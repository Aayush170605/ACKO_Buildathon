"""The worker: runs the jobs of the queue (backend/queue.py). Start it with

    python -m backend.worker

Docker runs it as the `worker` service; `docker compose up --scale worker=3` runs three. Each worker
takes one job at a time: claim it, do the work with no transaction open, then record the result.
SIGTERM (docker compose stop) lets the current job finish first.

Besides the jobs, every worker now and then: says it is alive (table `workers`), gives back jobs whose
worker died (the reaper), puts the next hourly SLA run in the queue (once, whatever the number of
workers) and deletes old finished jobs.
"""

import contextlib
import json
import logging
import os
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from prometheus_client import start_http_server
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from . import metrics, models, queue
from .models import engine
from .settings import settings

log = logging.getLogger("claimdesk.worker")
IST = timezone(timedelta(hours=5, minutes=30))
HEARTBEAT_SECONDS = 15  # how often a running job and the worker itself say they are alive
ALIVE_SECONDS = 60  # a worker not seen for this long counts as gone
CLEAN_UP_SECONDS = 3600
METRICS_SECONDS = 15  # how often the queue depth is read for Prometheus


class Busy(Exception):  # noqa: N818 - not an error: the job waits
    """Raised by a handler that can't start yet. The job goes back to the queue and this try doesn't count."""

    def __init__(self, delay: float = 5.0):
        super().__init__(f"busy, again in {delay:.0f} s")
        self.delay = delay


@dataclass
class Handler:
    run: Callable[[queue.Claimed], None]
    on_dead: Callable[[queue.Claimed, str], None] | None = None  # tell whoever waits that it never finished


HANDLERS: dict[str, Handler] = {}


def handles(kind: str, on_dead: Callable[[queue.Claimed, str], None] | None = None):
    """@handles("sla_sweep") def ...(job): registers the function that runs jobs of that kind."""

    def register(fn: Callable[[queue.Claimed], None]) -> Callable[[queue.Claimed], None]:
        HANDLERS[kind] = Handler(fn, on_dead)
        return fn

    return register


def load_handlers() -> None:
    """The modules that register handlers. Imported here, not at the top, so they can import this module."""
    from . import agent, mail, sla  # noqa: F401


# ---------------------------------------------------------------- the hourly SLA run (D7)

SLA_KIND = "sla_sweep"


def schedule_sla(now: datetime | None = None) -> int | None:
    """Put the SLA run of the next full hour in the queue. Every worker does this; the key
    sla:<that hour> makes sure only one job exists for it. Never at start-up, always at the next hour."""
    at = (now or datetime.now(IST)).astimezone(IST).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    with Session(engine) as s, s.begin():
        return queue.enqueue(s, SLA_KIND, {"hour": at.strftime("%Y-%m-%dT%H:00")}, run_at=at, dedupe_key=f"sla:{at:%Y-%m-%dT%H}")


def is_online(session: Session) -> bool:
    """Is at least one worker running? The ops app says so when none is, instead of 'working' forever."""
    cutoff = func.now() - timedelta(seconds=ALIVE_SECONDS)
    return session.execute(select(models.Worker.worker_id).where(models.Worker.seen_at > cutoff).limit(1)).first() is not None


# ---------------------------------------------------------------- one worker


class Worker:
    def __init__(self, worker_id: str | None = None):
        self.id = worker_id or f"{socket.gethostname()}-{os.getpid()}"
        self.stopping = threading.Event()
        self._due: dict[str, float] = {}

    # --- alive

    def say_alive(self) -> None:
        with Session(engine) as s, s.begin():
            s.execute(
                insert(models.Worker).values(worker_id=self.id).on_conflict_do_update(index_elements=["worker_id"], set_={"seen_at": func.now()})
            )

    def say_gone(self) -> None:
        with Session(engine) as s, s.begin():
            s.execute(delete(models.Worker).where(models.Worker.worker_id == self.id))

    # --- one job

    def process(self, job: queue.Claimed) -> str:
        """Run one job and record how it went. Returns the outcome, also written to the log."""
        beat = threading.Event()
        threading.Thread(target=self._beat, args=(job, beat), daemon=True).start()
        started = time.monotonic()
        try:
            handler = HANDLERS.get(job.kind)
            if handler is None:
                raise LookupError(f"No handler for jobs of kind {job.kind!r}.")
            handler.run(job)
            outcome = "succeeded" if queue.complete(job) else "ignored (no longer ours)"
        except Busy as b:
            outcome = "busy" if queue.release(job, b.delay) else "ignored (no longer ours)"
        except Exception as e:  # noqa: BLE001 - any failure is recorded on the job, the worker carries on
            error = f"{type(e).__name__}: {e}"
            metrics.job_failures.labels(job.kind).inc()
            state = queue.fail(job, error)
            outcome = state or "ignored (no longer ours)"
            if state == "dead":
                self.tell_dead(job, error)
        finally:
            beat.set()
        seconds = time.monotonic() - started
        metrics.job_duration.labels(job.kind, outcome.split(" ")[0]).observe(seconds)  # "ignored (no longer ours)" → ignored
        self.log("job", job=job.id, kind=job.kind, attempt=job.attempts, ms=int((time.monotonic() - started) * 1000), outcome=outcome)
        return outcome

    def _beat(self, job: queue.Claimed, done: threading.Event) -> None:
        """Keep the job's lock fresh while it runs (C7: a review can take longer than the reaper waits)."""
        while not done.wait(HEARTBEAT_SECONDS):
            try:
                if not queue.heartbeat(job):
                    return
            except Exception:  # noqa: BLE001 - the database may be away for a moment; try again next beat
                log.debug("heartbeat failed", exc_info=True)

    def tell_dead(self, job: queue.Claimed, error: str) -> None:
        handler = HANDLERS.get(job.kind)
        if handler and handler.on_dead:
            try:
                handler.on_dead(job, error)
            except Exception:  # noqa: BLE001
                log.exception("Could not record the dead job %s", job.id)

    # --- housekeeping

    def _is_due(self, name: str, every: float) -> bool:
        now = time.monotonic()
        if now < self._due.get(name, 0):
            return False
        self._due[name] = now + every
        return True

    def maintain(self) -> None:
        if self._is_due("alive", HEARTBEAT_SECONDS):
            self.say_alive()
        if self._is_due("reap", 30):
            for job in queue.reap(settings.job_visibility_timeout):
                self.log("job", job=job.id, kind=job.kind, attempt=job.attempts, outcome="dead (worker stopped)")
                self.tell_dead(job, "The worker stopped while it ran this job.")
        if settings.sla_scheduler and self._is_due("sla", 60):
            schedule_sla()
        if self._is_due("clean", CLEAN_UP_SECONDS):
            queue.clean_up()
        if self._is_due("metrics", METRICS_SECONDS):
            sample_metrics()

    # --- the loop

    def run_once(self) -> bool:
        """Do one due job, if there is one."""
        job = queue.claim_next(self.id)
        if job is None:
            return False
        self.process(job)
        return True

    def run(self) -> None:
        self.log("start", sla_scheduler=settings.sla_scheduler, poll=settings.poll_interval)
        pause = settings.poll_interval
        while not self.stopping.is_set():
            try:
                self.maintain()
                if not self.run_once():
                    self.stopping.wait(settings.poll_interval)
                pause = settings.poll_interval
            except Exception as e:  # noqa: BLE001 - e.g. PostgreSQL restarting. Wait, then carry on
                self.log("error", error=f"{type(e).__name__}: {str(e)[:300]}", again_in=pause)
                self.stopping.wait(pause)
                pause = min(pause * 2, 30)
        with contextlib.suppress(Exception):  # the database may be the reason it stops
            self.say_gone()
        self.log("stop")

    def stop(self, *_: object) -> None:
        """SIGTERM or SIGINT: finish the current job, then leave."""
        self.stopping.set()

    def log(self, event: str, **fields: object) -> None:
        log.info(json.dumps({"event": event, "worker": self.id, **fields}, ensure_ascii=False, default=str))


def drain(worker_id: str = "drain", limit: int = 1000) -> int:
    """Run every job that is due now, one after another, in this thread. For tests and scripts."""
    load_handlers()
    w = Worker(worker_id)
    done = 0
    while done < limit and w.run_once():
        done += 1
    return done


def healthy(host: str | None = None) -> bool:
    """For Docker's health check: has a worker in this container said it is alive in the last minute?"""
    cutoff = func.now() - timedelta(seconds=ALIVE_SECONDS)
    with Session(engine) as s:
        mine = select(models.Worker.worker_id).where(
            models.Worker.worker_id.startswith(f"{host or socket.gethostname()}-"), models.Worker.seen_at > cutoff
        )
        return s.execute(mine.limit(1)).first() is not None


def sample_metrics() -> None:
    """Jobs by kind and status, and messages not emailed yet, read from the database (CP-25)."""
    with Session(engine) as s:
        rows = [
            (k, st, n)
            for k, st, n in s.execute(select(models.Job.kind, models.Job.status, func.count()).group_by(models.Job.kind, models.Job.status))
        ]
        pending = (
            s.scalar(select(func.count()).select_from(models.Notification).where(models.Notification.delivery_status.in_(("pending", "failed")))) or 0
        )
    metrics.sample_queue(rows, pending, list(HANDLERS))


def main(argv: list[str] | None = None) -> None:
    args = argv if argv is not None else sys.argv[1:]
    if args == ["--health"]:
        sys.exit(0 if healthy() else 1)
    if args == ["--handlers"]:  # the kinds of job this worker can run
        load_handlers()
        print(" ".join(sorted(HANDLERS)))
        return
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_handlers()
    metrics.start_at_zero(settings.groq_model, sorted(HANDLERS))
    start_http_server(metrics.WORKER_PORT)  # Prometheus reads this worker's numbers at :9101/metrics
    worker = Worker()
    signal.signal(signal.SIGTERM, worker.stop)
    signal.signal(signal.SIGINT, worker.stop)
    worker.run()


if __name__ == "__main__":
    # `python -m backend.worker` runs this file as __main__, a second copy of the module. The handlers
    # register themselves in backend.worker, so start that one.
    from backend.worker import main as start

    start()

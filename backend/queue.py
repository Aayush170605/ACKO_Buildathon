"""A job queue in PostgreSQL (CP-16). No Redis, no Celery: one table, `jobs`.

- enqueue() writes a job in the CALLER's transaction, so the job exists exactly when the change that
  needs it was saved. A second job with the same dedupe_key is quietly dropped.
- claim_next() hands one job to one worker (FOR UPDATE SKIP LOCKED, in a short transaction of its own).
- complete(), fail(), release() and heartbeat() only touch a job that this worker still holds: same
  locked_by and same attempt. A worker that was too slow, whose job went to another worker, changes nothing.
- reap() gives jobs back whose worker stopped sending heartbeats, or marks them dead when their tries are used up.

A job can run more than once (a worker can die after the work but before complete()), so every handler
must be safe to run twice.
"""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from . import models
from .models import engine

BASE_DELAY = 5  # seconds before the first retry; doubles with every attempt
MAX_DELAY = 600  # never wait more than 10 minutes between tries
KEEP_FINISHED = timedelta(days=7)  # longer than any dedupe key has to last (the SLA key: one hour)
ERROR_LENGTH = 2000


@dataclass(frozen=True)
class Claimed:
    """A job as one worker holds it. `attempts` counts this run too."""

    id: int
    kind: str
    payload: dict
    attempts: int
    max_attempts: int
    locked_by: str


def enqueue(
    session: Session, kind: str, payload: dict | None = None, *, run_at: datetime | None = None, dedupe_key: str | None = None, max_attempts: int = 5
) -> int | None:
    """Add a job in the caller's transaction. Returns its id, or None when the dedupe key is taken.
    INSERT ... ON CONFLICT DO NOTHING: catching a duplicate-key error instead would break the caller's transaction."""
    stmt = (
        insert(models.Job)
        .values(kind=kind, payload=payload or {}, run_at=run_at or func.now(), dedupe_key=dedupe_key, max_attempts=max_attempts)
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
        .returning(models.Job.id)
    )
    return session.execute(stmt).scalar()


def claim_next(worker_id: str) -> Claimed | None:
    """The oldest job that is due, for this worker alone. Committed at once, so no transaction stays open
    while the work runs."""
    with Session(engine) as s, s.begin():
        job = s.execute(
            select(models.Job)
            .where(models.Job.status == "queued", models.Job.run_at <= func.now())
            .order_by(models.Job.run_at, models.Job.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalar()
        if job is None:
            return None
        job.status, job.locked_at, job.locked_by, job.updated_at = "running", func.now(), worker_id, func.now()
        job.attempts += 1
        return Claimed(job.id, job.kind, dict(job.payload), job.attempts, job.max_attempts, worker_id)


def _held(job: Claimed):
    """UPDATE ... for a job this worker still holds."""
    return update(models.Job).where(
        models.Job.id == job.id, models.Job.status == "running", models.Job.locked_by == job.locked_by, models.Job.attempts == job.attempts
    )


def _rows(s: Session, stmt) -> int:
    result: CursorResult = s.execute(stmt)  # type: ignore[assignment]  # an UPDATE or DELETE has a row count
    return result.rowcount


def _change(stmt) -> bool:
    with Session(engine) as s, s.begin():
        return _rows(s, stmt) == 1


def complete(job: Claimed) -> bool:
    """Done. False if the job was no longer this worker's (then nothing changed)."""
    return _change(_held(job).values(status="succeeded", locked_at=None, last_error=None, updated_at=func.now()))


def backoff(attempts: int) -> float:
    """Seconds before the next try: 10, 20, 40 ... at most 10 minutes, plus up to 5 seconds of jitter,
    so jobs that failed together don't all come back at the same moment."""
    return min(BASE_DELAY * 2**attempts, MAX_DELAY) + random.uniform(0, BASE_DELAY)  # noqa: S311 (not for security)


def fail(job: Claimed, error: str) -> str | None:
    """Try again later, or "dead" once the tries are used up. Returns the new state, None if the job was
    no longer this worker's."""
    if job.attempts >= job.max_attempts:
        values: dict = {"status": "dead"}
    else:
        values = {"status": "queued", "run_at": func.now() + timedelta(seconds=backoff(job.attempts))}
    ok = _change(_held(job).values(**values, locked_at=None, last_error=error[:ERROR_LENGTH], updated_at=func.now()))
    return values["status"] if ok else None


def release(job: Claimed, delay: float) -> bool:
    """Give the job back untouched (it could not start, e.g. another copilot review is running).
    This try does not count."""
    return _change(
        _held(job).values(
            status="queued", attempts=job.attempts - 1, run_at=func.now() + timedelta(seconds=delay), locked_at=None, updated_at=func.now()
        )
    )


def heartbeat(job: Claimed) -> bool:
    """Still working on it: keeps the reaper away from a long job (a copilot review can take minutes)."""
    return _change(_held(job).values(locked_at=func.now()))


def reap(timeout_seconds: int) -> list[Claimed]:
    """Jobs whose worker went quiet for longer than the timeout: back in the queue, or dead when their tries
    are used up. Returns the dead ones, so the caller can tell whoever waits for them."""
    dead = []
    with Session(engine) as s, s.begin():
        stuck = s.execute(
            select(models.Job)
            .where(models.Job.status == "running", models.Job.locked_at < func.now() - timedelta(seconds=timeout_seconds))
            .with_for_update(skip_locked=True)
        ).scalars()
        for job in stuck:
            job.last_error = f"The worker {job.locked_by} stopped answering while it ran this job."
            job.locked_at, job.updated_at = None, func.now()
            if job.attempts >= job.max_attempts:
                job.status = "dead"
                dead.append(Claimed(job.id, job.kind, dict(job.payload), job.attempts, job.max_attempts, job.locked_by or ""))
            else:
                job.status, job.run_at = "queued", func.now()
    return dead


def clean_up() -> int:
    """Delete finished jobs after a week, and idempotency keys after their 24 hours."""
    with Session(engine) as s, s.begin():
        old = _rows(s, delete(models.Job).where(models.Job.status.in_(("succeeded", "dead")), models.Job.updated_at < func.now() - KEEP_FINISHED))
        s.execute(delete(models.IdempotencyKey).where(models.IdempotencyKey.created_at < func.now() - timedelta(hours=24)))
        return old


def counts() -> dict[str, int]:
    """How many jobs are in each state."""
    with Session(engine) as s:
        rows = s.execute(select(models.Job.status, func.count()).group_by(models.Job.status))
        return {status: n for status, n in rows}  # noqa: C416 - typed rows, not plain pairs

"""The job queue and the worker (CP-16) and the hourly SLA run on it (CP-17)."""

import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend import models, queue, sla, worker
from backend.models import engine

IST = timezone(timedelta(hours=5, minutes=30))


def job_row(session, job_id):
    session.expire_all()
    return session.get_one(models.Job, job_id)


def add(session, kind="test", payload=None, **kw):
    job_id = queue.enqueue(session, kind, payload or {}, **kw)
    session.commit()
    return job_id


@pytest.fixture
def handler(monkeypatch):
    """A job kind "test" whose handler records what it ran. done.fail makes the next runs raise."""

    class Done(list):
        fail: Exception | None = None

    done = Done()

    def run(job):
        if done.fail:
            raise done.fail
        done.append(job.payload.get("n", job.id))

    monkeypatch.setitem(worker.HANDLERS, "test", worker.Handler(run))
    return done


# ---------- enqueue


def test_a_job_exists_only_if_the_change_that_needs_it_was_saved(session):
    queue.enqueue(session, "test", {"n": 1})
    session.rollback()
    assert session.scalar(select(func.count()).select_from(models.Job)) == 0
    queue.enqueue(session, "test", {"n": 1})
    session.commit()
    assert session.scalar(select(func.count()).select_from(models.Job)) == 1


def test_a_second_job_with_the_same_key_is_dropped_without_breaking_the_transaction(session):
    first = queue.enqueue(session, "test", dedupe_key="once")
    assert queue.enqueue(session, "test", dedupe_key="once") is None
    session.add(models.UserEvent(actor="test", action="ADDED", username="x"))  # the caller's transaction still works
    session.commit()
    assert first and session.scalar(select(func.count()).select_from(models.Job)) == 1


# ---------- taking, finishing, failing


def test_only_due_jobs_are_handed_out_one_worker_each(session):
    later = add(session, run_at=datetime.now(IST) + timedelta(hours=1))
    now = add(session)
    job = queue.claim_next("w1")
    assert (job.id, job.attempts, job.locked_by) == (now, 1, "w1")
    assert queue.claim_next("w2") is None  # the other one isn't due yet
    row = job_row(session, now)
    assert (row.status, row.locked_by) == ("running", "w1") and row.locked_at is not None
    assert job_row(session, later).status == "queued"


def test_a_finished_job_is_marked_succeeded(session):
    add(session)
    job = queue.claim_next("w1")
    assert queue.complete(job)
    assert job_row(session, job.id).status == "succeeded"


@pytest.mark.parametrize("attempts, seconds", [(1, 10), (2, 20), (3, 40), (6, 320), (7, 600), (20, 600)])
def test_the_wait_before_a_retry_doubles_up_to_ten_minutes(monkeypatch, attempts, seconds):
    monkeypatch.setattr(queue.random, "uniform", lambda a, b: 0)
    assert queue.backoff(attempts) == seconds
    monkeypatch.setattr(queue.random, "uniform", lambda a, b: b)
    assert queue.backoff(attempts) == seconds + queue.BASE_DELAY  # jitter of up to 5 seconds


def test_a_failed_job_comes_back_later_then_goes_dead(session, monkeypatch):
    monkeypatch.setattr(queue.random, "uniform", lambda a, b: 0)
    job_id = add(session, max_attempts=2)
    job = queue.claim_next("w1")
    assert queue.fail(job, "x" * 3000) == "queued"
    row = job_row(session, job_id)
    wait = (row.run_at - row.updated_at).total_seconds()
    assert row.status == "queued" and len(row.last_error) == 2000 and 9 < wait < 11
    assert queue.claim_next("w1") is None  # not before its time
    session.execute(update(models.Job).values(run_at=func.now()))
    session.commit()
    job = queue.claim_next("w1")
    assert job.attempts == 2 and queue.fail(job, "again") == "dead"
    assert (job_row(session, job_id).status, job_row(session, job_id).last_error) == ("dead", "again")


def test_a_job_that_could_not_start_goes_back_without_using_a_try(session):
    job_id = add(session)
    job = queue.claim_next("w1")
    assert queue.release(job, 30)
    row = job_row(session, job_id)
    assert (row.status, row.attempts) == ("queued", 0) and row.run_at > row.updated_at


# ---------- workers that die


def test_the_reaper_gives_back_a_job_whose_worker_went_quiet(session):
    job_id = add(session)
    job = queue.claim_next("w1")
    assert queue.reap(600) == []  # still fresh
    session.execute(update(models.Job).values(locked_at=func.now() - timedelta(minutes=11)))
    session.commit()
    assert queue.reap(600) == []
    row = job_row(session, job_id)
    assert row.status == "queued" and "w1 stopped answering" in row.last_error
    again = queue.claim_next("w2")
    assert (again.id, again.attempts) == (job.id, 2)
    # the first worker wakes up and tries to report: nothing changes, the job is w2's now
    assert not queue.complete(job) and queue.fail(job, "late") is None and not queue.heartbeat(job)
    assert queue.complete(again) and job_row(session, job_id).status == "succeeded"


def test_the_reaper_marks_a_job_dead_when_its_tries_are_used_up(session):
    job_id = add(session, max_attempts=1)
    queue.claim_next("w1")
    session.execute(update(models.Job).values(locked_at=func.now() - timedelta(minutes=11)))
    session.commit()
    [dead] = queue.reap(600)
    assert dead.id == job_id and job_row(session, job_id).status == "dead"


def test_a_heartbeat_keeps_a_long_job_away_from_the_reaper(session):
    add(session)
    job = queue.claim_next("w1")
    session.execute(update(models.Job).values(locked_at=func.now() - timedelta(minutes=11)))
    session.commit()
    assert queue.heartbeat(job)
    assert queue.reap(600) == [] and job_row(session, job.id).status == "running"


def test_the_worker_beats_while_a_job_runs(session, monkeypatch):
    beats = []
    monkeypatch.setattr(worker, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(worker.queue, "heartbeat", lambda job: beats.append(job.id) or len(beats) < 3)
    monkeypatch.setitem(worker.HANDLERS, "slow", worker.Handler(lambda job: threading.Event().wait(0.4)))
    add(session, "slow")
    worker.Worker("w1").run_once()
    assert len(beats) == 3  # it stops beating once the job is no longer its own


# ---------- the worker


def test_two_hundred_jobs_four_workers_each_job_once(session, handler):
    for n in range(200):
        queue.enqueue(session, "test", {"n": n})
    session.commit()

    def work(name):
        w = worker.Worker(name)
        while w.run_once():
            pass

    threads = [threading.Thread(target=work, args=(f"w{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert sorted(handler) == list(range(200))
    assert queue.counts() == {"succeeded": 200}
    assert len(set(session.scalars(select(models.Job.locked_by)))) > 1  # really shared out


def test_a_failing_job_is_retried_and_finally_reported_dead(session, handler, monkeypatch):
    told = []
    monkeypatch.setitem(worker.HANDLERS, "test", worker.Handler(worker.HANDLERS["test"].run, lambda job, error: told.append((job.id, error))))
    handler.fail = RuntimeError("SMTP down")
    job_id = add(session, max_attempts=2)
    w = worker.Worker("w1")
    assert w.process(queue.claim_next("w1")) == "queued"
    session.execute(update(models.Job).values(run_at=func.now()))
    session.commit()
    assert w.process(queue.claim_next("w1")) == "dead"
    assert told == [(job_id, "RuntimeError: SMTP down")]


def test_a_busy_handler_puts_its_job_back(session, monkeypatch):
    def busy(job):
        raise worker.Busy(20)

    monkeypatch.setitem(worker.HANDLERS, "test", worker.Handler(busy))
    job_id = add(session)
    assert worker.Worker("w1").run_once()
    assert (job_row(session, job_id).status, job_row(session, job_id).attempts) == ("queued", 0)


def test_a_job_of_an_unknown_kind_fails(session):
    job_id = add(session, "nobody-knows")
    assert worker.Worker("w1").process(queue.claim_next("w1")) == "queued"
    assert "No handler" in job_row(session, job_id).last_error


def test_the_worker_says_when_it_is_alive_and_when_it_leaves(session):
    assert not worker.is_online(session)
    w = worker.Worker("w1")
    w.maintain()
    assert worker.is_online(session)
    session.execute(update(models.Worker).values(seen_at=func.now() - timedelta(minutes=2)))
    session.commit()
    assert not worker.is_online(session)  # gone quiet = gone
    w.say_gone()
    assert session.scalar(select(func.count()).select_from(models.Worker)) == 0


def test_the_worker_rides_out_a_database_outage_and_stops_when_told(session, handler, monkeypatch):
    calls = {"n": 0}
    real = queue.claim_next

    def flaky(worker_id):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("SELECT", {}, Exception("the database is restarting"))
        job = real(worker_id)
        if job is None:
            w.stop()
        return job

    monkeypatch.setattr(worker.queue, "claim_next", flaky)
    add(session, payload={"n": 7})
    w = worker.Worker("w1")
    w.run()
    assert handler == [7] and calls["n"] >= 3
    assert session.scalar(select(func.count()).select_from(models.Worker)) == 0  # it said goodbye


def test_old_finished_jobs_and_keys_are_deleted(session):
    old, fresh = add(session), add(session)
    session.execute(update(models.Job).values(status="succeeded"))
    session.execute(update(models.Job).where(models.Job.id == old).values(updated_at=func.now() - timedelta(days=8)))
    session.add_all(
        [
            models.IdempotencyKey(key="a", subject="x", method="POST", path="/", request_hash="h", status_code=200, response_body={}),
            models.IdempotencyKey(
                key="b",
                subject="x",
                method="POST",
                path="/",
                request_hash="h",
                status_code=200,
                response_body={},
                created_at=func.now() - timedelta(hours=25),
            ),
        ]
    )
    session.commit()
    assert queue.clean_up() == 1
    assert session.scalars(select(models.Job.id)).all() == [fresh]
    assert session.scalars(select(models.IdempotencyKey.key)).all() == ["a"]


# ---------- the hourly SLA run (D7)


def test_the_sla_run_is_planned_once_for_the_next_full_hour(session):
    at = datetime(2026, 12, 17, 10, 0, 0, tzinfo=IST)
    assert worker.schedule_sla(at)
    assert worker.schedule_sla(at + timedelta(minutes=59)) is None  # three workers, one job
    assert worker.schedule_sla(at + timedelta(minutes=30)) is None
    job = session.scalars(select(models.Job)).one()
    assert (job.kind, job.dedupe_key, job.run_at) == ("sla_sweep", "sla:2026-12-17T11", datetime(2026, 12, 17, 11, tzinfo=IST))
    assert worker.schedule_sla(at + timedelta(hours=1))  # the hour after that is a new job


def test_the_worker_plans_the_sla_run_only_when_it_is_switched_on(session, monkeypatch):
    monkeypatch.setattr(worker, "settings", worker.settings.__class__(**{**worker.settings.__dict__, "sla_scheduler": False}))
    worker.Worker("w1").maintain()
    assert session.scalar(select(func.count()).select_from(models.Job)) == 0
    monkeypatch.setattr(worker, "settings", worker.settings.__class__(**{**worker.settings.__dict__, "sla_scheduler": True}))
    worker.Worker("w1").maintain()
    assert session.scalars(select(models.Job.kind)).all() == ["sla_sweep"]


def test_the_sla_job_runs_the_sla_rules(session):
    job_id = add(session, "sla_sweep")
    worker.drain()
    assert job_row(session, job_id).status == "succeeded"
    session.expire_all()
    # with today's real date every seeded claim waiting on documents is long overdue
    assert session.get_one(models.Claim, "CL-0113").status == "AUTO_CLOSED"


def test_two_sla_runs_take_turns(session):
    with engine.connect() as other:
        other.execute(select(func.pg_advisory_lock(sla.SLA_LOCK)))
        done = threading.Event()

        def run():
            with Session(engine) as s:
                sla.run_sla(s, "2026-12-12T18:00:00")
            done.set()

        t = threading.Thread(target=run)
        t.start()
        assert not done.wait(0.5)  # waits for the other run
        other.execute(select(func.pg_advisory_unlock(sla.SLA_LOCK)))
        other.commit()
        t.join(10)
    assert done.is_set()


def test_nothing_runs_the_sla_rules_inside_the_api(client):
    from backend import main

    assert not hasattr(main, "_hourly_sla")  # the worker does it now, once per hour however many APIs run


def test_the_command_starts_a_worker_that_knows_every_job():
    """`python -m backend.worker` runs the file as __main__: its handlers must still be found."""
    import os
    import subprocess
    import sys

    out = subprocess.run(
        [sys.executable, "-m", "backend.worker", "--handlers"], capture_output=True, text=True, env=os.environ, check=True, timeout=60
    )
    assert set(out.stdout.split()) == {"copilot_followup", "copilot_review", "outbox_dispatch", "sla_sweep"}


def test_the_health_check_looks_for_this_containers_worker(session, monkeypatch):
    assert not worker.healthy("box")
    worker.Worker("box-1").say_alive()
    assert worker.healthy("box") and not worker.healthy("other")
    with pytest.raises(SystemExit) as out:
        monkeypatch.setattr(worker.socket, "gethostname", lambda: "box")
        worker.main(["--health"])
    assert out.value.code == 0


def test_while_the_database_is_away_the_api_says_503(api, monkeypatch):
    from sqlalchemy.exc import OperationalError

    from backend import main

    def away(*a, **k):
        raise OperationalError("SELECT 1", {}, ConnectionRefusedError("connection refused"))

    monkeypatch.setattr(main.Session, "scalar", away)
    r = api.nobody.get("/api/health")
    assert r.status_code == 503 and r.headers["Retry-After"] == "5" and "not answering" in r.json()["detail"]

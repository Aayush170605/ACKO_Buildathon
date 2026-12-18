"""Prometheus metrics (CP-25): what is counted, by which labels, and that no claim id becomes a label."""

import re

import pytest
from prometheus_client import REGISTRY, generate_latest
from sqlalchemy.orm import Session

from backend import mail, metrics, models, worker

FAST_TRACK = {
    "policy_no": "MP-1004",
    "claim_type": "glass",
    "incident_date": "2026-12-10",
    "garage_id": "G-07",
    "documents_submitted": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "estimate": [{"item": "Windscreen", "part_type": "glass", "amount_inr": 9000}],
}


def value(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0


def test_requests_are_counted_by_route_template(api):
    before = value("http_requests_total", method="GET", route="/api/claims/{claim_id}", status="2xx")
    api.viewer.get("/api/claims/CL-0115")
    api.viewer.get("/api/claims/CL-0116")
    assert value("http_requests_total", method="GET", route="/api/claims/{claim_id}", status="2xx") == before + 2
    seconds = value("http_request_duration_seconds_count", method="GET", route="/api/claims/{claim_id}", status="2xx")
    assert seconds >= 2


def test_errors_and_unknown_paths_share_labels(api):
    before_404 = value("http_requests_total", method="GET", route="/api/claims/{claim_id}", status="4xx")
    api.viewer.get("/api/claims/CL-9999")
    assert value("http_requests_total", method="GET", route="/api/claims/{claim_id}", status="4xx") == before_404 + 1
    before = value("http_requests_total", method="GET", route="unmatched", status="4xx")
    api.nobody.get("/no/such/page/CL-0115")
    api.nobody.get("/another/one")
    assert value("http_requests_total", method="GET", route="unmatched", status="4xx") == before + 2


def test_the_metrics_page_has_no_claim_id_or_user_in_any_label(api):
    api.viewer.get("/api/claims/CL-0115")
    api.customer("MP-1004").post("/api/claims", FAST_TRACK)
    worker.drain()
    text = api.nobody.get("/metrics").text
    labels = " ".join(re.findall(r"\{([^}]*)\}", text))
    assert "http_requests_total" in text and "job_duration_seconds" in text
    assert not re.search(r"CL-\d|MP-\d|CU-\d|aayush|aarushi|avinash|@", labels)


@pytest.mark.usefixtures("filed_on_12_dec")
def test_jobs_and_email_are_timed_and_failures_counted(api, monkeypatch):
    done = value("job_duration_seconds_count", kind="outbox_dispatch", outcome="queued")
    failures = value("job_failures_total", kind="outbox_dispatch")

    def down(*a, **k):
        raise ConnectionRefusedError("Mailpit is stopped")

    monkeypatch.setattr(mail.smtplib, "SMTP", down)
    api.customer("MP-1004").post("/api/claims", FAST_TRACK)  # two messages, two email jobs
    worker.drain()
    assert value("job_failures_total", kind="outbox_dispatch") == failures + 2
    assert value("job_duration_seconds_count", kind="outbox_dispatch", outcome="queued") == done + 2


@pytest.mark.usefixtures("filed_on_12_dec")
def test_queue_depth_and_pending_email_are_read_from_the_database(api, session, monkeypatch):
    monkeypatch.setattr(mail.smtplib, "SMTP", None)  # nothing is sent: the jobs stay queued
    api.customer("MP-1004").post("/api/claims", FAST_TRACK)
    worker.sample_metrics()
    assert value("jobs_queue_depth", kind="outbox_dispatch", status="queued") == 2
    assert value("jobs_queue_depth", kind="copilot_review", status="queued") == 0  # every kind is there, 0 included
    assert value("outbox_pending") == 2


def test_model_calls_count_tokens_and_failed_checks():
    before = value("llm_tokens_total", direction="prompt", model="m")
    metrics.llm_call("m", {"prompt_tokens": 1200, "completion_tokens": 80}, 900)
    assert value("llm_tokens_total", direction="prompt", model="m") == before + 1200
    assert value("llm_tokens_total", direction="completion", model="m") >= 80
    failed = value("copilot_guardrail_failures_total", check="Amount matches the calculator")
    metrics.guardrail_failures([{"ok": False, "check": "Amount matches the calculator"}, {"ok": True, "check": "Other"}])
    assert value("copilot_guardrail_failures_total", check="Amount matches the calculator") == failed + 1
    assert value("copilot_guardrail_failures_total", check="Other") == 0


def test_with_several_processes_the_numbers_are_added_up(tmp_path, monkeypatch):
    """Multiprocess mode, as in the api container: two processes' files, one total."""
    import json
    import subprocess
    import sys

    script = (
        "from backend import metrics; metrics.observe_request('GET', '/api/health', 200, 0.01); "
        "metrics.observe_request('GET', '/api/health', 200, 0.02)"
    )
    env = {**__import__("os").environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path)}
    for _ in range(2):  # two separate processes, like two gunicorn workers
        subprocess.run([sys.executable, "-c", script], env=env, check=True, timeout=60)  # noqa: S603 - our own interpreter and code
    reader = (
        "from backend import metrics; import json; body, _ = metrics.exposition(); "
        "print(json.dumps([l for l in body.decode().splitlines() if l.startswith('http_requests_total{')]))"
    )
    out = subprocess.run([sys.executable, "-c", reader], env=env, check=True, capture_output=True, text=True, timeout=60)  # noqa: S603 - our own code
    lines = json.loads(out.stdout)
    assert any('route="/api/health"' in line and line.endswith(" 4.0") for line in lines), lines


def test_a_finished_review_is_counted(session):
    from backend import agent

    before = value("copilot_reviews_total", status="error")
    with Session(models.engine) as s, s.begin():
        r = models.AgentRun(claim_id="CL-0115", surveyor="Aarushi", status="running", started_at="2026-12-17T10:00:00", messages_json=[])
        s.add(r)
        s.flush()
        run_id = r.id
    agent._finish(run_id, "error", "test")
    assert value("copilot_reviews_total", status="error") == before + 1


def test_gunicorn_starts_with_an_empty_folder_and_forgets_stopped_processes(tmp_path, monkeypatch):
    import importlib.util
    from types import SimpleNamespace

    spec = importlib.util.spec_from_file_location("gunicorn_conf", "backend/gunicorn.conf.py")
    conf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conf)
    folder = tmp_path / "metrics"
    folder.mkdir()
    (folder / "counter_123.db").write_text("old numbers")
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(folder))
    conf.on_starting(None)
    assert folder.exists() and not list(folder.iterdir())
    gone = []
    monkeypatch.setattr("prometheus_client.multiprocess.mark_process_dead", gone.append)
    conf.child_exit(None, SimpleNamespace(pid=4321))
    assert gone == [4321]
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR")
    conf.on_starting(None)  # without the setting: nothing to do
    conf.child_exit(None, SimpleNamespace(pid=1))
    assert gone == [4321]


def test_a_starting_worker_creates_its_counters_at_zero():
    metrics.start_at_zero("test-model", ["outbox_dispatch"])
    text = generate_latest().decode()
    assert 'copilot_reviews_total{status="done"}' in text
    assert 'llm_tokens_total{direction="prompt",model="test-model"}' in text
    assert 'job_failures_total{kind="outbox_dispatch"}' in text

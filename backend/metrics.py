"""Prometheus metrics (CP-25).

The API runs several gunicorn processes, so it uses prometheus_client's multiprocess mode:
PROMETHEUS_MULTIPROC_DIR is set on the api service only (docker-compose.yml), gunicorn.conf.py empties
that folder at start and marks a stopped process dead, and /metrics adds up every process.
A worker is one process with its own port (9101); several workers are told apart by Prometheus.

Labels are never a claim id, a user or a raw path: only the route template ("/api/claims/{claim_id}"),
the method, the status class, a job kind, a model name or a check name. All of those are a short,
fixed list, so the number of series stays small.
"""

import os

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)

WORKER_PORT = 9101
SECONDS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
LONG_SECONDS = (0.05, 0.25, 1, 2.5, 5, 10, 30, 60, 120, 300, 600)

# ---- API
http_request_duration = Histogram("http_request_duration_seconds", "Time to answer a request", ["method", "route", "status"], buckets=SECONDS)
http_requests = Counter("http_requests_total", "Requests answered", ["method", "route", "status"])

# ---- worker (sampled from the jobs table every 15 s, so every worker reports the same number: use max())
jobs_queue_depth = Gauge("jobs_queue_depth", "Jobs by kind and status", ["kind", "status"], multiprocess_mode="max")
outbox_pending = Gauge("outbox_pending", "Messages not emailed yet (pending or failed)", multiprocess_mode="max")
job_duration = Histogram("job_duration_seconds", "Time a job took", ["kind", "outcome"], buckets=LONG_SECONDS)
job_failures = Counter("job_failures_total", "Job tries that failed", ["kind"])

# ---- copilot (runs on the worker)
llm_tokens = Counter("llm_tokens_total", "Tokens to and from the model", ["direction", "model"])
llm_request_duration = Histogram("llm_request_duration_seconds", "Time of one model call", buckets=LONG_SECONDS)
copilot_reviews = Counter("copilot_reviews_total", "Copilot runs that ended", ["status"])
copilot_guardrail_failures = Counter("copilot_guardrail_failures_total", "Draft checks that failed", ["check"])

UNMATCHED = "unmatched"


def start_at_zero(model: str, job_kinds: list[str]) -> None:
    """Creates the worker's counter series at 0 when it starts.

    Prometheus's increase() can't see the first step of a series that appears already at 1, so a worker
    that finishes one review an hour would report none, and tokens per review would look far too high.
    """
    for status in ("done", "error"):
        copilot_reviews.labels(status)
    for direction in ("prompt", "completion"):
        llm_tokens.labels(direction, model)
    for kind in job_kinds:
        job_failures.labels(kind)


def status_class(code: int) -> str:
    return f"{code // 100}xx"


def observe_request(method: str, route: str, code: int, seconds: float) -> None:
    labels = (method, route, status_class(code))
    http_request_duration.labels(*labels).observe(seconds)
    http_requests.labels(*labels).inc()


def llm_call(model: str, usage: dict, ms: int) -> None:
    llm_tokens.labels("prompt", model).inc(usage.get("prompt_tokens", 0))
    llm_tokens.labels("completion", model).inc(usage.get("completion_tokens", 0))
    llm_request_duration.observe(ms / 1000)


def guardrail_failures(checks: list[dict]) -> None:
    for c in checks:
        if not c.get("ok"):
            copilot_guardrail_failures.labels(c.get("check", "?")).inc()


def sample_queue(rows: list[tuple[str, str, int]], pending_mail: int, kinds: list[str]) -> None:
    """Every kind and status gets a number, 0 included, so a finished queue reads 0 and not 'no data'."""
    from .models import JOB_STATES

    seen = {(k, st): n for k, st, n in rows}
    for kind in sorted(set(kinds) | {k for k, _, _ in rows}):
        for st in JOB_STATES:
            jobs_queue_depth.labels(kind, st).set(seen.get((kind, st), 0))
    outbox_pending.set(pending_mail)


def exposition() -> tuple[bytes, str]:
    """The text Prometheus reads. In multiprocess mode, the sum over every API process."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST

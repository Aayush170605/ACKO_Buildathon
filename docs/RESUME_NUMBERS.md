# Numbers for a CV or an interview, and where each comes from

Only numbers from a real run whose output is in this repository. If a number isn't here, don't quote it.
Each line says the file to open and how to get the number again.

## What was built

| Claim | Source |
|---|---|
| Car insurance claims app with two front ends (customer, operations), one FastAPI backend and PostgreSQL 16 | `docker-compose.yml`, `backend/` |
| 10 database migrations, all through Alembic | `backend/migrations/versions/` (10 files) |
| 48 API endpoints, each with a role rule that a test checks against the table | `docs/rbac.md`, `tests/test_rbac.py` |
| PostgreSQL job queue (`FOR UPDATE SKIP LOCKED`), workers that scale out, retries with backoff, idempotency keys, optimistic locking | `backend/queue.py`, `backend/worker.py`, `backend/idempotency.py`, `tests/test_queue.py` |
| LLM claims copilot with 8 read-only tools; the server checks every draft (amount against the calculator, real clauses, evidence from tools it actually called, plain customer message); a person makes every decision | `backend/agent.py` (`TOOLS`, `guardrails`) |
| Prometheus metrics on the API and every worker, a 16-panel Grafana dashboard loaded from files | `backend/metrics.py`, `observability/` |

## Tests

| Number | Source |
|---|---|
| 856 automated tests, 97% of the backend covered, on a real PostgreSQL database; none calls the LLM | `./venv/bin/pytest --cov=backend` (17 Dec 2026). CI fails under 95% (`.github/workflows/ci.yml`) |
| The kit's checker: 7 of 7 practice claims match | `python3 Python_CheckingScript.py http://localhost:8011` |
| Our checker: 51 of 51 checks, 53 of 53 with a Groq key | `python3 Demo_CheckingScript.py http://localhost:8000` |

## Load test (k6, through nginx, 50 virtual users, 3 workers on)

Source: `load/results/2026-12-17-run1.json` … `run3.json` and `2026-12-17-runs.log`, explained in [PERFORMANCE.md](PERFORMANCE.md). Medians of three runs on one laptop (Apple M2).

| Number | |
|---|---|
| about 11,200 requests per run, 0 failed | 11,175 / 11,211 / 11,164 |
| 41.3 requests per second | median |
| p50 6.0 ms, p95 15.5 ms, p99 40.3 ms | median of the three runs |
| every email job sent within 10 s of the run's end | 0 open jobs after each run |

These are one laptop's numbers with everything on it, not a production capacity.

## Copilot evaluation

Source: `evals/results/2026-12-17-gpt-oss-120b-ci.jsonl` and its `-summary.json`, explained in [EVALS.md](EVALS.md).

| Number | |
|---|---|
| A 60-case golden set with a fixed dev/test split; labels from the rules engine, 11 judgement cases labelled by a person | `evals/golden/claims.jsonl`, `evals/golden/README.md` |
| First run: **N = 11** of the 20 CI cases (Groq's free-tier daily limit stopped it) | the summary file |
| Decision agreement 63.6% (7 of 11) | `decision_agreement_pct` |
| Every draft the copilot handed in passed the server's checks; 3 of 11 runs ended without a draft and count as failures (final checks 72.7%) | `final_checks_pass_pct`, `runs_without_a_draft` |
| About 23,000 tokens and a median of 100 s per review on the free tier | `tokens_mean`, `seconds_p50` |

N = 11 is small. Say "first run, 11 cases" whenever you quote these, and update this table when the run is complete.

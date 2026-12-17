# Performance: the k6 load test (CP-21)

Every number on this page comes from a file in [`load/results/`](../load/results/): the raw k6 summaries
(`2026-12-17-run1.json` … `run3.json`) and the log of the three runs (`2026-12-17-runs.log`). Nothing is
rounded up or estimated.

## Result

| | Run 1 | Run 2 | Run 3 | **Median** |
|---|---|---|---|---|
| Requests | 11,175 | 11,211 | 11,164 | **11,175** |
| Requests per second | 41.1 | 41.4 | 41.3 | **41.3** |
| Failed requests | 0.00% | 0.00% | 0.00% | **0.00%** |
| p50 (ms) | 5.5 | 6.0 | 6.1 | **6.0** |
| p95 (ms) | 14.6 | 15.5 | 15.8 | **15.5** |
| p99 (ms) | 44.0 | 31.5 | 40.3 | **40.3** |
| Slowest (ms) | 200.9 | 145.6 | 477.1 | **200.9** |
| Claims at the start → end | 13 → 1115 | 13 → 1155 | 13 → 1134 | |
| Email jobs still open 10 s after the run | 0 | 0 | 0 | |
| k6 pass marks met (exit code 0) | yes | yes | yes | |

## What was measured

| | |
|---|---|
| Script | [`load/load.js`](../load/load.js): up to 50 virtual users. 1 minute rising to 50, 3 minutes at 50, 30 seconds down. Each user waits 0.5–1.5 s between requests |
| Mix | 50% claims list by status (`GET /api/claims?status=…&limit=50`, staff), 25% one claim (`GET /api/claims/{id}`, staff), 15% payout preview (`POST /api/payout-preview`, customer), 10% new claims (`POST /api/claims`, customer, each with an `Idempotency-Key`) |
| Not included | the copilot (`/api/agent/*`): it calls Groq, which is not our server, and its free tier would set the pace |
| Target | `http://web:3001`: through nginx, as a browser would, on the Compose network (not through Docker Desktop's port forwarding) |
| Pass marks | fewer than 1% failed requests, and 95% of requests under 300 ms |
| Before each run | `POST /api/admin/reset`, so every run starts with the 13 claims of the data kit |
| Hourly SLA run | off (`CLAIMDESK_SLA_SCHEDULER=off`), so it can't change claims during a run |
| Worker | **on**, 3 of them: every claim filed also writes an email job, and the workers send it to Mailpit during the run |

From the run log:

```
machine: Apple M2, 8 cores, 16 GB; Docker: 8 CPUs, 8319705088 bytes
stack: web (nginx) -> api (gunicorn, WEB_CONCURRENCY=2) -> postgres 16; workers: 3 running; hourly SLA run: off
k6 2.4.0 in Docker on the Compose network, BASE=http://web:3001
```

## How to run it again

The commands below start a separate Compose project on other ports, so the normal stack and its data are
not touched. From the repo root:

```bash
COMPOSE_PROJECT_NAME=claimdesk-p2 API_IMAGE=claimdesk-p2-api WEB_IMAGE=claimdesk-p2-web API_PORT=8020 CUSTOMER_PORT=3020 OPS_PORT=3021 MAILPIT_PORT=8026 MAILPIT_SMTP_PORT=1026 POSTGRES_PORT=5436 CLAIMDESK_SLA_SCHEDULER=off docker compose up --build -d --wait --scale worker=3
```
Smoke test first (1 user, 30 s, every request must answer 2xx):
```bash
docker run --rm --network claimdesk-p2_default -v "$PWD/load:/load:ro" -v "$PWD/load/results:/results" -e BASE=http://web:3001 grafana/k6:2.4.0 run /load/smoke.js
```
Then, three times, a reset followed by the load test (`OUT` names the raw file in `load/results/`):
```bash
TOKEN=$(curl -s -X POST localhost:3021/api/auth/login -d 'username=aayush&password=123' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
```
```bash
curl -s -X POST localhost:3021/api/admin/reset -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{}'
```
```bash
docker run --rm --network claimdesk-p2_default -v "$PWD/load:/load:ro" -v "$PWD/load/results:/results" -e BASE=http://web:3001 -e OUT=2026-12-17-run1.json grafana/k6:2.4.0 run /load/load.js
```
Afterwards, reset once more and remove the test project with its data:
```bash
COMPOSE_PROJECT_NAME=claimdesk-p2 docker compose down -v
```

## Reading it

- The medians are the median of the three runs, each run's own figure taken from its raw file.
- The run is on one laptop, with k6, nginx, the API, PostgreSQL, three workers and Mailpit sharing its CPUs.
  The numbers say how this build behaves on this machine, not what a server would do.

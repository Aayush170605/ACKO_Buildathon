# ClaimDesk: car insurance claims, both sides of the desk

[![CI](https://github.com/Aayush170605/ACKO_Buildathon/actions/workflows/ci.yml/badge.svg)](https://github.com/Aayush170605/ACKO_Buildathon/actions/workflows/ci.yml)

Built for the ACKO AI-led Buildathon (12 Dec 2026), then upgraded: PostgreSQL with migrations, logins with roles, Docker, a test suite that covers 98% of the backend, and one design for both apps.

- **Customer app** (`:3000`): customers have an account (email and password). Signing up asks for the first car's insurance straight away, **Add Vehicle Insurance** adds more cars to the same account, and a click on a car files or follows its claims, with nothing to type again. A claim is filed in small steps, one question per screen, with the claim so far beside it. **The customer never types a repair price.** They upload the garage's quotation, or pick one of our garages, each listed with its address and phone number. Once a surveyor prices the quotation, the customer sees the payout line by line, with the reason behind every deduction and what is left of the garage's bill, plus honest no-claim-bonus advice.
- **Ops app** (`:3001`): an overview of what comes first and why, a list for each kind of work, and one page per claim with the facts on the left and the next step on the right. Surveyors price the quotation and the rules run again. A **claims copilot (Level 3B)** investigates a claim with read-only tools and drafts a decision plus the customer message. A person uses, edits or drops that draft.
- **Backend** (`:8000`): FastAPI + PostgreSQL 16, one shared database. A claim filed at :3000 appears in the :3001 queue.

| Submission | Where |
|---|---|
| Product note (written before 11:30, unchanged since) | [PRODUCT_NOTE.md](PRODUCT_NOTE.md) |
| Decision log (5–8 lines on top, full running log below) | [DECISION_LOG.md](DECISION_LOG.md) |
| Screenshots of the running apps | [Screenshots](#screenshots) · `docs/screenshots/` |
| Copilot tool-call log | Ops app → **Copilot log**, the `agent_runs` / `agent_steps` tables, and `logs/copilot.jsonl` |
| Self-tests | `Python_CheckingScript.py` → **7/7** · `Demo_CheckingScript.py` → **51/51** (53/53 with a Groq key) · `pytest` → **769 tests** · load test → [docs/PERFORMANCE.md](docs/PERFORMANCE.md) |

---

## Run it (1 command)

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/), open and running. From the repo root:

```bash
./start.sh
```

The first run takes a minute or two. It writes `.env` (with a fresh login secret), builds two images, creates the tables, loads the data kit and waits until everything is healthy. Run it again after changing code.

| Open | Address | Log in as |
|---|---|---|
| Customer app | http://localhost:3000 | create an account, or a seeded customer such as `imran@gmail.com` / `123` (the login page lists all 12) |
| Ops app | http://localhost:3001 | a staff login from the table below |
| Live database | http://localhost:8000/database | `aayush` (also at `/database` on :3000 and :3001) |
| Admin: people and access | http://localhost:3001/admin | `aayush` (the admin only) |
| API docs | http://localhost:8000/docs | "Authorize" with a staff login |
| Emails (Mailpit) | http://localhost:8025 | no login: every email the worker sends lands here, nothing leaves this machine |

| Staff login | Role | Can |
|---|---|---|
| `aayush` (Aayush) | ops_lead, the admin | everything a surveyor can, plus reset, the SLA job and the live database. Car insurance |
| `aarushi` (Aarushi) | surveyor | price, approve, reject, request documents, run the copilot. Car insurance |
| `avinash` (Avinash) | viewer | look, but change nothing. Life insurance, so not allowed to decide car claims |

The password for all three is `SEED_USER_PASSWORD` in `.env` (`123` while developing; outside development the app refuses passwords shorter than 8 characters). To add a person, change what they may do, set a new password or remove them: the **Admin** page of the ops app (http://localhost:3001/admin, for the admin only), or `python -m backend.users` in the terminal. Both are explained in [docs/users.md](docs/users.md). Who may call which endpoint: [docs/rbac.md](docs/rbac.md).

**Copilot (Level 3B):** put your Groq key after `GROQ_API_KEY=` in `.env` and run `./start.sh` again. Everything else works without it.

```bash
docker compose down
```
stops ClaimDesk. Your claims stay in a Docker volume and are there next time.

Background work (copilot reviews, emails, the hourly SLA run) is done by the **worker**. To watch it, or to run three of them:
```bash
docker compose logs -f api worker
```
```bash
docker compose up -d --scale worker=3
```

<details>
<summary>Settings (.env)</summary>

Every setting is explained in [.env.example](.env.example). `start.sh` adds new ones to your `.env` and never changes a line that is already there.

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `dev` (in `.env.example`) | `dev`, `test` or `prod`. `/database` and the sample customers exist only in `dev`. Nothing set means `prod` |
| `JWT_SECRET` | made by `start.sh` | Signs the 30-minute login tokens. The API won't start without it |
| `SEED_USER_PASSWORD` | `123` | Password of the three staff logins, used when they are first created. Outside `dev` it needs 8+ characters |
| `POSTGRES_*` | `claimdesk`, port 5433 | The database. Reachable from this machine only |
| `DATABASE_URL` | (empty) | Another PostgreSQL, for running without Docker |
| `WEB_BIND` | `127.0.0.1` | `0.0.0.0` lets other devices on your network open the two apps |
| `GROQ_API_KEY`, `GROQ_MODEL`, `COPILOT_MAX_STEPS` | (empty), `openai/gpt-oss-120b`, 12 | The copilot ([why this model](#level-3-option-chosen-3b--claims-reviewer-copilot)) |
| `CLAIMDESK_SLA_SCHEDULER` | `on` | The worker runs the SLA job at every full hour (IST), never at start-up. Set `off` for demos, the checkers and load tests; `POST /api/admin/run-sla` always works |
| `WEB_CONCURRENCY` | `2` | API processes. Any number works: the copilot runs on the worker |
| `POLL_INTERVAL`, `JOB_VISIBILITY_TIMEOUT` | `1`, `600` | How often an idle worker looks for jobs (seconds), and how long a job may go without a heartbeat before another worker takes it over |
| `SMTP_HOST`, `SMTP_PORT`, `ALLOW_EXTERNAL_SMTP` | `localhost`, `1025`, `false` | The mail server. In Docker it is Mailpit. Only Mailpit or this machine unless `ALLOW_EXTERNAL_SMTP=true`, and only to made-up `@example.test` addresses |
</details>

<details>
<summary>Run it without Docker, or on your own PostgreSQL</summary>

You need Python 3.12, Node 18+ and a PostgreSQL 16 or newer with an empty database. Copy `.env.example` to `.env`, then fill in `DATABASE_URL` and `JWT_SECRET`.

```bash
python3.12 -m venv venv && ./venv/bin/pip install -r requirements-dev.txt && npm install
```
```bash
./venv/bin/alembic upgrade head && ./venv/bin/python -m backend.seed
```
Then one terminal each for:
```bash
./venv/bin/uvicorn backend.main:app --port 8000
```
```bash
./venv/bin/python -m backend.worker
```
```bash
node customer-app/server.js
```
```bash
node ops-app/server.js
```
</details>

### Tests

```bash
docker compose up -d --wait postgres && ./venv/bin/pytest --cov=backend
```
769 tests on a real PostgreSQL database of their own (`claimdesk_test`), 97% of the backend covered. Background jobs run in the test itself (`worker.drain()`), and email goes to a stand-in mail server. They never call Groq: the copilot tests use a scripted model. CI runs them on every push, with ruff, mypy and both Docker builds.

The two checkers use only the Python standard library and talk to a running API. **Both reset the database they point at.**

```bash
python3 Demo_CheckingScript.py http://localhost:8000
```
Our checker. Expected: `DEMO: 51/51 checks pass`, or 53/53 with a Groq key (one live copilot review, up to a few minutes on the free tier). It logs in as each role and checks 10 claims worked out by hand, the SLA job, the customer flows, the copilot's guardrails, and who may do what.

```bash
docker compose --profile test up -d --wait practice-api && python3 Python_CheckingScript.py http://localhost:8011
```
The kit's checker, unchanged. Expected: `PRACTICE: 7/7 claims match`. It knows nothing about logins, so it gets its own API on :8011 with login switched off and a separate database. Login can only be switched off when `APP_ENV` is `dev` or `test`.

---

## Screenshots

Taken from the running apps on 17 Dec 2026. Most of them follow one claim, CL-0117, from the first click to the payout: Kavya logs in, adds a second car, and files a claim on her Tata Nexon, which was hit at a signal, OMR Motors quotes ₹23,000, and ClaimDesk pays ₹15,000. The copilot pictures show real reviews by `openai/gpt-oss-120b` on Groq.

| The customer's start page | Her cars, each with its policy and what needs her |
|---|---|
| ![Start page with an example payout](docs/screenshots/01-customer-home.png) | ![Your cars](docs/screenshots/21-customer-cars.png) |
| **Add Vehicle Insurance: another car on the same account** | **One car: its cover, its claims and File a claim** |
| ![Add Vehicle Insurance](docs/screenshots/02-customer-policy.png) | ![A car's page](docs/screenshots/22-customer-car.png) |
| **One question per screen** | |
| ![When and how did it happen](docs/screenshots/03-customer-details.png) | |
| **The garage's quotation instead of typed prices** | **Check it, see how the payout is worked out, send it** |
| ![Upload the quotation](docs/screenshots/05-customer-quotation.png) | ![Check it and send it](docs/screenshots/06-customer-review.png) |

| Ops: what comes first, and why | Ops: one claim, with the facts on the left and the next step on the right |
|---|---|
| ![Overview](docs/screenshots/08-ops-home.png) | ![Claim page](docs/screenshots/17-ops-claim.png) |
| **Ops: every claim that needs a decision** | **Ops: price the quotation and see the payout while typing** |
| ![Needs action](docs/screenshots/09-ops-queue.png) | ![Price the quotation](docs/screenshots/10-ops-pricing.png) |

| The copilot's draft, with a rule behind every reason | The draft in the surveyor's form |
|---|---|
| ![Copilot draft](docs/screenshots/13-ops-copilot-draft.png) | ![Draft in the form](docs/screenshots/14-ops-copilot-apply.png) |
| **Copilot log: every step of every review** | **The live database (development only)** |
| ![Copilot log](docs/screenshots/15-ops-copilot-log.png) | ![Live database](docs/screenshots/18-database.png) |
| **Admin: who can log in, and what each person may do** | |
| ![Admin page](docs/screenshots/20-ops-admin.png) | |

And what Kavya sees on the phone once the repair is priced:

<img src="docs/screenshots/16-customer-track-mobile.png" width="300" alt="The payout on a phone: each line with its reason, and what is left to pay">

More screens are in [`docs/screenshots/`](docs/screenshots/): the garage list, the last page, the priced claim, the copilot at work, and one row of the database.

---

## Architecture diagram

| Part | Port |
|---|---|
| Customer app | 3000 |
| Ops app | 3001 |
| Backend API | 8000 |

```
        browser                 Docker Compose (everything on 127.0.0.1)
┌──────────────────────┐      ┌────────────────────┐      ┌───────────────────────────────────┐      ┌─────────────────┐
│ Customer app  :3000  │─────►│ web (nginx)        │─────►│ api :8000  (gunicorn + FastAPI)   │─────►│ postgres 16     │
│ Ops app       :3001  │      │  HTML, CSS, JS     │ /api │  auth.py     login, roles         │      │  customers      │
└──────────────────────┘      │  /api, /database   │      │  accounts.py sign up, your cars   │      │  policies       │
                              │  → api, 8 MB limit │      │  routes.py   run_engine()         │      │  garages        │
                              └────────────────────┘      │  rules.py    rules engine, no LLM │      │  claims         │
                              ┌────────────────────┐      │  sla.py      SLA job              │      │  claim_events   │
                              │ migrate (runs once)│      │  agent.py    3B copilot           │      │  notifications  │
                              │  alembic + seed    │      │  db_admin.py /database page       │      │  attachments    │
                              └────────────────────┘      └───────────────────────────────────┘      │  users          │
                                                          ┌───────────────────────────────────┐      │  agent_runs     │
                              ┌────────────────────┐      │ worker × 1..n (python -m          │─────►│  agent_steps    │
                              │ mailpit  :8025     │◄─────│   backend.worker)                 │      │  jobs           │
                              │  catches the email │ SMTP │  copilot reviews, emails,         │      │  workers        │
                              └────────────────────┘      │  the hourly SLA run               │      │  idempotency_   │
                                                          └─────────────────┬─────────────────┘      │   keys          │
                                                                            ▼                        └─────────────────┘
                                                          Groq (chat API with tool calling)
                                                          key in .env, never in code or an image
```

- **One rules engine, no LLM.** `backend/rules.py` is plain Python. `routes.run_engine()` runs documents → payout → flags → triage in one place. It runs when a claim is filed, and again when the claim gets new facts (documents arrive, or a surveyor prices the quotation).
- **The LLM sits only in the copilot,** and the copilot only reads. It calls the same engine functions as tools and cannot change anything.
- **Audit trail:** every change goes to `claim_events` (who, when, from → to, note). **Outbox:** messages go to `notifications`, and a worker emails each one to Mailpit (see below).
- **Job queue in PostgreSQL** (`jobs`, no Redis): a job is written in the same transaction as the change that needs it, so it exists exactly when the change was saved. Workers take jobs with `FOR UPDATE SKIP LOCKED`, so two workers never take the same one; a job whose worker stops sending a heartbeat is taken over after `JOB_VISIBILITY_TIMEOUT`; a failed job is tried again later (5 s, 10 s, 20 s … up to 10 minutes) and is marked dead after its last try. A job can therefore run twice, so every job is written to be safe when repeated. Copilot reviews take turns (one at a time across all workers, because of Groq's free-tier limit) and the SLA run takes a database lock, so two runs never overlap.
- **Safe repeats:** filing a claim, pricing, a decision, Add Vehicle Insurance and starting a copilot review accept an `Idempotency-Key` header. The same key with the same body gives the first answer again (header `Idempotent-Replayed: true`) and does nothing twice; the same key with another body is `422`. Keys last 24 hours.
- **Edit conflicts:** every claim has a `version`, raised by each change. A change sent with `If-Match: <version>` is refused with `409` (`"error": "version_conflict"`) when someone else changed the claim first; the ops page then offers Reload, and nothing was saved.
- **Logins:** staff use a username and password, customers their email and password. Both get a signed token for 30 minutes. The role is checked on every call, and a customer only ever reaches the policies of their own account; anything else answers 404. Internal reasons, fraud flags and a recommended rejection never leave the server for a customer.
- **Uploads:** garage quotations are stored in `attachments`. The backend checks the file's own bytes for a PDF/PNG/JPEG/WEBP signature, with a 5 MB limit.

### How a claim moves

```mermaid
flowchart LR
  A[Customer files<br/>no prices typed] --> B{Engine R1–R8}
  B -->|quotation uploaded| Q[MANUAL_REVIEW<br/>quotation to price]
  B -->|garage picked, no quote yet| D[DOCS_PENDING]
  D -->|customer uploads quotation| Q
  Q -->|surveyor enters lines| B2{Engine again, R4–R8}
  B2 --> F[FAST_TRACK_APPROVED]
  B2 --> N[CUSTOMER_CONFIRMATION_PENDING<br/>honest NCB advice]
  B2 --> M[MANUAL / SENIOR REVIEW]
  M -->|copilot drafts, read-only| C[Draft + reasons + message]
  C -->|person applies / edits / discards| X[APPROVED / REJECTED with reason]
  N -->|go ahead| F
  N -->|pay myself| W[WITHDRAWN]
```

**Why the "quotation to price" hold exists.** A customer-app claim has no priced lines yet, so judging R6–R8 on ₹0 would be wrong; the claim waits in manual review until a surveyor prices it. The hold applies **only** when the customer app sends `quote_pending: true`. Judge payloads never send it, so the written rules apply to them unchanged, and the demo checker proves this.

<details>
<summary>Repo layout</summary>

```
backend/
  settings.py    every setting, read once from the environment and .env
  main.py        app, /api/health, /api/admin/*, the 409 and 503 answers
  auth.py        login, tokens, the role rule of every endpoint
  routes.py      claims, run_engine/recheck, quotation upload + pricing, status/notes, outbox
  rules.py       depreciation, payout, documents, flags, triage R1–R8, notifications
  sla.py         SLA rules S1–S3, and the hourly job the worker runs
  queue.py       the job queue in PostgreSQL: add, take, finish, retry, take over lost jobs
  worker.py      python -m backend.worker: runs the jobs, plans the hourly SLA run
  mail.py        notify() writes a message and its email job; the worker sends it to Mailpit
  idempotency.py the Idempotency-Key header: the same request twice is done once
  agent.py       Level 3B copilot: rulebook, read-only tools, agent loop, guardrails, /api/agent/*
  seed.py        first data, staff logins, reset   (reset keeps the copilot log and the logins)
  users.py       add a login, change a role or password: python -m backend.users (the rules for both)
  admin_users.py the Admin page's API: /api/admin/users
  models.py      SQLAlchemy tables
  migrations/    Alembic: every change to the tables
  db_admin.py    live database viewer
  data/          data kit + our garage contacts and synthetic claims
  Dockerfile
  static/        the page behind /database
shared/          one look for all pages: theme.css (colours, buttons, fields), ui.js (icons, messages),
                 desk.css and desk.js (menu and login of the ops app and the database page), logo.svg
customer-app/    index.html, app.js, style.css, server.js (only without Docker)
ops-app/         index.html, app.js (lists), claim.js (claim page, pricing), copilot.js, style.css,
                 server.js (only without Docker)
docker/          nginx image and rules, database set-up script
docs/            rbac.md (roles), baseline.md (before the upgrade), PERFORMANCE.md (load test), screenshots
load/            k6 load test: smoke.js, load.js, results/ (the raw output of every run)
tests/           pytest suite
.github/workflows/ci.yml     lint, types, tests, Docker builds
Python_CheckingScript.py     the kit's practice checker
Demo_CheckingScript.py       our checker (45 checks, 47 with a Groq key)
docker-compose.yml, start.sh, .env.example
```
</details>

<details>
<summary>The rules, the SLA job and the queue ranking</summary>

**Payout:** Σ (line after depreciation) − ₹1,000 deductible, clamped between ₹0 and the IDV. Theft pays IDV − ₹1,000.

**Depreciation:** plastic and rubber 50%, fibreglass 30%, paint 25%, glass and labour 0%. Metal goes by car age in full months: up to 6 → 0%, 7–12 → 5%, 13–24 → 10%, 25–36 → 15%, 37–48 → 25%, 49–60 → 35%, over 60 → 40%. Zero-dep means no depreciation, but only for the first 2 approved claims in a policy year.

**Documents:** accident: RC, licence, estimate, photos · theft: RC, licence, FIR, both keys · flood and glass: RC, photos, estimate · fire: RC, photos, estimate (our assumption; the brief lists none for fire). An uploaded quotation counts as the repair estimate.

**Triage** (first match wins): R1 inactive policy → reject recommended (₹0) · R2 exclusion → reject recommended (₹0) · R3 missing docs → docs pending · R4 theft, total loss or > ₹1,00,000 → senior review · R5 early, late or duplicate → manual review · R6 payout < NCB at stake → customer decides · R7 ≤ ₹25,000 at a network garage → fast track · R8 → manual review. A person confirms every rejection, and the engine never queues a rejection message.

**SLA:** S1 docs pending, < 3 reminders, ≥ 72h → reminder · S2 3 reminders and ≥ 15 days → auto-close · S3 in review > 48h → alert the ops lead (once per review period).

**What comes first** (`ops-app/app.js` `rankOf`, the first group that fits wins; the overview page shows the same groups with their counts):

| Group | When | Why here |
|---|---|---|
| Overdue | In review > 48h | SLA broken, the ops lead has been alerted |
| Due soon | Less than 12 of the 48h left | Clear it before it is overdue |
| High stakes | Senior review: theft, total loss, > ₹1L | Most money, needs a senior |
| Risk check | Reject recommended, or early/late/duplicate | A person must confirm |
| Ready to decide | Manual review, incl. quotations to price | Quick to clear |
| Waiting on customer | Docs pending / NCB choice | Nothing for ops to do yet |

Ties: least SLA time left first, then the biggest payout.
</details>

---

## API documentation

Most endpoints need a login. Get a token first; the examples below use `$TOKEN` (staff) and `$CUSTOMER` (a customer). Without a token the answer is `401`, with the wrong role `403`. The full table of roles is in [docs/rbac.md](docs/rbac.md).

```bash
TOKEN=$(curl -s localhost:8000/api/auth/login -d 'username=aayush&password=123' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
```
```bash
CUSTOMER=$(curl -s localhost:8000/api/auth/customer -H 'Content-Type: application/json' -d '{"email":"arjun@gmail.com","password":"123"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
```

**Base URL:** `http://localhost:8000`. The frontends reach the same paths through their own `/api` proxy. JSON in and out. Timestamps are IST with no timezone suffix (`2026-12-12T18:00:00`). The full interactive spec is at `/docs`.

### POST /api/admin/reset
- **What it does:** resets the database to exactly the data-kit seed (`seed_claims.json`). It also clears uploads. The copilot's run log is kept, because it is an audit record.
- **Request body:** `{}`
- **Response:** `{}`
- **Example:** `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/admin/reset -H 'Content-Type: application/json' -d '{}'`

### POST /api/claims
- **What it does:** files a claim and runs the rules engine on it (documents → payout → flags → triage R1–R8 → outbox).
- **Request body:** one claim object in the `practice_claims.json` shape: `claim_id` (optional; the next `CL-xxxx` if left out), `policy_no`, `claim_type`, `incident_date`, `reported_at`, `garage_id`, `description`, `declarations`, `documents_submitted`, `estimate[{item, part_type, amount_inr}]`. Optional fields the customer app adds: `quote_pending: true` and `quotation {filename, content_type, data_base64, issuer}` (PDF/JPG/PNG/WEBP ≤ 5 MB, bytes checked; a bad file → `400` and nothing is filed).
- **Response:** `{"claim_id", "status", "flags": [...], "estimated_payable_inr", "missing_documents": [...], "notifications": [...]}`. Status `201`. An unknown policy → `404`. Re-posting an existing `claim_id` replaces that claim, so only the ops lead may send `claim_id` or `reported_at`; a customer gets `422`.
- **Example:**
```bash
curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/claims -H 'Content-Type: application/json' -d '{
  "claim_id": "DEMO-1", "policy_no": "MP-1001", "claim_type": "accident",
  "incident_date": "2026-12-10", "reported_at": "2026-12-11T10:00:00", "garage_id": "G-01",
  "description": "Rear-ended at a signal",
  "declarations": {"driver_had_valid_licence": true, "alcohol_involved": false, "commercial_use": false},
  "documents_submitted": ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
  "estimate": [{"item": "Rear bumper", "part_type": "plastic", "amount_inr": 8000},
               {"item": "Paint", "part_type": "paint", "amount_inr": 3000}]}'
```
```json
{"claim_id":"DEMO-1","status":"FAST_TRACK_APPROVED","flags":[],"estimated_payable_inr":10000,"missing_documents":[],"notifications":["ACK","APPROVED"]}
```
MP-1001 has zero-dep, so nothing is depreciated: ₹11,000 − ₹1,000 = ₹10,000. That is ≤ ₹25,000 at a network garage, so R7 fast-tracks it.

### POST /api/admin/run-sla
- **What it does:** runs the SLA job (S1 reminder, S2 auto-close, S3 breach alert) as of `now`. Without Docker the same job also runs every hour on real IST time.
- **Request body:** `{"now": "2026-12-12T18:00:00"}` (`now` is optional and defaults to the current IST time)
- **Response:** `{"actions": [{"claim_id", "action": "REMINDER_SENT" | "AUTO_CLOSED" | "SLA_BREACH"}]}`
- **Example (right after a reset):** `{"actions":[{"claim_id":"CL-0111","action":"REMINDER_SENT"},{"claim_id":"CL-0113","action":"AUTO_CLOSED"},{"claim_id":"CL-0115","action":"SLA_BREACH"}]}`

### POST /api/agent/review (Level 3B)
- **What it does:** starts a copilot review of one claim in `MANUAL_REVIEW` or `SENIOR_REVIEW`. The run and its job are saved together and a worker does the review; poll the run for progress. While it waits, the run says so (`worker: {job, online}`). One review per claim at a time (`409` for a second one). Accepts `Idempotency-Key`.
- **Request body:** `{"claim_id": "CL-0115", "instruction": "optional free text"}`
- **Response:** `202` with the run: `{id, claim_id, surveyor, model, status: "running", steps: [...], recommendation: null, guardrails: null, outcome: null}`. Errors: `403` for anyone who isn't a surveyor or the ops lead, `409` if the claim isn't in review, `503` if no key is set.
- **Example:** `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/agent/review -H 'Content-Type: application/json' -d '{"claim_id":"CL-0115"}'`

### GET /api/agent/runs/{id}
- **What it does:** one copilot run with every step: the request, each model turn (with its reasoning when the model returns it), each tool call with its arguments and full result, the submitted draft, the server's checks, follow-up answers and the human outcome.
- **Request body:** none
- **Response:** `{id, status: "running"|"done"|"error", tool_calls, tokens, steps: [{seq, at, kind, name, args, result, summary, ms}], recommendation: {decision, amount_inr, confidence, summary, reasons: [{point, clause, evidence}], risks, open_questions, documents_to_request, customer_message}, guardrails: [{ok, check, detail}], outcome, outcome_by, outcome_note}`
- **Example:** `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/agent/runs/1`

### POST /api/claims/{id}/status
- **What it does:** a surveyor's decision. Approving needs `decision: 1`. Rejecting needs `decision: 0` and a written reason. Approve and reject queue a customer message. With `copilot_run_id`, the server records whether the person **accepted** the copilot's draft as is or **edited** it (decision, amount or message).
- **Request body:** `{status, decision, comment, approved_amount_inr, customer_message?, copilot_run_id?}`. `customer_message` is the reviewed draft and becomes the outbox text. The surveyor's name comes from the login; a `surveyor` field is still accepted, but has to match it.
- **Response:** the updated claim with its events and new `version`. `403` for anyone who isn't a surveyor or the ops lead, `400` for a rejection with no reason, `409` `version_conflict` when `If-Match` names an older version. Accepts `Idempotency-Key`.
- **Example:** `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/claims/CL-0115/status -H 'Content-Type: application/json' -d '{"status":"APPROVED","decision":1,"approved_amount_inr":21600,"comment":"photos match","copilot_run_id":1}'`

### POST /api/claims/{id}/estimate
- **What it does:** a surveyor prices the garage's quotation. The first pricing re-runs the engine on the real payout, which can fast-track the claim, send the NCB advice, or send it to senior review. Locked (`409`) once the claim is decided.
- **Request body:** `{estimate: [{item, part_type, amount_inr}], comment}`
- **Response:** the updated claim (new `status`, `engine_reason`, `estimate`, `version`). Accepts `Idempotency-Key` and `If-Match`, like the decision above.
- **Example:** `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/claims/CL-0115/estimate -H 'Content-Type: application/json' -d '{"estimate":[{"item":"Front bumper","part_type":"plastic","amount_inr":9000},{"item":"Labour","part_type":"labour","amount_inr":2500}]}'`

### Every other endpoint

| Method & path | What it does | Request body | Response | Example |
|---|---|---|---|---|
| `GET /api/claims?status=&policy_no=&sort=&limit=&offset=` | Claims list for the queue and Track. With `limit` (1–1,000) and `offset`, one page and a `total` | — | `{"claims": [{claim_id, status, version, flags, engine_reason, holder_first_name, make_model, has_quotation, …}]}`. Staff also get `payout_inr`, today's payout | `curl -H "Authorization: Bearer $TOKEN" 'localhost:8000/api/claims?status=MANUAL_REVIEW'` |
| `GET /api/claims/{id}` | One claim with events, attachments and the customer's contact | — | claim object + `events[]`, `attachments[]`, `customer` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/claims/CL-0115` |
| `GET /api/events?limit=` | Latest changes on all claims, newest first (staff). `limit` is 300 by default, at most 1,000 | — | `{"events": [{claim_id, holder_first_name, make_model, at, actor, action, from_status, to_status, note}]}` | `curl -H "Authorization: Bearer $TOKEN" 'localhost:8000/api/events?limit=20'` |
| `POST /api/auth/login` | Staff login (form fields `username`, `password`) | form | `{access_token, token_type, expires_in}`, or `401` | see above |
| `POST /api/auth/customer` | Customer login. A wrong password and an unknown email get the same answer | `{email, password}` | the same, or `401` | see above |
| `POST /api/auth/signup` | A new customer account and its first car's insurance, both or neither. Logs the customer in. `409` if the email has an account or the car is already insured | `{name, email, password, phone?, car: {make_model, reg_no, first_registration_date, city, start_date, idv_inr, base_od_premium_inr, ncb_percent, zero_dep_addon}}` | `{access_token, token_type, expires_in, customer_id, policy_no}` | `curl -X POST localhost:8000/api/auth/signup -H 'Content-Type: application/json' -d '{"name":"Meera Joshi","email":"meera@example.test","password":"choose-one","car":{"make_model":"Maruti Swift","reg_no":"MH-14-XY-4321","first_registration_date":"2024-03-10","city":"Pune","start_date":"2026-12-17","idv_inr":520000,"base_od_premium_inr":9000,"ncb_percent":20,"zero_dep_addon":false}}'` |
| `GET /api/my/policies` | The customer's account and cars, each with its claim counts | — | `{customer: {customer_id, name, email, phone}, policies: [{policy_no, vehicle, …, claims: {total, open, needs_you}}]}` | `curl -H "Authorization: Bearer $CUSTOMER" localhost:8000/api/my/policies` |
| `POST /api/my/policies` | Add Vehicle Insurance: another car on the same account. The policy number is made here (MP-1013 follows MP-1012) | the `car` object above | the new policy | `curl -H "Authorization: Bearer $CUSTOMER" -X POST localhost:8000/api/my/policies -H 'Content-Type: application/json' -d '{"make_model":"Kia Seltos","reg_no":"MH-12-KS-0042","first_registration_date":"2025-01-15","city":"Pune","start_date":"2026-12-17","idv_inr":1150000,"base_od_premium_inr":21000,"ncb_percent":0,"zero_dep_addon":true}'` |
| `GET /api/auth/me` | Who the token belongs to | — | `{role, name, username, customer_id, database_page}`, plus `email`, `phone` and `policies` for a customer. `database_page` says whether to show the link to `/database` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/auth/me` |
| `GET /api/policies/{no}` | One policy | — | `{policy_no, holder_first_name, vehicle, idv_inr, start_date, end_date, zero_dep_addon, ncb_percent, …}` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/policies/MP-1002` |
| `GET /api/garages` | Garages with network flag and contacts | — | `{"garages": [{garage_id, name, city, network, area, address, phone, hours}]}` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/garages` |
| `POST /api/payout-preview` | Line-by-line payout with a "why" per line | `{policy_no, claim_type, incident_date, estimate, claim_id?}`. Give `claim_id` for a claim that exists, so an approved one isn't counted against its own zero-dep limit | `{lines: [{item, part_type, amount_inr, dep_rate, payable_inr, why}], deductible, gross_inr, payable_inr, idv_inr, capped, zero_dep_applied, why_summary}` | `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/payout-preview -H 'Content-Type: application/json' -d '{"policy_no":"MP-1002","claim_type":"accident","incident_date":"2026-12-10","estimate":[{"item":"Bumper","part_type":"plastic","amount_inr":8000}]}'` |
| `POST /api/claims/{id}/documents` | Customer sends missing documents; the engine re-runs once complete | `{"documents": ["PHOTOS"]}` | updated claim | `curl -H "Authorization: Bearer $CUSTOMER" -X POST localhost:8000/api/claims/CL-0112/documents -H 'Content-Type: application/json' -d '{"documents":["PHOTOS"]}'` |
| `POST /api/claims/{id}/quotation` | Upload the garage's quotation after filing | `{filename, content_type, data_base64, issuer}` | updated claim (`400` for a bad file) | `curl -H "Authorization: Bearer $CUSTOMER" -X POST localhost:8000/api/claims/CL-0112/quotation -H 'Content-Type: application/json' -d "{\"filename\":\"q.pdf\",\"content_type\":\"application/pdf\",\"issuer\":\"OMR Motors\",\"data_base64\":\"$(base64 < q.pdf)\"}"` |
| `GET /api/attachments/{id}` | The uploaded file, inline | — | file bytes (PDF/PNG/JPEG/WEBP) | `curl -H "Authorization: Bearer $TOKEN" -O localhost:8000/api/attachments/1` |
| `POST /api/claims/{id}/customer-decision` | Customer's answer to the NCB advice | `{"decision": "proceed" \| "withdraw"}` | updated claim (R7/R8 or `WITHDRAWN`) | `curl -H "Authorization: Bearer $CUSTOMER" -X POST localhost:8000/api/claims/CL-0902/customer-decision -H 'Content-Type: application/json' -d '{"decision":"proceed"}'` |
| `POST /api/claims/{id}/note` | Audit-trail note | `{comment, copilot_run_id?}` | updated claim | `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/claims/CL-0115/note -H 'Content-Type: application/json' -d '{"comment":"called the garage"}'` |
| `GET /api/notifications?claim_id=` | Outbox, newest first, with how each email went | — | `{"notifications": [{template, to_role, message, created_at, to_address, delivery_status: "pending"\|"sent"\|"failed"\|"dead", attempts, sent_at}]}` | `curl -H "Authorization: Bearer $TOKEN" 'localhost:8000/api/notifications?claim_id=CL-0115'` |
| `GET /api/surveyors` | Staff names and what they do | — | `{"surveyors": [{name, line}]}` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/surveyors` |
| `GET /api/demo-customers` | The seeded customers for the login page, with the demo password (development only) | — | `{password, customers: [{name, email, cars, claims, needs_you}]}` | `curl localhost:8000/api/demo-customers` |
| `GET /api/health` | Status, which database, row counts | — | `{ok, db_file, policies, claims}` | `curl localhost:8000/api/health` |
| `GET /api/agent/config` | Copilot model and tools | — | `{configured, model, max_steps, tools[]}` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/agent/config` |
| `GET /api/agent/prompt` | Exact system prompt and tool schemas | — | `{system_prompt, tools[]}` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/agent/prompt` |
| `GET /api/agent/rules` | Rulebook clauses the copilot cites | — | `{"clauses": {"M-6": "…", "R7": "…"}}` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/agent/rules` |
| `GET /api/agent/runs?claim_id=` | Copilot runs, newest first | — | `{"runs": [{id, claim_id, status, recommendation, guardrails, outcome, tool_calls}]}` | `curl -H "Authorization: Bearer $TOKEN" 'localhost:8000/api/agent/runs?claim_id=CL-0115'` |
| `POST /api/agent/runs/{id}/ask` | Follow-up question in the same conversation | `{question}` | `202` + run (poll `GET /api/agent/runs/{id}`) | `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/agent/runs/5/ask -H 'Content-Type: application/json' -d '{"question":"Is the garage cashless?"}'` |
| `POST /api/agent/runs/{id}/outcome` | Surveyor discards a draft (logged) | `{outcome: "discarded", note}` | run with `outcome` | `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/agent/runs/5/outcome -H 'Content-Type: application/json' -d '{"outcome":"discarded","note":"photos show older damage"}'` |
| `GET /database` | The live database page (development only, for the ops lead) | — | HTML | open http://localhost:8000/database |
| `GET /api/db/tables` | Every table with its columns and row count | — | `{db_file, tables: [{name, columns, pk, count}]}` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/db/tables` |
| `GET /api/db/table/{t}?q=&sort=&desc=&limit=&offset=&brief=` | Rows of a table. `q` searches every column, `brief=1` cuts long texts | — | `{table, columns, pk, total, rows}` | `curl -H "Authorization: Bearer $TOKEN" 'localhost:8000/api/db/table/claims?q=theft&sort=reported_at&desc=1'` |
| `GET /api/db/table/{t}/row?key=` | One complete row by its key, or `404` | — | the row | `curl -H "Authorization: Bearer $TOKEN" 'localhost:8000/api/db/table/claims/row?key=CL-0115'` |
| `POST /api/db/table/{t}/update` · `insert` · `delete` | Change, add or delete a row. Deleting a claim also deletes its history, messages and files | `{pk, values}` | `{updated: 1}`, `{inserted: 1}` or `{deleted: 1}`, or `400` with the reason | `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/db/table/garages/update -H 'Content-Type: application/json' -d '{"pk":{"garage_id":"G-03"},"values":{"city":"Pune"}}'` |
| `POST /api/db/sql` | Run one SQL statement | `{sql}` | `{columns, rows}` for a query (at most 1,000 rows), else `{rowcount}` | `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/db/sql -H 'Content-Type: application/json' -d '{"sql":"SELECT status, count(*) FROM claims GROUP BY status"}'` |
| `GET /api/admin/users` | Staff logins and the last 50 changes to them (Admin page, ops lead only). Never a password hash | — | `{users: [{username, name, role, active, since, you}], events: [{at, actor, action, username, note}]}` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/admin/users` |
| `POST /api/admin/users` | Add a person. `409` if the username is taken | `{username, name, role, password}` | `{message, users, events}` | `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/admin/users -H 'Content-Type: application/json' -d '{"username":"meera","name":"Meera","role":"surveyor","password":"choose-one"}'` |
| `POST /api/admin/users/{username}` | Change one thing: `role`, `active` (log in or not) or `password`. Your own login can't be switched off or demoted | `{role}` or `{active}` or `{password}` | `{message, users, events}` | `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/admin/users/meera -H 'Content-Type: application/json' -d '{"active":false}'` |
| `POST /api/admin/users/{username}/remove` | Delete a login. Their name stays in the history of claims | — | `{message, users, events}` | `curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/admin/users/meera/remove` |
| `GET /api/db/data-check` | Compares `backend/data/*.json` with the database | — | `{db_file, data_dir, checks: [{file, table, in_file, in_db, missing, changed, ok}]}` | `curl -H "Authorization: Bearer $TOKEN" localhost:8000/api/db/data-check` |

---

## Level 3 option chosen: 3B — claims reviewer copilot

> "Review CL-0115 and tell me what to do." The copilot investigates, recommends a decision with reasons and clause references, and drafts the customer message. **A human approves, edits or rejects it.**

**How it meets each must-have**

| Must-have | How ClaimDesk does it |
|---|---|
| Acts **only through tools we expose**, never writes to the DB | `backend/agent.py` gives the model 8 read tools: `get_claim`, `get_policy`, `get_policy_claims`, `calculate_payout`, `check_rules`, `get_garage`, `lookup_rule`, `get_outbox`. The only other tool is `submit_recommendation`, which just stores a draft. **No tool changes a claim, moves money or sends a message**, and the demo checker asserts that exact tool list. |
| **Every tool call is visible** | Live on the claim's **Copilot** tab (each time it thinks, each tool it calls; open a line for the arguments and the raw result). Kept on the **Copilot log** page, in the `agent_runs` / `agent_steps` tables, and in `logs/copilot.jsonl`. The server writes all of this, never the model. |
| **Never approves money or rejects on its own** | The draft only fills the surveyor's decision form. The surveyor confirms it themselves (with the written reason a rejection needs). The history records whether the draft was used as it was, used with changes, or dropped, and by whom. A view-only login can't even run it (`403`). |
| **Asks or escalates when it doesn't know** | `NEED_HUMAN_JUDGEMENT` and `ESCALATE_SENIOR` are real options, plus an "open questions" list. The prompt makes it say when it can't see the photos or the quotation file, and forbids amounts that don't come from `calculate_payout`. If the model stops without a draft, it is nudged once, then the run stops with a visible error instead of making something up. |

**What makes it more than a chatbot**
- **The server checks every draft before a person sees it.** It recomputes the payout and checks: amount = calculator, amount ≤ IDV, every clause id exists in the rulebook, every reason is backed by a tool the copilot actually called, a rejection has a policy basis, and the customer message has no rule codes or placeholders. The result stands under the draft ("All 9 server checks passed"), and every check can be read.
- **It investigates before it drafts.** The server only accepts a draft after `get_claim`, `check_rules` and `calculate_payout` have run. If a check fails, the draft goes back to the copilot with the reasons, so the surveyor sees a corrected draft. `check_rules` re-runs R1–R8 on the claim *as it is now* and shows which rule decides.
- **Clause references are real.** Every reason cites a clause from the rules document (M-1…M-9, PAYOUT, B1, B2-flag, R1…R8, B4, S3). Click a clause to read its text.
- **The human stays in charge of the words too.** The draft message is editable, and when applied, that edited text is what goes to the customer's outbox. If the amount in the message doesn't match the approved amount, the form refuses to submit.
- **Follow-up questions** in the same conversation. The copilot calls tools again when it needs new facts (e.g. `get_garage` for "Is the garage cashless?").
- **It knows who pays what.** The payout tool also returns what the customer still pays the garage: wear plus the ₹1,000, not just the ₹1,000.

**AI used by the app (declared):** the copilot calls the **Groq API** (`openai/gpt-oss-120b`, OpenAI-compatible) with our own key from `.env`. The rules engine (Level 2) uses no AI at all.

**Design choice: our own loop with Groq tool calling.** The brief allows either the provided model or our own loop. We wrote a small loop (`agent._loop`, standard library only, no SDK) on the OpenAI-compatible chat API, because we needed:
- every step written to our own log as it happens,
- server-side checks between "model submits" and "human sees",
- the model and endpoint set in `.env` (`GROQ_MODEL`, `GROQ_BASE_URL`), never in code.

**Model: `openai/gpt-oss-120b` on Groq.** It is the strongest open model on Groq with tool use, it supports a reasoning effort setting (`low` keeps each review fast and token-efficient; its reasoning shows in the trace), and Groq's speed suits a review that needs 5–7 tool calls in a row. Temperature is 0.1 for steady answers. Tools run one at a time, so the trace reads like an investigation. The prompt is in `agent.SYSTEM_PROMPT` and is also viewable in the app (Copilot log → "Its instructions and tools").

---

### How to use the copilot (quick guide)

1. **Switch it on:** put your Groq key in `.env` (`GROQ_API_KEY=…`) and run `./start.sh`. The ops app's **Copilot log** page shows the model it is using.
2. **Log in** to the ops app as `aayush` or `aarushi`. `avinash` is view-only and gets a `403`.
3. **Open a claim in review** under *Needs action* (e.g. **CL-0115**, or the theft **CL-0116**), go to its **Copilot** tab and press **Review this claim**. To ask something specific, type it first, e.g. "Is this a duplicate of the other claim on this policy?".
4. **Watch it work:** *What it did, step by step* lists every step as it happens. Open a line for the raw result. It also says when it waits for Groq's speed limit. A review takes about a minute on the free plan.
5. **Read the draft:** the decision and amount, **Why** (each reason names its rule; click it for the text), **Check this yourself**, and *What the server checked*, with the result of every check.
6. **Decide yourself:** **Use this draft** fills the form on the right with the decision, amount, message and comment. Change what you want, then confirm. Or press **Drop it** and say why. If the amount in the message doesn't match the approved amount, the form won't send.
7. **Ask follow-ups** under the draft, e.g. "Is the garage cashless, and what does the customer pay?". The copilot can call tools again to answer.
8. **Look back:** every run, every step and what came of it is on the **Copilot log** page and in the claim's history. The same guide is built into the app ("How the copilot works").

**Live results on Groq (`openai/gpt-oss-120b`, 17 Dec 2026):**

| Claim | What the copilot did | Draft | Server checks |
|---|---|---|---|
| **CL-0115** accident, manual review | `get_claim` → `get_policy` → `check_rules` (R7) → first draft sent back, the payout was missing → `calculate_payout` | **Approve ₹21,600**: up to ₹25,000 at a network garage | 9/9 ✓ |
| **CL-0116** theft, senior review | `get_claim` → `get_policy` → `check_rules` (R4) → `calculate_payout` (IDV − ₹1,000 = ₹3,79,000) | **Send to a senior**: a theft, and more than ₹1,00,000 | 7/7 ✓ |
| Follow-up on CL-0115: "Is the garage cashless, and what does the customer pay?" | `get_garage` | Cashless: we pay the garage ₹21,600, and the customer's share of the bill is ₹11,400 | — |

## What's done, what isn't

- [x] **Level 1:** customer app (6-step wizard, quotation upload or garage list, upfront documents, payout explainer, track with timeline and "why?" breakdown, NCB choice); ops app (queue ranked by what comes first, with the method on the page, filters, sorting, search, one page per claim, status change + notes, history, mandatory rejection reason, quotation pricing); one shared API + database; data survives restarts; one-command run.
- [x] **Level 2** (the kit's `Python_CheckingScript.py` → **7/7**): documents, payout with depreciation, zero-dep limit, deductible and IDV cap, all six flags, triage R1–R8 with the NCB advisory, outbox with no automatic rejections, SLA job on a schedule and on demand. Our own `Demo_CheckingScript.py` → **51/51**, 53/53 with a live copilot run.
- [x] **Level 3 (3B):** claims reviewer copilot with read-only tools, a live + stored tool-call log, server-side draft checks, a person uses, changes or drops the draft, follow-up questions.
- [x] **Upgrade, phase 1 (16 Dec):** PostgreSQL 16 with Alembic migrations, logins and roles on every endpoint, one-command Docker start, 569 tests (97% of the backend), CI, and six older bugs fixed (listed in the [decision log](DECISION_LOG.md)).
- [x] **New design (17 Dec):** the customer app, the ops app and the database page share one look and one set of plain words, work from phone to wide screen, and keep what you typed when a session ends.
- [x] **Customer accounts (17 Dec):** a `customers` table (name, unique email, password hash, optional phone) that every policy points to. Sign up together with the first car's insurance, Add Vehicle Insurance for more cars, log in with email and password, and pick a car instead of typing a policy number. The 12 policy holders of the data kit come back as customers on every reset (`backend/data/customers.json`).
- [x] **People and access (17 Dec):** an Admin page in the ops app (http://localhost:3001/admin) to add people, change what they may do, set passwords, switch logins off or remove them, with a history of every change. Only the admin sees it
- [x] **Upgrade, phase 2 (17 Dec):** a job queue in PostgreSQL with a worker you can run several of (copilot reviews, emails, the hourly SLA run), safe repeats with `Idempotency-Key`, edit conflicts caught by a claim `version`, every message emailed to Mailpit by the worker, and a load test with k6: 50 users, three runs, no failed request, median p95 15.5 ms ([docs/PERFORMANCE.md](docs/PERFORMANCE.md)). Tried in Docker: 3 workers sent 300 emails with no repeat, a worker killed in the middle of a job lost nothing, and the API and workers carried on after PostgreSQL was stopped for 30 s.
- [ ] **Still to come:** measuring the copilot's answers, metrics.
- **Known limits:**
  - The copilot is text-only: photos and the quotation image are checked by the surveyor (the copilot lists them under "For you to check").
  - Signing up doesn't check the email address or the policy with an insurer's records, and there is no "forgot password" yet. A real insurer would add both.
  - Fire documents are our assumption (see the product note).
  - Email goes to Mailpit only, to made-up addresses (`mp-1004@example.test`, `ops-team@example.test`). No SMS.

## Data

| File | What it is |
|---|---|
| `backend/data/policies.json`, `garages.json`, `seed_claims.json`, `practice_*.json` | The data kit (unchanged) |
| `backend/data/garage_contacts.json` | Ours: synthetic address, phone and hours for each garage |
| `backend/data/customers.json` | Ours: the customer account behind each policy holder of the kit (CU-0001 Arjun … CU-0012 Divya, `<first name>@gmail.com`, password `SEED_USER_PASSWORD`). Seeded on start and on every reset, so every policy has its customer |
| `backend/data/demo_claims.json`, `ops_synthetic_claims.json` | Ours: synthetic claims, inserted into the DB by hand once for demos; never re-created; a reset removes them |

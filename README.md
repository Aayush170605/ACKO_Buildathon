# ClaimDesk: car insurance claims, both sides of the desk

Built for the ACKO AI-led Buildathon (12 Dec 2026).

- **Customer app** (`:3000`): file a claim in small steps, one question per screen. **The customer never types a repair price.** They upload the garage's quotation, or pick one of our garages, each listed with its address and phone number. Once a surveyor prices the quotation, the customer sees the payout line by line, with a "why?" on every deduction, plus honest no-claim-bonus advice.
- **Ops app** (`:3001`): a queue built for the 200th claim of the day. Claims are **ranked P1–P6**, with the ranking shown on the page, and every row carries the engine's verdict and the SLA clock. Surveyors price the quotation and the engine re-runs. A **claims copilot (Level 3B)** investigates a claim with read-only tools and drafts a decision plus the customer message. A person applies, edits or discards that draft.
- **Backend** (`:8000`): FastAPI + SQLite, one shared database. A claim filed at :3000 appears in the :3001 queue.

| Submission | Where |
|---|---|
| Product note (written before 11:30, unchanged since) | [PRODUCT_NOTE.md](PRODUCT_NOTE.md) |
| Decision log (5–8 lines on top, full running log below) | [DECISION_LOG.md](DECISION_LOG.md) |
| Screenshots of the running apps | [Screenshots](#screenshots) · `docs/screenshots/` |
| Copilot tool-call log | Ops app → **✨ Copilot log**, the `agent_runs` / `agent_steps` tables, and `logs/copilot.jsonl` |
| Self-tests | `Python_CheckingScript.py` → **7/7** · `Demo_CheckingScript.py` → **40/40** |

---

## Run it (3 commands or fewer)

You need Python 3.10+ and Node 18+. From the repo root:

```bash
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
```
```bash
npm install
```
```bash
./start.sh
```

`start.sh` starts all three servers and replaces any old ClaimDesk server still holding those ports. Ctrl+C stops everything. Open **http://localhost:3000** (customer) and **http://localhost:3001** (ops).

**Copilot (Level 3B):** `cp .env.example .env` and put your Groq key after `GROQ_API_KEY=` before `./start.sh`.

| Also running | URL |
|---|---|
| Live database viewer | http://localhost:8000/database |
| Interactive API docs (OpenAPI) | http://localhost:8000/docs |

<details>
<summary>Servers one by one, and environment variables</summary>

```bash
./venv/bin/uvicorn backend.main:app --port 8000
node customer-app/server.js     # :3000
node ops-app/server.js          # :3001
```

| Variable | Default | Purpose |
|---|---|---|
| `GROQ_API_KEY` | (empty) | Copilot LLM key, read from `.env` (gitignored, never in code) |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Copilot model ([why](#level-3-option-chosen-3b--claims-reviewer-copilot)) |
| `COPILOT_MAX_STEPS` | `12` | Most model turns per review |
| `CLAIMDESK_DB` | `<repo>/claims.db` | Use another SQLite file (testing on a copy) |
| `CLAIMDESK_SLA_SCHEDULER` | `on` | `off` pauses the hourly SLA job in a demo; on-demand `run-sla` still works |
| `BACKEND_URL` / `PORT` | `http://127.0.0.1:8000` / 3000, 3001 | Frontend proxy target and port |
</details>

### Self-tests

Both checkers use only the Python standard library. **Both reset the database they point at**, so for a database you want to keep, run them against a spare backend:

```bash
CLAIMDESK_DB=/tmp/claimdesk-test.db CLAIMDESK_SLA_SCHEDULER=off ./venv/bin/uvicorn backend.main:app --port 8010
```

```bash
python3 Python_CheckingScript.py http://localhost:8000
```
The kit's checker. Expected result: `PRACTICE: 7/7 claims match`.

```bash
python3 Demo_CheckingScript.py http://localhost:8000
```
Our checker. Expected result: `DEMO: 40/40 checks pass`. It has four parts:
1. 10 new claims, each result worked out by hand from the rules.
2. The SLA job.
3. The customer-app flows: upload checks, pricing → engine re-run, documents arriving later, the NCB choice, permissions, reset.
4. The copilot's guardrails: read-only tool list, 403 for Trisha, review statuses only, reviewed message → outbox. With a key in `.env` it also runs a live review and checks the claim was not touched.

---

## Screenshots

Taken from the running apps (desktop 1366px, plus the customer track page at phone width).

| Customer: one question per screen | Customer: quotation instead of prices |
|---|---|
| ![Policy found](docs/screenshots/02-customer-policy.png) | ![Upload the garage's quotation](docs/screenshots/05-customer-quotation.png) |
| **Customer: garages with address, phone, cashless** | **Customer: review before submit** |
| ![Garage list](docs/screenshots/04-customer-garages.png) | ![Review and payout explainer](docs/screenshots/06-customer-review.png) |

| Ops: priority-ranked queue (P1–P6, method on the page) | Ops: price the quotation, live payout preview |
|---|---|
| ![Ops queue](docs/screenshots/09-ops-queue.png) | ![Pricing](docs/screenshots/10-ops-pricing.png) |

| Copilot: every tool call visible, draft with clause references, server checks | Draft goes into the human's decision form |
|---|---|
| ![Copilot draft](docs/screenshots/13-ops-copilot-draft.png) | ![Apply draft](docs/screenshots/14-ops-copilot-apply.png) |

| Copilot log: every run, tool call and human outcome | Customer track (phone): payout with a "why?" per line |
|---|---|
| ![Copilot log](docs/screenshots/15-ops-copilot-log.png) | ![Track on mobile](docs/screenshots/16-customer-track-mobile.png) |

More screens are in [`docs/screenshots/`](docs/screenshots/): the customer home, details step and done screen, the ops home, the priced claim, and the copilot while it works.


---

## Architecture diagram

| Part | Port |
|---|---|
| Customer app | 3000 |
| Ops app | 3001 |
| Backend API | 8000 |

```
┌──────────────────────────┐
│ Customer app  :3000      │──┐  /api/*  same-origin proxy (8 MB body limit for uploads)
│ HTML/CSS/JS + Express    │  │
└──────────────────────────┘  ▼
                     ┌──────────────────────────────────┐      ┌────────────────┐
                     │ FastAPI backend  :8000           │─────►│ SQLite         │
                     │  routes.py   REST API,           │      │ claims.db      │
                     │              run_engine()        │      │  policies      │
                     │  rules.py    rules engine (no LLM)│     │  garages       │
                     │  sla.py      SLA job (hourly +   │      │  claims        │
                     │              on demand)          │      │  claim_events  │
                     │  agent.py    3B copilot: tools,  │      │  notifications │
                     │              loop, guardrails ───┼──┐   │  attachments   │
                     │  db_admin.py /database page      │  │   │  agent_runs    │
                     └──────────────────────────────────┘  │   │  agent_steps   │
┌──────────────────────────┐  ▲                            │   └────────────────┘
│ Ops app  :3001           │──┘                            ▼
│ HTML/CSS/JS + Express    │              Groq (OpenAI-compatible chat API, tool calling)
└──────────────────────────┘              key in .env, never in code
```

- **One rules engine, no LLM.** `backend/rules.py` is plain Python. `routes.run_engine()` runs documents → payout → flags → triage in one place. It runs when a claim is filed, and again when the claim gets new facts (documents arrive, or a surveyor prices the quotation).
- **The LLM sits only in the copilot,** and the copilot only reads. It calls the same engine functions as tools and cannot change anything.
- **Audit trail:** every change goes to `claim_events` (who, when, from → to, note). **Outbox:** messages go to `notifications`; nothing is really sent.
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
  main.py        app, startup seeding, /api/health, /api/admin/*, hourly SLA loop
  routes.py      claims, run_engine/recheck, quotation upload + pricing, status/notes, outbox
  rules.py       depreciation, payout, documents, flags, triage R1–R8, notifications
  sla.py         SLA rules S1–S3
  agent.py       Level 3B copilot: rulebook, read-only tools, agent loop, guardrails, /api/agent/*
  seed.py        seed / reset from backend/data/   (reset keeps the copilot log)
  models.py      SQLAlchemy tables
  db_admin.py    live database viewer
  data/          data kit + our garage contacts and synthetic claims
customer-app/    index.html, app.js, style.css, server.js
ops-app/         index.html, app.js, copilot.js, style.css, server.js
docs/screenshots/            README screenshots
Python_CheckingScript.py     the kit's practice checker
Demo_CheckingScript.py       our checker (40 checks)
.env.example                 copilot settings template (copy to .env)
start.sh                     starts everything
```
</details>

<details>
<summary>The rules, the SLA job and the queue ranking</summary>

**Payout:** Σ (line after depreciation) − ₹1,000 deductible, clamped between ₹0 and the IDV. Theft pays IDV − ₹1,000.

**Depreciation:** plastic and rubber 50%, fibreglass 30%, paint 25%, glass and labour 0%. Metal goes by car age in full months: up to 6 → 0%, 7–12 → 5%, 13–24 → 10%, 25–36 → 15%, 37–48 → 25%, 49–60 → 35%, over 60 → 40%. Zero-dep means no depreciation, but only for the first 2 approved claims in a policy year.

**Documents:** accident: RC, licence, estimate, photos · theft: RC, licence, FIR, both keys · flood and glass: RC, photos, estimate · fire: RC, photos, estimate (our assumption; the brief lists none for fire). An uploaded quotation counts as the repair estimate.

**Triage** (first match wins): R1 inactive policy → reject recommended (₹0) · R2 exclusion → reject recommended (₹0) · R3 missing docs → docs pending · R4 theft, total loss or > ₹1,00,000 → senior review · R5 early, late or duplicate → manual review · R6 payout < NCB at stake → customer decides · R7 ≤ ₹25,000 at a network garage → fast track · R8 → manual review. A person confirms every rejection, and the engine never queues a rejection message.

**SLA:** S1 docs pending, < 3 reminders, ≥ 72h → reminder · S2 3 reminders and ≥ 15 days → auto-close · S3 in review > 48h → alert the ops lead (once per review period).

**Queue priority** (`ops-app/app.js` `priorityOf`, first match wins; also shown on the page):

| Priority | When | Why first |
|---|---|---|
| P1 Overdue | In review > 48h | SLA broken, the ops lead has been alerted |
| P2 Due soon | Breaches within 12h | Clear it before it becomes P1 |
| P3 High stakes | Senior review: theft, total loss, > ₹1L | Most money, needs a senior |
| P4 Risk check | Reject recommended, or early/late/duplicate | A person must confirm |
| P5 Ready to decide | Manual review, incl. quotations to price | Quick to clear |
| P6 Waiting on customer | Docs pending / NCB choice | Nothing for ops to do yet |

Ties: least SLA time left first, then the biggest payout.
</details>

---

## API documentation

**Base URL:** `http://localhost:8000`. The frontends reach the same paths through their own `/api` proxy. JSON in and out. Timestamps are IST with no timezone suffix (`2026-12-12T18:00:00`). The full interactive spec is at `/docs`.

### POST /api/admin/reset
- **What it does:** resets the database to exactly the data-kit seed (`seed_claims.json`). It also clears uploads. The copilot's run log is kept, because it is an audit record.
- **Request body:** `{}`
- **Response:** `{}`
- **Example:** `curl -X POST localhost:8000/api/admin/reset -H 'Content-Type: application/json' -d '{}'`

### POST /api/claims
- **What it does:** files a claim and runs the rules engine on it (documents → payout → flags → triage R1–R8 → outbox).
- **Request body:** one claim object in the `practice_claims.json` shape: `claim_id` (optional; the next `CL-xxxx` if left out), `policy_no`, `claim_type`, `incident_date`, `reported_at`, `garage_id`, `description`, `declarations`, `documents_submitted`, `estimate[{item, part_type, amount_inr}]`. Optional fields the customer app adds: `quote_pending: true` and `quotation {filename, content_type, data_base64, issuer}` (PDF/JPG/PNG/WEBP ≤ 5 MB, bytes checked; a bad file → `400` and nothing is filed).
- **Response:** `{"claim_id", "status", "flags": [...], "estimated_payable_inr", "missing_documents": [...], "notifications": [...]}`. Status `201`. An unknown policy → `404`. Re-posting an existing `claim_id` replaces that claim.
- **Example:**
```bash
curl -X POST localhost:8000/api/claims -H 'Content-Type: application/json' -d '{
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
- **What it does:** runs the SLA job (S1 reminder, S2 auto-close, S3 breach alert) as of `now`. The same job also runs every hour on real IST time.
- **Request body:** `{"now": "2026-12-12T18:00:00"}` (`now` is optional and defaults to the current IST time)
- **Response:** `{"actions": [{"claim_id", "action": "REMINDER_SENT" | "AUTO_CLOSED" | "SLA_BREACH"}]}`
- **Example (right after a reset):** `{"actions":[{"claim_id":"CL-0111","action":"REMINDER_SENT"},{"claim_id":"CL-0113","action":"AUTO_CLOSED"},{"claim_id":"CL-0115","action":"SLA_BREACH"}]}`

### POST /api/agent/review (Level 3B)
- **What it does:** starts a copilot review of one claim in `MANUAL_REVIEW` or `SENIOR_REVIEW`. It runs in the background; poll the run for progress.
- **Request body:** `{"claim_id": "CL-0115", "surveyor": "Aayush", "instruction": "optional free text"}`
- **Response:** `202` with the run: `{id, claim_id, surveyor, model, status: "running", steps: [...], recommendation: null, guardrails: null, outcome: null}`. Errors: `403` for anyone who isn't a car surveyor, `409` if the claim isn't in review, `503` if no key is set.
- **Example:** `curl -X POST localhost:8000/api/agent/review -H 'Content-Type: application/json' -d '{"claim_id":"CL-0115","surveyor":"Aayush"}'`

### GET /api/agent/runs/{id}
- **What it does:** one copilot run with every step: the request, each model turn (with its reasoning when the model returns it), each tool call with its arguments and full result, the submitted draft, the server's checks, follow-up answers and the human outcome.
- **Request body:** none
- **Response:** `{id, status: "running"|"done"|"error", tool_calls, tokens, steps: [{seq, at, kind, name, args, result, summary, ms}], recommendation: {decision, amount_inr, confidence, summary, reasons: [{point, clause, evidence}], risks, open_questions, documents_to_request, customer_message}, guardrails: [{ok, check, detail}], outcome, outcome_by, outcome_note}`
- **Example:** `curl localhost:8000/api/agent/runs/1`

### POST /api/claims/{id}/status
- **What it does:** a surveyor's decision. Approving needs `decision: 1`. Rejecting needs `decision: 0` and a written reason. Approve and reject queue a customer message. With `copilot_run_id`, the server records whether the person **accepted** the copilot's draft as is or **edited** it (decision, amount or message).
- **Request body:** `{status, surveyor, decision, comment, approved_amount_inr, customer_message?, copilot_run_id?}`. `customer_message` is the reviewed draft and becomes the outbox text.
- **Response:** the updated claim with its events. `403` for anyone who isn't a car surveyor, `400` for a rejection with no reason.
- **Example:** `curl -X POST localhost:8000/api/claims/CL-0115/status -H 'Content-Type: application/json' -d '{"status":"APPROVED","surveyor":"Aayush","decision":1,"approved_amount_inr":21600,"comment":"photos match","copilot_run_id":1}'`

### POST /api/claims/{id}/estimate
- **What it does:** a surveyor prices the garage's quotation. The first pricing re-runs the engine on the real payout, which can fast-track the claim, send the NCB advice, or send it to senior review. Locked (`409`) once the claim is decided.
- **Request body:** `{surveyor, estimate: [{item, part_type, amount_inr}], comment}`
- **Response:** the updated claim (new `status`, `engine_reason`, `estimate`)
- **Example:** `curl -X POST localhost:8000/api/claims/CL-0913/estimate -H 'Content-Type: application/json' -d '{"surveyor":"Aayush","estimate":[{"item":"Front bumper","part_type":"plastic","amount_inr":9000},{"item":"Labour","part_type":"labour","amount_inr":2500}]}'`

### Every other endpoint

| Method & path | What it does | Request body | Response | Example |
|---|---|---|---|---|
| `GET /api/claims?status=&policy_no=&sort=` | Claims list for the queue and Track | — | `{"claims": [{claim_id, status, flags, engine_reason, holder_first_name, make_model, has_quotation, …}]}` | `curl 'localhost:8000/api/claims?status=MANUAL_REVIEW'` |
| `GET /api/claims/{id}` | One claim with events and attachments | — | claim object + `events[]`, `attachments[]` | `curl localhost:8000/api/claims/CL-0115` |
| `GET /api/policies?policy_no=&reg_no=` | Customer policy lookup (reg ignores case, spaces, dashes) | — | policy object, or `404` | `curl 'localhost:8000/api/policies?policy_no=MP-1002&reg_no=MH12CD5678'` |
| `GET /api/policies/{no}` | One policy | — | `{policy_no, holder_first_name, vehicle, idv_inr, start_date, end_date, zero_dep_addon, ncb_percent, …}` | `curl localhost:8000/api/policies/MP-1002` |
| `GET /api/garages` | Garages with network flag and contacts | — | `{"garages": [{garage_id, name, city, network, area, address, phone, hours}]}` | `curl localhost:8000/api/garages` |
| `POST /api/payout-preview` | Line-by-line payout with a "why" per line | `{policy_no, claim_type, incident_date, estimate}` | `{lines: [{item, part_type, amount_inr, dep_rate, payable_inr, why}], deductible, gross_inr, payable_inr, idv_inr, capped, zero_dep_applied, why_summary}` | `curl -X POST localhost:8000/api/payout-preview -H 'Content-Type: application/json' -d '{"policy_no":"MP-1002","claim_type":"accident","incident_date":"2026-12-10","estimate":[{"item":"Bumper","part_type":"plastic","amount_inr":8000}]}'` |
| `POST /api/claims/{id}/documents` | Customer sends missing documents; the engine re-runs once complete | `{"documents": ["PHOTOS"]}` | updated claim | `curl -X POST localhost:8000/api/claims/CL-0112/documents -H 'Content-Type: application/json' -d '{"documents":["PHOTOS"]}'` |
| `POST /api/claims/{id}/quotation` | Upload the garage's quotation after filing | `{filename, content_type, data_base64, issuer}` | updated claim (`400` for a bad file) | `curl -X POST localhost:8000/api/claims/CL-0114/quotation -H 'Content-Type: application/json' -d "{\"filename\":\"q.pdf\",\"content_type\":\"application/pdf\",\"issuer\":\"OMR Motors\",\"data_base64\":\"$(base64 < q.pdf)\"}"` |
| `GET /api/attachments/{id}` | The uploaded file, inline | — | file bytes (PDF/PNG/JPEG/WEBP) | `curl -O localhost:8000/api/attachments/1` |
| `POST /api/claims/{id}/customer-decision` | Customer's answer to the NCB advice | `{"decision": "proceed" \| "withdraw"}` | updated claim (R7/R8 or `WITHDRAWN`) | `curl -X POST localhost:8000/api/claims/CL-0902/customer-decision -H 'Content-Type: application/json' -d '{"decision":"proceed"}'` |
| `POST /api/claims/{id}/note` | Audit-trail note | `{surveyor, comment, copilot_run_id?}` | updated claim | `curl -X POST localhost:8000/api/claims/CL-0115/note -H 'Content-Type: application/json' -d '{"surveyor":"Aayush","comment":"called the garage"}'` |
| `GET /api/notifications?claim_id=` | Outbox, newest first | — | `{"notifications": [{template, to_role, message, created_at}]}` | `curl 'localhost:8000/api/notifications?claim_id=CL-0115'` |
| `GET /api/surveyors` | Who can act (Trisha is view-only) | — | `{"surveyors": [{name, line}]}` | `curl localhost:8000/api/surveyors` |
| `GET /api/demo-claims` | Sample customers for the dropdowns | — | `{"demo": [{claim_id, policy_no, reg_no, holder_first_name, make_model, label, in_db}]}` | `curl localhost:8000/api/demo-claims` |
| `GET /api/health` | Status, DB file, row counts | — | `{ok, db_file, policies, claims}` | `curl localhost:8000/api/health` |
| `GET /api/agent/config` | Copilot model and tools | — | `{configured, model, max_steps, tools[]}` | `curl localhost:8000/api/agent/config` |
| `GET /api/agent/prompt` | Exact system prompt and tool schemas | — | `{system_prompt, tools[]}` | `curl localhost:8000/api/agent/prompt` |
| `GET /api/agent/rules` | Rulebook clauses the copilot cites | — | `{"clauses": {"M-6": "…", "R7": "…"}}` | `curl localhost:8000/api/agent/rules` |
| `GET /api/agent/runs?claim_id=` | Copilot runs, newest first | — | `{"runs": [{id, claim_id, status, recommendation, guardrails, outcome, tool_calls}]}` | `curl 'localhost:8000/api/agent/runs?claim_id=CL-0115'` |
| `POST /api/agent/runs/{id}/ask` | Follow-up question in the same conversation | `{surveyor, question}` | `202` + run (poll `GET /api/agent/runs/{id}`) | `curl -X POST localhost:8000/api/agent/runs/5/ask -H 'Content-Type: application/json' -d '{"surveyor":"Aayush","question":"Is the garage cashless?"}'` |
| `POST /api/agent/runs/{id}/outcome` | Surveyor discards a draft (logged) | `{surveyor, outcome: "discarded", note}` | run with `outcome` | `curl -X POST localhost:8000/api/agent/runs/5/outcome -H 'Content-Type: application/json' -d '{"surveyor":"Aayush","outcome":"discarded","note":"photos show older damage"}'` |
| `GET /database` · `/api/db/*` | Live database viewer (local demo tool) | `{pk, values}` / `{sql}` for writes | table rows / query result | open http://localhost:8000/database |

---|---|
| `GET /api/claims?status=&policy_no=&sort=` | Claims list (adds `holder_first_name`, `make_model`, `has_quotation`) |
| `GET /api/claims/{id}` | Claim detail with its events and attachments |
| `GET /api/policies?policy_no=&reg_no=` · `GET /api/policies/{no}` | Customer policy lookup (registration compared ignoring case, spaces and dashes) · one policy |
| `GET /api/garages` | Garages with network flag + `area, address, phone, hours` |
| `POST /api/payout-preview` | `{policy_no, claim_type, incident_date, estimate}` → line-by-line breakdown with a "why" per line |
| `POST /api/claims/{id}/documents` | `{documents: [...]}`: the customer sends missing documents; the engine re-runs once nothing is missing |
| `POST /api/claims/{id}/quotation` | `{filename, content_type, data_base64, issuer}`: upload the quotation after filing |
| `GET /api/attachments/{id}` | The uploaded file, served inline |
| `POST /api/claims/{id}/customer-decision` | `{decision: "proceed"\|"withdraw"}`: the answer to the NCB advice |
| `POST /api/claims/{id}/note` | `{surveyor, comment, copilot_run_id?}`: audit-trail note |
| `GET /api/notifications?claim_id=` | Outbox, newest first |
| `GET /api/surveyors` · `GET /api/demo-claims` · `GET /api/health` | Surveyors (Trisha is view-only) · sample customers · status and row counts |
| `GET /api/agent/config` · `/api/agent/prompt` · `/api/agent/rules` | Copilot model and tool list · the exact system prompt and tool schemas · the rulebook clauses it cites |
| `GET /api/agent/runs?claim_id=` | Copilot runs, newest first |
| `POST /api/agent/runs/{id}/ask` | `{surveyor, question}`: a follow-up question in the same conversation |
| `POST /api/agent/runs/{id}/outcome` | `{surveyor, outcome: "discarded", note}`: the person throws the draft away (logged) |
| `/database`, `/api/db/*` | Live database viewer (local demo tool, no auth) |

---

## Level 3 option chosen: 3B — claims reviewer copilot

> "Review CL-0115 and tell me what to do." The copilot investigates, recommends a decision with reasons and clause references, and drafts the customer message. **A human approves, edits or rejects it.**

**How it meets each must-have**

| Must-have | How ClaimDesk does it |
|---|---|
| Acts **only through tools we expose**, never writes to the DB | `backend/agent.py` gives the model 8 read tools: `get_claim`, `get_policy`, `get_policy_claims`, `calculate_payout`, `check_rules`, `get_garage`, `lookup_rule`, `get_outbox`. The only other tool is `submit_recommendation`, which just stores a draft. **No tool changes a claim, moves money or sends a message**, and the demo checker asserts that exact tool list. |
| **Every tool call is visible** | Live in the claim page (each model turn, each tool call with arguments; click a line for the raw result). Kept on the **✨ Copilot log** page with stats, in the `agent_runs` / `agent_steps` tables, and in `logs/copilot.jsonl`. The server writes all of this, never the model. |
| **Never approves money or rejects on its own** | The draft only fills the surveyor's decision form. The surveyor confirms it themselves (with the written reason a rejection needs). The audit trail records "draft accepted / edited / discarded by Aayush". Trisha (view-only) can't even run it (`403`). |
| **Asks or escalates when it doesn't know** | `NEED_HUMAN_JUDGEMENT` and `ESCALATE_SENIOR` are real options, plus an "open questions" list. The prompt makes it say when it can't see the photos or the quotation file, and forbids amounts that don't come from `calculate_payout`. If the model stops without a draft, it is nudged once, then the run stops with a visible error instead of making something up. |

**What makes it more than a chatbot**
- **The server checks every draft before a person sees it.** It recomputes the payout and checks: amount = calculator, amount ≤ IDV, every clause id exists in the rulebook, every reason is backed by a tool the copilot actually called, a rejection has a policy basis, and the customer message has no rule codes or placeholders. The result shows as "🛡 9/9 checks" next to the draft.
- **It investigates before it drafts.** The server only accepts a draft after `get_claim`, `check_rules` and `calculate_payout` have run. If a check fails, the draft goes back to the copilot with the reasons, so the surveyor sees a corrected draft. `check_rules` re-runs R1–R8 on the claim *as it is now* and shows which rule decides.
- **Clause references are real.** Every reason cites a clause from the rules document (M-1…M-9, PAYOUT, B1, B2-flag, R1…R8, B4, S3). Hover a clause chip to read its text.
- **The human stays in charge of the words too.** The draft message is editable, and when applied, that edited text is what goes to the customer's outbox. If the amount in the message doesn't match the approved amount, the form refuses to submit.
- **Follow-up questions** in the same conversation. The copilot calls tools again when it needs new facts (e.g. `get_garage` for "Is the garage cashless?").

**AI used by the app (declared):** the copilot calls the **Groq API** (`openai/gpt-oss-120b`, OpenAI-compatible) with our own key from `.env`. The rules engine (Level 2) uses no AI at all.

**Design choice: our own loop with Groq tool calling.** The brief allows either the provided model or our own loop. We wrote a small loop (`agent._loop`, standard library only, no SDK) on the OpenAI-compatible chat API, because we needed:
- every step written to our own log as it happens,
- server-side checks between "model submits" and "human sees",
- the model and endpoint set in `.env` (`GROQ_MODEL`, `GROQ_BASE_URL`), never in code.

**Model: `openai/gpt-oss-120b` on Groq.** It is the strongest open model on Groq with tool use, it supports a reasoning effort setting (`low` keeps each review fast and token-efficient; its reasoning shows in the trace), and Groq's speed suits a review that needs 5–7 tool calls in a row. Temperature is 0.1 for steady answers. Tools run one at a time, so the trace reads like an investigation. The prompt is in `agent.SYSTEM_PROMPT` and is also viewable in the app (Copilot log → "Show the prompt & tools").

---

### How to use the copilot (quick guide)

1. **Switch it on:** put your Groq key in `.env` (`GROQ_API_KEY=…`) and run `./start.sh`. The ops app's **✨ Copilot log** page shows the model it is using.
2. **Pick a car surveyor** on the ops home page: Aayush or Vaibhav. Trisha is view-only and gets a `403`.
3. **Open a claim in review:** use the queue tab *Manual review* or *Senior review* (e.g. **CL-0115**, or the theft claim **CL-0116**), then press **✨ Review this claim**. To ask something specific, type it first, e.g. "Is this a duplicate of the other claim on this policy?".
4. **Watch it work:** *What the copilot did* lists every model turn and tool call as it happens. Click a line for the raw result. **⏸** lines show it pacing itself to the API's rate limit.
5. **Read the draft:** the decision and amount, **why** (each reason cites a rule clause; hover the chip for its text), **For you to check**, and the **🛡 server checks**. Every check is listed with its result.
6. **Decide yourself:** edit the message to the customer if you like, then press **Use this draft →**. That only fills your decision form (action, amount, comment, message). Check it and press **Confirm**. Or press **Discard** and give a reason. If the amount in the message doesn't match the approved amount, the form won't submit.
7. **Ask follow-ups** under the draft, e.g. "Is the garage cashless, and what does the customer pay?". The copilot can call tools again to answer.
8. **Audit:** every run, tool call and outcome (accepted / edited / discarded, and by whom) is on the **✨ Copilot log** page and in the claim's audit trail. The same guide is built into the app (claim page → "How to use the copilot").

**Live results on Groq (`openai/gpt-oss-120b`):**

| Claim | What the copilot did | Draft | Server checks |
|---|---|---|---|
| **CL-0115** accident, manual review | `get_claim` → `get_policy` → `check_rules` (R7) → `calculate_payout` → `get_garage` | **Approve ₹21,600**, "settled directly with Baner Auto Works (cashless)" | 9/9 ✓ |
| **CL-0116** theft, senior review | `get_claim` → `check_rules` (R4) → `calculate_payout` (IDV − ₹1,000 = ₹3,79,000) | **Escalate to senior**: theft needs a senior's sign-off | 7/7 ✓ |
| Follow-up on CL-0115: "Is the garage cashless?" | `get_garage` | "Cashless network garage; the customer pays only the ₹1,000 deductible" | — |

## What's done, what isn't

- [x] **Level 1:** customer app (6-step wizard, quotation upload or garage list, upfront documents, payout explainer, track with timeline and "why?" breakdown, NCB choice); ops app (P1–P6 ranked queue with the method on the page, filters, sorting, search, one-screen claim detail, status change + notes, audit trail, mandatory rejection reason, quotation pricing); one shared API + SQLite; data survives restarts; ≤ 3-command run.
- [x] **Level 2** (`python3 Python_CheckingScript.py http://localhost:8000` → **7/7**): documents, payout with depreciation, zero-dep limit, deductible and IDV cap, all six flags, triage R1–R8 with the NCB advisory, outbox with no automatic rejections, SLA job on a schedule and on demand. Our own `Demo_CheckingScript.py` → **40/40**.
- [x] **Level 3 (3B):** claims reviewer copilot with read-only tools, a live + stored tool-call log, server-side draft checks, apply / edit / discard by a person, follow-up questions.
- **Known limits:**
  - The copilot is text-only: photos and the quotation image are checked by the surveyor (the copilot lists them under "For you to check").
  - No real login: surveyors are picked from a list, and the customer is identified by policy number + registration.
  - Fire documents are our assumption (see the product note).
  - Messages go to an outbox table, not real SMS or email.

## Data

| File | What it is |
|---|---|
| `backend/data/policies.json`, `garages.json`, `seed_claims.json`, `practice_*.json` | The data kit (unchanged) |
| `backend/data/garage_contacts.json` | Ours: synthetic address, phone and hours for each garage |
| `backend/data/demo_claims.json`, `ops_synthetic_claims.json` | Ours: synthetic claims, inserted into the DB by hand once for demos; never re-created; a reset removes them |

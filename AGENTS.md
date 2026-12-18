# GlassBox — Project Guide (AGENTS.md)

Reference this file before building anything. Hackathon: ACKO AI-led Buildathon, 12 Dec 2026.
Repo: https://github.com/Aayush170605/ACKO_Buildathon.git (user commits/pushes only).

## Product
GlassBox — car insurance claims, both sides:
- **Customer app** (port 3000): stress-free claim filing + tracking, as a one-question-per-screen wizard: policy lookup (policy no. + vehicle reg) → claim type → date/description/quick checks → repair (upload the garage's quotation, or pick a garage) → documents → review & submit. **The customer never types repair prices** (12 Dec decision); the brief allows "or let the garage add them". Track: clear status timeline, what's needed from customer (upload quotation / send docs / NCB choice), what happens next, payout breakdown once priced.
- **Ops app** (port 3001): claims queue with real filters/sorting; claim detail (policy, vehicle, docs, estimate, history); status change + notes; every change in an audit trail. Human-in-the-loop decisions only.
- **Backend API + PostgreSQL** (port 8000): all data flows through here. Both apps share one DB.

A claim filed at 3000 must appear in 3001's queue. No customer/ops toggle, no separate DBs.

**16 Dec: this is now a Docker + PostgreSQL app with logins.** Read "Upgrade, phase 1" near the end first. The checkpoint notes of 12 Dec below are kept as history; where they mention SQLite, `claims.db`, the surveyor picker or `CLAIMDESK_DB`, the upgrade section wins.

**17 Dec: customers have accounts.** Read "Customer accounts" near the end: email + password login, signup together with the first car's insurance, Add Vehicle Insurance, and a car page instead of typing a policy number. Where older notes describe the policy step, the policy lookup or demo dropdowns, that section wins.

**18 Dec: the app is called GlassBox** (written exactly so: capital G and B, no space), formerly ClaimDesk. Use GlassBox in every page, text and doc. Lower-case technical names stay `claimdesk` (database and user, Docker project and volumes, `CLAIMDESK_SLA_SCHEDULER`, `CLAIMDESK_DB`, browser storage keys, `claimdesk.local` message ids) so existing data, settings and sessions keep working. Left unchanged on purpose: `Python_CheckingScript.py` (kit), `PRODUCT_NOTE.md`, the older lines of `DECISION_LOG.md`, `docs/openapi-baseline.json` and `load/results/` (records of their day). Screenshots taken before 18 Dec still show ClaimDesk.

**17 Dec: the customer app, the ops app and `/database` have a new design.** Read "New design" near the end before changing a page. Where the notes of 12 Dec describe screens, that section wins.

**17 Dec: the copilot is measured, and the stack has metrics.** Read "Upgrade, phase 3" at the end: golden set, eval runner and gate, Prometheus and Grafana.

**17 Dec: background work runs on a worker.** Read "Upgrade, phase 2" at the end: job queue in PostgreSQL, copilot and SLA on the worker, Idempotency-Key, claim versions, email through Mailpit, load test. Where older notes mention a thread, the in-API scheduler or one API process, that section wins.

## Our bet: radical payout transparency
Most teams ship a generic claim form + a data table. Our differentiator: **show the payout before submit, and make every deduction explainable in plain words.** Everything below is core product, not polish.

**Customer app — transparency-first:**
- Wizard of small steps; required documents shown upfront by claim type, validated before Submit (the repair estimate can come later when the customer picked a garage that hasn't quoted yet).
- **No customer-typed prices.** Option 1: upload the garage's quotation (PDF/JPG/PNG/WEBP ≤ 5 MB, garage name required, file bytes checked server-side). Option 2: browse garages with area, address, phone, hours, cashless badge (`garage_contacts.json`), pick one, upload its quotation later from Track.
- **Before submit:** "How your payout will be worked out" — this car's real depreciation rates (from `/api/payout-preview`), cashless note, NCB heads-up. Theft shows the exact payout (IDV − ₹1,000).
- **After pricing:** payout breakdown on Track with a **"why?" on every line** (same explanations as the engine).
- **Honest NCB advisory**: "Claiming ₹4,200 would cost you ₹6,000 in no-claim bonus at renewal. Many people pay small repairs themselves. Want to continue?" (R6 → CUSTOMER_CONFIRMATION_PENDING). An insurer advising against claiming = opinionated product thinking judges remember.

**Ops app — designed for the 200th claim of the day:**
- **Overview** opens first: how many claims need a decision, the next five, and "What comes first" with the count of each group. One button opens the most urgent claim.
- **One list per kind of work** in the menu: Needs action, To price, Waiting on customer, Approved, Closed, All claims, each with its count. A row says whose car it is, the next step and why, the payout and the time left. Search, filters for kind and status, sorting.
- **What comes first** (first group that fits wins, `rankOf` in `ops-app/app.js`): Overdue (review > 48h) · Due soon (less than 12h left) · High stakes (senior review) · Risk check (reject recommended, or filed early, late or twice) · Ready to decide (incl. quotations to price) · Waiting on customer. Tie-break: least time left, then biggest payout.
- "Due in 6 h" and "Overdue by 9 h" are red. Red is used only for the review deadline.
- **One page per claim:** tabs Claim / Copilot / History on the left, **one box with the next step on the right** (one or two main buttons, the rest under "Something else"). "Next claim" goes on to the next one in the list.
- **Price the quotation** on its own page: the uploaded file beside the lines, the payout while typing, and what saving will do → `POST /api/claims/{id}/estimate` → the engine re-runs.
- **The reason in words** on every claim ("CL-0115 on the same policy happened 1 day apart"); the rule itself is one click away ("The rule behind it").
- **Written reason required for rejections** (matches B4: no auto rejections).

## Design system (ACKO-style palette — STRICT, use only these colours)
- **UI style (17 Dec, new design):** professional and calm. System font, flat palette colours only, few boxes and shadows, one main button per page. Line icons from `shared/ui.js`, **no emojis**. Plain words for everything a person reads: no rule codes, status codes or flag names on the surface. Details are in "New design" near the end
Source: user-provided ACKO brand codes (strict).
- **Primary `#8E1EA2`** rgb(142,30,162) — headers, primary buttons, ops app accent
- **Secondary `#C654C3`** rgb(198,84,195) — links, active states, highlights
- **Tertiary `#FFC0DE`** rgb(255,192,222) — chips, banners, soft backgrounds
- **Surface** — near-white pink tint of tertiary (e.g. `#FFF4FA`) — page/app backgrounds
Rules: flat colours only (no gradients), white text on primary/secondary, dark text on tertiary/surface, red reserved exclusively for SLA-breach urgency. Reuse in both apps for a single brand feel.

## Architecture
```
browser ──► web (nginx, 3000 customer + 3001 ops) ──► api (FastAPI, gunicorn, 8000) ──► postgres 16 (5433 on this machine)
            serves the pages, forwards /api and /database        migrate runs first: alembic upgrade head + seed
                                                    worker × n (python -m backend.worker) ──► postgres (jobs) · Groq · mailpit (SMTP 1025, UI 8025)
optional (--profile observability): prometheus :9090 reads api:8000/metrics + worker:9101 (DNS) · grafana :3002
Without Docker the two server.js files do nginx's job.
```

## Tech stack (decided)
- Backend: Python (venv), FastAPI + Uvicorn, port 8000
- DB: PostgreSQL 16 via SQLAlchemy + psycopg 3, tables through Alembic, seeded from `data/seed_claims.json`. The old `claims.db` is only an archive on the author's machine
- Frontends: plain HTML/CSS/vanilla JS (no framework), each served by a tiny Node Express server on 3000 and 3001
- Rules engine (Level 2): plain Python only, never an LLM
- LLM (Level 3 only): Groq OpenAI-compatible API (`openai/gpt-oss-120b`); key in `.env` (never in code)

## Repo layout (planned)
```
backend/          FastAPI app (main.py, models, routes, rules engine)
  data/           policies.json, garages.json, seed_claims.json, practice_*.json (kit)
                  garage_contacts.json, customers.json, demo_claims.json, ops_synthetic_claims.json (ours)
shared/           theme.css, ui.js (both apps), desk.css, desk.js (ops app + /database), logo.svg
customer-app/     static HTML/CSS/JS + server.js (Express, :3000)
ops-app/          static HTML/CSS/JS + server.js (Express, :3001): app.js lists, claim.js claim page + pricing, copilot.js, admin.js people and access
Python_CheckingScript.py  judges' scorer (provided kit)   Demo_CheckingScript.py  ours (51 checks, 53 with a Groq key)
backend/accounts.py  customer signup, cars   backend/agent.py  Level 3B copilot   ops-app/copilot.js  its UI   docs/screenshots/  README images   .env.example
AGENTS.md  README.md  PRODUCT_NOTE.md  DECISION_LOG.md
backend/migrations/  Alembic   tests/  pytest   docker/  nginx + database set-up   docker-compose.yml   docs/rbac.md  roles
venv/  claims.db  .env (gitignored)
```

## Data kit files (PROVIDED ✅ — currently in `data/`; move to `backend/data/` in CP1)
- `policies.json` — 12 motor policies (car, IDV, dates, zero-dep, NCB) → policies table
- `garages.json` — garages + network flag → garages table, cashless logic
- `seed_claims.json` — 13 claims in various states → DB seed; `/api/admin/reset` restores exactly this
- `customers.json` (ours, 17 Dec) — the customer account behind each policy holder: CU-0001 Arjun … CU-0012 Divya, email `<first name>@gmail.com`, password `SEED_USER_PASSWORD`, each with its policy numbers → customers table + `policies.customer_id`. Seeded on start and on every reset
- `demo_claims.json` (ours) — 4 synthetic claims (they once filled the customer app's sample dropdowns, removed 17 Dec): CL-0901 Arjun/MP-1001 fast-track approved · CL-0902 Neha/MP-1006 NCB advisory · CL-0903 Divya/MP-1012 docs pending · CL-0904 Imran/MP-1003 manual review
- `ops_synthetic_claims.json` (ours) — 8 synthetic pending claims for the ops queue (CL-0905–0912): R1 policy inactive, R4 theft + total-loss, R5 early / duplicate+late, R3 docs, R6 NCB, R8 zero-dep exhausted; mix of breached / due-soon SLAs
- **Synthetic data rule:** both files were inserted into claims.db by hand ONCE (12 Dec 2026, `seed.insert_synthetic_once`). Nothing re-creates them: not server start, not reset, no endpoint. `POST /api/admin/reset` restores the 13 data-kit claims exactly and removes them for good.
- **Live DB state (12 Dec, after the Level 2 review):** 20 claims = 13 data-kit seed claims + PC-1…PC-7 left by a practice-checker run against :8000. That run's resets removed the synthetic claims; per the rule above they were not re-inserted
- `practice_claims.json` / `practice_expected.json` — Level 2 self-test; `check_practice.py http://localhost:8000` must pass all 7 after reset
- Use these files to populate the DB for testing and understanding the domain before building UI.

## Core domain rules (from 02-rules — Level 2, but design for them now)
- **Covered**: accident, fire, theft, flood/natural calamity, broken glass. No third-party.
- **Payout** = Σ(line after depreciation) − ₹1,000 deductible, clamped ₹0..IDV. Theft = IDV − ₹1,000.
- **Depreciation**: plastic/rubber 50%, fibreglass 30%, glass 0%, paint 25%, labour 0%, metal by car age in full months (≤6:0%, 7–12:5%, 13–24:10%, 25–36:15%, 37–48:25%, 49–60:35%, >60:40%).
- **Zero-dep**: no depreciation, only first 2 approved claims (FAST_TRACK_APPROVED/APPROVED/SETTLED) per policy year; 3rd+ uses normal depreciation.
- **Exclusions**: no licence, alcohol/drugs, commercial use of private car, mechanical/electrical breakdown/wear.
- **Policy active**: incident date within start_date..end_date. Cashless only at network garages.
- **NCB**: paid claim zeroes NCB; NCB at stake = ncb_percent × base_od_premium_inr.
- **Docs by claim type**: accident→RC,DRIVING_LICENCE,REPAIR_ESTIMATE,PHOTOS; theft→RC,DRIVING_LICENCE,FIR,BOTH_KEYS; flood→RC,PHOTOS,REPAIR_ESTIMATE; glass→RC,PHOTOS,REPAIR_ESTIMATE.
- **Flags**: EARLY_CLAIM (<15d from start), LATE_INTIMATION (>7d report lag), DUPLICATE_SUSPECTED (same policy, ±3d incident, not REJECTED/AUTO_CLOSED), TOTAL_LOSS_CANDIDATE (non-theft gross >75% IDV), HIGH_VALUE (payout >₹1,00,000), ZERO_DEP_EXHAUSTED, NCB_ADVISORY (R6).
- **Triage (first match wins)**: R1 policy inactive→REJECT_RECOMMENDED (payout 0) · R2 exclusion→REJECT_RECOMMENDED · R3 missing docs→DOCS_PENDING · R4 theft/total-loss/high-value→SENIOR_REVIEW · R5 early/late/duplicate→MANUAL_REVIEW · R6 payout < NCB at stake→CUSTOMER_CONFIRMATION_PENDING + NCB_ADVISORY · R7 payout ≤₹25,000 & network garage→FAST_TRACK_APPROVED · R8 else→MANUAL_REVIEW.
- **Notifications**: outbox table. Never auto-send rejections. REMINDER/AUTO_CLOSED to customer, SLA_BREACH to ops lead.
- **SLA job**: S1 DOCS_PENDING <3 reminders & ≥72h→REMINDER · S2 3 reminders & ≥15d→AUTO_CLOSED · S3 review >48h→SLA_BREACH. Runs on schedule + on demand with a `now`.

## API contract (mandatory, exact field names)
- `POST /api/admin/reset` → `{}` → DB = seed data exactly
- `POST /api/claims` (body: claim object, practice_claims.json shape) → `{"claim_id", "status", "flags":[...], "estimated_payable_inr", "missing_documents":[...], "notifications":[...]}`
- `POST /api/admin/run-sla` `{"now":"2026-12-12T18:00:00"}` → `{"actions":[{"claim_id","action":"REMINDER_SENT"|"AUTO_CLOSED"|"SLA_BREACH"}]}`
- Timestamps: IST, no timezone suffix. JSON in/out.

Additional endpoints (ours): list claims, claim detail, policy lookup, garages, status update + note (with audit trail), timeline, outbox view, **payout preview** (live breakdown for the customer form).
- `POST /api/auth/signup`, `GET|POST /api/my/policies`, `GET /api/demo-customers` (dev): customer accounts, see "Customer accounts". The public policy lookup and `/api/demo-claims` were removed on 17 Dec
- `POST /api/claims/{id}/customer-decision` `{"decision":"proceed"|"withdraw"}` — customer answers the NCB advisory: proceed → triage continues at R7/R8 (`rules.after_customer_ok`: fast track if payout ≤ ₹25,000 at a network garage, else manual review), withdraw → WITHDRAWN; logged in the audit trail
- `GET /api/notifications?claim_id=` — outbox view (B4), newest first; shown in the ops claim detail
- `GET /api/garages` adds `area, address, phone, hours` from `backend/data/garage_contacts.json` (ours; `garages.json` untouched)
- `POST /api/claims` optional UI-only fields: `quote_pending` (hold R6–R8 as "quotation to price" while no lines exist — never sent by judges, so rules stay verbatim for them) and `quotation {filename, content_type, data_base64, issuer}` (saved to `attachments`, adds REPAIR_ESTIMATE)
- `POST /api/claims/{id}/documents` `{documents}` and `POST /api/claims/{id}/quotation` — customer sends missing items; if a DOCS_PENDING claim is now complete, `routes.recheck()` re-runs the engine
- `POST /api/claims/{id}/estimate` `{surveyor, estimate, comment}` — car surveyors price the quotation; first pricing re-runs the engine while the claim is NEW/MANUAL_REVIEW/DOCS_PENDING; 409 once decided
- `GET /api/attachments/{id}` — the uploaded file, inline
- `GET /api/events?limit=` — latest changes on all claims, for the ops Activity page (staff)
- `GET /api/claims` gives staff `payout_inr` (today's payout, worked out by the calculator); `POST /api/payout-preview` takes an optional `claim_id`, so an approved claim isn't counted against its own zero-dep limit; `GET /api/auth/me` says whether to show the link to `/database` (`database_page`)
- Engine entry point: `routes.run_engine()` (B1 docs → payout → B2 flags → B3 triage + side effects + quotation hold + B4 notifications), used by create and `recheck()`; siblings for DUPLICATE exclude the claim itself

Startup: empty DB (fresh clone) → seeded from the data kit only (no synthetic claims). Existing data is never wiped except by reset.
`GET /api/claims` rows also carry `holder_first_name` and `make_model` (for the ops queue/search).

## Checkpoints

### Level 1 (50%)
- [x] CP1: Repo scaffolding — folders, venv deps (fastapi, uvicorn, sqlalchemy), .gitignore, Express servers
- [x] CP2: Data kit copied to `backend/data/`; DB schema + seed script; reset restores seed exactly
- [x] CP3: Backend CRUD — policies, garages, claims list/detail, file claim, status update + note, audit trail, timeline
- [x] CP4 (reworked 12 Dec, UI pass 2 — see "UI rework" below): Customer app — file claim flow + track timeline; live payout preview with per-line "why?", upfront doc checklist validated pre-submit, honest NCB advisory; empty states, mobile width
  - Home page: quote "Why does everyone make the day bad 😭??" / "Lucky for you, we aren't like that 🥰" as plain headings, File/Track toggle with quick-start form
  - "Pick a sample customer" dropdown (4 demo claims) on home, file and track views
  - Filing bug fixed: the page called `http://localhost:8000` directly and fetch errors were unhandled, so when CORS blocked it (e.g. opened as 127.0.0.1 or from another device) Submit silently did nothing. Now `customer-app/server.js` proxies `/api/*` to the backend (same origin, `BACKEND_URL` env to override) and every call shows a readable error
  - Track: 4-step progress (Filed → Checking → Decision → Repaired & paid), "we need from you" (missing docs / NCB choice with buttons), payout, "what happens next", friendly history. Internal REJECT_RECOMMENDED shown as "being reviewed"
  - Customer app uses only palette colours (no red/green); errors use primary
- [x] CP5 (reworked 12 Dec — priority ranking P1–P6, lanes, legend, pricing panel): Ops app — queue defaulting to "Needs action" with count tabs, SLA-urgency sort (breach countdown in red), engine verdict on each row; one-screen claim detail with flag chips + tooltips, audit trail, mandatory rejection reason
  - Same `/api` proxy as the customer app (`ops-app/server.js`), so the queue loads however the page is opened
  - Home page in the customer-app style: quote "Claim 200 of the day shouldn't feel like claim 200 😮‍💨" / "Lucky for you, the queue sorts itself ☕" as plain headings, surveyor picker, live stat tiles (needs action, SLA breached, waiting on customer, approved)
  - Surveyors (exactly 3): Aayush and Vaibhav = car insurance surveyors, can act. Trisha = health insurance only, shown on purpose so guides see the rule; she can browse the queue but every action is locked (UI) and the backend returns 403 for her (`CAR_SURVEYORS` in routes.py). Choice remembered in localStorage
  - Queue: "Needs action" default (includes REJECT_RECOMMENDED: a person must confirm), tabs with counts + red breach counts, sorted by SLA time left, "breaches in Xh" red inside 12h, engine verdict per row, search
  - Detail: flags as chips with tooltips, depreciation per line, payable, docs, declarations, audit trail; action buttons (approve/reject/request docs/manual/senior/settle/note); rejection needs a written reason
- [x] CP6: End-to-end: claim filed at 3000 → visible in 3001 → ops action → customer sees it; data survives restart (verified 12 Dec on spare ports against a DB copy)
- [x] CP7: README with run steps (≤3 commands) + PRODUCT_NOTE.md + DECISION_LOG.md started — README.md written 12 Dec: 3-command setup (venv+pip, npm install, ./start.sh), architecture diagram, rules summary, full API reference with a verified curl example

### Level 2 (30%) — starts after PO checkpoint review of Level 1
- [x] CP8: Rules engine — depreciation, zero-dep, payout calc (plain Python)
  - **Approved plan (12 Dec):** `rules.py` is the single source of truth; no LLM anywhere. Payout = Σ(line after depreciation) − ₹1,000, clamped ₹0..IDV; theft = IDV − ₹1,000. Zero-dep counts approved claims (FAST_TRACK_APPROVED/APPROVED/SETTLED) within the policy year (start→end, incident-date basis); 3rd+ claim uses normal depreciation
- [x] CP9: Flags + triage R1–R8 on claim creation; missing-docs check
  - **Stage 1 (done): document check + payout + flags** wired into `POST /api/claims`: B1 doc map in `rules.DOCS_BY_TYPE`/`missing_documents()`, `compute_flags()` (B2, all six flags), zero-dep 2-claim limit via `approved_count_this_year()`
  - **Stage 2 (done): triage + outbox + SLA + contract:**
    - `rules.triage()` — R1–R8 first match wins → status + `engine_reason` on creation; R1 adds POLICY_INACTIVE, R2 adds EXCLUSION, R6 adds NCB_ADVISORY, R1/R2 zero the payout; `rules.exclusion_applies()` (M-6) + `rules.build_notifications()` (B4)
    - `POST /api/claims` accepts judge-shaped payloads (`claim_id`, `reported_at`, nested `declarations` with flat-field fallback) and returns exactly `{claim_id, status, flags, estimated_payable_inr, missing_documents, notifications}`; notifications rows written to the outbox (REJECT_RECOMMENDED writes none)
    - `backend/sla.py` `run_sla(now)`: S1 reminder (bumps `reminders_sent`/`last_reminder_at`), S2 auto-close, S3 breach to ops lead; exposed as `POST /api/admin/run-sla` `{"now":...}` → `{"actions":[...]}` + hourly asyncio scheduler with real IST
    - **Verified 12 Dec: all 7 practice claims match `practice_expected.json` on every field** (status, flags, payout, missing docs, notifications); SLA endpoint verified against seed data (reminder, auto-close, breach all fire)
- [x] CP10: Notifications outbox (no auto rejections) — ACK/DOCS_MISSING/APPROVED/NCB_ADVISORY written at triage; SLA writes REMINDER/AUTO_CLOSED/SLA_BREACH
- [x] CP11: SLA job (schedule + on-demand `now`) — `backend/sla.py` + `POST /api/admin/run-sla` + hourly scheduler
- [x] CP12: API contract endpoints exact; all 7 practice claims match after reset ✓ — **official kit checker** is in the repo as `Python_CheckingScript.py` (reads `data/practice_*.json`); run `python3 Python_CheckingScript.py http://localhost:8000` → PRACTICE 7/7 (12 Dec). `ServerStub_Script.py` = the kit's stub server, reference only
  - **Our demo checker** `Demo_CheckingScript.py` (stdlib): 10 extra claims with hand-worked expectations, SLA run, customer-app flows (upload checks, pricing → re-triage, docs later, NCB choice, 403, reset) and copilot guardrails (Part 4; live run only if a key is set) → `DEMO: 40/40`. Both checkers reset the DB they target
- [x] CP13: Decision visibility in ops UI ("R7: payout ₹6,750 ≤ ₹25,000, network garage → fast track") + customer payout estimate
  - Ops: engine reason on every queue row + detail banner, depreciation per line, payable, flags as chips, audit trail and an **Outbox** box per claim. Customer: live breakdown with "why?" before submit; triaged status, payout and next step right after submit and on Track

### Level 2 review (12 Dec) — brief items 1–7 vs code
| Brief item | Where | Status |
|---|---|---|
| 1 Document check (B1) | `rules.DOCS_BY_TYPE`, `missing_documents()` | ✓ (fire uses RC/PHOTOS/REPAIR_ESTIMATE — our assumption, not in the doc list) |
| 2 Payout (Part A): depreciation by part + car age, zero-dep 2-claim limit, deductible, IDV cap | `rules.calculate_payout`, `routes.payout_for` (one path for triage, preview and NCB re-check) | ✓ integer maths, .5 rounds up |
| 3 Flags (B2) | `rules.compute_flags` | ✓ all six |
| 4 Triage R1–R8 first match wins, NCB advisory → customer decides | `rules.triage` + `after_customer_ok` (R7/R8) | ✓ reasons use ₹ with Indian grouping |
| 5 Notifications outbox, never auto-reject | `rules.build_notifications`; ops APPROVED/REJECTED by a person queue a message (rejection carries the written reason) | ✓ engine never queues a rejection |
| 6 SLA job, schedule + on demand `now` | `backend/sla.py`, `POST /api/admin/run-sla`, hourly scheduler | ✓ S3 alerts once per review period (no repeats from the hourly run); S2 at ≥15 days |
| 7 API contract (Part C) | `POST /api/claims`, `/api/admin/reset`, `/api/admin/run-sla` | ✓ 7/7 practice claims match after reset |
| Visibility | ops verdict column/detail/outbox; customer breakdown + estimate | ✓ |
- Robustness fixes from the review: re-posting an existing `claim_id` replaces that claim instead of a 500; fast-track claims store `approved_amount_inr` at creation; ops moving a claim to DOCS_PENDING restarts the reminder count; customer timeline no longer breaks on SLA events (SLA_BREACH hidden from customers)
- B4/B5/Part C re-check (12 Dec): S3's "alert once" check now only counts alerts dated between the status change and the given `now` (compared as datetimes), so an alert written by the real-time hourly job can't hide the result of an on-demand run. An ops user setting FAST_TRACK_APPROVED now queues an APPROVED message with the amount, the same as APPROVED
- Decision: an unknown `policy_no` returns 404 "policy not found" (no policy to triage against)
- Ops "request documents" (→ DOCS_PENDING) queues a `DOCS_MISSING` message listing the actual missing documents, like the engine path; if none are missing it carries the surveyor's comment
- **Open risk — fire documents:** B1 lists no documents for fire and no kit claim is fire; we assume RC/PHOTOS/REPAIR_ESTIMATE (same as flood). Confirm with the PO if possible; otherwise keep this documented assumption
- **Demo switch — SLA scheduler:** the hourly job uses real IST time and can change a claim mid-demo (e.g. bump `reminders_sent`). Start the backend with `CLAIMDESK_SLA_SCHEDULER=off` to pause it; `POST /api/admin/run-sla` still works on demand. Default is on (spec)
- SLA by hand at `now=2026-12-12T18:00:00` after reset: CL-0111 REMINDER (80h since last), CL-0113 AUTO_CLOSED (3 reminders, 22 days), CL-0115 SLA_BREACH (57h in review); CL-0112/0114/0116 correctly untouched
- Note: running the checker against :8000 resets the live DB, which removes the one-time synthetic claims (by design they are not re-created)

### UI rework (12 Dec, after Level 2)
- Customer: 6-step wizard (theft swaps "Repair" for "Payout"), progress bar + clickable done steps, claim-type tiles (one tap advances), yes/no toggles for exclusions with a kind note, quotation drop zone with preview, garage cards with city filter + cashless filter, document tiles, review page with "Change" links and the payout explainer, done screen with next step. Track: dot progress, upload quotation / tick sent docs inline, "How we got this" breakdown, toast feedback
- Ops: home stat tiles (incl. quotations to price), 6 priority lanes, legend table (open by default, remembered), grouped rows by priority, one column fewer (type under claim id), detail = main column + sticky decision side panel, pricing panel with live preview and rule hint; view-only surveyor locks every control
- Replaced the earlier AI's guard (it changed status for *any* payload with an empty estimate, which could break hidden judge claims) with the explicit `quote_pending` flag
- **Verified 12 Dec:** `Python_CheckingScript.py` 7/7; `Demo_CheckingScript.py` 34/34 (10 hand-worked claims, SLA, quotation flows); browser walk-through on spare ports (:8010/:3010/:3011, DB copy) at desktop and 375px; no console errors; uploads survive restart

### Level 3 (20%) — option 3B, claims reviewer copilot (ops side, NOT 3A)
- [x] CP14 (12 Dec): `backend/agent.py` + `ops-app/copilot.js`
  - **LLM:** Groq OpenAI-compatible chat API, model `openai/gpt-oss-120b`, reasoning_effort low, max_tokens 1200 (Groq free tier = 8,000 tokens/min; 429s are waited out and shown in the trace), temperature 0.1. Settings in `.env` (gitignored; template `.env.example`): `GROQ_API_KEY`, `GROQ_MODEL`, `GROQ_BASE_URL`, `COPILOT_MAX_STEPS=12` (the unused ACKO gateway settings were removed). Real env vars win over `.env`. Key never in code
  - **Own agent loop** (stdlib urllib, no SDK) in a background thread; retries 429/5xx/tool_use_failed; nudges once if the model stops without a draft, then stops with a visible error
  - **Tools (read-only):** get_claim, get_policy, get_policy_claims, calculate_payout (routes.payout_for), check_rules (R1–R8 trace on the claim as it is now), get_garage, lookup_rule (RULEBOOK of M-1…M-9, PAYOUT, B1, B2-<flag>, R1–R8, B4, S3), get_outbox; plus submit_recommendation (stores a draft only). No tool writes
  - **Draft:** decision APPROVE | REJECT | REQUEST_DOCUMENTS | ESCALATE_SENIOR | NEED_HUMAN_JUDGEMENT, amount (approve only), confidence, summary, reasons [{point, clause, evidence=tool}], risks, open_questions, documents_to_request, customer_message
  - **Guardrails** (`agent.guardrails`, server-side): amount = calculator, ≤ IDV, priced before approve, clause ids exist, evidence tools were actually called, claim + payout looked at, rejection has a policy basis, no rule codes in the customer message
  - **Log:** tables `agent_runs`, `agent_steps` (kept on reset: `seed.KEEP_ON_RESET`), `logs/copilot.jsonl` (gitignored), claim audit trail notes by actor `copilot`
  - **Human in the loop:** "Use this draft" fills the decision form (action, comment, amount, editable customer message); `/status` and `/note` accept `customer_message` + `copilot_run_id` → outcome accepted/edited recorded by `agent.record_decision`; Discard → `/api/agent/runs/{id}/outcome`. Message amount must match the approved amount (UI check). a viewer (Avinash) → 403; only MANUAL_REVIEW/SENIOR_REVIEW claims (409 otherwise); 503 without key
  - **API:** `POST /api/agent/review`, `GET /api/agent/runs[?claim_id]`, `GET /api/agent/runs/{id}`, `POST /api/agent/runs/{id}/ask`, `POST /api/agent/runs/{id}/outcome`, `GET /api/agent/config|prompt|rules`
  - **Ops UI:** copilot box at the top of claim detail (live trace with clickable raw results, verdict, clause chips with rule text, server checks, editable draft, follow-up questions), "✨ Copilot log" page (stats, every run, full trace, the prompt & tools)
  - **Verified 12 Dec** with a scripted OpenAI-compatible stand-in (no real Groq call yet): good draft 8/8 checks; bad draft caught (amount, IDV, fake clause, R-code in message); stall → error; provider down → error; draft → outbox + outcome; Python checker 7/7, Demo checker 40/40 (Part 4 = copilot)
- **Live on Groq (12 Dec, 17:30):** free tier = 8,000 tokens/min for gpt-oss-120b (llama-3.3-70b is 404 on this key). Loop waits out 429s (`_retry_after`, shown as ⏸ "wait" steps), stops cleanly on the daily cap. `submit_recommendation` is refused until get_claim, check_rules, calculate_payout ran (`REQUIRED_TOOLS`); failed guardrails go back to the model once (`retried`). Extra check: no placeholders like "[First Name]" in the message; get_claim carries customer_first_name. Results: CL-0115 approve ₹21,600 8/8; CL-0116 theft → refused once, then ESCALATE_SENIOR, all checks passed; follow-up called get_garage. ~30–60 s per review
- In-app guide: "How to use the copilot" (`CP_GUIDE` in copilot.js) on the claim page and Copilot log page; README has the same as "How to use the copilot (quick guide)"
- Screenshots for the README: `docs/screenshots/` (01–16); 01–11 and 16 from test servers on a DB copy, 12–15 (copilot) from the live app with real Groq runs #5 (CL-0115) and #6 (CL-0116)

## Working rules
- I never commit/push — user does.
- Keep code simple; every decision explainable in viva (user must own it).
- Level 2 target: all 7 practice claims match `practice_expected.json` after reset.
- Deliverables: PRODUCT_NOTE.md (by 11:30, no edits after), README (follows the kit's README template: run, architecture table, API docs per endpoint, Level 3 option, done/not done, screenshots), DECISION_LOG.md (8 template lines on top + full running log), AI session logs, app left running after 16:00.
- Never squash/rebase/force-push; repo must stay public.

## Live database page (`/database`)
- `http://localhost:8000/database` (also at `:3000/database` and `:3001/database`): `backend/db_admin.py` + `backend/static/database.html`
- Only when `APP_ENV=dev`, and only for the ops lead (`aayush`). Anywhere else it answers 404. Password hashes are never shown, not in the tables and not through the SQL box
- Addresses: `#table/claims`, `#row/claims/CL-0115`, `#add/garages`, `#sql`, `#check`, so Back works and a row can be linked
- The menu lists every table with its row count. Search looks in every column, a click on a column name sorts, **Live updates** refreshes every 3 s and lights up what changed
- **Click a row to open it in a panel** on the right: one field per column, Save only when something changed, Delete asks first and says what goes with it. Deleting a claim also deletes its history, messages and files
- "Run SQL" takes one statement (⌘/Ctrl + Enter) and has four examples
- **Demo data check**: compares `backend/data/policies.json`, `garages.json`, `seed_claims.json` with the DB row by row and lists anything missing or changed
- API behind it: `GET /api/db/tables`, `GET /api/db/table/{t}?q=&sort=&desc=&brief=`, `GET /api/db/table/{t}/row?key=`, `POST /api/db/table/{t}/update|insert|delete` (`{pk, values}`), `POST /api/db/sql` (`{sql}`), `GET /api/db/data-check`

## New design (17 Dec 2026)
One look for the customer app, the ops app and `/database`. Asked for because the old pages looked bland and the ops page was overwhelming.
- **Shared files (`shared/`):** `theme.css` holds every colour, size, button, field, dialog and message; `ui.js` the icons, formatting, the question window (`ask`), short messages (`toast`) and the "not connected" banner. `desk.css` and `desk.js` are the frame of the ops app and the database page: purple menu, login window, API calls, sessions. A change there reaches every page. Without Docker the two `server.js` files serve `/shared`; in Docker the web image has a copy of it and the API serves it for `/database` (dev only)
- **No new colour, font or library.** Only the palette above and the system font. Nothing is loaded from the internet
- **Customer app:** start page with the form, an example payout on a drawn car (each line can be opened) and how it works; a six-step wizard with "Your claim" beside it; tracking with one card per claim: what we need from you, the four stages, the payout with a reason on every line, **who gets the money** ("We pay the garage" when it is cashless, "We pay you back" elsewhere, `paysWhom`) and **the customer's part of the garage's bill** (wear + ₹1,000, `leftToPay` in `customer-app/app.js`)
- **Ops app:** Overview, the lists, the claim page, pricing, Activity, Copilot log, Admin (ops lead only). Every page has its own address (`#claims/needs`, `#claim/CL-0115`, `#claim/CL-0117/price`, `#activity`, `#copilot`, `#admin`; `/admin` redirects there), so Back, reload and a second tab work. Never put a second set of decision buttons on the claim page: the box on the right is the only place to decide
- **Words:** say what happened and what to do next. Status and flag names are translated in `STATUS`, `FLAGS` and `DECISIONS`; reasons come from the rules in plain sentences (`rules.py`, `why`). Keep the engine's reason behind "The rule behind it"
- **Every screen works from 320 px to 1,600 px**, with the keyboard, with a visible focus, and without motion when the system asks for that. On touch screens buttons and links are at least 44 px high (`pointer: coarse` in `theme.css`; only the cells of the database grid are denser). Fields use 16 px text
- **Copilot texts:** the payout tool returns `customer_pays_inr` (garage total − payout). Before 17 Dec the instructions said a cashless customer pays only the ₹1,000, which is wrong without zero-dep. The instructions carry today's date and name no real claim ids, because the model once priced the example instead of the claim
- **Screenshots** in `docs/screenshots/` (01–19) were taken on 17 Dec from a test stack; 12–15 show real Groq reviews. Deleted on 18 Dec: the README's screenshots replace them. Retake those when a page changes

## Upgrade, phase 1 (16 Dec 2026)
- **Settings** (`backend/settings.py`): the only place that reads the environment. A real variable beats `.env`, an empty value means the default, no `APP_ENV` means `prod`. The API refuses to start without a `JWT_SECRET` of 32+ characters, or with `AUTH_ENFORCE=false` outside dev/test
- **Database:** every table change is an Alembic migration (`backend/migrations/versions/`); never `create_all()`. Claim numbers come from the sequence `claim_id_seq`, so claims filed at the same moment can't collide. Two posts of the same `claim_id` take turns (advisory lock)
- **Reset** (`seed.reset()`): one transaction, so a reset that fails changes nothing. It names its tables (`RESET_TABLES`) and never uses CASCADE: logins and the copilot log stay. It gives up after 10 s (503) when another transaction is in the way
- **Logins** (`backend/auth.py`, 17 Dec): `aayush` = ops_lead (the admin, car insurance), `aarushi` = surveyor (car insurance), `avinash` = viewer (life insurance, may only look); password `SEED_USER_PASSWORD` (`123` in dev; 8+ characters required outside dev and test), stored as an argon2 hash. Migration 0003 removed the logins of 16 Dec (priya, vaibhav, trisha). More logins, roles, passwords: the **Admin page** (`localhost:3001/admin`, `ops-app/admin.js`, API `backend/admin_users.py` = `/api/admin/users*`, ops lead only) or `python -m backend.users`; both use the rules in `backend/users.py` (never leave no active ops lead; on the page nobody can switch off, demote or remove themselves). Every change is written to the table `user_events` (kept on reset) and shown under "Recent changes" (`docs/users.md`). Never add a login in a migration with a password in it. Customers log in with email + password (see "Customer accounts"). Tokens: HS256, 30 minutes, memory or sessionStorage only, never in a URL. The role is read from the database on each call, not from the token
- **Roles:** the type of an endpoint's `user` parameter (`AnyUser`, `Customer`, `Filer`, `Staff`, `Surveyor`, `OpsLead`, or the markers `Public`, `DevOnly`) is its rule. `docs/rbac.md` lists them all and `tests/test_rbac.py` fails when an endpoint is missing there or differs. **A new endpoint needs a rule and a row in that table**
- **Customer view** (`routes.customer_view`): no `engine_reason`, no fraud flags, REJECT_RECOMMENDED shown as MANUAL_REVIEW, no SLA alerts or copilot notes. Another customer's data is 404. Only the ops lead may send `claim_id` or `reported_at`
- **Names** in the audit trail come from the login. A `surveyor` field in a body is optional and must match it
- **Front ends:** a login window opens over the ops page or `/database` when a session ends, so half-typed prices, comments and fields stay. Quotation files are fetched with the token and shown from a blob URL. The wizard goes back to step 1 and then returns to where the customer was
- Both apps show a "not connected to the backend" banner while `/api/health` fails (checked every 5 s); `/api/health` also names the database in use
- **Docker:** `docker-compose.yml` = postgres, migrate (runs once), api, web, plus `practice-api` (profile `test`, :8011, login off, own database) for the kit's checker. Ports are on 127.0.0.1 only (`WEB_BIND` opens the two apps to the network). Images get files from an allow list (`.dockerignore`), so `.env` can't end up in one
- ~~One API process~~ (16 Dec) — replaced in phase 2: the copilot and the SLA job run on the worker, `WEB_CONCURRENCY=2`
- **Tests:** `./venv/bin/pytest --cov=backend` → 690 tests, 98% coverage (17 Dec, with customer accounts), on the database `claimdesk_test`. Warnings count as failures. The copilot tests use a scripted model; nothing calls Groq. CI (`.github/workflows/ci.yml`): ruff, mypy, pytest with at least 95% coverage, both Docker builds
- **Checkers:** `Demo_CheckingScript.py http://localhost:8000` → 51/51, 53/53 with a Groq key. `Python_CheckingScript.py http://localhost:8011` → 7/7
- Next phases: ~~job queue + worker, idempotency keys, edit conflicts, real email~~ (phase 2, done), copilot evaluation, metrics

## Run
```
./start.sh              # everything in Docker; also creates or completes .env. Run it again after changing code
./start.sh --pull       # the same with the images from Docker Hub (aayushdevelops/glassbox-api, glassbox-web; ARM64 only)
docker compose down     # stop, data is kept
docker compose logs -f api
```
Without Docker: see "Run it without Docker" in README.md.

**README (18 Dec):** written from scratch for the public repo. It never mentions the event it was built for (only the repo URL carries that name). Its screenshots are `docs/screenshots/customer-*`, `ops-*`, `database.png`, `email-inbox.png`, `grafana-dashboard.png`, `prometheus-*` (taken 18 Dec from the Docker Hub images); the older numbered `01–22` files and `grafana.png` were deleted on 18 Dec. Limitations go only in its last section, "To be worked upon". Numbers in it must come from a file in the repo, as everywhere else.

## Customer accounts (17 Dec 2026)
Asked for because finding a policy by number + registration every time was poor. One customer, many cars, every claim leads back to one person.
- **Tables** (migration 0005): `customers` (`customer_id` like `CU-0013` from `customer_id_seq`, `name`, `email` unique and lower case = the login, `password_hash` argon2, `phone` optional, `created_at`). `policies.customer_id` points at it (nullable only so the set-up step can fill older databases). Policies a customer adds get `MP-1013`… from `policy_no_seq`. Claims still point at a policy
- **Seed and reset:** `seed.seed()` creates the customers of `customers.json` before the policies and links them; one argon2 hash per run serves all of them (`_hash_once`). `RESET_TABLES` includes `customers`, so a reset removes signups and puts the 12 back; numbering restarts after the highest CU-/MP-/CL- number (`_restart_numbers`). `python -m backend.seed` on an older database adds missing customers and links policies without an owner (`seed_customers`)
- **API** (`backend/accounts.py`): `POST /api/auth/signup` = account + first car in one transaction (no account without a car; `409` for a known email or a car already insured for those dates); `POST /api/auth/customer` = `{email, password}`; `GET /api/my/policies` = account + cars with claim counts; `POST /api/my/policies` = Add Vehicle Insurance; `GET /api/demo-customers` = sample logins with the demo password, dev only. Car checks: make/model, registration like `MH-12-AB-1234` (stored with dashes, compared without), dates, IDV ₹50,000–₹1,00,00,000, premium, NCB slab 0/20/25/35/45/50, zero-dep only up to 5 years, end date = start + 1 year − 1 day
- **Tokens:** a customer token's `sub` is the customer id; `auth.read_token` reads the customer and their policy numbers from the database on every call (`Principal.policies`), so an added car counts at once. Ownership checks use `policy_no in user.policies`
- **Staff** get `customer` (id, name, email, phone) on `GET /api/claims/{id}` and see it on the ops claim page ("Customer"). Not given to the copilot
- **Customer app:** start page → Log in / Create an account. `#login` (dev: sample customers), `#signup` → `#signup/car`, `#cars` (Your cars, Add Vehicle Insurance), `#car/MP-1004` (cover, claims, File a claim), `#file/MP-1004/<step>` (five steps, no policy step), `#add-car`. The token sits in sessionStorage (`claimdesk_customer_token`), so a reload keeps the session in that tab; a session that ends sends the customer to log in and back to the same page with what they typed. The forms post (never GET), so a password can't end up in an address. A date outside the car's cover gets a plain note before sending
- **Not yet:** checking the email address, "forgot password", checking a new policy against an insurer's records. The seeded `@gmail.com` addresses are made up; real email later (CP-20) must only go to `@example.test`

## Upgrade, phase 2 (17 Dec 2026)
- **Queue** (`backend/queue.py`, table `jobs`, migration 0006): PostgreSQL only, never Redis/Celery. `enqueue(session, kind, payload, dedupe_key=, max_attempts=)` writes in the caller's transaction, so a job exists exactly when the change behind it was saved (`ON CONFLICT (dedupe_key) DO NOTHING`). `claim_next` = `FOR UPDATE SKIP LOCKED`. Finish/fail/heartbeat only touch a job still `running` with the same `locked_by` and `attempts`, so a worker that was taken over can't overwrite the new one. Retry after min(5·2ⁿ, 600) s + jitter; dead after `max_attempts`. Jobs without a heartbeat for `JOB_VISIBILITY_TIMEOUT` (600 s) are taken over. Finished jobs go after 7 days, idempotency keys after 24 h. **Delivery is at least once: every handler must be safe to run twice**
- **Worker** (`backend/worker.py`, `python -m backend.worker`, Compose service `worker`, `--scale worker=3`): handlers register with `@handles(kind, on_dead=)`; `Busy(seconds)` gives a job back without using a try. Table `workers` (seen_at) drives `--health` and the copilot's "no worker is running". SIGTERM finishes the current job first (`stop_grace_period: 5m`). Logs are JSON lines. Tests run jobs with `worker.drain()`. `python -m` runs the file as `__main__`, so the guard at the bottom starts `backend.worker.main` — the copy the handlers registered in
- **Copilot on the worker** (`agent.py`): `start_review` writes the run and its job (`copilot_review`) in one transaction (`agent_runs.job_id`); a partial unique index allows one running review per claim (409). Advisory lock `COPILOT_LOCK` (session level, own connection) lets one review talk to Groq at a time across all workers; the others `Busy(5)`. Model errors are final (the run says so); a worker that died mid-run is retried once from the start (a "restart" step). A run whose job is gone or dead is closed as an error when someone looks at it. Follow-up questions are jobs too (`copilot_followup`). Never hold a transaction open during a model call
- **SLA** (D7, recommendation taken): the worker plans `sla_sweep` for the next full IST hour (dedupe key `sla:<YYYY-MM-DDTHH>`, so three workers plan it once), never at start-up. `CLAIMDESK_SLA_SCHEDULER=off` for demos, checkers and load tests. `run_sla` takes `pg_advisory_xact_lock(SLA_LOCK)` and locks the claim rows, so two runs never overlap. The in-API scheduler is gone
- **Idempotency-Key** (`backend/idempotency.py`, table `idempotency_keys`, migration 0007): on file claim, pricing, status, Add Vehicle Insurance and start review. Key per (key, caller). Same key + same method/path/body → the saved answer, header `Idempotent-Replayed: true`; another body or path → 422. Twins take turns on an advisory lock; the answer is saved in the same transaction as the change, only on success. Not on Add person: its body holds a password and usernames are unique anyway. The front ends make one key per action (`keyFor`/`keyDone` in `shared/ui.js`) and reuse it on a retry
- **Versions** (`claims.version`, migration 0008): raised once per transaction by a `before_flush` listener in `models.py`, so every change counts without each route remembering it. `routes.lock_claim` = `SELECT … FOR UPDATE` + `If-Match` check → `VersionConflict` → 409 `{"error":"version_conflict","current_version":N}`. Without `If-Match` a change goes through as before (the judges' checker sends none). The ops page sends the version it shows and offers Reload on a conflict (`showError` in `shared/desk.js`). Notes don't raise the version
- **Email** (`backend/mail.py`, migration 0009): `notify(session, claim_id, policy_no, template, to_role, message, at)` is the only way to write a message: the row and its `outbox_dispatch` job together. The worker sends it with smtplib (Message-ID `<notification-<id>@claimdesk.local>`), marks it `sent`, `failed` (retried, up to 10 tries) or `dead`. Only to Mailpit/localhost unless `ALLOW_EXTERNAL_SMTP=true`, and only to made-up addresses: `<policy_no>@example.test` for customers, `ops-team@example.test` for the ops lead — never the customers table's emails. The engine still never queues a rejection. Reset deletes pending email jobs, since message ids start again. The ops History tab shows each message's email state
- **503** when the database is away (any endpoint, `Retry-After: 5`); the pool reconnects by itself
- **Paging:** `GET /api/claims?limit=&offset=` (sorted and paged in the database) adds `total`; without them the answer is unchanged
- **Load test** (`load/`, k6 in Docker on the Compose network against nginx, never the copilot): `smoke.js` (1 user, 30 s) and `load.js` (up to 50 users). Raw output in `load/results/`, numbers and method in `docs/PERFORMANCE.md`. Never quote a number that isn't in `load/results/`
- **Tests (17 Dec, phase 2):** 769 tests, 97% coverage; `Demo_CheckingScript.py` 53/53 with a Groq key (the live review ran on the worker); `Python_CheckingScript.py` 7/7 on `practice-api` (`PRACTICE_PORT` moves it off 8011); load test 3 runs × ~11,200 requests, 0 failed, median p95 15.5 ms
- **Checked in Docker (17 Dec, own Compose project on other ports):** 3 workers sent 300 emails, about 100 each, none twice; a worker killed (SIGKILL) mid-job (Docker does not restart a container killed by hand; `up -d --scale worker=3` brings it back): another took it over after the timeout, the email arrived once; Mailpit stopped: the claim was filed, the email went out on the next try; PostgreSQL stopped 30 s: the API answered 503, then 200 one second after it was back, workers logged the outage and carried on without a restart; the hourly SLA run fired at the full hour and emailed its six messages; through nginx `If-Match` and `Idempotency-Key` arrive unchanged; a stale ops page shows the conflict message, Reload shows the new state and keeps the form. One live Groq review ended "stopped without handing in a suggestion" (the model answered in text twice; the Level 3 loop nudges once) — the worker side was fine, and the checker's live run finished with a draft

## Upgrade, phase 3 (17 Dec 2026)
- **D8, D9 taken as recommended.** Claims outside review are moved to MANUAL_REVIEW through the normal status endpoint before the copilot looks (the engine reason stays). The Groq budget is spread over days when the daily cap needs it; the CI eval gate is started by hand
- **Golden set** (`evals/golden/`): 60 hand-written cases on the 12 policies (`build.py` → `claims.jsonl`), split fixed before any run: every 3rd case dev (20), the rest test (40). Labels come from the engine (`label.py`, which files each case on a freshly reset database), except the 11 R5 cases, labelled by a person with a reason in `note`. `label.py --check` and `tests/test_golden.py` (all 60, in-process) fail when the engine and a label disagree. Read `evals/golden/README.md` before changing a case. Never label with the model being evaluated
- **Runner** (`evals/run_eval.py`, client in `evals/client.py`): reset → file → price → customer's choice → D8 → `POST /api/agent/review` → wait for the worker, one case at a time, resumable (`--resume`). A daily limit, outage or lost worker is "not run" and never scored; a model that stops without a draft is scored as wrong. Drafts refused because the required tools weren't called are counted apart from first-draft checks. Writes `evals/results/<stamp>-<model>-<subset>.jsonl` and `-summary.json`. `agent_runs` gained `prompt_tokens`, `completion_tokens`, `prompt_hash` (sha256 of the instruction template, 12 characters) and `temperature` (migration 0010)
- **Gate** (`evals/gate.py`, `.github/workflows/eval.yml`, `evals/baseline.json`): the 20 cases of `evals/golden/ci_cases.txt`; fails if agreement drops more than 5 points (one case = 5 points: one more wrong passes, two fail), if any final draft fails the checks, or if not all 20 could be scored. Manual dispatch only; the first step looks for the `GROQ_API_KEY` secret and skips cleanly without it. `baseline.json` changes only in a commit that says why
- **Metrics** (`backend/metrics.py`, prometheus-client 0.27.0): API middleware labels by route template (`request.scope["route"].path`, else `unmatched`), method and status class. `GET /metrics` is Public in `docs/rbac.md` but not forwarded by nginx. The API uses multiprocess mode (`PROMETHEUS_MULTIPROC_DIR=/dev/shm/metrics` on the api service only; `backend/gunicorn.conf.py` empties it at start and marks stopped processes dead). Worker: port 9101, job duration and failures, queue depth and unsent email sampled every 15 s, LLM tokens and call time, finished reviews, failed draft checks by check name. Never put a claim id, user or raw path in a label
- **Tests (17 Dec, phase 3):** 856 tests, 97% coverage (incl. the 60 golden labels in-process); `Python_CheckingScript.py` 7/7; `Demo_CheckingScript.py` 51/53 (the two live-copilot checks hit Groq's daily limit). First eval: 11 of 20 CI cases, 63.6% agreement, `evals/results/2026-12-17-gpt-oss-120b-ci.jsonl`; no `baseline.json` until a complete run
- **Grafana** (`observability/`): Prometheus v3.17.0 and Grafana 13.4.0 under the `observability` profile. Data source and the 16-panel dashboard are files (`observability/grafana/dashboards/claimdesk.json`). Queue depth uses max() because every worker reports the same table. Anonymous viewer only when `GRAFANA_ANONYMOUS=true` (dev); `start.sh` makes `GRAFANA_ADMIN_PASSWORD`


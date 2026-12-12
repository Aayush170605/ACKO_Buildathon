# ClaimDesk — Project Guide (AGENTS.md)

Reference this file before building anything. Hackathon: ACKO AI-led Buildathon, 12 Dec 2026.
Repo: https://github.com/Aayush170605/ACKO_Buildathon.git (user commits/pushes only).

## Product
ClaimDesk — car insurance claims, both sides:
- **Customer app** (port 3000): stress-free claim filing + tracking, as a one-question-per-screen wizard: policy lookup (policy no. + vehicle reg) → claim type → date/description/quick checks → repair (upload the garage's quotation, or pick a garage) → documents → review & submit. **The customer never types repair prices** (12 Dec decision); the brief allows "or let the garage add them". Track: clear status timeline, what's needed from customer (upload quotation / send docs / NCB choice), what happens next, payout breakdown once priced.
- **Ops app** (port 3001): claims queue with real filters/sorting; claim detail (policy, vehicle, docs, estimate, history); status change + notes; every change in an audit trail. Human-in-the-loop decisions only.
- **Backend API + SQLite** (port 8000): all data flows through here. Both apps share one DB.

A claim filed at 3000 must appear in 3001's queue. No customer/ops toggle, no separate DBs.

## Our bet: radical payout transparency
Most teams ship a generic claim form + a data table. Our differentiator: **show the payout before submit, and make every deduction explainable in plain words.** Everything below is core product, not polish.

**Customer app — transparency-first:**
- Wizard of small steps; required documents shown upfront by claim type, validated before Submit (the repair estimate can come later when the customer picked a garage that hasn't quoted yet).
- **No customer-typed prices.** Option 1: upload the garage's quotation (PDF/JPG/PNG/WEBP ≤ 5 MB, garage name required, file bytes checked server-side). Option 2: browse garages with area, address, phone, hours, cashless badge (`garage_contacts.json`), pick one, upload its quotation later from Track.
- **Before submit:** "How your payout will be worked out" — this car's real depreciation rates (from `/api/payout-preview`), cashless note, NCB heads-up. Theft shows the exact payout (IDV − ₹1,000).
- **After pricing:** payout breakdown on Track with a **"why?" on every line** (same explanations as the engine).
- **Honest NCB advisory**: "Claiming ₹4,200 would cost you ₹6,000 in no-claim bonus at renewal. Many people pay small repairs themselves. Want to continue?" (R6 → CUSTOMER_CONFIRMATION_PENDING). An insurer advising against claiming = opinionated product thinking judges remember.

**Ops app — designed for the 200th claim of the day:**
- Default view = **"Needs action"**, not "All claims". Tabs with counts (incl. "To price").
- **Priority ranking P1–P6** (first match wins), shown on the page as "How we rank the queue" and as clickable lanes with counts: P1 Overdue (review > 48h) · P2 Due soon (breach within 12h) · P3 High stakes (senior review) · P4 Risk check (reject recommended or R5 fraud flag) · P5 Ready to decide (incl. quotations to price) · P6 Waiting on customer. Tie-break: least SLA left, then biggest payout. Logic in `ops-app/app.js` `priorityOf`. Also sort by SLA / payout / newest, filter by type, search.
- "breaches in 6h" in red; red is used only for SLA.
- **Price the quotation:** claim detail shows the uploaded file (image inline / PDF embedded), surveyor types the lines with a live payout preview → `POST /api/claims/{id}/estimate` → engine re-runs.
- **Engine verdict on every queue row** (e.g. "R7 · ₹6,750 · network → fast track") so ops can skim without opening each claim.
- Claim detail fits one screen. Flags as chips with tooltips explaining each. Audit trail as "Priya · 12:40 · Manual review → Approved · 'photos confirm damage'".
- **Written reason required for rejections** (matches B4: no auto rejections).

## Design system (ACKO-style palette — STRICT, use only these colours)
- **UI style (12 Dec, UI rework):** interactive and friendly, still flat palette only. System font, 10–16px rounded corners, palette-tinted shadows, short step/fade transitions, selectable tiles and cards, toasts, a few functional emoji icons (claim types, repair options). Ops app uses large type (16px base, 16–17px rows, 26–30px headings) for reading claims all day
Source: user-provided ACKO brand codes (strict).
- **Primary `#8E1EA2`** rgb(142,30,162) — headers, primary buttons, ops app accent
- **Secondary `#C654C3`** rgb(198,84,195) — links, active states, highlights
- **Tertiary `#FFC0DE`** rgb(255,192,222) — chips, banners, soft backgrounds
- **Surface** — near-white pink tint of tertiary (e.g. `#FFF4FA`) — page/app backgrounds
Rules: flat colours only (no gradients), white text on primary/secondary, dark text on tertiary/surface, red reserved exclusively for SLA-breach urgency. Reuse in both apps for a single brand feel.

## Architecture
```
customer-app (3000, Express static) ──┐
                                      ├──► FastAPI backend (8000, uvicorn) ──► SQLite (claims.db)
ops-app (3001, Express static) ───────┘
```

## Tech stack (decided)
- Backend: Python (venv), FastAPI + Uvicorn, port 8000
- DB: SQLite via SQLAlchemy, seeded from `data/seed_claims.json`
- Frontends: plain HTML/CSS/vanilla JS (no framework), each served by a tiny Node Express server on 3000 and 3001
- Rules engine (Level 2): plain Python only, never an LLM
- LLM (Level 3 only): Groq OpenAI-compatible API (`openai/gpt-oss-120b`); key in `.env` (never in code)

## Repo layout (planned)
```
backend/          FastAPI app (main.py, models, routes, rules engine)
  data/           policies.json, garages.json, seed_claims.json, practice_*.json (kit)
                  garage_contacts.json, demo_claims.json, ops_synthetic_claims.json (ours)
customer-app/     static HTML/CSS/JS + server.js (Express, :3000)
ops-app/          static HTML/CSS/JS + server.js (Express, :3001)
Python_CheckingScript.py  judges' scorer (provided kit)   Demo_CheckingScript.py  ours (40 checks)
backend/agent.py  Level 3B copilot   ops-app/copilot.js  its UI   docs/screenshots/  README images   .env.example
AGENTS.md  README.md  PRODUCT_NOTE.md  DECISION_LOG.md
venv/  claims.db (gitignored)
```

## Data kit files (PROVIDED ✅ — currently in `data/`; move to `backend/data/` in CP1)
- `policies.json` — 12 motor policies (car, IDV, dates, zero-dep, NCB) → policies table
- `garages.json` — garages + network flag → garages table, cashless logic
- `seed_claims.json` — 13 claims in various states → DB seed; `/api/admin/reset` restores exactly this
- `demo_claims.json` (ours) — 4 synthetic claims for the customer app's "pick a sample customer" dropdowns: CL-0901 Arjun/MP-1001 fast-track approved · CL-0902 Neha/MP-1006 NCB advisory · CL-0903 Divya/MP-1012 docs pending · CL-0904 Imran/MP-1003 manual review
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
- `GET /api/policies?policy_no=&reg_no=` — lookup; reg compared ignoring case, spaces and dashes
- `GET /api/demo-claims` — the 4 demo claims for the "pick a sample customer" dropdowns (`in_db` false after a reset)
- `POST /api/claims/{id}/customer-decision` `{"decision":"proceed"|"withdraw"}` — customer answers the NCB advisory: proceed → triage continues at R7/R8 (`rules.after_customer_ok`: fast track if payout ≤ ₹25,000 at a network garage, else manual review), withdraw → WITHDRAWN; logged in the audit trail
- `GET /api/notifications?claim_id=` — outbox view (B4), newest first; shown in the ops claim detail
- `GET /api/garages` adds `area, address, phone, hours` from `backend/data/garage_contacts.json` (ours; `garages.json` untouched)
- `POST /api/claims` optional UI-only fields: `quote_pending` (hold R6–R8 as "quotation to price" while no lines exist — never sent by judges, so rules stay verbatim for them) and `quotation {filename, content_type, data_base64, issuer}` (saved to `attachments`, adds REPAIR_ESTIMATE)
- `POST /api/claims/{id}/documents` `{documents}` and `POST /api/claims/{id}/quotation` — customer sends missing items; if a DOCS_PENDING claim is now complete, `routes.recheck()` re-runs the engine
- `POST /api/claims/{id}/estimate` `{surveyor, estimate, comment}` — car surveyors price the quotation; first pricing re-runs the engine while the claim is NEW/MANUAL_REVIEW/DOCS_PENDING; 409 once decided
- `GET /api/attachments/{id}` — the uploaded file, inline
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
  - **Human in the loop:** "Use this draft" fills the decision form (action, comment, amount, editable customer message); `/status` and `/note` accept `customer_message` + `copilot_run_id` → outcome accepted/edited recorded by `agent.record_decision`; Discard → `/api/agent/runs/{id}/outcome`. Message amount must match the approved amount (UI check). Trisha → 403; only MANUAL_REVIEW/SENIOR_REVIEW claims (409 otherwise); 503 without key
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
- `http://localhost:8000/database` (also proxied at `:3000/database` and `:3001/database`) — `backend/db_admin.py` + `backend/static/database.html`
- Browse every table, double-click a cell to edit, add/delete rows (deleting a claim also deletes its events), run any SQL, auto-refresh every 3s with changed rows highlighted
- **Data folder check**: compares `backend/data/policies.json`, `garages.json`, `seed_claims.json` with the DB row by row and lists anything missing/changed — proof the apps run on the real data kit
- API behind it: `GET /api/db/tables`, `GET /api/db/table/{t}?q=`, `POST /api/db/table/{t}/update|insert|delete` (`{pk, values}`), `POST /api/db/sql` (`{sql}`), `GET /api/db/data-check`. Table/column names are checked against the live schema; values are bound parameters
- No auth: local demo tool only

## Connection notes
- DB file is always the repo-root `claims.db` (absolute path in `models.py`), whatever folder uvicorn runs from; `CLAIMDESK_DB` env overrides it (testing). `GET /api/health` reports the live DB file + counts
- Both apps show a dark "not connected to the backend" banner when `/api/health` fails (re-checks every 5s)
- 12 Dec issue: policy lookup failed because the :8000 backend wasn't running and :3000/:3001 were old processes without the `/api` proxy. The data itself was fine. `./start.sh` replaces stale ClaimDesk servers on those ports, then starts all three

## Run (target: 3 commands)
`./start.sh` starts everything (Ctrl+C stops all). Or separately:
```
./venv/bin/uvicorn backend.main:app --port 8000
node customer-app/server.js   # :3000
node ops-app/server.js        # :3001
```

# Baseline before the upgrade

What ClaimDesk does today, recorded before any upgrade work. Later phases are compared with this file.

- Recorded: 16 December 2026
- Commit: `0993d025fb5e7e0bd7caa0456c254e027e0c909f` (`main`, same as GitHub)
- Machine: Apple M2, 16 GB, macOS 26.6.2

## 1. Checker results

| Run | Groq key | Result |
|---|---|---|
| `Python_CheckingScript.py` | not needed | **7/7** |
| `Demo_CheckingScript.py` | none | **38/38** |
| `Demo_CheckingScript.py` | set | **40/40** |

The demo checker has 38 checks that need no LLM. The other 2 are one live copilot run, which only happens
when a key is set. That run reviewed CL-0115 on `openai/gpt-oss-120b`, used 19,615 tokens and finished
without an error. The whole checker took about 90 seconds with the key.

How to repeat it. Both checkers reset the database they point at, so use a throwaway file:

```bash
GROQ_API_KEY= CLAIMDESK_DB=/tmp/claimdesk-test.db CLAIMDESK_SLA_SCHEDULER=off \
  ./venv/bin/uvicorn backend.main:app --port 8010
python3 Python_CheckingScript.py http://localhost:8010
python3 Demo_CheckingScript.py http://localhost:8010
```

Leave out `GROQ_API_KEY=` to use the key in `.env`.

<details><summary>Practice checker output</summary>

```
PC-1   PASS
PC-2   PASS
PC-3   PASS
PC-4   PASS
PC-5   PASS
PC-6   PASS
PC-7   PASS

run-sla answered with 3 action(s). Check them against the SLA rules yourself.

PRACTICE: 7/7 claims match
```

</details>

<details><summary>Demo checker output, no key</summary>

```
Part 1 — new claims, expectations worked out by hand
  PASS  DC-01 CUSTOMER_CONFIRMATION_PENDING (4000−50% + 2000−25% = 3500 − 1000 = 2500 < NCB 50%×7500 = 3750 → R6)
  PASS  DC-02 MANUAL_REVIEW                 (zero-dep, 0 approved claims → no depreciation: 39000 − 1000 = 38000 > 25000 → R8)
  PASS  DC-03 DOCS_PENDING                  (CL-0112 (glass, 15 Nov, docs pending) is 2 days away → duplicate; estimate missing → R3)
  PASS  DC-04 REJECT_RECOMMENDED            (policy ended 27 Nov → R1, payout 0, no rejection message sent)
  PASS  DC-05 SENIOR_REVIEW                 (theft = IDV 16,00,000 − 1000; payout > 1,00,000 → HIGH_VALUE; theft → R4)
  PASS  DC-06 MANUAL_REVIEW                 (2 settled claims this policy year → zero-dep used up; car 23 months → metal 10%: 18000+6000+3000−1000 = 26000 → R8)
  PASS  DC-07 REJECT_RECOMMENDED            (alcohol → R2 exclusion, payout 0)
  PASS  DC-08 MANUAL_REVIEW                 (4 days after start → early; reported 15 days later → late; CL-0105 is REJECTED so no duplicate → R5)
  PASS  DC-09 FAST_TRACK_APPROVED           (car 47 months → metal 25%: 9000+3000+2000−1000 = 13000 > NCB 4000, ≤ 25000 at a network garage → R7)
  PASS  DC-10 SENIOR_REVIEW                 (gross 1,50,000 > 75% of IDV 1,80,000; car > 60 months → metal 40%: 90000 − 1000 = 89000 → R4)

Part 2 — SLA job at now = 2026-12-12T18:00:00
  PASS  CL-0111 docs pending 80h since last reminder → REMINDER_SENT
  PASS  CL-0113 3 reminders, 22 days → AUTO_CLOSED
  PASS  CL-0115 manual review 57h → SLA_BREACH
  PASS  nothing else fires (CL-0112/0114/0116 untouched)
  PASS  running it again at the same now sends nothing twice

Part 3 — customer-app flows (quotation instead of customer-typed prices)
  PASS  a fake PDF (text file) is refused with 400 and no claim is filed
  PASS  a quotation without the garage's name is refused
  PASS  claim with a garage PDF quotation → MANUAL_REVIEW (quotation to price), nothing missing
  PASS  the quotation counts as the repair estimate
  PASS  the uploaded file comes back byte-for-byte as application/pdf
  PASS  ops queue row says a quotation is attached
  PASS  Trisha (health insurance only) cannot price a car claim → 403
  PASS  Aayush prices it (₹13,000) → engine re-runs → FAST_TRACK_APPROVED for ₹13,000
  PASS  customer gets one ACK and one APPROVED message
  PASS  estimate is locked once the claim is approved → 409
  PASS  'I need a garage' (no quotation yet) → DOCS_PENDING asking for the repair estimate
  PASS  customer uploads the garage's photo quotation later → re-check → MANUAL_REVIEW to price
  PASS  priced at ₹2,500 < ₹3,750 NCB → CUSTOMER_CONFIRMATION_PENDING with NCB_ADVISORY
  PASS  the honest NCB message is queued for the customer
  PASS  customer goes ahead → R7 (≤ ₹25,000, network garage) → FAST_TRACK_APPROVED
  PASS  seed CL-0112 (glass, missing photos + estimate) sends photos only → still DOCS_PENDING
  PASS  …then the estimate → engine re-runs: reported 25 days after the incident → R5 MANUAL_REVIEW, payout ₹11,500
  PASS  API payload with an empty estimate still follows the rules verbatim (R6, no quotation hold)
  PASS  reset → exactly the 13 seed claims and no uploaded files

Part 4 — Level 3B claims copilot (guardrails that hold without an LLM)
  PASS  copilot exposes only read tools + submit_recommendation (no tool writes claims, money or messages)
  PASS  Trisha (health only) cannot run the copilot on a car claim → 403
  PASS  copilot only reviews MANUAL_REVIEW / SENIOR_REVIEW claims (CL-0111 docs pending → 409)
  PASS  a person's reviewed draft message is what the customer gets (outbox)
  (skipped live copilot run: no API key in .env)

DEMO: 38/38 checks pass
```

</details>

<details><summary>Demo checker output, with a key</summary>

```
Part 1 — new claims, expectations worked out by hand
  PASS  DC-01 CUSTOMER_CONFIRMATION_PENDING (4000−50% + 2000−25% = 3500 − 1000 = 2500 < NCB 50%×7500 = 3750 → R6)
  PASS  DC-02 MANUAL_REVIEW                 (zero-dep, 0 approved claims → no depreciation: 39000 − 1000 = 38000 > 25000 → R8)
  PASS  DC-03 DOCS_PENDING                  (CL-0112 (glass, 15 Nov, docs pending) is 2 days away → duplicate; estimate missing → R3)
  PASS  DC-04 REJECT_RECOMMENDED            (policy ended 27 Nov → R1, payout 0, no rejection message sent)
  PASS  DC-05 SENIOR_REVIEW                 (theft = IDV 16,00,000 − 1000; payout > 1,00,000 → HIGH_VALUE; theft → R4)
  PASS  DC-06 MANUAL_REVIEW                 (2 settled claims this policy year → zero-dep used up; car 23 months → metal 10%: 18000+6000+3000−1000 = 26000 → R8)
  PASS  DC-07 REJECT_RECOMMENDED            (alcohol → R2 exclusion, payout 0)
  PASS  DC-08 MANUAL_REVIEW                 (4 days after start → early; reported 15 days later → late; CL-0105 is REJECTED so no duplicate → R5)
  PASS  DC-09 FAST_TRACK_APPROVED           (car 47 months → metal 25%: 9000+3000+2000−1000 = 13000 > NCB 4000, ≤ 25000 at a network garage → R7)
  PASS  DC-10 SENIOR_REVIEW                 (gross 1,50,000 > 75% of IDV 1,80,000; car > 60 months → metal 40%: 90000 − 1000 = 89000 → R4)

Part 2 — SLA job at now = 2026-12-12T18:00:00
  PASS  CL-0111 docs pending 80h since last reminder → REMINDER_SENT
  PASS  CL-0113 3 reminders, 22 days → AUTO_CLOSED
  PASS  CL-0115 manual review 57h → SLA_BREACH
  PASS  nothing else fires (CL-0112/0114/0116 untouched)
  PASS  running it again at the same now sends nothing twice

Part 3 — customer-app flows (quotation instead of customer-typed prices)
  PASS  a fake PDF (text file) is refused with 400 and no claim is filed
  PASS  a quotation without the garage's name is refused
  PASS  claim with a garage PDF quotation → MANUAL_REVIEW (quotation to price), nothing missing
  PASS  the quotation counts as the repair estimate
  PASS  the uploaded file comes back byte-for-byte as application/pdf
  PASS  ops queue row says a quotation is attached
  PASS  Trisha (health insurance only) cannot price a car claim → 403
  PASS  Aayush prices it (₹13,000) → engine re-runs → FAST_TRACK_APPROVED for ₹13,000
  PASS  customer gets one ACK and one APPROVED message
  PASS  estimate is locked once the claim is approved → 409
  PASS  'I need a garage' (no quotation yet) → DOCS_PENDING asking for the repair estimate
  PASS  customer uploads the garage's photo quotation later → re-check → MANUAL_REVIEW to price
  PASS  priced at ₹2,500 < ₹3,750 NCB → CUSTOMER_CONFIRMATION_PENDING with NCB_ADVISORY
  PASS  the honest NCB message is queued for the customer
  PASS  customer goes ahead → R7 (≤ ₹25,000, network garage) → FAST_TRACK_APPROVED
  PASS  seed CL-0112 (glass, missing photos + estimate) sends photos only → still DOCS_PENDING
  PASS  …then the estimate → engine re-runs: reported 25 days after the incident → R5 MANUAL_REVIEW, payout ₹11,500
  PASS  API payload with an empty estimate still follows the rules verbatim (R6, no quotation hold)
  PASS  reset → exactly the 13 seed claims and no uploaded files

Part 4 — Level 3B claims copilot (guardrails that hold without an LLM)
  PASS  copilot exposes only read tools + submit_recommendation (no tool writes claims, money or messages)
  PASS  Trisha (health only) cannot run the copilot on a car claim → 403
  PASS  copilot only reviews MANUAL_REVIEW / SENIOR_REVIEW claims (CL-0111 docs pending → 409)
  PASS  a person's reviewed draft message is what the customer gets (outbox)
  PASS  live run on openai/gpt-oss-120b: finishes with a draft and server checks
  PASS  every tool call is logged, and the claim is untouched (still MANUAL_REVIEW, nothing approved)

DEMO: 40/40 checks pass
```

</details>

## 2. Frozen API contract

`Python_CheckingScript.py` sends no auth header, waits up to 30 seconds and needs a 2xx answer.
These calls and fields must keep working in every later phase.

| Call | Body | What it reads |
|---|---|---|
| `POST /api/admin/reset` | `{}` | any JSON |
| `POST /api/claims` | one claim from `practice_claims.json` | the five fields below |
| `POST /api/admin/run-sla` | `{"now": "2026-12-12T18:00:00"}` | `actions`, a list (only counted) |

| Field of the `POST /api/claims` answer | How it is compared |
|---|---|
| `status` | exact |
| `flags` | order ignored |
| `estimated_payable_inr` | within ₹1 |
| `missing_documents` | order ignored |
| `notifications` | exact, order matters |

The checker reads `data/practice_claims.json` and `data/practice_expected.json` through the symlink
`data -> backend/data`, so the symlink has to stay.

Also frozen: every path, method and field in [openapi-baseline.json](openapi-baseline.json) (35 operations on
34 paths; the `/database` page is the 36th route and is not in the schema), and timestamps in the form
`2026-12-12T18:00:00` (IST, no suffix).

## 3. SQLite inventory

Code that depends on SQLite, or that PostgreSQL treats differently.

| Where | What |
|---|---|
| `backend/models.py:13-15` | `CLAIMDESK_DB`, `DB_FILE`, the `sqlite:///` URL, `check_same_thread` |
| `backend/models.py:56-58, 64` | JSON stored as text on `claims`: declarations, documents, estimate, flags |
| `backend/models.py:127-129` | JSON stored as text on `agent_runs`: messages, recommendation, guardrails |
| `backend/models.py:146-147` | JSON stored as text on `agent_steps`: args, result. `result_json` defaults to `""`, which is not valid JSON |
| `backend/models.py:153` | `create_all()` in `init_db()` |
| `backend/seed.py:94-95` | `drop_all()` and `create_all()` in `reset()` |
| `backend/seed.py:58-86` | policies, garages and claims are added with no flush between them; with foreign keys enforced the insert fails |
| `backend/routes.py:383-385` | the next `CL-xxxx` id is the highest existing number plus one, so two claims filed at once can get the same id |
| `backend/db_admin.py:77` | `LIKE`, which ignores case in SQLite but not in PostgreSQL |
| `backend/db_admin.py:79` | falls back to `ORDER BY rowid` |
| `backend/db_admin.py:63, 188` | `db_file` in responses |
| `backend/main.py:49` | `db_file` in `/api/health` |
| `backend/db_admin.py:139` | `PRAGMA` named in a docstring |
| `backend/static/database.html:158` | sends numbers for boolean columns |

Searched for and not found: `INSERT OR REPLACE`, `sqlite_master`, `json_extract`, `datetime('now')`, and any
PRAGMA call. Booleans already use a real boolean type.

Indexes to keep: `policies.reg_no`, `claims.policy_no`, `claims.status`, `claim_events.claim_id`,
`notifications.claim_id`, `attachments.claim_id`, `agent_runs.claim_id`, `agent_steps.run_id`.

## 4. Versions in use

`requirements.txt` does not pin versions. These are the ones the results above came from:
Python 3.14.6, FastAPI 0.168.0, Uvicorn 0.56.0, SQLAlchemy 2.1.10, Pydantic 2.14.4, Starlette 1.10.0,
Node 22.23.3.

ClaimDesk has no Dockerfile, Compose file, image or container at this point. Everything runs directly on the Mac.

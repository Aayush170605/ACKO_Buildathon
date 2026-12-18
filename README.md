<p align="center">
  <img src="shared/logo.svg" width="76" alt="GlassBox logo">
</p>

<h1 align="center">GlassBox</h1>

<p align="center">
  <b>Car insurance claims with every rupee explained.</b><br>
  A customer app, an operations desk and an AI copilot, all on one FastAPI + PostgreSQL backend.
</p>

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-8E1EA2">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.168-8E1EA2">
  <img alt="PostgreSQL 16" src="https://img.shields.io/badge/PostgreSQL-16-8E1EA2">
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-8E1EA2">
  <img alt="856 tests" src="https://img.shields.io/badge/tests-856%20passing-C654C3">
  <img alt="97% coverage" src="https://img.shields.io/badge/coverage-97%25-C654C3">
</p>

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/customer-track.png" alt="Customer app: an approved claim with every payout line explained"></td>
    <td width="50%"><img src="docs/screenshots/ops-claim.png" alt="Ops app: one page per claim, with the reason and the decision box"></td>
  </tr>
  <tr>
    <td align="center"><sub>The customer sees what is paid, line by line, and why</sub></td>
    <td align="center"><sub>The surveyor sees the reason, the payout and one place to decide</sub></td>
  </tr>
</table>

---

## Contents

- [The problem](#the-problem)
- [The idea: radical payout transparency](#the-idea-radical-payout-transparency)
- [What GlassBox does](#what-glassbox-does)
- [Screenshots](#screenshots)
- [Quick start](#quick-start)
- [Tech stack](#tech-stack)
- [Architecture](#architecture)
- [The rulebook, implemented](#the-rulebook-implemented)
- [The claims copilot](#the-claims-copilot)
- [Engineering highlights](#engineering-highlights)
- [Testing and quality](#testing-and-quality)
- [Observability](#observability)
- [API reference](#api-reference)
- [Repository layout](#repository-layout)
- [To be worked upon](#to-be-worked-upon)

---

## The problem

A car accident is already a bad day. Filing the insurance claim often makes it worse: long forms, documents
asked for one at a time, a status that says "under review" for days, and in the end a payout figure full of
deductions that nobody explains.

The people on the other side have the opposite problem. An operations team handles hundreds of claims a day,
checks the same rules by hand on every one of them, chases missing documents, and has to notice which claims
are about to miss their deadline.

GlassBox serves both sides from one system. A claim filed in the customer app shows up in the operations
queue at once, a written rulebook decides what happens to it, and a person makes every decision that
involves money.

## The idea: radical payout transparency

Most claim tools are a form for the customer and a table for the staff. GlassBox bets that the most stressful
part of a claim is the money, so it shows the money, early and honestly:

- **The payout before you submit.** While filing, the customer sees how this car's payout will be worked out:
  its real wear rates by part, the ₹1,000 share, and whether the garage is cashless. A theft claim shows the
  exact amount.
- **A "why" on every line.** Once the garage's quotation is priced, every line of the payout opens to a plain
  sentence: *"Metal loses value as the car gets older. On the day it happened this car was 47 full months
  old, so 25% comes off."*
- **Honest advice, even when it means claiming less.** When a small claim would cost more in lost no-claim
  bonus than it pays, GlassBox says so: *"This claim would cost you more than it pays"*, and lets the
  customer choose.
- **Who pays whom.** "We pay the garage" at a cashless garage, "We pay you back" anywhere else, and the
  customer's own part of the bill, in rupees.
- **The customer never types a price.** They upload the garage's quotation, or pick a garage and upload it
  later. A surveyor prices it, and the rules engine runs again on the real figures.

For operations, the bet is a desk designed for the 200th claim of the day: the queue sorts itself by what
comes first, every claim states its reason in one sentence, and there is exactly one place on the page to
decide.

## What GlassBox does

| | |
|---|---|
| **Customer app** (port 3000) | Account with email and password, signed up together with the first car's insurance; more cars with *Add Vehicle Insurance*. A five-step claim wizard with the documents needed for that claim type shown upfront. Upload the garage's quotation (PDF, JPG, PNG or WEBP up to 5 MB, checked on the server by its bytes) or pick from garages with address, phone, hours and a cashless badge. Tracking with four stages, what we need from you, the payout with a reason on every line, and the no-claim bonus choice. Works from 320 px phones to wide screens. |
| **Ops app** (port 3001) | An overview with what needs a decision and the next five claims. One list per kind of work (Needs action, To price, Waiting on customer, Approved, Closed, All claims) with counts, search, filters and sorting. One page per claim: the reason in words, the payout table, documents, history and the copilot, and a single decision box. Pricing the quotation beside the uploaded file with the payout updating while you type. Activity feed of every change, people and access for the admin. Written reason required for every rejection. |
| **Rules engine** | Plain Python, no AI: documents, depreciation, zero-dep limit, deductible and IDV cap, seven flags, triage rules R1 to R8, notifications, and the deadline job. It runs when a claim is filed and again whenever the claim gets new facts. |
| **Claims copilot** | An AI reviewer on the ops side. It investigates a claim only through read-only tools, drafts a decision with reasons that cite the rulebook, and drafts the customer message. The server checks every draft before a person sees it, and the person decides. |
| **Platform** | Logins and roles on every endpoint, a job queue in PostgreSQL with workers you can scale out, email through a local mail catcher, safe retries with idempotency keys, edit-conflict detection, a live database page, Prometheus metrics and a Grafana dashboard, 856 tests, CI and a load test. |

---

## Screenshots

### Customer app

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/customer-home.png" alt="Start page"></td>
    <td width="50%"><img src="docs/screenshots/customer-review.png" alt="Review before submit"></td>
  </tr>
  <tr>
    <td><b>Start page.</b> An example payout on a drawn car; every line opens to its reason.</td>
    <td><b>Before submit.</b> This car's real wear rates, the cashless note and a heads-up about the no-claim bonus.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/customer-ncb.png" alt="Honest no-claim bonus advice"></td>
    <td width="50%"><img src="docs/screenshots/customer-track.png" alt="Approved claim with payout breakdown"></td>
  </tr>
  <tr>
    <td><b>Honest advice.</b> A ₹3,200 payout against a ₹4,000 no-claim bonus: GlassBox says so and lets the customer decide.</td>
    <td><b>Approved.</b> "We pay the garage ₹16,500", every line with its reason, and the customer's part of the ₹25,000 bill.</td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/customer-mobile-1.png" width="300" alt="Tracking on a phone">
  &nbsp;&nbsp;
  <img src="docs/screenshots/customer-mobile-2.png" width="300" alt="Payout on a phone">
  <br><sub>The same claim on a phone</sub>
</p>

### Ops app

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/ops-overview.png" alt="Overview"></td>
    <td width="50%"><img src="docs/screenshots/ops-needs.png" alt="Needs action list"></td>
  </tr>
  <tr>
    <td><b>Overview.</b> How many claims need a decision, what comes first, and one button to the most urgent claim.</td>
    <td><b>Needs action.</b> Whose car, the next step and why, the payout and the time left. Red is used only for deadlines.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/ops-pricing.png" alt="Pricing the garage's quotation"></td>
    <td width="50%"><img src="docs/screenshots/ops-activity.png" alt="Activity feed"></td>
  </tr>
  <tr>
    <td><b>Pricing.</b> The garage's quotation beside the lines, the payout while typing, and what saving will do.</td>
    <td><b>Activity.</b> Every change on every claim with who made it: people, the rules, the deadline job and the copilot.</td>
  </tr>
</table>

### The copilot

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/ops-copilot.png" alt="Copilot draft: approve"></td>
    <td width="50%"><img src="docs/screenshots/ops-copilot-person.png" alt="Copilot hands the decision to a person"></td>
  </tr>
  <tr>
    <td><b>A draft to approve ₹21,600</b> with reasons that cite the rulebook, a customer message, and all 9 server checks passed.</td>
    <td><b>When it isn't sure, it says so.</b> A possible duplicate: "This one needs your own judgement", with what to check.</td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/ops-copilot-trace.png" width="80%" alt="Every step the copilot took">
  <br><sub>Every step is visible: each tool it called, what came back, and each wait for the model's rate limit</sub>
</p>

### Under the hood

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/database.png" alt="Live database page"></td>
    <td width="50%"><img src="docs/screenshots/email-inbox.png" alt="Emails caught by Mailpit"></td>
  </tr>
  <tr>
    <td><b>Live database page</b> for the admin in development: every table, search, sort, edit a row, run SQL.</td>
    <td><b>Real email.</b> Workers send every message to Mailpit, so nothing leaves the machine.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/ops-admin.png" alt="People and access"></td>
    <td width="50%"><img src="docs/screenshots/prometheus-targets.png" alt="Prometheus targets"></td>
  </tr>
  <tr>
    <td><b>People and access.</b> The admin adds people, changes roles and passwords; every change is logged.</td>
    <td><b>Prometheus</b> finds the API and every worker by name: here three workers are up.</td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/grafana-dashboard.png" width="85%" alt="Grafana dashboard">
  <br><sub>The Grafana dashboard after a k6 load test (the plateau) and two live copilot reviews (tokens and model-call time)</sub>
</p>

---

## Quick start

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) running. On Windows, run the
commands in WSL.

### Option A: use the ready-made images from Docker Hub

```bash
git clone https://github.com/Aayush170605/ACKO_Buildathon.git glassbox
```
```bash
cd glassbox
```
```bash
./start.sh --pull
```

`start.sh --pull` creates `.env` with a fresh signing secret, downloads the two GlassBox images, creates the
tables, loads the demo data and waits until every service is healthy. The images are on Docker Hub:

```bash
docker pull aayushdevelops/glassbox-api:latest
```
```bash
docker pull aayushdevelops/glassbox-web:latest
```

The published images are built for ARM64 (Apple silicon Macs and ARM Linux). On an Intel or AMD machine,
use Option B, which builds the same images locally.

### Option B: build from source

```bash
./start.sh
```

Same result, with the images built from the code on your machine. Run it again after changing code.

### Open it

| What | Address | Log in with |
|---|---|---|
| Customer app | http://localhost:3000 | `kavya@gmail.com` / `123`, or any of the 12 sample customers listed on the login page, or create an account |
| Ops app | http://localhost:3001 | `aayush` / `123` (admin), `aarushi` / `123` (car surveyor), `avinash` / `123` (view only) |
| Live database | http://localhost:8000/database | `aayush` |
| Interactive API docs | http://localhost:8000/docs | "Authorize" with a staff login |
| Emails | http://localhost:8025 | no login |

The demo password is `123` in development. The admin can add people and change roles on the ops app's
**Admin** page ([docs/users.md](docs/users.md)).

**Switch on the copilot:** put a Groq API key after `GROQ_API_KEY=` in `.env` and run `./start.sh` (or
`./start.sh --pull`) again. Everything else works without it.

**Metrics and dashboards:**
```bash
docker compose --profile observability up -d
```
Prometheus opens at http://localhost:9090 and Grafana at http://localhost:3002, with the GlassBox dashboard
ready and no login needed in development.

**Run three workers:**
```bash
docker compose up -d --scale worker=3
```

**Stop** (your data stays in a Docker volume for next time):
```bash
docker compose down
```

<details>
<summary>Settings in <code>.env</code></summary>

Every setting is explained in [.env.example](.env.example). `start.sh` adds new settings to your `.env` and
never changes a line that is already there.

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `dev` | `dev`, `test` or `prod`. The database page and the sample customers exist only in `dev` |
| `JWT_SECRET` | made by `start.sh` | Signs the 30-minute login tokens. The API refuses to start without one of 32+ characters |
| `SEED_USER_PASSWORD` | `123` | Password of the sample logins. Outside `dev` it needs 8+ characters |
| `GROQ_API_KEY`, `GROQ_MODEL`, `COPILOT_MAX_STEPS` | empty, `openai/gpt-oss-120b`, `12` | The copilot |
| `API_IMAGE`, `WEB_IMAGE` | built locally | Set by `start.sh --pull` to the Docker Hub images |
| `WEB_BIND` | `127.0.0.1` | `0.0.0.0` opens the two apps to other devices on your network |
| `WEB_CONCURRENCY` | `2` | API processes |
| `POLL_INTERVAL`, `JOB_VISIBILITY_TIMEOUT` | `1`, `600` | How often an idle worker looks for jobs, and how long a job may go without a heartbeat before another worker takes it over (seconds) |
| `GRAFANA_ADMIN_PASSWORD`, `GRAFANA_ANONYMOUS` | made by `start.sh`, `true` | Grafana's admin, and viewing without a login in development |
| `SMTP_HOST`, `SMTP_PORT`, `ALLOW_EXTERNAL_SMTP` | `localhost`, `1025`, `false` | The mail server: Mailpit in Docker, and only made-up `@example.test` addresses |
</details>

<details>
<summary>Run it without Docker</summary>

You need Python 3.12, Node 18+ and an empty PostgreSQL 16 database. Copy `.env.example` to `.env` and fill
in `DATABASE_URL` and `JWT_SECRET`.

```bash
python3.12 -m venv venv && ./venv/bin/pip install -r requirements-dev.txt && npm install
```
```bash
./venv/bin/alembic upgrade head && ./venv/bin/python -m backend.seed
```
Then one terminal each:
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

---

## Tech stack

| Layer | Technology | Why |
|---|---|---|
| Backend | Python 3.12, FastAPI 0.168, gunicorn with uvicorn workers | Typed request models, automatic OpenAPI docs, several processes behind one port |
| Database | PostgreSQL 16, SQLAlchemy 2.1, Alembic 1.20, psycopg 3 | One database for both apps, every table change as a migration, row locks and advisory locks for concurrency |
| Background work | Job queue in PostgreSQL (`FOR UPDATE SKIP LOCKED`), Python workers | No extra broker to run: a job is saved in the same transaction as the change that needs it |
| Front ends | Plain HTML, CSS and JavaScript, served by nginx 1.28 | No framework and no build step: fast pages, nothing to compile, every line readable |
| Auth | argon2 password hashes, PyJWT (HS256, 30-minute tokens) | Modern hashing, short sessions, role read from the database on every call |
| AI | Groq chat API with tool calling, `openai/gpt-oss-120b`, an agent loop written on the standard library | Full control over every step, the log and the server-side checks; no SDK in between |
| Email | SMTP from the workers to Mailpit | Real email flow, nothing leaves the machine |
| Observability | prometheus-client 0.27, Prometheus 3.17, Grafana 13.4 | Request and job metrics, a 16-panel dashboard loaded from files |
| Quality | pytest, coverage, ruff, mypy, k6 2.4, GitHub Actions | Tests on a real PostgreSQL, lint and types in CI, a reproducible load test |
| Delivery | Docker, Docker Compose, Docker Hub | One command to run everything, images ready to pull |

---

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    C["Customer app :3000"]
    O["Ops app :3001"]
  end
  subgraph Compose["Docker Compose"]
    W["web: nginx<br/>pages + /api proxy"]
    A["api: FastAPI on gunicorn :8000<br/>auth · claims · rules engine"]
    MG["migrate, runs once<br/>Alembic + demo data"]
    K["worker × n<br/>email · copilot · hourly SLA run"]
    P[("PostgreSQL 16<br/>claims · audit trail · jobs")]
    M["Mailpit :8025"]
  end
  subgraph Optional["profile: observability"]
    PR["Prometheus :9090"]
    G["Grafana :3002"]
  end
  L["Groq: gpt-oss-120b"]

  C --> W
  O --> W
  W -->|/api| A
  MG --> P
  A --> P
  K --> P
  K -->|SMTP| M
  K -->|tool calling| L
  PR -.->|/metrics| A
  PR -.->|:9101| K
  G -.-> PR
```

- **One backend, one database.** Both apps talk to the same API. A claim filed at :3000 is in the ops queue
  at :3001 the moment it is saved.
- **One rules engine, no AI.** `backend/rules.py` is plain Python, and `routes.run_engine()` runs documents →
  payout → flags → triage → notifications in one place, on filing and again when new facts arrive.
- **The AI only reads.** The copilot calls the same engine functions as tools and has no tool that writes.
- **Slow work never blocks a request.** Emails, copilot reviews and the hourly deadline run are jobs, done by
  workers.
- **Everything leaves a trail.** Every change is a row in `claim_events` (who, when, from → to, note), every
  message a row in `notifications` with its email status, every copilot step a row in `agent_steps`.

### How a claim moves

```mermaid
flowchart LR
  A["Customer files<br/>no prices typed"] --> B{"Rules engine<br/>R1–R8"}
  B -->|quotation uploaded| Q["Manual review:<br/>quotation to price"]
  B -->|documents missing| D["Docs pending"]
  D -->|customer sends them| B
  Q -->|surveyor prices it| B2{"Rules engine<br/>again"}
  B2 --> F["Fast-track approved"]
  B2 --> N["Customer decides<br/>no-claim bonus advice"]
  B2 --> M["Manual or senior review"]
  M -->|copilot drafts, read-only| CP["Draft + reasons + message"]
  CP -->|a person decides| X["Approved / rejected<br/>with written reason"]
  N -->|go ahead| F
  N -->|pay it myself| WD["Withdrawn"]
```

### What comes first in the ops queue

The first group that fits wins (`rankOf` in `ops-app/app.js`). Ties go to the claim with the least time
left, then the biggest payout.

| Group | When | Why it is here |
|---|---|---|
| Overdue | In review for more than 48 hours | The deadline has passed and the ops lead has been told |
| Due soon | Less than 12 of the 48 hours left | Clear it before it is overdue |
| High stakes | Senior review: theft, total loss, payout over ₹1,00,000 | The most money, needs a senior |
| Risk check | Rejection recommended, or filed early, late or twice | A person must confirm |
| Ready to decide | Manual review, including quotations to price | Quick to clear |
| Waiting on customer | Documents pending, or the no-claim bonus choice | Nothing for ops to do yet |

### Design

One look across the customer app, the ops app and the database page, from one set of shared files
(`shared/theme.css`, `shared/ui.js`):

- A strict four-colour palette: primary `#8E1EA2`, secondary `#C654C3`, tertiary `#FFC0DE` and a near-white
  surface `#FFF4FA`. Flat colours only. **Red is reserved for one thing: a review deadline.**
- The system font, line icons, no emojis, and plain words everywhere a person reads: no status codes, rule
  codes or flag names on the screen. The rule itself is one click away under "The rule behind it".
- Every screen works from 320 px to 1,600 px, with the keyboard and a visible focus, without motion when the
  system asks for that, and with 44 px touch targets on touch screens.
- Every page has its own address (`#claim/CL-0115`, `#claim/CL-0117/price`, `#car/MP-1004`), so Back,
  reload and a second tab all work. When a session ends, a login window opens over the page and what you
  typed stays.

---

## The rulebook, implemented

GlassBox runs the claims of a fictional motor insurer, **SureDrive**, against its written rulebook. Every
rule below is implemented in plain Python and covered by tests. Amounts are in rupees, timestamps are IST.

### Motor policy

| Rule | In brief | In GlassBox |
|---|---|---|
| M-1 Covered | Accident, fire, theft, flood or natural calamity, broken glass. Third-party claims are out of scope | `routes.ClaimType` accepts exactly these five |
| M-2 IDV | The insured declared value is the most a claim can pay | Payout clamped to the IDV in `rules.calculate_payout()` |
| M-3 Deductible | ₹1,000 per claim, paid by the customer | `rules.DEDUCTIBLE` |
| M-4 Depreciation | Plastic and rubber 50%, fibreglass 30%, paint 25%, glass 0%, labour 0%. Metal by the car's age in full months: up to 6 → 0%, 7–12 → 5%, 13–24 → 10%, 25–36 → 15%, 37–48 → 25%, 49–60 → 35%, over 60 → 40%. A month counts once its day is reached | `rules.DEPRECIATION`, `METAL_DEPRECIATION`, `metal_depreciation()` |
| M-5 Zero-dep | With the add-on, nothing is depreciated, for the first 2 approved claims (fast-track approved, approved, settled) of the policy year. The 3rd and later use normal depreciation | `routes.approved_count_this_year()`, `rules.calculate_payout()` |
| M-6 Exclusions | No valid licence, alcohol or drugs, commercial use of a private car, mechanical or electrical breakdown, wear and tear | `rules.exclusion_applies()` |
| M-7 Active policy | The incident date falls between the policy's start and end dates, both included | Triage rule R1 in `rules.triage()` |
| M-8 Cashless | Only at network garages | Triage rule R7, and "We pay the garage" / "We pay you back" in the customer app |
| M-9 No-claim bonus | NCB at stake = NCB % × base own-damage premium; a paid claim resets it at renewal | `rules.ncb_at_stake()` |

### Payout

| Rule | In brief | In GlassBox |
|---|---|---|
| Repair claims | Sum of every line after depreciation − ₹1,000, never below ₹0 and never above the IDV. Rounded to the nearest rupee | `rules.calculate_payout()`, the single path used by triage, the customer's preview and the copilot (`routes.payout_for()`) |
| Theft | IDV − ₹1,000 | `routes.payout_for()` |

### Documents (B1)

| Claim type | Documents needed | In GlassBox |
|---|---|---|
| Accident | RC, driving licence, repair estimate, photos | `rules.DOCS_BY_TYPE`, `rules.missing_documents()` |
| Theft | RC, driving licence, FIR, both keys | 〃 |
| Flood | RC, photos, repair estimate | 〃 |
| Glass | RC, photos, repair estimate | 〃 |
| Fire | RC, photos, repair estimate (the rulebook names none; GlassBox asks for the same as flood) | 〃 |

An uploaded garage quotation counts as the repair estimate. The customer sees the list for their claim type
before they start, and the wizard checks it before Submit.

### Flags (B2)

| Flag | Raised when | In GlassBox |
|---|---|---|
| `EARLY_CLAIM` | The incident is less than 15 days after the policy started | `rules.compute_flags()` |
| `LATE_INTIMATION` | The claim is reported more than 7 days after the incident | 〃 |
| `DUPLICATE_SUSPECTED` | Another claim on the same policy, not rejected or auto-closed, with an incident within 3 days | 〃 (a claim is never its own duplicate) |
| `TOTAL_LOSS_CANDIDATE` | Not theft, and the garage's total is more than 75% of the IDV | 〃 |
| `HIGH_VALUE` | The payout is more than ₹1,00,000 | 〃 |
| `ZERO_DEP_EXHAUSTED` | A zero-dep policy already has 2 approved claims this policy year | 〃 |
| `NCB_ADVISORY` | Triage rule R6 applies | `rules.triage()` |

In the ops app each flag is a sentence ("CL-0110 on the same policy happened 2 days apart"); customers never
see the fraud-related flags.

### Triage (B3), first match wins

| Rule | When | Result | In GlassBox |
|---|---|---|---|
| R1 | Policy not active on the incident date | Rejection recommended, payout ₹0, flag `POLICY_INACTIVE` | `rules.triage()` |
| R2 | An exclusion applies | Rejection recommended, payout ₹0, flag `EXCLUSION` | 〃 |
| R3 | A required document is missing | Docs pending | 〃 |
| R4 | Theft, total-loss candidate or high value | Senior review | 〃 |
| R5 | Early claim, late intimation or suspected duplicate | Manual review | 〃 |
| R6 | NCB at stake > 0 and payout below it | Customer decides, flag `NCB_ADVISORY` | 〃, then `rules.after_customer_ok()` when the customer goes ahead |
| R7 | Payout up to ₹25,000 at a network garage | Fast-track approved | `rules.after_customer_ok()` |
| R8 | Anything else | Manual review | 〃 |

The engine only ever *recommends* a rejection. A person confirms it, with a written reason.

### Notifications (B4)

| Message | To | When | In GlassBox |
|---|---|---|---|
| `ACK` | Customer | Every claim filed | `rules.build_notifications()` |
| `DOCS_MISSING` | Customer | Docs pending, naming the documents | 〃 |
| `APPROVED` | Customer | Approved, with the amount | 〃, and on a surveyor's approval |
| `NCB_ADVISORY` | Customer | R6, with the payout and the bonus at stake | 〃 |
| `REMINDER` | Customer | Deadline rule S1 | `sla.run_sla()` |
| `AUTO_CLOSED` | Customer | Deadline rule S2 | 〃 |
| `SLA_BREACH` | Ops lead | Deadline rule S3 | 〃 |
| Rejection | Customer | Only when a person rejects, with their written reason. The engine never queues one | the status change in `backend/routes.py` |

Every message is written with `mail.notify()` together with its email job, in one transaction; a worker sends
it.

### Deadlines (B5)

| Rule | When | Action | In GlassBox |
|---|---|---|---|
| S1 | Docs pending, fewer than 3 reminders, 72 hours since the last one | Send a reminder | `sla.run_sla()` |
| S2 | 3 reminders sent and 15 days passed | Auto-close the claim | 〃 |
| S3 | In manual or senior review for more than 48 hours | Alert the ops lead, once per review period | 〃 |

The job runs on a worker at every full hour (IST), and on demand at any `now` through
`POST /api/admin/run-sla`. A database lock makes sure two runs never overlap.

### API contract

| Endpoint | In brief |
|---|---|
| `POST /api/admin/reset` | `{}` → the database is exactly the demo data again |
| `POST /api/claims` | A claim object → `{claim_id, status, flags, estimated_payable_inr, missing_documents, notifications}` |
| `POST /api/admin/run-sla` | `{"now": "2026-12-12T18:00:00"}` → `{"actions": [{claim_id, action}]}` with `REMINDER_SENT`, `AUTO_CLOSED` or `SLA_BREACH` |

The rulebook's reference checker replays its 7 practice claims and compares every field:
`PRACTICE: 7/7 claims match`.

---

## The claims copilot

> *"Review CL-0115 and tell me what to do."* The copilot investigates, recommends a decision with reasons and
> clause references, and drafts the customer message. **A person approves, edits or drops it.**

```mermaid
sequenceDiagram
  actor S as Surveyor
  participant API as API
  participant Wk as Worker
  participant LLM as Groq gpt-oss-120b
  S->>API: Review this claim
  API->>API: save the run and its job together
  API-->>S: 202, follow the run live
  Wk->>LLM: claim id, instructions and 9 tools
  loop until a draft is handed in
    LLM->>Wk: call a read-only tool
    Wk->>Wk: run it on the real data, log the step
    Wk->>LLM: the tool's result
  end
  LLM->>Wk: submit_recommendation
  Wk->>Wk: server checks the draft, sent back once if a check fails
  Wk-->>S: draft, reasons, checks, every step
  S->>API: use it, edit it or drop it, then decide
```

| Must-have | How GlassBox does it |
|---|---|
| **Acts only through tools we expose** | Eight read-only tools: `get_claim`, `get_policy`, `get_policy_claims`, `calculate_payout`, `check_rules`, `get_garage`, `lookup_rule`, `get_outbox`. The ninth, `submit_recommendation`, only stores a draft. No tool changes a claim, moves money or sends a message. |
| **Every tool call is visible** | Live on the claim's Copilot tab, one line per step; open a line for the arguments and the raw result. Kept for good on the Copilot log page and in `agent_runs` / `agent_steps`. The server writes the log, never the model. |
| **Never approves money or rejects on its own** | "Use this draft" only fills the surveyor's decision form. The surveyor confirms, and a rejection still needs their written reason. The history records whether the draft was used as is, edited or dropped. A view-only login can't run it. |
| **Asks or escalates when unsure** | "Needs your own judgement" and "Send to a senior" are real outcomes, with a list of things to check. It must say when it can't see photos or the quotation file. If the model stops without a draft, it is nudged once, then the run ends with a visible message instead of a guess. |

**What makes it more than a chatbot:**

- **The server checks every draft before a person sees it:** the amount equals the calculator, stays within
  the IDV and comes after the claim was priced; every clause exists in the rulebook; every reason is backed by
  a tool the copilot actually called; it looked at the claim and the payout; a rejection has a policy basis;
  the customer message has no rule codes or placeholders. A failed check goes back to the model once.
- **It investigates before it drafts.** A draft is refused until `get_claim`, `check_rules` and
  `calculate_payout` have run. `check_rules` replays R1 to R8 on the claim as it is now.
- **Real citations.** Every reason cites a rulebook clause (M-1…M-9, payout, B1, B2 flags, R1…R8, B4, S3);
  click it to read the clause.
- **Follow-up questions** in the same conversation, with new tool calls when needed ("Is the garage cashless,
  and what does the customer pay?").
- **Runs on the workers.** One review per claim at a time, one model call at a time across all workers to
  respect the rate limit, and a review whose worker died is restarted once.
- **Measured.** A 60-case golden set with a fixed dev/test split, labels from the rules engine (never from the
  model), a resumable evaluation runner and a CI gate ([docs/EVALS.md](docs/EVALS.md)).

**Why our own loop on Groq:** every step goes to our own log as it happens, the server checks sit between
"the model submits" and "a person sees", and the model and endpoint live in `.env`, never in code.
`openai/gpt-oss-120b` is a strong open model with tool calling and a reasoning-effort setting; temperature is
0.1 for steady answers.

---

## Engineering highlights

| | |
|---|---|
| **Job queue in PostgreSQL** | Jobs are written in the caller's transaction, so a job exists exactly when its change was saved. Workers take jobs with `FOR UPDATE SKIP LOCKED`, retry with exponential backoff and jitter, and take over a job whose worker stopped sending heartbeats. Delivery is at least once, so every handler is safe to run twice. Tested with three workers: 300 emails, about 100 each, none sent twice; a worker killed mid-job lost nothing. |
| **Safe retries** | Filing a claim, pricing, a decision, Add Vehicle Insurance and starting a review accept an `Idempotency-Key`. The same key and body return the saved answer (`Idempotent-Replayed: true`); the same key with another body is `422`. The front ends make one key per action and reuse it on a retry. |
| **Edit conflicts** | Every claim has a `version`, raised once per transaction by a SQLAlchemy listener. A change sent with `If-Match` is refused with `409 version_conflict` if someone else changed the claim first; the ops page offers Reload and keeps the form. |
| **Logins and roles** | Staff log in with a username, customers with an email; argon2 hashes, 30-minute tokens kept in memory or session storage, never in a URL. The role is read from the database on every call. 48 endpoints, each with a role rule that a test compares with [docs/rbac.md](docs/rbac.md). A customer reaches only their own cars; anything else is `404`. |
| **Customer view** | Internal reasons, fraud flags and recommended rejections never leave the server for a customer: a recommended rejection shows as "being reviewed" until a person decides. |
| **Database discipline** | 10 Alembic migrations and no `create_all()`. Claim, customer and policy numbers come from sequences, so simultaneous filings never collide. Reset runs in one transaction with a lock timeout. When the database is away, the API answers `503` with `Retry-After` and reconnects by itself. |
| **Uploads** | Quotations are checked by their own bytes (PDF, PNG, JPEG, WEBP signatures) with a 5 MB limit, and served back only with a token, as a blob URL. |
| **Containers** | Images built from an allow list, so `.env` can never end up in one. Every port is bound to 127.0.0.1. Workers finish their current job on shutdown. |

---

## Testing and quality

| Check | Result |
|---|---|
| Automated tests (`pytest`, real PostgreSQL, the model scripted, no live AI calls) | **856 passing, 97% of the backend covered** |
| Lint and types (`ruff`, `ruff format`, `mypy`) | clean |
| Rulebook reference checker, 7 practice claims, every field | **7/7** |
| GlassBox's own end-to-end checker: hand-worked claims, deadlines, customer flows, copilot guardrails, who may do what, customer accounts | **53/53** with a live copilot review |
| Golden labels still agree with the engine | 60/60 |
| Load test: k6 through nginx, up to 50 virtual users, 3 workers sending email | **3 runs × ~11,200 requests, 0 failed, median p95 15.5 ms, 41.3 requests/s** ([docs/PERFORMANCE.md](docs/PERFORMANCE.md)) |

CI (GitHub Actions) runs ruff, mypy, the tests with a 95% coverage floor and both Docker builds on every push.
The copilot's evaluation gate runs on demand.

```bash
python3.12 -m venv venv && ./venv/bin/pip install -r requirements-dev.txt
```
```bash
docker compose up -d --wait postgres && ./venv/bin/pytest --cov=backend
```
```bash
python3 Demo_CheckingScript.py http://localhost:8000
```
```bash
docker compose --profile test up -d --wait practice-api && python3 Python_CheckingScript.py http://localhost:8011
```

The two checkers reset the database they point at. The second one gets its own API on :8011 with login
switched off and a separate database.

---

## Observability

```bash
docker compose --profile observability up -d
```

- **API metrics** at `/metrics`: requests by route template, method and status class, and their latency.
  Labels never carry a claim id, a user or a raw path. `/metrics` is not reachable through the two apps.
- **Worker metrics** on port 9101 inside Docker: job duration and failures, queue depth by kind, unsent
  email, LLM tokens and model-call time, finished reviews, and failed draft checks by check name.
- **Prometheus** finds every worker by name, so `--scale worker=3` shows three targets.
- **Grafana** opens the 16-panel GlassBox dashboard, provisioned from `observability/` with no clicks.

<p align="center">
  <img src="docs/screenshots/prometheus-graph.png" width="80%" alt="Request rate by route in Prometheus">
  <br><sub>Request rate by route in Prometheus during the load test</sub>
</p>

---

## API reference

Base URL `http://localhost:8000`; the apps reach the same paths through their own `/api`. JSON in and out,
timestamps in IST without a timezone suffix. The full interactive spec is at `/docs`.

```bash
TOKEN=$(curl -s localhost:8000/api/auth/login -d 'username=aayush&password=123' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
```
```bash
CUSTOMER=$(curl -s localhost:8000/api/auth/customer -H 'Content-Type: application/json' -d '{"email":"arjun@gmail.com","password":"123"}' | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
```

### File a claim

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

MP-1001 has zero-dep, so nothing is depreciated: ₹11,000 − ₹1,000 = ₹10,000, which is within ₹25,000 at a
network garage, so R7 fast-tracks it. `claim_id` and `reported_at` may only be sent by the ops lead; the
customer app leaves them out and gets the next `CL-` number. An unknown policy is `404`.

### Run the deadline job

```bash
curl -H "Authorization: Bearer $TOKEN" -X POST localhost:8000/api/admin/run-sla -H 'Content-Type: application/json' -d '{"now":"2026-12-12T18:00:00"}'
```
Right after a reset:
```json
{"actions":[{"claim_id":"CL-0111","action":"REMINDER_SENT"},{"claim_id":"CL-0113","action":"AUTO_CLOSED"},{"claim_id":"CL-0115","action":"SLA_BREACH"}]}
```

### Every endpoint

No token is `401`, the wrong role `403`. **Own** = only the customer's own cars and claims (anything else is
`404`). **Surveyor** includes the ops lead. **Dev** = only when `APP_ENV=dev`.

<details>
<summary>All 48 endpoints and who may call them</summary>

| Endpoint | Who | What it does |
|---|---|---|
| `GET /api/health` | public | Status, database in use, row counts |
| `GET /metrics` | public, not forwarded by nginx | Prometheus metrics |
| `POST /api/auth/login` | public | Staff login (form fields `username`, `password`) → token |
| `POST /api/auth/customer` | public | Customer login `{email, password}` → token |
| `POST /api/auth/signup` | public | Account and the first car's insurance together → token, customer id, policy number |
| `GET /api/auth/me` | anyone logged in | Who the token belongs to, and whether to show the database link |
| `GET /api/demo-customers` | dev | The sample customers for the login page |
| `GET /api/my/policies` | customer | The account and its cars with claim counts |
| `POST /api/my/policies` | customer | Add Vehicle Insurance: another car on the same account |
| `GET /api/policies/{policy_no}` | own, staff | One policy |
| `GET /api/garages` | anyone logged in | Garages with network flag, area, address, phone, hours |
| `GET /api/surveyors` | staff | Staff names and what they do |
| `GET /api/claims` | own, staff | Claims list; `status`, `policy_no`, `sort`, `limit`, `offset`. Staff also get today's payout |
| `GET /api/claims/{claim_id}` | own, staff | One claim with history and files; staff also get the customer's contact |
| `GET /api/events` | staff | Latest changes on all claims, for the Activity page |
| `GET /api/attachments/{attachment_id}` | own, staff | The uploaded quotation file |
| `POST /api/payout-preview` | own, staff | Line-by-line payout with a reason per line |
| `POST /api/claims` | own, ops lead | File a claim and run the rules engine |
| `POST /api/claims/{claim_id}/documents` | own | Send missing documents; the engine re-runs once complete |
| `POST /api/claims/{claim_id}/quotation` | own | Upload the garage's quotation after filing |
| `POST /api/claims/{claim_id}/customer-decision` | own | Answer the no-claim bonus advice: `proceed` or `withdraw` |
| `POST /api/claims/{claim_id}/estimate` | surveyor | Price the quotation; the engine re-runs on the real payout |
| `POST /api/claims/{claim_id}/status` | surveyor | A decision: approve with amount, reject with written reason, request documents, escalate |
| `POST /api/claims/{claim_id}/note` | surveyor | A note in the audit trail |
| `GET /api/notifications` | staff | Outbox for a claim, with each email's delivery status |
| `GET /api/agent/config` | staff | Copilot model and tools |
| `GET /api/agent/rules` | staff | The rulebook clauses the copilot cites |
| `GET /api/agent/prompt` | staff | The copilot's exact instructions and tool schemas |
| `GET /api/agent/runs` | staff | Copilot runs, newest first |
| `GET /api/agent/runs/{run_id}` | staff | One run with every step, the draft and the server checks |
| `POST /api/agent/review` | surveyor | Start a copilot review of a claim in review → `202` |
| `POST /api/agent/runs/{run_id}/ask` | surveyor | Follow-up question in the same conversation |
| `POST /api/agent/runs/{run_id}/outcome` | surveyor | Drop a draft, with a reason |
| `GET /api/admin/users` | ops lead | Staff logins and the latest changes to them |
| `POST /api/admin/users` | ops lead | Add a person |
| `POST /api/admin/users/{username}` | ops lead | Change a role, switch a login on or off, set a password |
| `POST /api/admin/users/{username}/remove` | ops lead | Remove a login (their name stays in claim history) |
| `POST /api/admin/reset` | ops lead | Back to the demo data, in one transaction |
| `POST /api/admin/run-sla` | ops lead | Run the deadline job at a given `now` |
| `GET /database` | dev (the page asks for the ops lead) | The live database page |
| `GET /api/db/tables` | dev, ops lead | Every table with columns and row count |
| `GET /api/db/table/{table}` | dev, ops lead | Rows, with search across every column and sorting |
| `GET /api/db/table/{table}/row` | dev, ops lead | One complete row by key |
| `POST /api/db/table/{table}/update` | dev, ops lead | Change a row |
| `POST /api/db/table/{table}/insert` | dev, ops lead | Add a row |
| `POST /api/db/table/{table}/delete` | dev, ops lead | Delete a row (a claim takes its history, messages and files with it) |
| `POST /api/db/sql` | dev, ops lead | Run one SQL statement |
| `GET /api/db/data-check` | dev, ops lead | Compare the demo data files with the database |
</details>

---

## Repository layout

<details>
<summary>Where everything lives</summary>

```
backend/
  main.py          app, health, reset, deadline endpoint, 409/503 answers
  settings.py      every setting, read once from the environment and .env
  auth.py          logins, tokens, the role rule of every endpoint
  accounts.py      customer sign-up and cars
  routes.py        claims, run_engine() / recheck(), uploads, pricing, decisions, outbox
  rules.py         depreciation, payout, documents, flags, triage R1–R8, notifications
  sla.py           deadline rules S1–S3 and the hourly job
  queue.py         the job queue in PostgreSQL
  worker.py        python -m backend.worker: runs jobs, plans the hourly run
  mail.py          notify(): a message and its email job together
  idempotency.py   the Idempotency-Key header
  agent.py         the copilot: rulebook, tools, agent loop, server checks, /api/agent/*
  metrics.py       Prometheus metrics for the API and the workers
  db_admin.py      the live database page
  users.py, admin_users.py   people and access
  seed.py          demo data, reset
  models.py        tables (SQLAlchemy)
  migrations/      Alembic, 10 migrations
  data/            policies, garages, claims, customers, garage contacts
shared/            theme.css, ui.js, desk.css, desk.js, logo.svg: one look for every page
customer-app/      index.html, app.js, style.css
ops-app/           index.html, app.js (lists), claim.js (claim page, pricing), copilot.js, admin.js, style.css
docker/            nginx image and database set-up
observability/     Prometheus config, Grafana data source and dashboard
evals/             golden set, evaluation runner, gate, results
load/              k6 scripts and the raw results of every run
tests/             pytest suite
docs/              roles, people, performance, evaluation, screenshots
docker-compose.yml, start.sh, .env.example
```
</details>

---

## To be worked upon

What the next iteration of GlassBox would take on:

- **Finish the copilot evaluation.** The first run stopped at Groq's free daily token limit after 11 of the
  20 gate cases, with 63.6% decision agreement (N = 11). It continues with `--resume`, and the first complete
  run becomes the gate's baseline. In that run 3 of 11 reviews ended without a draft; making the model always
  hand one in is the next improvement.
- **Let the copilot see images.** It reads text only, so photos and the quotation image are checked by the
  surveyor (the copilot lists them under "Check this yourself"). A vision model could compare the quotation
  with the photos.
- **Account features.** Email verification, "forgot password", and checking a new policy against the
  insurer's records.
- **Real delivery.** Email goes to Mailpit, to made-up `@example.test` addresses. Production would use a real
  mail provider, plus SMS or WhatsApp updates.
- **Multi-architecture images.** The Docker Hub images are ARM64 only; publishing `linux/amd64` alongside
  would let Option A run on every machine.
- **Fire claims.** The rulebook lists no documents for fire; GlassBox asks for the same as flood until the
  insurer confirms.
- **Faster reviews.** On Groq's free tier a review takes about one to two minutes and reviews run one at a
  time. A paid tier would allow parallel reviews.
- **Hosting.** GlassBox runs on one machine with Docker Compose, and the load-test numbers are from one laptop.
  A production setup would add a managed database, several API and worker hosts, and backups.

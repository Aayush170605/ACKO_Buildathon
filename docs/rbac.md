# Who can do what

Every endpoint and the roles that may call it. The tests read this table and compare it with the code, so
an endpoint that is missing here, or whose rule changed, fails the build (`tests/test_rbac.py`).

- **public**: no login needed.
- **own**: only for the customer's own policies (every car in their account). Anything else answers 404, as if it didn't exist.
- **dev**: only when `APP_ENV=dev`. Otherwise the endpoint answers 404 for everyone.
- No token, or one that has ended, answers 401. A token with the wrong role answers 403.

| Endpoint | public | customer | viewer | surveyor | ops_lead |
|---|---|---|---|---|---|
| `GET /api/health` | yes | yes | yes | yes | yes |
| `GET /metrics` | yes | yes | yes | yes | yes |
| `POST /api/auth/login` | yes | yes | yes | yes | yes |
| `POST /api/auth/customer` | yes | yes | yes | yes | yes |
| `POST /api/auth/signup` | yes | yes | yes | yes | yes |
| `GET /api/auth/me` | - | yes | yes | yes | yes |
| `GET /api/demo-customers` | dev | dev | dev | dev | dev |
| `GET /api/my/policies` | - | yes | - | - | - |
| `POST /api/my/policies` | - | yes | - | - | - |
| `GET /api/policies/{policy_no}` | - | own | yes | yes | yes |
| `GET /api/garages` | - | yes | yes | yes | yes |
| `GET /api/surveyors` | - | - | yes | yes | yes |
| `GET /api/claims` | - | own | yes | yes | yes |
| `GET /api/claims/{claim_id}` | - | own | yes | yes | yes |
| `GET /api/events` | - | - | yes | yes | yes |
| `GET /api/attachments/{attachment_id}` | - | own | yes | yes | yes |
| `POST /api/payout-preview` | - | own | yes | yes | yes |
| `POST /api/claims` | - | own | - | - | yes |
| `POST /api/claims/{claim_id}/documents` | - | own | - | - | - |
| `POST /api/claims/{claim_id}/quotation` | - | own | - | - | - |
| `POST /api/claims/{claim_id}/customer-decision` | - | own | - | - | - |
| `POST /api/claims/{claim_id}/estimate` | - | - | - | yes | yes |
| `POST /api/claims/{claim_id}/status` | - | - | - | yes | yes |
| `POST /api/claims/{claim_id}/note` | - | - | - | yes | yes |
| `GET /api/notifications` | - | - | yes | yes | yes |
| `GET /api/agent/config` | - | - | yes | yes | yes |
| `GET /api/agent/rules` | - | - | yes | yes | yes |
| `GET /api/agent/prompt` | - | - | yes | yes | yes |
| `GET /api/agent/runs` | - | - | yes | yes | yes |
| `GET /api/agent/runs/{run_id}` | - | - | yes | yes | yes |
| `POST /api/agent/review` | - | - | - | yes | yes |
| `GET /api/admin/users` | - | - | - | - | yes |
| `POST /api/admin/users` | - | - | - | - | yes |
| `POST /api/admin/users/{username}` | - | - | - | - | yes |
| `POST /api/admin/users/{username}/remove` | - | - | - | - | yes |
| `POST /api/agent/runs/{run_id}/ask` | - | - | - | yes | yes |
| `POST /api/agent/runs/{run_id}/outcome` | - | - | - | yes | yes |
| `POST /api/admin/reset` | - | - | - | - | yes |
| `POST /api/admin/run-sla` | - | - | - | - | yes |
| `GET /database` | dev | dev | dev | dev | dev |
| `GET /api/db/tables` | - | - | - | - | dev |
| `GET /api/db/table/{table}` | - | - | - | - | dev |
| `GET /api/db/table/{table}/row` | - | - | - | - | dev |
| `POST /api/db/table/{table}/update` | - | - | - | - | dev |
| `POST /api/db/table/{table}/insert` | - | - | - | - | dev |
| `POST /api/db/table/{table}/delete` | - | - | - | - | dev |
| `POST /api/db/sql` | - | - | - | - | dev |
| `GET /api/db/data-check` | - | - | - | - | dev |

`GET /metrics` holds counts and timings only (by route template, never a claim id or a user). It is on the API port, which is open to this machine only, and nginx does not forward it, so it is not reachable on :3000 or :3001. Prometheus reads it inside the Compose network.

## What a customer sees of a claim

The same fields as staff, with the internal parts blanked on the server, so they never reach the browser:

- `engine_reason` is empty and fraud flags are left out (`NCB_ADVISORY` and `ZERO_DEP_EXHAUSTED` stay).
- `REJECT_RECOMMENDED` shows as `MANUAL_REVIEW`. Only a person rejects a claim, and the customer hears it from them.
- The history leaves out SLA alerts and copilot notes.
- A customer can't choose `claim_id` or `reported_at` (422), because posting an existing id replaces that claim.

## Names

The surveyor's name in the audit trail comes from the login. If a request still sends `surveyor`, it has to
match the login, otherwise the answer is 403.

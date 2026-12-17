// Shared by smoke.js and load.js. Run with the grafana/k6 image on the Compose network (see README.md here).
import http from "k6/http";
import { check } from "k6";

export const BASE = (__ENV.BASE || "http://web:3001").replace(/\/$/, "");
const PASSWORD = __ENV.PASSWORD || "123";
const STAFF = __ENV.STAFF || "aarushi";
// the seeded customers and their first car (backend/data/customers.json)
export const CUSTOMERS = [
  ["arjun@gmail.com", "MP-1001"], ["sneha@gmail.com", "MP-1002"], ["imran@gmail.com", "MP-1003"], ["kavya@gmail.com", "MP-1004"],
  ["rohit@gmail.com", "MP-1005"], ["neha@gmail.com", "MP-1006"], ["vikram@gmail.com", "MP-1007"], ["priyanka@gmail.com", "MP-1008"],
];
export const STATUSES = ["MANUAL_REVIEW", "DOCS_PENDING", "SENIOR_REVIEW", "FAST_TRACK_APPROVED", "APPROVED", "CUSTOMER_CONFIRMATION_PENDING"];

const json = { "Content-Type": "application/json" };

/** Log in once, before the virtual users start: one staff token, one token per customer, the claim ids. */
export function logIn() {
  const staff = http.post(`${BASE}/api/auth/login`, { username: STAFF, password: PASSWORD });
  check(staff, { "staff login 200": r => r.status === 200 });
  const customers = CUSTOMERS.map(([email, policy]) => {
    const r = http.post(`${BASE}/api/auth/customer`, JSON.stringify({ email, password: PASSWORD }), { headers: json });
    check(r, { "customer login 200": x => x.status === 200 });
    return { token: r.json("access_token"), policy };
  });
  const staffToken = staff.json("access_token");
  const list = http.get(`${BASE}/api/claims?sort=claim_id`, { headers: auth(staffToken) });
  return { staff: staffToken, customers, claims: list.json("claims").map(c => c.claim_id) };
}

export const auth = token => ({ Authorization: `Bearer ${token}` });
export const pick = a => a[Math.floor(Math.random() * a.length)];

export function listByStatus(t) {
  return http.get(`${BASE}/api/claims?status=${pick(STATUSES)}&limit=50`, { headers: auth(t.staff), tags: { name: "GET /api/claims?status" } });
}

export function oneClaim(t) {
  return http.get(`${BASE}/api/claims/${pick(t.claims)}`, { headers: auth(t.staff), tags: { name: "GET /api/claims/{id}" } });
}

export function preview(t) {
  const c = pick(t.customers);
  const body = { policy_no: c.policy, claim_type: "accident", incident_date: "2026-12-10", estimate: [{ item: "Bumper", part_type: "plastic", amount_inr: 8500 }, { item: "Labour", part_type: "labour", amount_inr: 2000 }] };
  return http.post(`${BASE}/api/payout-preview`, JSON.stringify(body), { headers: { ...json, ...auth(c.token) }, tags: { name: "POST /api/payout-preview" } });
}

export function fileClaim(t) {
  const c = pick(t.customers);
  const body = {
    policy_no: c.policy, claim_type: "glass", incident_date: "2026-12-10", garage_id: "G-07", description: "Load test: windscreen cracked",
    documents_submitted: ["RC", "PHOTOS", "REPAIR_ESTIMATE"], estimate: [{ item: "Windscreen", part_type: "glass", amount_inr: 9000 }],
  };
  const key = `load-${__VU}-${__ITER}-${Date.now()}`;
  return http.post(`${BASE}/api/claims`, JSON.stringify(body), { headers: { ...json, ...auth(c.token), "Idempotency-Key": key }, tags: { name: "POST /api/claims" } });
}

/** The raw summary, saved under load/results/ (OUT), and the usual text on the screen. */
export function summary(data) {
  const out = { stdout: textSummary(data) };
  if (__ENV.OUT) out[`/results/${__ENV.OUT}`] = JSON.stringify(data, null, 2);
  return out;
}

function textSummary(data) {
  const d = data.metrics.http_req_duration.values, f = data.metrics.http_req_failed.values, n = data.metrics.http_reqs.values;
  return `\nrequests ${n.count} (${n.rate.toFixed(1)}/s)  failed ${(f.rate * 100).toFixed(2)}%  ` +
    `p50 ${d.med.toFixed(1)} ms  p95 ${d["p(95)"].toFixed(1)} ms  p99 ${(d["p(99)"] || 0).toFixed(1)} ms\n`;
}

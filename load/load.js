// Up to 50 virtual users: 1 minute up, 3 minutes steady, 30 seconds down. With think time between requests.
// Mix: 50% lists by status, 25% one claim, 15% payout previews, 10% new claims (each with an Idempotency-Key).
// Never the copilot: it calls Groq, which isn't our server.
import { check, sleep } from "k6";
import { fileClaim, listByStatus, logIn, oneClaim, preview, summary } from "./common.js";

export const options = {
  scenarios: {
    ramp: { executor: "ramping-vus", startVUs: 0, stages: [{ duration: "1m", target: 50 }, { duration: "3m", target: 50 }, { duration: "30s", target: 0 }], gracefulRampDown: "10s" },
  },
  thresholds: { http_req_failed: ["rate<0.01"], http_req_duration: ["p(95)<300"] },
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
};

export const setup = logIn;

export default function (t) {
  const roll = Math.random();
  const r = roll < 0.5 ? listByStatus(t) : roll < 0.75 ? oneClaim(t) : roll < 0.9 ? preview(t) : fileClaim(t);
  check(r, { "2xx": x => x.status >= 200 && x.status < 300 });
  sleep(0.5 + Math.random());  // think time
}

export const handleSummary = summary;

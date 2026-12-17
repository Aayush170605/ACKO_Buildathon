// 1 virtual user for 30 seconds: every kind of request must answer 2xx.
import { check, sleep } from "k6";
import { fileClaim, listByStatus, logIn, oneClaim, preview, summary } from "./common.js";

export const options = {
  vus: 1,
  duration: "30s",
  thresholds: { checks: ["rate==1"], http_req_failed: ["rate==0"] },
  summaryTrendStats: ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
};

export const setup = logIn;

export default function (t) {
  for (const [name, call] of [["list", listByStatus], ["claim", oneClaim], ["preview", preview], ["file", fileClaim]]) {
    const r = call(t);
    check(r, { [`${name} 2xx`]: x => x.status >= 200 && x.status < 300 });
  }
  sleep(1);
}

export const handleSummary = summary;

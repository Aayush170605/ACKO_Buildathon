"""ClaimDesk demo checker — our own 'hidden claims', on top of the official practice checker.

Standard library only, like the kit's checker. Start the backend, then:
  python3 Demo_CheckingScript.py http://localhost:8000

WARNING: it calls POST /api/admin/reset many times, so the database ends up as the
data kit's 13 seed claims (point it at a spare backend if you want to keep your data:
CLAIMDESK_DB=/tmp/test.db ./venv/bin/uvicorn backend.main:app --port 8010).

Part 1 — 10 new claims, each expected result worked out by hand from 02-rules
         (depreciation, zero-dep limit, deductible, IDV cap, flags, R1–R8, outbox).
Part 2 — the SLA job at now = 2026-12-12T18:00:00.
Part 3 — the customer-app flows: quotation upload, file checks, surveyor pricing,
         re-check after documents, NCB choice, permissions, reset.
"""
import base64
import json
import sys
import urllib.error
import urllib.request

ALL = {
    "accident": ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
    "theft": ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
    "flood": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "glass": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
}
OK_DECL = {"driver_had_valid_licence": True, "alcohol_involved": False, "commercial_use": False, "cause": "collision"}


def claim(cid, policy, ctype, incident, reported, garage, estimate, docs=None, decl=None):
    return {"claim_id": cid, "policy_no": policy, "claim_type": ctype, "incident_date": incident,
            "reported_at": reported, "garage_id": garage, "description": "demo checker",
            "declarations": decl or OK_DECL, "documents_submitted": ALL[ctype] if docs is None else docs,
            "estimate": [{"item": i, "part_type": p, "amount_inr": a} for i, p, a in estimate]}


# (claim, expected, how the expectation was worked out)
CASES = [
    (claim("DC-01", "MP-1009", "accident", "2026-12-10", "2026-12-10T12:00:00", "G-09",
           [("Front bumper", "plastic", 4000), ("Paint", "paint", 2000)]),
     {"status": "CUSTOMER_CONFIRMATION_PENDING", "flags": ["NCB_ADVISORY"], "estimated_payable_inr": 2500,
      "missing_documents": [], "notifications": ["ACK", "NCB_ADVISORY"]},
     "4000−50% + 2000−25% = 3500 − 1000 = 2500 < NCB 50%×7500 = 3750 → R6"),
    (claim("DC-02", "MP-1003", "accident", "2026-12-08", "2026-12-09T10:00:00", "G-04",
           [("Door", "metal", 30000), ("Window", "glass", 5000), ("Labour", "labour", 4000)]),
     {"status": "MANUAL_REVIEW", "flags": [], "estimated_payable_inr": 38000,
      "missing_documents": [], "notifications": ["ACK"]},
     "zero-dep, 0 approved claims → no depreciation: 39000 − 1000 = 38000 > 25000 → R8"),
    (claim("DC-03", "MP-1001", "glass", "2026-11-17", "2026-11-18T09:00:00", "G-01",
           [("Windscreen", "glass", 12000)], docs=["RC", "PHOTOS"]),
     {"status": "DOCS_PENDING", "flags": ["DUPLICATE_SUSPECTED"], "estimated_payable_inr": 11000,
      "missing_documents": ["REPAIR_ESTIMATE"], "notifications": ["ACK", "DOCS_MISSING"]},
     "CL-0112 (glass, 15 Nov, docs pending) is 2 days away → duplicate; estimate missing → R3"),
    (claim("DC-04", "MP-1005", "accident", "2026-12-01", "2026-12-02T10:00:00", "G-06",
           [("Bumper", "plastic", 8000)]),
     {"status": "REJECT_RECOMMENDED", "flags": ["POLICY_INACTIVE"], "estimated_payable_inr": 0,
      "missing_documents": [], "notifications": ["ACK"]},
     "policy ended 27 Nov → R1, payout 0, no rejection message sent"),
    (claim("DC-05", "MP-1010", "theft", "2026-12-05", "2026-12-05T20:00:00", "G-01", []),
     {"status": "SENIOR_REVIEW", "flags": ["HIGH_VALUE"], "estimated_payable_inr": 1599000,
      "missing_documents": [], "notifications": ["ACK"]},
     "theft = IDV 16,00,000 − 1000; payout > 1,00,000 → HIGH_VALUE; theft → R4"),
    (claim("DC-06", "MP-1008", "accident", "2026-12-06", "2026-12-07T11:00:00", "G-08",
           [("Bonnet", "metal", 20000), ("Headlamp", "glass", 6000), ("Labour", "labour", 3000)]),
     {"status": "MANUAL_REVIEW", "flags": ["ZERO_DEP_EXHAUSTED"], "estimated_payable_inr": 26000,
      "missing_documents": [], "notifications": ["ACK"]},
     "2 settled claims this policy year → zero-dep used up; car 23 months → metal 10%: 18000+6000+3000−1000 = 26000 → R8"),
    (claim("DC-07", "MP-1011", "accident", "2026-12-11", "2026-12-11T22:00:00", "G-10",
           [("Bumper", "plastic", 6000)], decl={**OK_DECL, "alcohol_involved": True}),
     {"status": "REJECT_RECOMMENDED", "flags": ["EXCLUSION"], "estimated_payable_inr": 0,
      "missing_documents": [], "notifications": ["ACK"]},
     "alcohol → R2 exclusion, payout 0"),
    (claim("DC-08", "MP-1012", "accident", "2026-10-05", "2026-10-20T10:00:00", "G-11",
           [("Bumper", "plastic", 6000), ("Labour", "labour", 1000)]),
     {"status": "MANUAL_REVIEW", "flags": ["EARLY_CLAIM", "LATE_INTIMATION"], "estimated_payable_inr": 3000,
      "missing_documents": [], "notifications": ["ACK"]},
     "4 days after start → early; reported 15 days later → late; CL-0105 is REJECTED so no duplicate → R5"),
    (claim("DC-09", "MP-1004", "accident", "2026-12-10", "2026-12-10T15:00:00", "G-05",
           [("Door", "metal", 12000), ("Paint", "paint", 4000), ("Labour", "labour", 2000)]),
     {"status": "FAST_TRACK_APPROVED", "flags": [], "estimated_payable_inr": 13000,
      "missing_documents": [], "notifications": ["ACK", "APPROVED"]},
     "car 47 months → metal 25%: 9000+3000+2000−1000 = 13000 > NCB 4000, ≤ 25000 at a network garage → R7"),
    (claim("DC-10", "MP-1009", "flood", "2026-12-05", "2026-12-06T08:00:00", "G-09",
           [("Engine", "metal", 150000)]),
     {"status": "SENIOR_REVIEW", "flags": ["TOTAL_LOSS_CANDIDATE"], "estimated_payable_inr": 89000,
      "missing_documents": [], "notifications": ["ACK"]},
     "gross 1,50,000 > 75% of IDV 1,80,000; car > 60 months → metal 40%: 90000 − 1000 = 89000 → R4"),
]


class Api:
    def __init__(self, base):
        self.base = base.rstrip("/")

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, method=method, data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                ctype = r.headers.get("content-type", "")
                return r.status, (json.loads(raw or b"{}") if "json" in ctype else raw), ctype
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), "application/json"

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body=None):
        return self.call("POST", path, body or {})


passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def same(field, got, want):
    if field in ("flags", "missing_documents"):
        return sorted(got or []) == sorted(want or [])
    if field == "estimated_payable_inr":
        return got is not None and abs(int(got) - int(want)) <= 1
    return got == want


def b64(raw):
    return base64.b64encode(raw).decode()


PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def ui_claim(policy, garage, docs, quotation=None):
    body = {"policy_no": policy, "claim_type": "accident", "incident_date": "2026-12-11", "garage_id": garage,
            "description": "demo checker (customer app)", "documents_submitted": docs, "estimate": [],
            "quote_pending": True, "driver_had_valid_licence": True, "alcohol_involved": False,
            "commercial_use": False, "cause": "collision"}
    if quotation:
        body["quotation"] = quotation
    return body


def main(base):
    api = Api(base)

    print("Part 1 — new claims, expectations worked out by hand")
    for body, want, why in CASES:
        api.post("/api/admin/reset")
        code, got, _ = api.post("/api/claims", body)
        diffs = [f"{f}: got {got.get(f)!r}, want {want[f]!r}" for f in want if not same(f, got.get(f), want[f])]
        check(f"{body['claim_id']} {want['status']:<29} ({why})", code == 201 and not diffs, f"[{code}] " + "; ".join(diffs))

    print("\nPart 2 — SLA job at now = 2026-12-12T18:00:00")
    api.post("/api/admin/reset")
    _, sla, _ = api.post("/api/admin/run-sla", {"now": "2026-12-12T18:00:00"})
    acts = {(a["claim_id"], a["action"]) for a in sla.get("actions", [])}
    check("CL-0111 docs pending 80h since last reminder → REMINDER_SENT", ("CL-0111", "REMINDER_SENT") in acts)
    check("CL-0113 3 reminders, 22 days → AUTO_CLOSED", ("CL-0113", "AUTO_CLOSED") in acts)
    check("CL-0115 manual review 57h → SLA_BREACH", ("CL-0115", "SLA_BREACH") in acts)
    check("nothing else fires (CL-0112/0114/0116 untouched)", len(acts) == 3, str(sorted(acts)))
    _, sla2, _ = api.post("/api/admin/run-sla", {"now": "2026-12-12T18:00:00"})
    check("running it again at the same now sends nothing twice", not sla2.get("actions"), str(sla2))

    print("\nPart 3 — customer-app flows (quotation instead of customer-typed prices)")
    api.post("/api/admin/reset")
    _, before, _ = api.get("/api/claims")
    code, bad, _ = api.post("/api/claims", ui_claim("MP-1004", "G-05", ["RC", "DRIVING_LICENCE", "PHOTOS"],
                            {"filename": "quote.pdf", "content_type": "application/pdf",
                             "data_base64": b64(b"just some text, not a pdf"), "issuer": "OMR Motors"}))
    _, after, _ = api.get("/api/claims")
    check("a fake PDF (text file) is refused with 400 and no claim is filed",
          code == 400 and len(after["claims"]) == len(before["claims"]), f"[{code}] {bad}")
    code, bad, _ = api.post("/api/claims", ui_claim("MP-1004", "G-05", ["RC", "DRIVING_LICENCE", "PHOTOS"],
                            {"filename": "quote.pdf", "content_type": "application/pdf", "data_base64": b64(PDF), "issuer": " "}))
    check("a quotation without the garage's name is refused", code == 400, f"[{code}] {bad}")

    code, r, _ = api.post("/api/claims", ui_claim("MP-1004", "G-05", ["RC", "DRIVING_LICENCE", "PHOTOS"],
                          {"filename": "omr-quote.pdf", "content_type": "application/pdf", "data_base64": b64(PDF), "issuer": "OMR Motors"}))
    cid = r.get("claim_id")
    check("claim with a garage PDF quotation → MANUAL_REVIEW (quotation to price), nothing missing",
          code == 201 and r["status"] == "MANUAL_REVIEW" and r["missing_documents"] == [] and r["flags"] == [], str(r))
    _, d, _ = api.get(f"/api/claims/{cid}")
    check("the quotation counts as the repair estimate", "REPAIR_ESTIMATE" in d["documents_submitted"])
    att = (d.get("attachments") or [{}])[0]
    code, raw, ctype = api.get(att.get("url", "/api/attachments/0"))
    check("the uploaded file comes back byte-for-byte as application/pdf", code == 200 and raw == PDF and ctype.startswith("application/pdf"))
    check("ops queue row says a quotation is attached",
          any(c["claim_id"] == cid and c["has_quotation"] for c in api.get("/api/claims")[1]["claims"]))

    lines = [{"item": "Door", "part_type": "metal", "amount_inr": 12000}, {"item": "Paint", "part_type": "paint", "amount_inr": 4000},
             {"item": "Labour", "part_type": "labour", "amount_inr": 2000}]
    code, _, _ = api.post(f"/api/claims/{cid}/estimate", {"surveyor": "Trisha", "estimate": lines})
    check("Trisha (health insurance only) cannot price a car claim → 403", code == 403)
    code, d, _ = api.post(f"/api/claims/{cid}/estimate", {"surveyor": "Aayush", "estimate": lines, "comment": "matches quote"})
    check("Aayush prices it (₹13,000) → engine re-runs → FAST_TRACK_APPROVED for ₹13,000",
          code == 200 and d["status"] == "FAST_TRACK_APPROVED" and d["approved_amount_inr"] == 13000, f"{d.get('status')} {d.get('engine_reason')}")
    _, n, _ = api.get(f"/api/notifications?claim_id={cid}")
    check("customer gets one ACK and one APPROVED message", sorted(x["template"] for x in n["notifications"]) == ["ACK", "APPROVED"])
    code, _, _ = api.post(f"/api/claims/{cid}/estimate", {"surveyor": "Aayush", "estimate": lines})
    check("estimate is locked once the claim is approved → 409", code == 409)

    code, r, _ = api.post("/api/claims", ui_claim("MP-1009", "G-09", ["RC", "DRIVING_LICENCE", "PHOTOS"]))
    cid2 = r.get("claim_id")
    check("'I need a garage' (no quotation yet) → DOCS_PENDING asking for the repair estimate",
          r.get("status") == "DOCS_PENDING" and r.get("missing_documents") == ["REPAIR_ESTIMATE"], str(r))
    code, d, _ = api.post(f"/api/claims/{cid2}/quotation", {"filename": "photo.png", "content_type": "image/png",
                                                           "data_base64": b64(PNG), "issuer": "Malviya Nagar Motors"})
    check("customer uploads the garage's photo quotation later → re-check → MANUAL_REVIEW to price",
          code == 200 and d["status"] == "MANUAL_REVIEW" and not d["estimate"], f"[{code}] {d.get('status')}")
    code, d, _ = api.post(f"/api/claims/{cid2}/estimate", {"surveyor": "Vaibhav", "estimate": [
        {"item": "Front bumper", "part_type": "plastic", "amount_inr": 4000}, {"item": "Paint", "part_type": "paint", "amount_inr": 2000}]})
    check("priced at ₹2,500 < ₹3,750 NCB → CUSTOMER_CONFIRMATION_PENDING with NCB_ADVISORY",
          d.get("status") == "CUSTOMER_CONFIRMATION_PENDING" and "NCB_ADVISORY" in d.get("flags", []), str(d.get("engine_reason")))
    _, n, _ = api.get(f"/api/notifications?claim_id={cid2}")
    check("the honest NCB message is queued for the customer", "NCB_ADVISORY" in [x["template"] for x in n["notifications"]])
    code, d, _ = api.post(f"/api/claims/{cid2}/customer-decision", {"decision": "proceed"})
    check("customer goes ahead → R7 (≤ ₹25,000, network garage) → FAST_TRACK_APPROVED", d.get("status") == "FAST_TRACK_APPROVED")

    code, d, _ = api.post("/api/claims/CL-0112/documents", {"documents": ["PHOTOS"]})
    check("seed CL-0112 (glass, missing photos + estimate) sends photos only → still DOCS_PENDING",
          code == 200 and d["status"] == "DOCS_PENDING", f"{d.get('status')}")
    code, d, _ = api.post("/api/claims/CL-0112/documents", {"documents": ["REPAIR_ESTIMATE"]})
    check("…then the estimate → engine re-runs: reported 25 days after the incident → R5 MANUAL_REVIEW, payout ₹11,500",
          code == 200 and d["status"] == "MANUAL_REVIEW" and d["flags"] == ["LATE_INTIMATION"]
          and "₹11,500" in d["engine_reason"], f"{d.get('status')} {d.get('engine_reason')}")

    body = claim("DC-11", "MP-1009", "accident", "2026-12-10", "2026-12-10T12:00:00", "G-09", [])
    api.post("/api/admin/reset")
    _, r, _ = api.post("/api/claims", body)
    check("API payload with an empty estimate still follows the rules verbatim (R6, no quotation hold)",
          r.get("status") == "CUSTOMER_CONFIRMATION_PENDING" and r.get("estimated_payable_inr") == 0, str(r))

    api.post("/api/admin/reset")
    _, h, _ = api.get("/api/health")
    _, t, _ = api.get("/api/db/table/attachments")
    check("reset → exactly the 13 seed claims and no uploaded files", h.get("claims") == 13 and t.get("total") == 0, f"{h} {t.get('total')}")

    print("\nPart 4 — Level 3B claims copilot (guardrails that hold without an LLM)")
    code, cfg, _ = api.get("/api/agent/config")
    tools = set(cfg.get("tools", []))
    check("copilot exposes only read tools + submit_recommendation (no tool writes claims, money or messages)",
          code == 200 and tools == {"get_claim", "get_policy", "get_policy_claims", "calculate_payout", "check_rules",
                                    "get_garage", "lookup_rule", "get_outbox", "submit_recommendation"}, str(sorted(tools)))
    code, _, _ = api.post("/api/agent/review", {"claim_id": "CL-0115", "surveyor": "Trisha"})
    check("Trisha (health only) cannot run the copilot on a car claim → 403", code == 403)
    code, _, _ = api.post("/api/agent/review", {"claim_id": "CL-0111", "surveyor": "Aayush"})
    check("copilot only reviews MANUAL_REVIEW / SENIOR_REVIEW claims (CL-0111 docs pending → 409)",
          code in (409, 503), f"[{code}]")
    code, d, _ = api.post("/api/claims/CL-0116/status", {"status": "MANUAL_REVIEW", "surveyor": "Aayush", "comment": "check"})
    code, d, _ = api.post("/api/claims/CL-0116/status", {"status": "REJECTED", "surveyor": "Aayush", "decision": 0,
                          "comment": "Theft not proven", "customer_message": "Hi Neha, we could not approve this claim yet."})
    _, n, _ = api.get("/api/notifications?claim_id=CL-0116")
    check("a person's reviewed draft message is what the customer gets (outbox)",
          n["notifications"][0]["message"] == "Hi Neha, we could not approve this claim yet.", str(n["notifications"][:1]))
    api.post("/api/admin/reset")
    if cfg.get("configured"):
        import time
        code, run, _ = api.post("/api/agent/review", {"claim_id": "CL-0115", "surveyor": "Aayush"})
        for _ in range(90):
            time.sleep(1)
            _, run, _ = api.get(f"/api/agent/runs/{run['id']}")
            if run.get("status") != "running":
                break
        _, c, _ = api.get("/api/claims/CL-0115")
        check(f"live run on {cfg.get('model')}: finishes with a draft and server checks",
              run.get("status") == "done" and run.get("recommendation") and run.get("guardrails"),
              f"{run.get('status')} {run.get('error')}")
        check("every tool call is logged, and the claim is untouched (still MANUAL_REVIEW, nothing approved)",
              run.get("tool_calls", 0) >= 2 and c["status"] == "MANUAL_REVIEW" and c["approved_amount_inr"] is None,
              f"{run.get('tool_calls')} calls, {c['status']}")
        api.post("/api/admin/reset")
    else:
        print("  (skipped live copilot run: no API key in .env)")

    print(f"\nDEMO: {passed}/{passed + failed} checks pass")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 Demo_CheckingScript.py http://localhost:8000")
    main(sys.argv[1])

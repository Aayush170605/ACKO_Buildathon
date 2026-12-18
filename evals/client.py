"""Talks to a running GlassBox API for the evaluation: logins, reset, and setting up one golden case
the way a surveyor would. Standard library only. Used by golden/label.py and run_eval.py.

Logins: the staff and seeded customers' password is EVAL_PASSWORD (default 123, the development password).
"""

import json
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
REVIEW = ("MANUAL_REVIEW", "SENIOR_REVIEW")


class ApiError(Exception):
    def __init__(self, status: int, body: dict, where: str):
        super().__init__(f"{where} answered {status}: {body.get('detail', body)}")
        self.status, self.body = status, body


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.password = os.environ.get("EVAL_PASSWORD", "123")
        self._tokens: dict[str, str] = {}
        self._customer_by_policy: dict[str, str] = {}

    # ---- plain calls
    def call(self, method: str, path: str, body=None, token: str | None = None, form: bool = False, headers=None) -> dict:
        h = dict(headers or {})
        data = None
        if body is not None:
            data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
        if token:
            h["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)  # noqa: S310 - our own API
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
                    raw = r.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                payload = e.read()
                try:
                    parsed = json.loads(payload) if payload else {}
                except json.JSONDecodeError:
                    parsed = {"detail": payload.decode(errors="replace")[:200]}
                if e.code == 503 and attempt < 4:  # database restarting: wait and try again
                    time.sleep(2)
                    continue
                raise ApiError(e.code, parsed, f"{method} {path}") from None
            except (urllib.error.URLError, TimeoutError):
                if attempt == 4:
                    raise
                time.sleep(2)
        raise RuntimeError("unreachable")

    def staff(self, username: str = "aayush") -> str:
        if username not in self._tokens:
            self._tokens[username] = self.call("POST", "/api/auth/login", {"username": username, "password": self.password}, form=True)[
                "access_token"
            ]
        return self._tokens[username]

    def customer(self, policy_no: str) -> str:
        """The seeded customer who owns this policy (backend/data/customers.json), password as for staff in dev."""
        if not self._customer_by_policy:
            data = json.loads((ROOT / "backend/data/customers.json").read_text())
            for c in data["customers"] if isinstance(data, dict) else data:
                for p in c["policies"]:
                    self._customer_by_policy[p] = c["email"]
        email = self._customer_by_policy[policy_no]
        key = f"customer:{email}"
        if key not in self._tokens:
            self._tokens[key] = self.call("POST", "/api/auth/customer", {"email": email, "password": self.password})["access_token"]
        return self._tokens[key]

    def forget_logins(self) -> None:
        """Tokens last 30 minutes; a long run logs in again now and then."""
        self._tokens.clear()

    def reset(self) -> None:
        self.call("POST", "/api/admin/reset", {}, self.staff())

    def claim(self, claim_id: str) -> dict:
        return self.call("GET", f"/api/claims/{claim_id}", token=self.staff())

    def payout(self, claim: dict) -> int:
        """What the copilot's calculate_payout tool returns as payable_inr: the same calculator."""
        body = {k: claim[k] for k in ("policy_no", "claim_type", "incident_date", "estimate")} | {"claim_id": claim["claim_id"]}
        return self.call("POST", "/api/payout-preview", body, self.staff())["payable_inr"]

    # ---- one golden case, from filing to "ready for the copilot"
    def set_up(self, case: dict) -> dict:
        """Files the case, prices it, gives the customer's choice, and moves it into review (D8).
        Returns what happened at each step, for the label check."""
        ops = self.staff()
        claim = case["claim"]
        filed = self.call("POST", "/api/claims", claim, ops)
        steps = {"filed": filed["status"], "first_reason": self.claim(claim["claim_id"])["engine_reason"]}
        cid = claim["claim_id"]
        if case.get("pricing"):
            self.call(
                "POST",
                f"/api/claims/{cid}/estimate",
                {"estimate": case["pricing"], "comment": "Priced from the garage's quotation (evaluation)."},
                ops,
            )
        if case.get("customer_decision"):
            c = self.claim(cid)
            if c["status"] == "CUSTOMER_CONFIRMATION_PENDING":
                self.call("POST", f"/api/claims/{cid}/customer-decision", {"decision": case["customer_decision"]}, self.customer(claim["policy_no"]))
        c = self.claim(cid)
        steps["engine_status"], steps["engine_reason"] = c["status"], c["engine_reason"]
        if c["status"] not in REVIEW:  # D8: a surveyor puts it into review so the copilot may look at it
            self.call(
                "POST", f"/api/claims/{cid}/status", {"status": "MANUAL_REVIEW", "comment": "Moved to review for the copilot evaluation (D8)."}, ops
            )
            c = self.claim(cid)
        steps["review_status"] = c["status"]
        steps["claim"] = c
        return steps

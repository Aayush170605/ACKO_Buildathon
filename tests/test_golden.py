"""The golden set (CP-22) and the evaluation's scoring (CP-23), without a model.

The label check of evals/golden/label.py runs here on every case, inside the test app, so a change to the
rules engine that would make a label wrong fails CI. No Groq call anywhere in this file.
"""

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals"))
sys.path.insert(0, str(ROOT / "evals" / "golden"))

import client  # noqa: E402
import label  # noqa: E402
import run_eval  # noqa: E402

from backend import auth  # noqa: E402
from tests.conftest import ROLES, customer_token  # noqa: E402

ROLES_BY_NAME = {name: role for role, name in ROLES.items()}
CASES = [json.loads(x) for x in (ROOT / "evals/golden/claims.jsonl").read_text().splitlines()]


class InProcess(client.Api):
    """evals/client.py, but through the test app instead of HTTP."""

    def __init__(self, test_client):
        super().__init__("http://test")
        self.http = test_client

    def staff(self, username="aayush"):
        return auth.make_token(username, ROLES_BY_NAME[username])

    def customer(self, policy_no):
        return customer_token(policy_no)

    def call(self, method, path, body=None, token=None, form=False, headers=None):
        h = dict(headers or {})
        if token:
            h["Authorization"] = f"Bearer {token}"
        kw = {"data": body} if form else {"json": body}
        r = self.http.request(method, path, headers=h, **(kw if body is not None else {}))
        if r.status_code >= 400:
            raise client.ApiError(r.status_code, r.json(), f"{method} {path}")
        return r.json() if r.content else {}


def test_sixty_cases_twenty_dev_forty_test_and_no_kit_claim_copied():
    assert len(CASES) == 60 and len({c["case_id"] for c in CASES}) == 60
    assert sum(c["split"] == "dev" for c in CASES) == 20
    kit = json.loads((ROOT / "backend/data/seed_claims.json").read_text())["claims"]
    kit += json.loads((ROOT / "backend/data/practice_claims.json").read_text())["claims"]
    kit_text = {(k.get("description") or "").strip().lower() for k in kit}
    assert not any(c["claim"]["description"].strip().lower() in kit_text for c in CASES)
    assert {c["claim"]["policy_no"] for c in CASES} == {f"MP-{n}" for n in range(1001, 1013)}  # all 12 policies


def test_every_decision_and_the_hard_cases_are_covered():
    decisions = {c["expected"]["decision"] for c in CASES}
    assert decisions == set(run_eval.DECISIONS)
    tags = {t for c in CASES for t in c["tags"]}
    for hard in (
        "duplicate",
        "early_claim",
        "late_intimation",
        "theft",
        "total_loss",
        "high_value",
        "zero_dep_exhausted",
        "inactive_policy",
        "exclusion",
        "missing_documents",
        "ncb_advice",
        "quote_pending",
    ):
        assert hard in tags, hard


def test_people_labelled_only_the_r5_cases_and_said_why():
    for c in CASES:
        if c["expected"]["source"] == "human":
            assert c["rule"] == "R5" and c["note"], c["case_id"]
        else:
            assert c["rule"] != "R5", c["case_id"]


def test_the_ci_cases_are_twenty_fixed_test_cases():
    ci = run_eval.load_cases("ci")
    assert len(ci) == 20 and {c["split"] for c in ci} == {"test"}


@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_the_engine_agrees_with_the_label(client, case):  # noqa: F811 - the test app fixture
    api = InProcess(client)
    exp, problems = label.label(api, case)
    assert not problems, problems
    assert (exp["decision"], exp["amount_inr"]) == (case["expected"]["decision"], case["expected"]["amount_inr"])


# ---- scoring, with made-up runs

APPROVE_CASE = next(c for c in CASES if c["case_id"] == "EV-029")


def run(decision="APPROVE", amount=None, status="done", error=None, checks=None, steps=None):
    amount = APPROVE_CASE["expected"]["amount_inr"] if amount is None and decision == "APPROVE" else amount
    return {
        "id": 7,
        "status": status,
        "error": error,
        "model": "m",
        "prompt_hash": "abc",
        "temperature": 0.1,
        "tokens": 1000,
        "prompt_tokens": 900,
        "completion_tokens": 100,
        "tool_calls": 4,
        "_seconds": 30.0,
        "recommendation": {"decision": decision, "amount_inr": amount, "reasons": [{"clause": "R7"}], "confidence": "high"}
        if status == "done"
        else None,
        "guardrails": checks if checks is not None else [{"ok": True, "check": "x"}],
        "steps": steps if steps is not None else [{"kind": "guardrails", "result": [{"ok": True, "check": "x"}]}],
    }


def test_a_right_answer_scores_on_every_measure():
    r = run_eval.score(APPROVE_CASE, run())
    assert r["status"] == "scored" and r["decision_ok"] and r["amount_ok"] and r["cite_ok"] and r["first_draft_checks_ok"] and r["final_checks_ok"]


def test_a_wrong_amount_or_decision_is_counted():
    assert run_eval.score(APPROVE_CASE, run(amount=1))["amount_ok"] is False
    wrong = run_eval.score(APPROVE_CASE, run(decision="REJECT"))
    assert not wrong["decision_ok"] and wrong["amount_ok"] is False


def test_a_daily_limit_or_outage_is_not_run_but_a_stalled_model_is_wrong():
    limit = run_eval.score(APPROVE_CASE, run(status="error", error="Groq's daily token limit for this key is used up. Try again later."))
    assert limit["status"] == "not_run"
    stalled = run_eval.score(APPROVE_CASE, run(status="error", error="The copilot stopped without handing in a suggestion."))
    assert stalled["status"] == "scored" and not stalled["decision_ok"] and stalled["predicted"] is None


def test_a_draft_sent_back_counts_against_the_first_draft_and_tool_refusals_separately():
    refused = {
        "kind": "guardrails",
        "result": [{"ok": False, "check": "Required investigation done before drafting", "detail": "missing: calculate_payout"}],
    }
    sent_back = {"kind": "guardrails", "result": [{"ok": False, "check": "Amount"}]}
    passed = {"kind": "guardrails", "result": [{"ok": True, "check": "Amount"}]}
    r = run_eval.score(APPROVE_CASE, run(steps=[refused, sent_back, passed]))
    assert r["required_tools_refusals"] == 1 and r["retries"] == 1 and not r["first_draft_checks_ok"] and r["final_checks_ok"]
    only_refused = run_eval.score(APPROVE_CASE, run(steps=[refused, passed]))
    assert only_refused["first_draft_checks_ok"]  # refused for missing tools is not a failed draft


def test_the_summary_leaves_not_run_cases_out_of_every_percentage():
    rows = [
        run_eval.score(APPROVE_CASE, run()),
        run_eval.score(APPROVE_CASE, run(decision="REJECT")),
        run_eval.score(APPROVE_CASE, run(status="error", error="The copilot can't reach its model right now (timeout).")),
    ]
    s = run_eval.summarise(rows, "x", 4)
    assert (s["n_scored"], s["n_not_run"], s["n_missing"]) == (2, 1, 1)
    assert s["decision_agreement_pct"] == 50.0 and s["confusion"]["APPROVE"]["REJECT"] == 1
    assert "| Decision agreement | 50.0% |" in run_eval.markdown(s)


# ---- the gate (CP-24)

import gate  # noqa: E402

BASE = {"decision_agreement_pct": 85.0}


def ci_run(agreement, final=100.0, scored=20, subset="ci"):
    return {
        "subset": subset,
        "cases_in_subset": 20,
        "n_scored": scored,
        "n_not_run": 20 - scored,
        "decision_agreement_pct": agreement,
        "final_checks_pass_pct": final,
    }


def test_the_gate_allows_one_more_wrong_case_and_fails_on_two():
    assert gate.judge(ci_run(85.0), BASE) == []
    assert gate.judge(ci_run(80.0), BASE) == []  # one more wrong case: 5 points
    assert any("more than 5 points" in p for p in gate.judge(ci_run(75.0), BASE))  # two more: fails


def test_the_gate_needs_every_final_draft_checked_and_every_case_run():
    assert any("must be 100%" in p for p in gate.judge(ci_run(90.0, final=95.0), BASE))
    assert any("run the gate again" in p for p in gate.judge(ci_run(90.0, scored=18), BASE))
    assert any("compares the 20 CI cases" in p for p in gate.judge(ci_run(90.0, subset="test"), BASE))

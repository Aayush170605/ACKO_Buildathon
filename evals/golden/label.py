"""Labels the golden set from the rules engine, or checks the labels (CP-22).

  python evals/golden/label.py http://127.0.0.1:8000           # fill in the engine's labels
  python evals/golden/label.py http://127.0.0.1:8000 --check   # change nothing; fail on any disagreement

Every case is filed on a freshly reset database (POST /api/admin/reset, so this needs the ops lead's
login and resets the database it points at). The case is priced, the customer's choice given and the
claim moved into review exactly as the evaluation does. Then:

  rule the engine applied        expected decision        amount
  R1, R2                         REJECT                   none
  R3                             REQUEST_DOCUMENTS        none
  R4                             ESCALATE_SENIOR          none
  R7, R8 (priced)                APPROVE                  payable_inr from the payout calculator
  waiting for prices             NEED_HUMAN_JUDGEMENT     none
  R5                             a person decides: the label written in build.py, with its reason

A case also fails the check when the engine's rule is not the one the case was built for (`rule`).
The labels are never produced by the model being evaluated.
"""

import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

from client import Api  # noqa: E402

FILE = HERE / "claims.jsonl"
BY_RULE = {
    "R1": ("REJECT", ["R1", "M-7"]),
    "R2": ("REJECT", ["R2", "M-6"]),
    "R3": ("REQUEST_DOCUMENTS", ["R3", "B1"]),
    "R4": ("ESCALATE_SENIOR", ["R4"]),
    "R7": ("APPROVE", ["R7", "PAYOUT"]),
    "R8": ("APPROVE", ["R8", "PAYOUT"]),
    "hold": ("NEED_HUMAN_JUDGEMENT", ["R8", "PAYOUT", "B1"]),
}


def rule_of(reason: str) -> str:
    if reason.startswith("Waiting for prices"):
        return "hold"
    m = re.match(r"(R\d)", reason or "")
    return m.group(1) if m else "?"


def label(api: Api, case: dict) -> tuple[dict, list[str]]:
    """The engine's label for one case, and the problems found."""
    api.reset()
    s = api.set_up(case)
    problems = []
    first, final = rule_of(s["first_reason"]), rule_of(s["engine_reason"])
    built_for = case["rule"]
    seen = first if built_for == "R6" else final
    if seen != built_for:
        problems.append(f"built for {built_for}, the engine applied {seen} ({s['engine_reason'][:90]})")
    if built_for == "R6" and final not in ("R7", "R8"):
        problems.append(f"after the customer's yes the engine should go on to R7/R8, it gave {final}")
    if s["review_status"] not in ("MANUAL_REVIEW", "SENIOR_REVIEW"):
        problems.append(f"not in review for the copilot: {s['review_status']}")
    payout = api.payout(s["claim"])
    if case.get("expected", {}).get("source") == "human":
        exp = dict(case["expected"])
        if final != "R5":
            problems.append(f"a person's label needs an R5 case, the engine applied {final}")
        if exp["decision"] == "APPROVE":
            exp["amount_inr"] = payout
        exp["engine"] = {"rule": final, "reason": s["engine_reason"], "payable_inr": payout}
        return exp, problems
    decision, cite = BY_RULE.get(final, ("?", []))
    if decision == "?":
        problems.append(f"no label rule for {final}")
    return {
        "decision": decision,
        "amount_inr": payout if decision == "APPROVE" else None,
        "must_cite": cite,
        "source": "engine",
        "engine": {"rule": final, "reason": s["engine_reason"], "payable_inr": payout},
    }, problems


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    check = "--check" in sys.argv
    if not args:
        sys.exit(__doc__)
    api = Api(args[0])
    cases = [json.loads(x) for x in FILE.read_text().splitlines()]
    bad = 0
    for i, case in enumerate(cases, 1):
        if i % 20 == 0:
            api.forget_logins()
        exp, problems = label(api, case)
        old = case.get("expected")
        if check and old:
            for k in ("decision", "amount_inr"):
                if old.get(k) != exp.get(k):
                    problems.append(f"label says {k}={old.get(k)}, the engine now gives {exp.get(k)}")
        if not check:
            case["expected"] = exp
        mark = "ok " if not problems else "BAD"
        bad += bool(problems)
        print(f"{mark} {case['case_id']} {case['split']:<4} {exp['decision']:<21} {exp['amount_inr'] or '':>7}  {'; '.join(problems)}")
    api.reset()
    if not check:
        FILE.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases))
    counts: dict[str, int] = {}
    for c in cases:
        d = (c.get("expected") or {}).get("decision", "?")
        counts[d] = counts.get(d, 0) + 1
    print(f"\n{len(cases)} cases, {bad} with problems. Decisions: {counts}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

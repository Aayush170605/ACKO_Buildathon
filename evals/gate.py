"""The eval gate (CP-24): compares a run of the 20 CI cases with evals/baseline.json.

  python evals/gate.py evals/results/<run>-summary.json

Fails (exit 1) when:
  - decision agreement fell more than 5 points below the baseline. One case is 5 points of 20, so one
    more wrong case passes and two more fail;
  - any final draft failed the server checks (final checks must stay at 100%);
  - not all 20 cases could be scored (a rate limit or outage leaves the gate unable to judge: run it again).

evals/baseline.json changes only in a commit that says why (a better prompt, a new model).
"""

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).parent
BASELINE = HERE / "baseline.json"
MAX_DROP = 5.0


def judge(run: dict, base: dict) -> list[str]:
    problems = []
    if run.get("subset") != "ci":
        problems.append(f"this is a run of '{run.get('subset')}', the gate compares the 20 CI cases")
    if run["n_scored"] < run["cases_in_subset"]:
        problems.append(f"only {run['n_scored']} of {run['cases_in_subset']} cases could be scored ({run['n_not_run']} not run): run the gate again")
    agreement, floor = run.get("decision_agreement_pct") or 0.0, base["decision_agreement_pct"] - MAX_DROP
    if agreement < floor:
        problems.append(f"decision agreement {agreement}% is more than {MAX_DROP:g} points below the baseline {base['decision_agreement_pct']}%")
    if (run.get("final_checks_pass_pct") or 0.0) < 100.0:
        problems.append(f"final drafts passing the server checks: {run.get('final_checks_pass_pct')}%, must be 100%")
    return problems


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    run = json.loads(pathlib.Path(sys.argv[1]).read_text())
    if not BASELINE.exists():
        sys.exit("No evals/baseline.json yet: it is made from the first complete run of the 20 CI cases (see docs/EVALS.md).")
    base = json.loads(BASELINE.read_text())
    problems = judge(run, base)
    print(
        f"Baseline {base['decision_agreement_pct']}% (prompt {', '.join(base.get('prompt_hash', []))}); this run {run.get('decision_agreement_pct')}% on {run['n_scored']} cases."
    )
    for p in problems:
        print("FAIL:", p)
    print("Gate passed." if not problems else "Gate failed.")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()

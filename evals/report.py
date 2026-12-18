"""Writes docs/EVALS.md from the result files, so every number on that page comes from evals/results/.

  python evals/report.py evals/results/<run>.jsonl [more runs]

The summary of each run is re-computed from its .jsonl (the per-case rows), and the -summary.json next to
it is written again, so the two always match.
"""

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

import run_eval  # noqa: E402

DOC = HERE.parent / "docs" / "EVALS.md"
NOTES = "<!-- notes: written by a person, kept by report.py -->"


def load(path: pathlib.Path) -> tuple[list[dict], dict]:
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    subset = path.stem.rsplit("-", 1)[-1]
    cases = run_eval.load_cases(subset) if subset in ("dev", "test", "all", "ci") else rows
    s = run_eval.summarise(rows, subset, len(cases))
    s["results_file"] = path.name
    path.with_name(path.stem + "-summary.json").write_text(json.dumps(s, indent=2, ensure_ascii=False) + "\n")
    return rows, s


def case_table(rows: list[dict]) -> str:
    out = [
        "| Case | Split | Expected | Copilot | Amount expected / given | Final checks | Tool calls | Seconds | Tokens | Note |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(rows, key=lambda x: x["case_id"]):
        if r["status"] == "not_run":
            out.append(f"| {r['case_id']} | {r['split']} | {r['expected']} | not run | | | | | | {r['error'] or ''} |")
            continue
        amount = f"{r['expected_amount']} / {r['predicted_amount']}" if r["expected_amount"] is not None else ""
        mark = "" if r["decision_ok"] else " ✗"
        out.append(
            f"| {r['case_id']} | {r['split']} | {r['expected']} | {(r['predicted'] or 'no draft')}{mark} | {amount} | "
            f"{'pass' if r['final_checks_ok'] else 'fail'} | {r['tool_calls']} | {r['seconds']} | {r['tokens']} | {(r['error'] or '')[:80]} |"
        )
    return "\n".join(out)


def main() -> None:
    paths = [pathlib.Path(p) for p in sys.argv[1:]]
    if not paths:
        sys.exit(__doc__)
    parts = []
    for path in paths:
        rows, s = load(path)
        parts.append((path, rows, s))
    head = parts[0][2]
    doc = [
        "# Copilot evaluation (CP-23)",
        "",
        "How often the claims copilot recommends what a careful reviewer would, on the 60-case golden set",
        "([evals/golden/README.md](../evals/golden/README.md) explains the cases and where each right answer",
        "comes from). Every number here is computed from the per-case rows in `evals/results/`; this page is",
        "written by `python evals/report.py <results>.jsonl`, so it can't drift from them.",
        "",
        f"Model `{head['model']}`, temperature {head['temperature']}, instructions version {', '.join(head['prompt_hash'])}",
        "(a hash of the copilot's instruction template, recorded on every run).",
        "",
    ]
    for path, rows, s in parts:
        complete = s["n_missing"] == 0 and s["n_not_run"] == 0
        doc += [
            f"## {s['subset']} cases: `{path.name}`",
            "",
            f"**N = {s['n_scored']}** scored of {s['cases_in_subset']}"
            + (
                "."
                if complete
                else f" — {s['n_not_run']} not run (the model could not be reached or the daily limit ran out) and {s['n_missing']} not tried yet. The run is resumable: `python evals/run_eval.py --subset {s['subset']} --resume {path}`."
            ),
            "",
            run_eval.markdown(s),
            "",
            "<details><summary>Every case</summary>",
            "",
            case_table(rows),
            "",
            "</details>",
            "",
        ]
    doc += [
        "## How to read it",
        "",
        "- **Decision agreement**: the copilot's decision equals the label. Not-run cases are left out of every percentage, and N says how many were scored.",
        "- **Amount exactly right**: on cases whose label is an approval, the copilot's amount equals the payout calculator's to the rupee (a wrong decision counts as a wrong amount).",
        "- **First draft passed the checks**: the server's checks on the first draft it handed in. A draft refused only because the required tools (claim, rules, payout) weren't called yet is counted on its own line, not as a failed draft.",
        "- **Final draft passed the checks**: after its one chance to fix what the server sent back. Runs that ended without any draft count as failed here.",
        "- **Runs that ended without a draft**: the model answered in plain text twice instead of handing in a recommendation; the loop nudges once and then stops. These are scored as wrong.",
        "- **Seconds per review** include the waits for Groq's free tier (8,000 tokens a minute), which are most of the time.",
        "",
        "## What is not measured",
        "",
        "- Photos and quotation images: the copilot can't see them, and the golden set doesn't pretend it can.",
        "- The quality of the customer message beyond the server's checks (no rule codes, right amount, no placeholders).",
        "- Other models. The numbers are for one model and one version of the instructions.",
        "",
        "## Run it",
        "",
        "```bash",
        "python evals/run_eval.py --base http://127.0.0.1:8000 --subset test",
        "```",
        "It resets the database it points at, so use a test stack. Then `python evals/report.py <the .jsonl>` rewrites this page.",
        "",
    ]
    notes = DOC.read_text().split(NOTES, 1)[1] if DOC.exists() and NOTES in DOC.read_text() else "\n"
    DOC.write_text("\n".join(doc) + "\n" + NOTES + notes)
    print(f"wrote {DOC.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main()

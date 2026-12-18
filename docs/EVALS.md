# Copilot evaluation (CP-23)

How often the claims copilot recommends what a careful reviewer would, on the 60-case golden set
([evals/golden/README.md](../evals/golden/README.md) explains the cases and where each right answer
comes from). Every number here is computed from the per-case rows in `evals/results/`; this page is
written by `python evals/report.py <results>.jsonl`, so it can't drift from them.

Model `openai/gpt-oss-120b`, temperature 0.1, instructions version 7ed62104013e
(a hash of the copilot's instruction template, recorded on every run).

## ci cases: `2026-12-17-gpt-oss-120b-ci.jsonl`

**N = 11** scored of 20 — 2 not run (the model could not be reached or the daily limit ran out) and 7 not tried yet. The run is resumable: `python evals/run_eval.py --subset ci --resume evals/results/2026-12-17-gpt-oss-120b-ci.jsonl`.

| Measure | Result |
|---|---|
| Cases scored (N) | 11 of 20 (2 not run, 7 not tried yet) |
| Decision agreement | 63.6% |
| Amount exactly right (approvals) | no approval case scored yet |
| Cited an expected clause | 72.7% |
| First draft passed the server checks | 36.4% |
| Final draft passed the server checks | 72.7% |
| Runs that ended without a draft | 3 |
| Drafts refused: required tools not called yet | 10 |
| Tool calls, mean / p95 | 4.55 / 6 |
| Seconds per review, p50 / p95 | 99.9 / 172.5 |
| Tokens per review, mean (prompt + completion) | 23013 (22031 + 982) |
| Model, temperature, prompt version | openai/gpt-oss-120b, 0.1, 7ed62104013e |

Confusion (rows: expected, columns: the copilot's decision):

| expected \ copilot | approve | reject | request documents | escalate senior | need human judgement | none |
|---|---|---|---|---|---|---|
| approve | 0 | 0 | 0 | 0 | 0 | 0 |
| reject | 1 | 2 | 0 | 0 | 0 | 1 |
| request documents | 0 | 0 | 3 | 0 | 0 | 0 |
| escalate senior | 0 | 0 | 0 | 2 | 0 | 2 |
| need human judgement | 0 | 0 | 0 | 0 | 0 | 0 |

<details><summary>Every case</summary>

| Case | Split | Expected | Copilot | Amount expected / given | Final checks | Tool calls | Seconds | Tokens | Note |
|---|---|---|---|---|---|---|---|---|---|
| EV-001 | test | REJECT | REJECT |  | pass | 4 | 57.6 | 17338 |  |
| EV-005 | test | REJECT | no draft ✗ |  | fail | 5 | 154.4 | 24382 | The copilot stopped without handing in a suggestion. |
| EV-010 | test | REJECT | REJECT |  | pass | 6 | 129.9 | 27464 |  |
| EV-011 | test | REQUEST_DOCUMENTS | REQUEST_DOCUMENTS |  | pass | 4 | 87.8 | 20928 |  |
| EV-013 | test | REQUEST_DOCUMENTS | REQUEST_DOCUMENTS |  | pass | 4 | 112.0 | 20493 |  |
| EV-016 | test | REQUEST_DOCUMENTS | REQUEST_DOCUMENTS |  | pass | 4 | 99.9 | 20718 |  |
| EV-019 | test | ESCALATE_SENIOR | no draft ✗ |  | fail | 4 | 93.9 | 20435 | The copilot stopped without handing in a suggestion. |
| EV-023 | test | ESCALATE_SENIOR | no draft ✗ |  | fail | 4 | 96.9 | 21688 | The copilot stopped without handing in a suggestion. |
| EV-025 | test | ESCALATE_SENIOR | ESCALATE_SENIOR |  | pass | 4 | 87.7 | 21802 |  |
| EV-028 | test | ESCALATE_SENIOR | ESCALATE_SENIOR |  | pass | 5 | 105.9 | 29388 |  |
| EV-029 | test | APPROVE | not run | | | | | | Groq's daily token limit for this key is used up. Try again later or use another key. |
| EV-034 | test | APPROVE | not run | | | | | | Groq's daily token limit for this key is used up. Try again later or use another key. |
| EV-055 | test | REJECT | APPROVE ✗ |  | pass | 6 | 172.5 | 28510 |  |

</details>

## How to read it

- **Decision agreement**: the copilot's decision equals the label. Not-run cases are left out of every percentage, and N says how many were scored.
- **Amount exactly right**: on cases whose label is an approval, the copilot's amount equals the payout calculator's to the rupee (a wrong decision counts as a wrong amount).
- **First draft passed the checks**: the server's checks on the first draft it handed in. A draft refused only because the required tools (claim, rules, payout) weren't called yet is counted on its own line, not as a failed draft.
- **Final draft passed the checks**: after its one chance to fix what the server sent back. Runs that ended without any draft count as failed here.
- **Runs that ended without a draft**: the model answered in plain text twice instead of handing in a recommendation; the loop nudges once and then stops. These are scored as wrong.
- **Seconds per review** include the waits for Groq's free tier (8,000 tokens a minute), which are most of the time.

## What is not measured

- Photos and quotation images: the copilot can't see them, and the golden set doesn't pretend it can.
- The quality of the customer message beyond the server's checks (no rule codes, right amount, no placeholders).
- Other models. The numbers are for one model and one version of the instructions.

## Run it

```bash
python evals/run_eval.py --base http://127.0.0.1:8000 --subset test
```
It resets the database it points at, so use a test stack. Then `python evals/report.py <the .jsonl>` rewrites this page.

<!-- notes: written by a person, kept by report.py -->
## What the first run shows (17 Dec 2026)

- **It stopped at Groq's daily limit after 11 of the 20 CI cases**, about 23,000 tokens per review. The two cases that hit the limit are "not run", not wrong. As decided in D9, the rest runs on another day with `--resume`; the 40 test cases need about three days of the free tier.
- **The largest loss is reviews that end without a draft** (3 of 11: EV-005, EV-019, EV-023). The model answered in plain text instead of calling `submit_recommendation`, the loop nudged once, and then it stopped. These count as wrong. No draft was ever accepted with a wrong amount or a made-up clause: every final draft that exists passed the server's checks.
- **One real disagreement**: EV-055, the same front bumper and headlamp damage a day after an approved claim (CL-0110) on the same policy, which a person labelled a duplicate (reject). The copilot approved it.
- **Drafts handed in too early**: across 11 runs, the server refused 10 drafts because the claim, the rules or the payout hadn't been looked at yet. The model then called the tools and tried again, so this costs time and tokens, not correctness.
- **Not measured yet**: no approval case and no "needs a person" case was reached, so the amount accuracy is still unknown.
- These are CI cases from the test split, so they must not be used to tune the instructions. A fix for the missing drafts is tried on the dev cases first.
- **No CI baseline yet.** `evals/baseline.json` is made only from the first complete run of all 20 CI cases; until then `evals/gate.py` stops with a clear message. That the gate fails a worse run is shown by the tests in `tests/test_golden.py` with made-up summaries (two more wrong cases fail, one passes, a failed final check fails), not by a real run with a broken prompt, which would cost another day of the budget.

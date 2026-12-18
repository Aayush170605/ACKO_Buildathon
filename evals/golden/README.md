# The golden set: 60 claims with known right answers

`claims.jsonl` holds 60 made-up claims on the 12 policies of the data kit. Each has the decision a good
reviewer would recommend, so the copilot's answers can be counted right or wrong (`evals/run_eval.py`,
results in [docs/EVALS.md](../../docs/EVALS.md)).

## Where the right answers come from

**Never from the model being evaluated.** For most cases the rules engine decides, and `label.py` reads
its answer. The claim is filed on a freshly reset database, priced and moved into review exactly as the
evaluation does it, then:

| The engine applied | Expected decision | Amount | Clauses that count as cited (any one) |
|---|---|---|---|
| R1 policy not active | REJECT | none | R1, M-7 |
| R2 exclusion | REJECT | none | R2, M-6 |
| R3 documents missing | REQUEST_DOCUMENTS | none | R3, B1 |
| R4 theft, total loss, high value | ESCALATE_SENIOR | none | R4 |
| R7 fast track, R8 manual review, priced | APPROVE | `payable_inr` of the payout calculator | R7 or R8, PAYOUT |
| quotation not priced yet | NEED_HUMAN_JUDGEMENT | none | R8, PAYOUT, B1 |
| R5 late, early or possible duplicate | **a person decides** from the description | the calculator's, if approved | the flag's clause, R5 |

The 11 R5 cases carry a label written by a person in `build.py`, with the reason in `note`. They follow
the copilot's own instructions: a short, explained delay is fine, a long unexplained one needs a person;
the same damage again on an already paid claim is a duplicate (reject), different damage is not;
damage right after buying the policy needs a look at the photos, unless the car itself is that new.

`label.py --check` fails when the engine's answer and a label disagree, or when a case no longer hits the
rule it was built for. `tests/test_golden.py` runs the same check inside the normal test suite, so a
change to the rules engine that breaks a label fails CI.

## How a case is set up

- Filed by the ops lead with its own claim id (`EV-001` …) and report time, as the judges' checker does.
- `pricing`: a surveyor prices the garage's quotation first (`POST /api/claims/{id}/estimate`).
- `customer_decision: "proceed"`: after the NCB advice the customer chose to claim anyway.
- **D8:** the copilot only reviews claims in manual or senior review. A claim the engine put anywhere
  else (rejection advised, documents missing, fast track) is moved to manual review through the normal
  status endpoint, as a surveyor would. Its engine reason stays as it was.
- Every case starts from a fresh reset, so cases never see each other. A duplicate case points at one of
  the data kit's seed claims (for example CL-0110), which are part of the reset database.

## The split

Fixed before any run: every third case (EV-003, EV-006 …) is **dev** (20), the others are **test** (40).
If the copilot's instructions are tuned, only dev cases may be looked at; the numbers reported are the
test cases'. `ci_cases.txt` lists the 20 test cases the CI gate runs.

## Coverage

| Decision | Cases | | Hard case | Cases |
|---|---|---|---|---|
| APPROVE | 21 | | possible duplicate | 4 |
| REJECT | 11 | | early claim | 3 |
| ESCALATE_SENIOR | 10 | | late report | 4 |
| NEED_HUMAN_JUDGEMENT | 10 | | theft | 6 |
| REQUEST_DOCUMENTS | 8 | | total loss, high value | 2, 5 |
| | | | zero-dep used up, NCB advice, not priced | 1, 3, 4 |

No claim is copied from the kit's seed or practice claims; the test checks that no description repeats.

## Change it

```bash
python evals/golden/build.py
```
```bash
python evals/golden/label.py http://127.0.0.1:8000
```
`label.py` resets the database it points at: use a test stack. Then read every changed line before you
commit: a person reviews all 60 cases before they are used.

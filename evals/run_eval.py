"""Runs the copilot on the golden set and scores it (CP-23).

  python evals/run_eval.py --base http://127.0.0.1:8000 --subset test
  python evals/run_eval.py --base http://127.0.0.1:8000 --subset ci --resume evals/results/<file>.jsonl

--subset: test (40, the cases we report), dev (20, the only ones to look at while changing the prompt),
ci (the 20 fixed cases of the CI gate, from the test split), all (60), or a list such as EV-001,EV-019.

For every case: reset the database, file the claim, price it, give the customer's choice, move it into
review (D8), start a copilot review through the API and the queue, and wait for the worker to finish.
One review at a time; the copilot's own pacing waits out Groq's per-minute limit. A case that could not
run (daily limit, model unreachable, worker gone) is recorded as "not run" and never scored as wrong.
Run the same command with --resume to continue a file: cases already in it are skipped.

This resets the database it points at. Point it at a test stack, never at data you want to keep.
Needs a Groq key in that API's environment. Nothing here prints the key or the prompt.
"""

import argparse
import datetime as dt
import json
import pathlib
import statistics
import sys
import time

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

from client import Api, ApiError  # noqa: E402

GOLDEN = HERE / "golden" / "claims.jsonl"
CI_CASES = HERE / "golden" / "ci_cases.txt"
DECISIONS = ["APPROVE", "REJECT", "REQUEST_DOCUMENTS", "ESCALATE_SENIOR", "NEED_HUMAN_JUDGEMENT"]
WAIT_LIMIT = 20 * 60  # a review normally takes 1–3 minutes on the free tier
# errors that say nothing about the copilot's judgement: the case is "not run"
NOT_RUN = (
    "daily token limit",
    "can't reach its model",
    "refused the API key",
    "The model answered HTTP 5",
    "worker stopped",
    "backend restarted",
    "no worker",
)


def load_cases(subset: str) -> list[dict]:
    cases = [json.loads(x) for x in GOLDEN.read_text().splitlines()]
    if subset == "all":
        return cases
    if subset in ("dev", "test"):
        return [c for c in cases if c["split"] == subset]
    if subset == "ci":
        wanted = [x.split("#")[0].strip() for x in CI_CASES.read_text().splitlines() if x.split("#")[0].strip()]
    else:
        wanted = [x.strip() for x in subset.split(",")]
    by_id = {c["case_id"]: c for c in cases}
    return [by_id[w] for w in wanted]


def review(api: Api, case: dict) -> dict:
    """Set the case up, run one copilot review, and return what it did."""
    api.reset()
    api.set_up(case)
    cid = case["claim"]["claim_id"]
    t0 = time.time()
    run = api.call("POST", "/api/agent/review", {"claim_id": cid}, api.staff("aarushi"), headers={"Idempotency-Key": f"eval-{cid}-{int(t0)}"})
    while run["status"] == "running" and time.time() - t0 < WAIT_LIMIT:
        time.sleep(3)
        run = api.call("GET", f"/api/agent/runs/{run['id']}", token=api.staff("aarushi"))
    run["_seconds"] = round(time.time() - t0, 1)
    return run


def score(case: dict, run: dict) -> dict:
    exp = case["expected"]
    rec = run.get("recommendation") or {}
    steps = run.get("steps") or []
    checks = [s for s in steps if s["kind"] == "guardrails"]
    refused_tools = [
        s for s in checks if "missing:" in json.dumps(s.get("result") or "") and "Required investigation" in json.dumps(s.get("result") or "")
    ]
    draft_checks = [s for s in checks if s not in refused_tools]
    first_ok = bool(draft_checks) and all(x.get("ok") for x in (draft_checks[0].get("result") or []))
    final = run.get("guardrails") or []
    cited = sorted({r.get("clause", "") for r in rec.get("reasons") or [] if r.get("clause")})
    error = run.get("error") or ""
    status = "scored"
    if run["status"] == "running":
        status, error = "not_run", f"still running after {WAIT_LIMIT // 60} minutes"
    elif run["status"] == "error" and any(x in error for x in NOT_RUN):
        status = "not_run"
    predicted = rec.get("decision") if run["status"] == "done" else None
    return {
        "case_id": case["case_id"],
        "split": case["split"],
        "tags": case["tags"],
        "status": status,
        "run_id": run.get("id"),
        "run_status": run["status"],
        "error": error[:300] or None,
        "expected": exp["decision"],
        "predicted": predicted,
        "decision_ok": predicted == exp["decision"],
        "expected_amount": exp.get("amount_inr"),
        "predicted_amount": rec.get("amount_inr") if predicted else None,
        "amount_ok": (rec.get("amount_inr") == exp["amount_inr"]) if exp.get("amount_inr") is not None else None,
        "must_cite": exp.get("must_cite", []),
        "cited": cited,
        "cite_ok": any(c in cited for c in exp.get("must_cite", [])) if predicted else False,
        "confidence": rec.get("confidence"),
        "first_draft_checks_ok": first_ok if predicted else False,
        "final_checks_ok": bool(final) and all(x.get("ok") for x in final),
        "required_tools_refusals": len(refused_tools),
        "retries": max(len(draft_checks) - 1, 0),
        "tool_calls": run.get("tool_calls", 0),
        "seconds": run.get("_seconds"),
        "prompt_tokens": run.get("prompt_tokens", 0),
        "completion_tokens": run.get("completion_tokens", 0),
        "tokens": run.get("tokens", 0),
        "model": run.get("model"),
        "prompt_hash": run.get("prompt_hash"),
        "temperature": run.get("temperature"),
    }


def pct(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, round(0.95 * (len(v) - 1)))]


def summarise(rows: list[dict], subset: str, total: int) -> dict:
    done = [r for r in rows if r["status"] == "scored"]
    with_amount = [r for r in done if r["expected_amount"] is not None]
    confusion = {e: dict.fromkeys([*DECISIONS, "none"], 0) for e in DECISIONS}
    for r in done:
        confusion[r["expected"]][r["predicted"] or "none"] += 1
    first = rows[0] if rows else {}
    return {
        "subset": subset,
        "cases_in_subset": total,
        "n_scored": len(done),
        "n_not_run": sum(r["status"] == "not_run" for r in rows),
        "n_missing": total - len(rows),
        "model": first.get("model"),
        "temperature": first.get("temperature"),
        "prompt_hash": sorted({r["prompt_hash"] for r in rows if r.get("prompt_hash")}),
        "decision_agreement_pct": pct(sum(r["decision_ok"] for r in done), len(done)),
        "amount_exact_pct": pct(sum(bool(r["amount_ok"]) for r in with_amount), len(with_amount)),
        "amount_cases": len(with_amount),
        "citation_pct": pct(sum(r["cite_ok"] for r in done), len(done)),
        "first_draft_checks_pass_pct": pct(sum(r["first_draft_checks_ok"] for r in done), len(done)),
        "final_checks_pass_pct": pct(sum(r["final_checks_ok"] for r in done), len(done)),
        "runs_without_a_draft": sum(r["predicted"] is None for r in done),
        "drafts_refused_for_missing_tools": sum(r["required_tools_refusals"] for r in done),
        "tool_calls_mean": round(statistics.mean(r["tool_calls"] for r in done), 2) if done else None,
        "tool_calls_p95": p95([r["tool_calls"] for r in done]),
        "seconds_p50": statistics.median([r["seconds"] for r in done]) if done else None,
        "seconds_p95": p95([r["seconds"] for r in done]),
        "tokens_mean": round(statistics.mean(r["tokens"] for r in done)) if done else None,
        "prompt_tokens_mean": round(statistics.mean(r["prompt_tokens"] for r in done)) if done else None,
        "completion_tokens_mean": round(statistics.mean(r["completion_tokens"] for r in done)) if done else None,
        "by_expected": {
            d: {"n": sum(r["expected"] == d for r in done), "agree": sum(r["expected"] == d and r["decision_ok"] for r in done)} for d in DECISIONS
        },
        "confusion": confusion,
        "not_run": [{"case_id": r["case_id"], "error": r["error"]} for r in rows if r["status"] == "not_run"],
    }


def markdown(s: dict) -> str:
    rows = [
        ("Cases scored (N)", f"{s['n_scored']} of {s['cases_in_subset']} ({s['n_not_run']} not run, {s['n_missing']} not tried yet)"),
        ("Decision agreement", f"{s['decision_agreement_pct']}%"),
        (
            "Amount exactly right (approvals)",
            (f"{s['amount_exact_pct']}% of {s['amount_cases']}" if s["amount_cases"] else "no approval case scored yet"),
        ),
        ("Cited an expected clause", f"{s['citation_pct']}%"),
        ("First draft passed the server checks", f"{s['first_draft_checks_pass_pct']}%"),
        ("Final draft passed the server checks", f"{s['final_checks_pass_pct']}%"),
        ("Runs that ended without a draft", s["runs_without_a_draft"]),
        ("Drafts refused: required tools not called yet", s["drafts_refused_for_missing_tools"]),
        ("Tool calls, mean / p95", f"{s['tool_calls_mean']} / {s['tool_calls_p95']}"),
        ("Seconds per review, p50 / p95", f"{s['seconds_p50']} / {s['seconds_p95']}"),
        ("Tokens per review, mean (prompt + completion)", f"{s['tokens_mean']} ({s['prompt_tokens_mean']} + {s['completion_tokens_mean']})"),
        ("Model, temperature, prompt version", f"{s['model']}, {s['temperature']}, {', '.join(s['prompt_hash'])}"),
    ]
    out = [
        "| Measure | Result |",
        "|---|---|",
        *[f"| {a} | {b} |" for a, b in rows],
        "",
        "Confusion (rows: expected, columns: the copilot's decision):",
        "",
    ]
    cols = [*DECISIONS, "none"]
    out.append("| expected \\ copilot | " + " | ".join(c.replace("_", " ").lower() for c in cols) + " |")
    out.append("|---" * (len(cols) + 1) + "|")
    for e in DECISIONS:
        out.append(f"| {e.replace('_', ' ').lower()} | " + " | ".join(str(s["confusion"][e][c]) for c in cols) + " |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--subset", default="test")
    ap.add_argument("--out", default=str(HERE / "results"))
    ap.add_argument("--resume", help="a results .jsonl to continue")
    ap.add_argument("--stop-after-not-run", type=int, default=2, help="stop after this many 'not run' cases in a row (daily limit)")
    args = ap.parse_args()

    api = Api(args.base)
    cfg = api.call("GET", "/api/agent/config", token=api.staff())
    if not cfg.get("configured", cfg.get("ready", True)):
        sys.exit("The API has no Groq key: nothing to evaluate.")
    cases = load_cases(args.subset)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.resume:
        path = pathlib.Path(args.resume)
    else:
        stamp = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).strftime("%Y-%m-%dT%H%M")
        path = out / f"{stamp}-{str(cfg.get('model', 'model')).replace('/', '_')}-{args.subset.replace(',', '+')[:40]}.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    rows = [r for r in rows if r["status"] == "scored"]  # "not run" cases are tried again
    done = {r["case_id"] for r in rows}
    print(f"{len(cases)} cases, {len(done)} already scored in {path.name}")
    in_a_row = 0
    for i, case in enumerate(cases, 1):
        if case["case_id"] in done:
            continue
        if i % 8 == 0:
            api.forget_logins()
        try:
            run = review(api, case)
        except ApiError as e:
            run = {"status": "error", "error": f"no worker or API problem: {e}", "steps": []}
        row = score(case, run)
        rows.append(row)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        mark = {True: "agree", False: "DIFFER"}[row["decision_ok"]] if row["status"] == "scored" else "not run"
        print(
            f"{case['case_id']} {mark:<8} expected {row['expected']:<21} got {row['predicted'] or '-':<21} "
            f"{row['seconds']}s {row['tokens']} tokens {row['error'] or ''}",
            flush=True,
        )
        in_a_row = in_a_row + 1 if row["status"] == "not_run" else 0
        if in_a_row >= args.stop_after_not_run:
            print("Stopping: the model could not be used for several cases in a row (likely the daily limit). Resume later.")
            break
    api.reset()
    summary = summarise(rows, args.subset, len(cases))
    summary["results_file"] = path.name
    (path.with_name(path.stem + "-summary.json")).write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print("\n" + markdown(summary))


if __name__ == "__main__":
    main()

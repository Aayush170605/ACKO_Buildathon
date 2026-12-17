"""The claims copilot with a scripted model: no network, no key, no Groq."""

import io
import json
import ssl
import urllib.error
import urllib.request
from dataclasses import replace
from email.message import Message

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import agent, models, worker

READ_TOOLS = {"get_claim", "get_policy", "get_policy_claims", "calculate_payout", "check_rules", "get_garage", "lookup_rule", "get_outbox"}
CLAIM = "CL-0115"
PAYABLE = 21600
INVESTIGATE = [("get_claim", {"claim_id": CLAIM}), ("check_rules", {"claim_id": CLAIM}), ("calculate_payout", {"claim_id": CLAIM})]


def draft(**change):
    return {
        "decision": "APPROVE",
        "amount_inr": PAYABLE,
        "confidence": "medium",
        "summary": "Fine to approve.",
        "reasons": [{"point": "The payout is right", "clause": "PAYOUT", "evidence": "calculate_payout"}],
        "customer_message": "Hi, your claim is approved for ₹21,600.",
        **change,
    }


class FakeModel:
    """Answers with the scripted turns in order. A turn is a list of (tool, arguments), or a text."""

    def __init__(self):
        self.turns, self.seen = [], []

    def __call__(self, cfg, messages, on_wait=None):
        self.seen.append(json.loads(json.dumps(messages)))
        turn = self.turns.pop(0)
        if isinstance(turn, BaseException):  # SystemExit stands for a worker that was killed
            raise turn
        if isinstance(turn, str):
            message = {"content": turn}
        else:
            message = {
                "content": "",
                "reasoning": "thinking",
                "tool_calls": [
                    {"id": f"c{len(self.seen)}-{i}", "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}
                    for i, (name, args) in enumerate(turn)
                ],
            }
        return {"choices": [{"message": message}], "usage": {"total_tokens": 100}}


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(agent, "chat", fake)
    monkeypatch.setattr(agent, "settings", replace(agent.settings, groq_api_key="fake", copilot_max_steps=6))
    monkeypatch.setattr(agent, "_jsonl", lambda *a, **k: None)
    return fake


def review(api, model, *turns, claim=CLAIM):
    """Start a review, let a worker do it (in this thread), and return the finished run."""
    model.turns = list(turns)
    r = api.surveyor.post("/api/agent/review", {"claim_id": claim, "instruction": "Is this fine?"})
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "running"  # the API only writes the run and its job
    worker.drain()
    return api.viewer.get(f"/api/agent/runs/{r.json()['id']}").json()


def ask(api, run_id, question):
    r = api.surveyor.post(f"/api/agent/runs/{run_id}/ask", {"question": question})
    if r.status_code == 202:
        worker.drain()
        return api.viewer.get(f"/api/agent/runs/{run_id}").json()
    return r


def submit(**change):
    return [("submit_recommendation", draft(**change))]


# ---------- what it can do ----------


def test_the_tool_list_is_read_only_and_exact(api):
    assert set(agent.TOOL_FUNCS) == READ_TOOLS
    assert {t["function"]["name"] for t in agent.TOOLS} == READ_TOOLS | {"submit_recommendation"}
    assert set(api.viewer.get("/api/agent/config").json()["tools"]) == READ_TOOLS | {"submit_recommendation"}


def test_the_instructions_carry_todays_date(api, model):
    review(api, model, INVESTIGATE, submit())
    sent = model.seen[0][0]["content"]
    assert f"Today is {agent._day(agent.now_ist())}." in sent
    assert api.viewer.get("/api/agent/prompt").json()["system_prompt"] == sent


def test_the_customer_pays_the_rest_of_the_garages_bill(api, session):
    """Not just the ₹1,000 deductible: what comes off for wear is theirs too."""
    pay = agent.t_calculate_payout(session, CLAIM)
    assert (pay["gross_inr"], pay["payable_inr"], pay["customer_pays_inr"]) == (33000, PAYABLE, 11400)
    assert "customer_pays_inr" not in agent.t_calculate_payout(session, "CL-0116")  # a theft has no garage
    assert "customer_pays_inr from calculate_payout" in api.viewer.get("/api/agent/prompt").json()["system_prompt"]


def test_the_steps_sum_up_a_claim_in_one_line(session):
    accident, theft = agent.t_get_claim(session, CLAIM), agent.t_get_claim(session, "CL-0116")
    assert agent._tool_summary("get_claim", accident) == "Accident, reported 1 day after it happened. 4 lines from the garage, ₹33,000 in all."
    assert (
        agent._tool_summary("get_claim", {**accident, "estimate_lines": []}) == "Accident, reported 1 day after it happened. There are no prices yet."
    )
    assert agent._tool_summary("get_claim", theft) == "Theft, reported the same day."


def test_the_instructions_name_no_real_claim(api):
    """Once the model priced the claim from an example instead of the one it was asked about."""
    shown = json.dumps(api.viewer.get("/api/agent/prompt").json())
    assert "CL-" not in shown and "MP-" not in shown and "G-0" not in shown


def test_every_read_tool_leaves_the_database_alone(session):
    args = {"get_policy": "MP-1001", "get_policy_claims": "MP-1001", "get_garage": "G-01", "lookup_rule": "M-6"}
    for name, tool in agent.TOOL_FUNCS.items():
        result = tool(session, args.get(name, CLAIM))
        assert result and "error" not in result
        assert agent._tool_summary(name, result)
        assert not session.new and not session.dirty and not session.deleted


def test_a_run_never_changes_the_claim(api, model, session):
    def row():
        session.expire_all()
        return {c.name: getattr(session.get(models.Claim, CLAIM), c.name) for c in models.Claim.__table__.columns}

    def outbox():
        return api.viewer.get("/api/notifications").json()

    before, messages = row(), outbox()
    run = review(api, model, INVESTIGATE, submit())
    assert run["status"] == "done"
    assert row() == before and outbox() == messages
    notes = [e for e in api.viewer.get(f"/api/claims/{CLAIM}").json()["events"] if e["actor"] == "copilot"]
    assert [e["note"] for e in notes] == ["The copilot suggested to approve ₹21,600 (run 1)"]  # only a line in the history


def test_a_good_draft_is_stored_with_its_checks_and_trace(api, model):
    run = review(api, model, INVESTIGATE, submit())
    assert run["recommendation"]["amount_inr"] == PAYABLE
    assert all(c["ok"] for c in run["guardrails"]) and len(run["guardrails"]) == 9
    assert [s["kind"] for s in run["steps"]] == ["start", "llm", "tool", "tool", "tool", "llm", "recommendation", "guardrails"]
    assert (run["tool_calls"], run["tokens"], run["surveyor"]) == (3, 200, "Aarushi")
    assert [r["id"] for r in api.viewer.get(f"/api/agent/runs?claim_id={CLAIM.lower()}").json()["runs"]] == [run["id"]]


# ---------- server checks ----------


@pytest.mark.parametrize(
    "change, check",
    [
        ({"decision": "PAY_NOW"}, "Decision is one of the allowed options"),
        ({"amount_inr": PAYABLE + 2}, "Approve amount equals the payout calculator"),
        ({"amount_inr": 99_000_000}, "Amount within the IDV (M-2)"),
        ({"decision": "REJECT"}, "Rejection cites a policy basis (M-1, M-6, M-7 or a duplicate)"),
        ({"decision": "REQUEST_DOCUMENTS", "documents_to_request": ["PASSPORT"]}, "Requested documents are real document types"),
        ({"decision": "REQUEST_DOCUMENTS"}, "Requested documents are real document types"),
        ({"reasons": [{"point": "x", "clause": "M-99", "evidence": "get_claim"}]}, "Every reason cites a real rulebook clause"),
        ({"reasons": []}, "Every reason cites a real rulebook clause"),
        ({"reasons": [{"point": "x", "clause": "M-8", "evidence": "get_garage"}]}, "Every reason is backed by a tool the copilot actually called"),
        ({"customer_message": "R5 flagged LATE_INTIMATION."}, "Customer message is plain words (no rule codes or flag names)"),
        ({"customer_message": ""}, "Customer message is plain words (no rule codes or flag names)"),
        ({"customer_message": "Hi [First Name], all good."}, "Customer message has no placeholders (real name and facts filled in)"),
    ],
)
def test_each_check_catches_its_mistake(session, change, check):
    results = {c["check"]: c["ok"] for c in agent.guardrails(session, CLAIM, draft(**change), {"get_claim", "check_rules", "calculate_payout"})}
    assert results[check] is False


def test_a_draft_without_looking_at_the_claim_fails(session):
    results = {c["check"]: c["ok"] for c in agent.guardrails(session, CLAIM, draft(), {"check_rules"})}
    assert results["Looked at the claim and ran the payout calculator before deciding"] is False


def test_an_unpriced_claim_cannot_be_approved(api, session):
    session.get(models.Claim, CLAIM).estimate_json = []
    session.commit()
    results = {c["check"]: c["ok"] for c in agent.guardrails(session, CLAIM, draft(), {"get_claim", "check_rules", "calculate_payout"})}
    assert results["Claim is priced before approving"] is False


def test_special_spaces_and_hyphens_become_ordinary_ones(api, model):
    run = review(api, model, INVESTIGATE, submit(summary="Not the same damage as CL\u20110103.", customer_message="Hi, you get ₹\u202f21,600."))
    assert run["recommendation"]["summary"] == "Not the same damage as CL-0103."
    assert run["recommendation"]["customer_message"] == "Hi, you get ₹ 21,600."
    model.turns = ["The garage asks\u00a0₹33,000."]
    answered = ask(api, run["id"], "How much?")
    assert answered["steps"][-1]["summary"] == "The garage asks ₹33,000."


def test_a_failed_draft_goes_back_to_the_model_once(api, model):
    run = review(api, model, INVESTIGATE, submit(amount_inr=1), submit())
    answer = json.loads(model.seen[-1][-1]["content"])
    assert answer["recorded"] is False and "₹21,600" in answer["fix_these"][0]
    assert run["status"] == "done" and all(c["ok"] for c in run["guardrails"])


def test_a_second_failed_draft_is_stored_with_its_failed_check(api, model):
    run = review(api, model, INVESTIGATE, submit(amount_inr=1), submit(amount_inr=2))
    assert run["status"] == "done"
    assert [c["check"] for c in run["guardrails"] if not c["ok"]] == ["Approve amount equals the payout calculator"]


def test_a_draft_before_the_investigation_is_refused(api, model):
    run = review(api, model, submit(), INVESTIGATE, submit())
    assert "Call get_claim, check_rules, calculate_payout first" in model.seen[1][-1]["content"]
    assert run["status"] == "done"


def test_only_an_approval_carries_an_amount(api, model):
    run = review(api, model, INVESTIGATE, submit(decision="ESCALATE_SENIOR", amount_inr=5))
    assert run["recommendation"]["amount_inr"] is None


# ---------- when the model misbehaves ----------


def test_wrong_tool_calls_are_answered_not_crashed(api, model):
    review(
        api,
        model,
        [("delete_claim", {}), ("get_claim", {"claim_id": "CL-9"}), ("get_claim", "{broken"), ("get_policy", {"nope": 1})],
        INVESTIGATE,
        submit(),
    )
    answers = [m["content"] for m in model.seen[1] if m["role"] == "tool"]
    assert [a for a, part in zip(answers, ("Unknown tool", "No claim", "not valid JSON", "bad arguments"), strict=True) if part not in a] == []


def test_the_model_is_reminded_once_then_stopped(api, model):
    run = review(api, model, "I think it's fine.", "Still fine.")
    assert (run["status"], run["error"]) == ("error", "The copilot stopped without handing in a suggestion.")


def test_it_stops_at_the_step_limit(api, model):
    run = review(api, model, *[[("get_claim", {"claim_id": CLAIM})]] * 6)
    assert run["status"] == "error" and "stopped after 6 steps" in run["error"]


def test_a_provider_error_ends_the_run_with_a_message(api, model):
    run = review(api, model, agent.LLMError("provider is down"))
    assert (run["status"], run["error"], run["steps"][-1]["kind"]) == ("error", "provider is down", "error")


# ---------- starting, asking, deciding ----------


def test_who_and_what_can_be_reviewed(api, model):
    assert api.surveyor.post("/api/agent/review", {"claim_id": "CL-0111"}).status_code == 409
    assert api.surveyor.post("/api/agent/review", {"claim_id": "CL-0"}).status_code == 404
    assert api.viewer.post("/api/agent/review", {"claim_id": CLAIM}).status_code == 403


def test_a_run_lost_in_a_restart_is_reported(api, session):
    session.add(models.AgentRun(claim_id=CLAIM, surveyor="Aarushi", started_at="2026-12-12T10:00:00"))
    session.commit()
    run = api.viewer.get("/api/agent/runs/1").json()
    assert run["status"] == "error" and "Interrupted" in run["error"]


def test_a_second_review_returns_the_one_already_running(api, model):
    first = api.surveyor.post("/api/agent/review", {"claim_id": CLAIM}).json()
    again = api.surveyor.post("/api/agent/review", {"claim_id": CLAIM}).json()
    assert first["id"] == again["id"] and again["status"] == "running"
    assert api.surveyor.post(f"/api/agent/runs/{first['id']}/ask", {"question": "why?"}).status_code == 409


def test_a_follow_up_question_keeps_the_conversation(api, model):
    run = review(api, model, INVESTIGATE, submit())
    model.turns = ["Because the estimate matches."]
    after = ask(api, run["id"], "Why approve?")
    assert (after["status"], after["steps"][-1]["summary"]) == ("done", "Because the estimate matches.")
    asked = model.seen[-1]
    assert asked[0]["role"] == "system" and asked[-1]["content"] == "Surveyor Aarushi asks: Why approve?"
    assert api.surveyor.post("/api/agent/runs/99/ask", {"question": "why?"}).status_code == 404


@pytest.mark.parametrize("message, outcome", [("Hi, your claim is approved for ₹21,600.", "accepted"), ("Hi Rahul, approved!", "edited")])
def test_what_the_surveyor_did_with_the_draft_is_recorded(api, model, message, outcome):
    run = review(api, model, INVESTIGATE, submit())
    d = api.surveyor.post(
        f"/api/claims/{CLAIM}/status",
        {"status": "APPROVED", "decision": 1, "approved_amount_inr": PAYABLE, "customer_message": message, "copilot_run_id": run["id"]},
    ).json()
    said = {"accepted": "as it was (run 1)", "edited": "with changes (run 1) | changed the message"}[outcome]
    assert d["events"][-1]["note"] == f"Aarushi used the copilot's draft {said}"
    after = api.viewer.get(f"/api/agent/runs/{run['id']}").json()
    assert (after["outcome"], after["outcome_by"]) == (outcome, "Aarushi")
    assert api.viewer.get(f"/api/notifications?claim_id={CLAIM}").json()["notifications"][0]["message"] == message


def test_a_different_decision_or_amount_counts_as_edited(api, model):
    run = review(api, model, INVESTIGATE, submit())
    api.surveyor.post(f"/api/claims/{CLAIM}/status", {"status": "APPROVED", "decision": 1, "approved_amount_inr": 20000, "copilot_run_id": run["id"]})
    assert "amount ₹21,600 → ₹20,000" in api.viewer.get(f"/api/agent/runs/{run['id']}").json()["outcome_note"]


def test_a_note_can_close_a_draft(api, model):
    run = review(api, model, INVESTIGATE, submit(decision="NEED_HUMAN_JUDGEMENT"))
    api.surveyor.post(f"/api/claims/{CLAIM}/note", {"comment": "Will visit the garage", "copilot_run_id": run["id"]})
    assert api.viewer.get(f"/api/agent/runs/{run['id']}").json()["outcome"] == "accepted"


def test_discarding_a_draft(api, model, session):
    run = review(api, model, INVESTIGATE, submit())
    url = f"/api/agent/runs/{run['id']}/outcome"
    assert api.surveyor.post(url, {"outcome": "maybe"}).status_code == 400
    assert api.surveyor.post(url, {"outcome": "discarded", "note": "I know this case"}).json()["outcome"] == "discarded"
    assert api.viewer.get(f"/api/claims/{CLAIM}").json()["events"][-1]["note"] == "Aarushi dropped the copilot's draft (run 1) | I know this case"
    session.add(models.AgentRun(claim_id=CLAIM, surveyor="Aarushi", started_at="x", status="error"))
    session.commit()
    assert api.surveyor.post("/api/agent/runs/2/outcome", {"outcome": "discarded"}).status_code == 409
    assert api.surveyor.post("/api/agent/runs/99/outcome", {"outcome": "discarded"}).status_code == 404


def test_the_log_file_gets_one_line_per_event(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "ROOT", tmp_path)
    agent._jsonl(7, {"kind": "start"})
    agent._jsonl(7, {"kind": "answer"})
    lines = [json.loads(x) for x in (tmp_path / "logs/copilot.jsonl").read_text().splitlines()]
    assert [(x["run_id"], x["kind"]) for x in lines] == [(7, "start"), (7, "answer")]


# ---------- the HTTP client, with the network replaced ----------

CFG = {"model": "openai/gpt-oss-120b", "base_url": "https://llm.test/v1/", "api_key": "k"}


@pytest.fixture
def provider(monkeypatch):
    """provider.replies: what the next requests get, half a second each. provider.waits: how long the client slept."""

    class Provider:
        replies, waits, requests, clock = [], [], [], 1000.0

    p = Provider()
    p.replies, p.waits, p.requests = [], [], []

    def sleep(seconds):
        p.waits.append(seconds)
        p.clock += seconds

    def urlopen(req, timeout, context):
        assert context.verify_mode is ssl.CERT_REQUIRED
        p.requests.append(req)
        p.clock += 0.5
        reply = p.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(agent.time, "sleep", sleep)
    monkeypatch.setattr(agent.time, "time", lambda: p.clock)
    return p


def http_error(code, body="", retry_after=None):
    headers = Message()
    if retry_after:
        headers["retry-after"] = retry_after
    return urllib.error.HTTPError("https://llm.test", code, "", headers, io.BytesIO(body.encode()))


def test_a_rate_limit_is_waited_out(provider):
    provider.replies = [http_error(429, "try again in 1m2.5s"), http_error(429, "try again in 2s"), http_error(429, "", "4"), {"ok": True}]
    told = []
    assert agent.chat(CFG, [], on_wait=told.append) == {"ok": True, "ms": 500}  # the model's own time, without the 37 seconds of waiting
    assert provider.waits == told == [30.0, 2.5, 4.5]  # never more than 30 seconds at once
    assert provider.requests[0].full_url == "https://llm.test/v1/chat/completions"


def test_hiccups_are_retried(provider):
    provider.replies = [http_error(503), urllib.error.URLError("no route"), http_error(400, "tool_use_failed"), {"ok": True}]
    assert agent.chat(CFG, [])["ok"]


@pytest.mark.parametrize(
    "error, message",
    [
        (http_error(401), "refused the API key"),
        (http_error(429, "tokens per day"), "daily token limit"),
        (http_error(400, "bad request"), "HTTP 400"),
    ],
    ids=["bad key", "daily limit", "bad request"],
)
def test_hopeless_errors_stop_at_once(provider, error, message):
    provider.replies = [error]
    with pytest.raises(agent.LLMError, match=message):
        agent.chat(CFG, [])


def test_an_unreachable_model_is_reported_in_plain_words(provider):
    provider.replies = [urllib.error.URLError("Connection refused") for _ in range(8)]
    with pytest.raises(agent.LLMError, match=r"can't reach its model right now \(Connection refused\)"):
        agent.chat(CFG, [])


def test_it_gives_up_after_eight_tries(provider):
    provider.replies = [http_error(500) for _ in range(8)]
    with pytest.raises(agent.LLMError, match="HTTP 500"):
        agent.chat(CFG, [])


# ---------- the rulebook and the trace ----------


@pytest.mark.parametrize("case, rule", [("CL-0115", "R7"), ("CL-0116", "R4"), ("CL-0111", "R3")])
def test_the_rule_trace_names_one_deciding_rule(session, case, rule):
    trace = agent.rule_trace(session, session.get(models.Claim, case))
    assert trace["first_matching_rule"] == rule
    assert [r["rule"] for r in trace["rules"] if r["decides"]] == [rule]


def test_the_rule_trace_gives_only_the_reasons_that_count(session):
    def why_senior(case):
        return agent.rule_trace(session, session.get(models.Claim, case))["rules"][3]["detail"]

    assert why_senior("CL-0116") == "every theft goes to a senior; the payout ₹3,79,000 is more than ₹1,00,000"
    assert why_senior("CL-0115") == "no theft, no possible total loss, and the payout isn't more than ₹1,00,000"


def test_the_rule_trace_agrees_with_the_engine(api, session):
    """Two places work out R1-R8. They have to agree on every seed claim the engine would triage today."""
    from Demo_CheckingScript import CASES

    for body, _, _ in CASES:
        api.ops_lead.post("/api/claims", body)
        c = session.execute(select(models.Claim).where(models.Claim.claim_id == body["claim_id"])).scalar_one()
        assert c.engine_reason.startswith(agent.rule_trace(session, c)["first_matching_rule"] + ":"), c.claim_id
        session.rollback()  # a reset waits for open transactions
        api.ops_lead.post("/api/admin/reset")


def test_rulebook_lookups(api, session):
    assert api.viewer.get("/api/agent/rules").json()["clauses"]["M-3"].startswith("Compulsory deductible")
    assert "SureDrive" in api.viewer.get("/api/agent/prompt").json()["system_prompt"]
    assert agent.t_lookup_rule(session, "late")["matches"].keys() == {"B2-LATE_INTIMATION"}
    assert agent.t_get_garage(session, "G-77")["known"] is False
    for tool, missing in ((agent.t_get_policy, "MP-0"), (agent.t_get_policy_claims, "MP-0"), (agent.t_get_claim, "")):
        with pytest.raises(agent.ToolError):
            tool(session, missing)


# ---------- on the queue (CP-17)


def test_the_run_and_its_job_are_saved_together(api, model, session):
    run = api.surveyor.post("/api/agent/review", {"claim_id": CLAIM}).json()
    job = session.get_one(models.Job, session.get_one(models.AgentRun, run["id"]).job_id)
    assert (job.kind, job.status, job.payload["run_id"], job.max_attempts) == ("copilot_review", "queued", run["id"], 2)
    assert run["worker"] == {"job": "queued", "online": False}  # the ops app says no worker is running


def test_the_database_allows_one_running_review_per_claim(session):
    from sqlalchemy.exc import IntegrityError

    for _ in range(2):
        session.add(models.AgentRun(claim_id=CLAIM, surveyor="Aarushi", started_at="x", status="running"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_an_error_from_the_model_is_final(api, model, session):
    run = review(api, model, RuntimeError("Groq is down"))
    assert run["status"] == "error" and "Groq is down" in run["error"]
    assert session.get_one(models.Job, 1).status == "succeeded"  # not tried again: the queue never saw an error


def test_a_worker_that_died_mid_review_starts_it_again_cleanly(api, model, session):
    from sqlalchemy import func, update

    from backend import queue

    run = api.surveyor.post("/api/agent/review", {"claim_id": CLAIM}).json()
    job = queue.claim_next("dies")
    model.turns = [INVESTIGATE]  # the first worker gets one turn done, then the process is killed
    model.turns.append(SystemExit())
    with pytest.raises(SystemExit):
        agent.work(job)
    session.execute(update(models.Job).values(locked_at=func.now() - func.make_interval(0, 0, 0, 0, 0, 11)))
    session.commit()
    assert queue.reap(600) == []  # back in the queue for its second and last try
    model.turns = [INVESTIGATE, submit()]
    worker.drain()
    after = api.viewer.get(f"/api/agent/runs/{run['id']}").json()
    kinds = [s["kind"] for s in after["steps"]]
    assert after["status"] == "done" and kinds[:2] == ["start", "restart"]
    assert kinds.count("llm") == 2 and after["tokens"] == 200  # the lost turn is gone, not counted twice
    assert session.get_one(models.Job, job.id).attempts == 2


def test_a_review_whose_job_died_is_reported(api, model, session):
    from backend import queue

    run = api.surveyor.post("/api/agent/review", {"claim_id": CLAIM}).json()
    job = queue.claim_next("w1")
    queue.fail(job, "first")
    session.expire_all()
    j = session.get_one(models.Job, job.id)
    j.status, j.attempts = "running", 2
    session.commit()
    worker.Worker("w1").tell_dead(queue.Claimed(job.id, job.kind, job.payload, 2, 2, "w1"), "gone")
    after = api.viewer.get(f"/api/agent/runs/{run['id']}").json()
    assert (after["status"], after["error"]) == ("error", agent.STOPPED)
    again = api.surveyor.post("/api/agent/review", {"claim_id": CLAIM}).json()
    assert again["id"] != run["id"]  # a new review can start


def test_a_running_review_without_its_job_is_closed_when_someone_looks(api, model, session):
    run = api.surveyor.post("/api/agent/review", {"claim_id": CLAIM}).json()
    session.execute(models.Job.__table__.delete())
    session.commit()
    assert api.viewer.get(f"/api/agent/runs/{run['id']}").json()["error"] == agent.STOPPED


def test_one_review_at_a_time_across_all_workers(api, model, session):
    run = api.surveyor.post("/api/agent/review", {"claim_id": CLAIM}).json()
    with agent.copilot_slot() as mine:  # another worker is talking to the model
        assert mine
        assert worker.drain() == 1
        job = session.get_one(models.Job, 1)
        assert (job.status, job.attempts) == ("queued", 0)  # waits its turn, without using a try
    with agent.copilot_slot() as mine:
        assert mine  # the lock was given back
    assert api.viewer.get(f"/api/agent/runs/{run['id']}").json()["status"] == "running"


def test_a_job_for_a_finished_run_does_nothing(api, model, session):
    run = review(api, model, INVESTIGATE, submit())
    from backend import queue

    with Session(models.engine) as s, s.begin():
        queue.enqueue(s, "copilot_review", {"run_id": run["id"], "messages": 2, "steps": 1, "tokens": 0})
    assert worker.drain() == 1 and model.seen[-1]  # no new model call
    assert api.viewer.get(f"/api/agent/runs/{run['id']}").json()["steps"] == run["steps"]

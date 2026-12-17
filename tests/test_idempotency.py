"""Idempotency keys (CP-18): the same change sent twice is done once, and both callers get the same answer."""

import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from backend import agent, models, seed, worker
from backend.main import app

CLAIM = {
    "policy_no": "MP-1004",
    "claim_type": "glass",
    "incident_date": "2026-12-10",
    "garage_id": "G-07",
    "description": "Windscreen cracked",
    "documents_submitted": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "estimate": [{"item": "Windscreen", "part_type": "glass", "amount_inr": 9000}],
}


SEEDED = 2  # MP-1004 has two claims in the data kit


def send(who, path, body, key=None):
    headers = {**who.headers, **({"Idempotency-Key": key} if key else {})}
    return who.client.post(path, json=body, headers=headers)


def count(session, model, *where):
    session.expire_all()
    return session.scalar(select(func.count()).select_from(model).where(*where))


def test_a_claim_sent_twice_with_one_key_is_filed_once(api, session):
    kavya = api.customer("MP-1004")
    first = send(kavya, "/api/claims", CLAIM, "k-1")
    again = send(kavya, "/api/claims", CLAIM, "k-1")
    assert first.status_code == again.status_code == 201
    assert first.json() == again.json() and again.headers["Idempotent-Replayed"] == "true"
    assert count(session, models.Claim, models.Claim.policy_no == "MP-1004") == SEEDED + 1


def test_without_the_header_nothing_changes(api, session):
    kavya = api.customer("MP-1004")
    assert send(kavya, "/api/claims", CLAIM).json()["claim_id"] != send(kavya, "/api/claims", CLAIM).json()["claim_id"]
    assert count(session, models.IdempotencyKey) == 0


def test_two_identical_requests_at_the_same_moment_give_one_claim(api, session):
    headers = {**api.customer("MP-1004").headers, "Idempotency-Key": "same-moment"}
    answers, start = [], threading.Barrier(2)

    def post():
        with TestClient(app) as c:
            start.wait()
            answers.append(c.post("/api/claims", json=CLAIM, headers=headers))

    threads = [threading.Thread(target=post) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert [a.status_code for a in answers] == [201, 201] and answers[0].json() == answers[1].json()
    assert count(session, models.Claim, models.Claim.policy_no == "MP-1004") == SEEDED + 1


def test_the_same_key_for_something_else_is_refused(api):
    kavya = api.customer("MP-1004")
    send(kavya, "/api/claims", CLAIM, "k-2")
    changed = send(kavya, "/api/claims", {**CLAIM, "description": "Something else"}, "k-2")
    assert changed.status_code == 422 and "different details" in changed.json()["detail"]
    from tests.test_rbac import CAR

    elsewhere = send(kavya, "/api/my/policies", CAR, "k-2")
    assert elsewhere.status_code == 422 and "POST /api/claims" in elsewhere.json()["detail"]


def test_keys_belong_to_whoever_sent_them(api, session):
    assert send(api.customer("MP-1004"), "/api/claims", CLAIM, "shared").status_code == 201
    assert send(api.customer("MP-1001"), "/api/claims", {**CLAIM, "policy_no": "MP-1001"}, "shared").status_code == 201
    assert count(session, models.IdempotencyKey) == 2


def test_a_failed_request_is_not_remembered(api, session):
    kavya = api.customer("MP-1004")
    assert send(kavya, "/api/claims", {**CLAIM, "claim_type": "volcano"}, "k-3").status_code == 422
    assert send(api.surveyor, "/api/claims/CL-0115/estimate", {"estimate": []}, "k-3").status_code == 400
    assert count(session, models.IdempotencyKey) == 0


def test_a_key_lasts_a_day(api, session):
    kavya = api.customer("MP-1004")
    first = send(kavya, "/api/claims", CLAIM, "k-4").json()
    session.execute(update(models.IdempotencyKey).values(created_at=func.now() - timedelta(hours=25)))
    session.commit()
    assert send(kavya, "/api/claims", CLAIM, "k-4").json()["claim_id"] != first["claim_id"]


def test_a_key_must_be_reasonable(api):
    assert send(api.customer("MP-1004"), "/api/claims", CLAIM, "x" * 201).status_code == 400


def test_a_status_change_sent_twice_is_made_once(api, session):
    body = {"status": "APPROVED", "decision": 1, "approved_amount_inr": 21600}
    first = send(api.surveyor, "/api/claims/CL-0115/status", body, "s-1")
    again = send(api.surveyor, "/api/claims/CL-0115/status", body, "s-1")
    assert first.json() == again.json()
    changes = models.ClaimEvent.claim_id == "CL-0115", models.ClaimEvent.action == "STATUS_CHANGE", models.ClaimEvent.to_status == "APPROVED"
    assert count(session, models.ClaimEvent, *changes) == 1
    assert count(session, models.Notification, models.Notification.claim_id == "CL-0115", models.Notification.template == "APPROVED") == 1


def test_a_pricing_sent_twice_is_saved_once(api, session):
    body = {"estimate": [{"item": "Bumper", "part_type": "plastic", "amount_inr": 8000}]}
    send(api.surveyor, "/api/claims/CL-0115/estimate", body, "p-1")
    send(api.surveyor, "/api/claims/CL-0115/estimate", body, "p-1")
    assert count(session, models.ClaimEvent, models.ClaimEvent.claim_id == "CL-0115", models.ClaimEvent.note.like("%priced the quotation%")) == 1


def test_a_copilot_review_sent_twice_starts_one_run(api, session, monkeypatch):
    monkeypatch.setattr(agent, "settings", agent.settings.__class__(**{**agent.settings.__dict__, "groq_api_key": "fake"}))
    monkeypatch.setattr(agent, "chat", lambda *a, **k: (_ for _ in ()).throw(agent.LLMError("no model in tests")))
    first = send(api.surveyor, "/api/agent/review", {"claim_id": "CL-0115"}, "r-1")
    worker.drain()  # it ends (with an error); without the key a second request would start a new run
    again = send(api.surveyor, "/api/agent/review", {"claim_id": "CL-0115"}, "r-1")
    assert first.status_code == again.status_code == 202 and first.json()["id"] == again.json()["id"]
    assert count(session, models.AgentRun) == 1


def test_a_car_added_twice_with_one_key_is_added_once(api, session):
    from tests.test_rbac import CAR

    kavya = api.customer("MP-1004")
    first = send(kavya, "/api/my/policies", CAR, "c-1")
    again = send(kavya, "/api/my/policies", CAR, "c-1")
    assert first.status_code == again.status_code == 200 and first.json() == again.json()  # not "already insured"


@pytest.mark.parametrize("key", ["k-5"])
def test_a_reset_forgets_the_keys(api, session, key):
    send(api.customer("MP-1004"), "/api/claims", CLAIM, key)
    seed.reset()
    assert count(session, models.IdempotencyKey) == 0

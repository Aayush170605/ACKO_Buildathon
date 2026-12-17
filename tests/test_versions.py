"""Claim versions (CP-19): a change made from an old copy of a claim is refused instead of overwriting."""

import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend import models
from backend.main import app
from backend.sla import run_sla

APPROVE = {"status": "APPROVED", "decision": 1, "approved_amount_inr": 21600}
NOTE = {"comment": "Called the garage"}


def version(api, claim_id="CL-0115"):
    return api.viewer.get(f"/api/claims/{claim_id}").json()["version"]


def send(who, path, body, if_match=None):
    headers = {**who.headers, **({"If-Match": if_match} if if_match is not None else {})}
    return who.client.post(path, json=body, headers=headers)


def test_every_claim_has_a_version_and_a_change_raises_it(api):
    v = version(api)
    assert v == 1 and api.viewer.get("/api/claims").json()["claims"][0]["version"] == 1
    assert send(api.surveyor, "/api/claims/CL-0115/note", NOTE).status_code == 200
    assert version(api) == v  # a note is not a change to the claim
    assert send(api.surveyor, "/api/claims/CL-0115/status", APPROVE, str(v)).json()["version"] == v + 1


@pytest.mark.parametrize("value", ["1", '"1"', 'W/"1"', " 1 "])
def test_if_match_is_read_with_or_without_quotes(api, value):
    assert send(api.surveyor, "/api/claims/CL-0115/status", APPROVE, value).status_code == 200


def test_a_change_from_an_old_copy_is_refused(api):
    send(api.surveyor, "/api/claims/CL-0115/status", APPROVE, "1")
    late = send(api.ops_lead, "/api/claims/CL-0115/status", {"status": "REJECTED", "decision": 0, "comment": "No"}, "1")
    assert late.status_code == 409
    assert late.json() == {
        "error": "version_conflict",
        "current_version": 2,
        "detail": "This claim changed while you were looking at it. Reload to see the latest.",
    }
    assert api.viewer.get("/api/claims/CL-0115").json()["status"] == "APPROVED"  # the first one stands


def test_a_bad_if_match_is_explained(api):
    assert send(api.surveyor, "/api/claims/CL-0115/status", APPROVE, "latest").status_code == 400


def test_without_if_match_a_change_goes_through_as_before(api):
    send(api.surveyor, "/api/claims/CL-0115/status", APPROVE)
    assert send(api.ops_lead, "/api/claims/CL-0115/status", {"status": "SETTLED", "decision": 1}).status_code == 200


def test_two_updates_at_the_same_moment_with_one_version_give_one_success(api):
    start, answers = threading.Barrier(2), []
    bodies = [APPROVE, {"status": "REJECTED", "decision": 0, "comment": "Not covered"}]

    def post(body, who):
        with TestClient(app) as c:
            start.wait()
            answers.append(c.post("/api/claims/CL-0115/status", json=body, headers={**who.headers, "If-Match": "1"}).status_code)

    threads = [threading.Thread(target=post, args=(b, w)) for b, w in zip(bodies, (api.surveyor, api.ops_lead), strict=True)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(answers) == [200, 409]
    assert version(api) == 2


def test_pricing_documents_and_a_quotation_all_raise_it(api):
    from tests.conftest import PDF, b64

    assert (
        send(api.surveyor, "/api/claims/CL-0115/estimate", {"estimate": [{"item": "Door", "part_type": "metal", "amount_inr": 5000}]}, "1").json()[
            "version"
        ]
        == 2
    )
    owner = api.customer("MP-1004")  # Kavya: CL-0114 waits on her driving licence
    docs = send(owner, "/api/claims/CL-0114/documents", {"documents": ["DRIVING_LICENCE"]}, "1")
    assert docs.status_code == 200 and docs.json()["version"] == 2  # one raise, though the engine ran again
    quote = {"filename": "q.pdf", "content_type": "application/pdf", "data_base64": b64(PDF), "issuer": "OMR Motors"}
    assert send(owner, "/api/claims/CL-0114/quotation", quote, "1").status_code == 409
    assert send(owner, "/api/claims/CL-0114/quotation", quote, "2").json()["version"] == 3


def test_the_customers_choice_raises_it(api):
    r = api.ops_lead.post(
        "/api/claims",
        {
            "claim_id": "NC-1",
            "policy_no": "MP-1009",
            "claim_type": "accident",
            "incident_date": "2026-12-10",
            "reported_at": "2026-12-10T12:00:00",
            "garage_id": "G-09",
            "documents_submitted": ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
            "estimate": [{"item": "Bumper", "part_type": "plastic", "amount_inr": 4000}],
        },
    ).json()
    assert r["status"] == "CUSTOMER_CONFIRMATION_PENDING"
    sameer = api.customer("MP-1009")
    assert send(sameer, "/api/claims/NC-1/customer-decision", {"decision": "withdraw"}, "1").json()["version"] == 2


def test_the_sla_run_raises_it(api):
    with Session(models.engine) as s:
        actions = run_sla(s, "2026-12-12T18:00:00")
    changed = {a["claim_id"] for a in actions if a["action"] in ("REMINDER_SENT", "AUTO_CLOSED")}
    assert changed and all(version(api, c) == 2 for c in changed)

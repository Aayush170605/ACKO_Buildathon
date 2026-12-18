"""Claims through the API: the brief's contract, the customer and surveyor flows, and the bugs fixed in the upgrade."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select, text

from backend import models, seed
from Demo_CheckingScript import CASES, claim, same, ui_claim

from .conftest import PDF, PNG, b64

LINES = [
    {"item": "Door", "part_type": "metal", "amount_inr": 12000},
    {"item": "Paint", "part_type": "paint", "amount_inr": 4000},
    {"item": "Labour", "part_type": "labour", "amount_inr": 2000},
]
DOCS = ["RC", "DRIVING_LICENCE", "PHOTOS"]
QUOTE = {"filename": "quote.pdf", "content_type": "application/pdf", "data_base64": b64(PDF), "issuer": "OMR Motors"}


def templates(api, claim_id):
    return [n["template"] for n in api.ops_lead.get(f"/api/notifications?claim_id={claim_id}").json()["notifications"]]


# ---------- the brief's contract ----------


@pytest.mark.parametrize("body, want, why", CASES, ids=[c[0]["claim_id"] for c in CASES])
def test_hand_worked_claims(api, body, want, why):
    r = api.ops_lead.post("/api/claims", body)
    assert r.status_code == 201
    got = r.json()
    assert [f for f in want if not same(f, got[f], want[f])] == [], f"{why}: {got}"


def kit(name):
    return json.loads((seed.DATA_DIR / name).read_text())


PRACTICE = {c["claim_id"]: c for c in kit("practice_claims.json")["claims"]}


@pytest.mark.parametrize("want", kit("practice_expected.json")["expected"], ids=lambda w: w["claim_id"])
def test_practice_claims(api, want):
    got = api.ops_lead.post("/api/claims", PRACTICE[want["claim_id"]]).json()
    fields = ("status", "flags", "estimated_payable_inr", "missing_documents", "notifications")
    assert set(got) == {"claim_id", *fields}
    assert all(same(f, got[f], want[f]) for f in fields), got


def test_an_empty_estimate_still_follows_the_rules(api):
    r = api.ops_lead.post("/api/claims", claim("DC-11", "MP-1009", "accident", "2026-12-10", "2026-12-10T12:00:00", "G-09", [])).json()
    assert (r["status"], r["estimated_payable_inr"]) == ("CUSTOMER_CONFIRMATION_PENDING", 0)


def test_posting_the_same_id_again_replaces_the_claim(api):
    first = claim("X-1", "MP-1004", "glass", "2026-12-10", "2026-12-10T12:00:00", "G-05", [("Windscreen", "glass", 9000)])
    api.ops_lead.post("/api/claims", first)
    before = api.ops_lead.get("/api/claims/X-1").json()
    api.ops_lead.post("/api/claims", first)
    after = api.ops_lead.get("/api/claims/X-1").json()
    assert after.pop("version") == before.pop("version") + 1  # it goes on counting, so an open page sees the change (CP-19)
    assert after == before
    assert templates(api, "X-1") == ["APPROVED", "ACK"]


# ---------- claim numbers ----------

BASIC = {
    "policy_no": "MP-1004",
    "claim_type": "glass",
    "incident_date": "2026-12-10",
    "garage_id": "G-05",
    "documents_submitted": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "estimate": [{"item": "Windscreen", "part_type": "glass", "amount_inr": 9000}],
}


def test_the_first_new_claim_after_a_reset_is_cl_0117(api):
    assert api.ops_lead.post("/api/claims", BASIC).json()["claim_id"] == "CL-0117"
    api.ops_lead.post("/api/admin/reset")
    assert api.ops_lead.post("/api/claims", BASIC).json()["claim_id"] == "CL-0117"


def test_twenty_claims_at_once_get_twenty_numbers(api):
    with ThreadPoolExecutor(20) as pool:
        answers = list(pool.map(lambda _: api.ops_lead.post("/api/claims", BASIC), range(20)))
    assert {r.status_code for r in answers} == {201}
    assert len({r.json()["claim_id"] for r in answers}) == 20


def test_a_number_used_by_hand_is_skipped(api):
    api.ops_lead.post("/api/claims", {**BASIC, "claim_id": "CL-0118"})
    assert [api.ops_lead.post("/api/claims", BASIC).json()["claim_id"] for _ in range(2)] == ["CL-0117", "CL-0119"]


@pytest.mark.usefixtures("filed_on_12_dec")
def test_the_same_id_posted_at_once_leaves_one_complete_claim(api):
    with ThreadPoolExecutor(8) as pool:
        codes = {r.status_code for r in pool.map(lambda _: api.ops_lead.post("/api/claims", {**BASIC, "claim_id": "CL-0500"}), range(8))}
    assert codes == {201}
    assert len(api.ops_lead.get("/api/claims/CL-0500").json()["events"]) == 2
    assert templates(api, "CL-0500") == ["APPROVED", "ACK"]


# ---------- reset ----------


def test_reset_restores_the_data_kit_and_keeps_logins_and_copilot_log(api, session):
    api.ops_lead.post("/api/claims", BASIC)
    api.customer("MP-1001").post("/api/claims/CL-0112/quotation", QUOTE)
    session.add(models.AgentRun(claim_id="CL-0115", surveyor="Aarushi", started_at="2026-12-12T10:00:00"))
    session.commit()
    assert api.ops_lead.post("/api/admin/reset").json() == {}
    count = {
        m.__tablename__: session.scalar(select(func.count()).select_from(m))
        for m in (models.Policy, models.Garage, models.Claim, models.Notification, models.Attachment, models.AgentRun, models.User)
    }
    assert count == {"policies": 12, "garages": 11, "claims": 13, "notifications": 0, "attachments": 0, "agent_runs": 1, "users": 3}


def test_a_reset_that_fails_changes_nothing(api, session, monkeypatch):
    new = api.ops_lead.post("/api/claims", BASIC).json()["claim_id"]
    real, calls = seed._add_claim, []

    def breaks_halfway(s, c):
        calls.append(c)
        if len(calls) == 5:
            raise RuntimeError("disk full")
        real(s, c)

    monkeypatch.setattr(seed, "_add_claim", breaks_halfway)
    with pytest.raises(RuntimeError, match="disk full"):
        seed.reset()
    assert session.get(models.Claim, new) is not None
    assert api.ops_lead.post("/api/claims", BASIC).json()["claim_id"] == "CL-0118"  # the numbering went on too


def test_a_reset_does_not_wait_forever(api, session, monkeypatch):
    monkeypatch.setattr(seed, "RESET_LOCK_TIMEOUT", "100ms")
    session.execute(select(models.Claim)).all()  # an open transaction somewhere else
    assert api.ops_lead.post("/api/admin/reset").status_code == 503
    session.rollback()
    assert api.ops_lead.post("/api/admin/reset").status_code == 200


def test_seeding_again_changes_nothing(api, session):
    api.ops_lead.post("/api/claims", BASIC)
    hashes = select(models.User.username, models.User.password_hash).order_by(models.User.username)
    before = session.execute(hashes).all()
    seed.seed_if_empty()
    assert session.scalar(select(func.count()).select_from(models.Claim)) == 14
    assert session.execute(hashes).all() == before


def test_synthetic_claims_are_only_added_by_hand(api, session):
    demo = select(func.count()).select_from(models.Claim).where(models.Claim.claim_id.like("CL-09%"))
    assert session.scalar(demo) == 0
    assert seed.insert_synthetic_once("demo_claims.json") == ["CL-0901", "CL-0902", "CL-0903", "CL-0904"]
    assert seed.insert_synthetic_once("demo_claims.json") == []
    assert session.scalar(demo) == 4


# ---------- quotation → pricing → decision ----------


@pytest.mark.parametrize(
    "change, message",
    [
        ({"data_base64": b64(b"just some text, not a pdf")}, "PDF or a photo"),
        ({"issuer": " "}, "Tell us which garage"),
        ({"data_base64": "%%%"}, "couldn't read"),
        ({"data_base64": ""}, "empty"),
        ({"data_base64": b64(b"%PDF" + b"x" * (5 * 1024 * 1024))}, "over 5 MB"),
    ],
)
def test_a_bad_quotation_is_refused_and_nothing_is_filed(api, change, message):
    r = api.customer("MP-1004").post("/api/claims", ui_claim("MP-1004", "G-05", DOCS, {**QUOTE, **change}))
    assert r.status_code == 400 and message in r.json()["detail"]
    assert api.ops_lead.get("/api/health").json()["claims"] == 13


def test_a_quotation_is_priced_and_fast_tracked(api):
    customer = api.customer("MP-1004")
    r = customer.post("/api/claims", ui_claim("MP-1004", "G-05", DOCS, QUOTE)).json()
    assert (r["status"], r["missing_documents"], r["flags"]) == ("MANUAL_REVIEW", [], [])
    url = f"/api/claims/{r['claim_id']}"

    detail = api.surveyor.get(url).json()
    assert "REPAIR_ESTIMATE" in detail["documents_submitted"]
    file = api.surveyor.get(detail["attachments"][0]["url"])
    assert (file.content, file.headers["content-type"]) == (PDF, "application/pdf")
    assert [c["has_quotation"] for c in api.surveyor.get("/api/claims").json()["claims"] if c["claim_id"] == r["claim_id"]] == [True]

    assert api.viewer.post(f"{url}/estimate", {"estimate": LINES}).status_code == 403
    priced = api.surveyor.post(f"{url}/estimate", {"estimate": LINES, "comment": "matches quote"}).json()
    assert (priced["status"], priced["approved_amount_inr"]) == ("FAST_TRACK_APPROVED", 13000)
    assert sorted(templates(api, r["claim_id"])) == ["ACK", "APPROVED"]
    assert api.surveyor.post(f"{url}/estimate", {"estimate": LINES}).status_code == 409
    assert customer.post(f"{url}/quotation", QUOTE).status_code == 409
    assert customer.post(f"{url}/documents", {"documents": ["RC"]}).status_code == 409


def test_garage_first_quotation_later_then_the_bonus_advice(api):
    customer = api.customer("MP-1009")
    r = customer.post("/api/claims", ui_claim("MP-1009", "G-09", DOCS)).json()
    assert (r["status"], r["missing_documents"]) == ("DOCS_PENDING", ["REPAIR_ESTIMATE"])
    url = f"/api/claims/{r['claim_id']}"
    photo = {"filename": "photo.png", "content_type": "image/png", "data_base64": b64(PNG), "issuer": "Malviya Nagar Motors"}
    assert customer.post(f"{url}/quotation", photo).json()["status"] == "MANUAL_REVIEW"
    d = api.surveyor.post(
        f"{url}/estimate",
        {
            "estimate": [
                {"item": "Front bumper", "part_type": "plastic", "amount_inr": 4000},
                {"item": "Paint", "part_type": "paint", "amount_inr": 2000},
            ]
        },
    ).json()
    assert d["status"] == "CUSTOMER_CONFIRMATION_PENDING" and "NCB_ADVISORY" in d["flags"]
    assert "NCB_ADVISORY" in templates(api, r["claim_id"])
    assert customer.post(f"{url}/customer-decision", {"decision": "maybe"}).status_code == 400
    assert customer.post(f"{url}/customer-decision", {"decision": "proceed"}).json()["status"] == "FAST_TRACK_APPROVED"
    assert customer.post(f"{url}/customer-decision", {"decision": "proceed"}).status_code == 409


def test_the_customer_can_withdraw_and_keep_the_bonus(api):
    api.ops_lead.post("/api/claims", CASES[0][0])
    d = api.customer("MP-1009").post("/api/claims/DC-01/customer-decision", {"decision": "withdraw"}).json()
    assert d["status"] == "WITHDRAWN"


def test_missing_documents_arrive_one_by_one(api):
    customer = api.customer("MP-1001")
    url = "/api/claims/CL-0112"
    assert customer.post(f"{url}/documents", {"documents": ["FIR"]}).status_code == 400
    assert customer.post(f"{url}/documents", {"documents": ["PHOTOS"]}).json()["status"] == "DOCS_PENDING"
    assert customer.post(f"{url}/documents", {"documents": ["REPAIR_ESTIMATE"]}).json()["status"] == "MANUAL_REVIEW"
    d = api.surveyor.get(url).json()
    assert d["flags"] == ["LATE_INTIMATION"] and "₹11,500" in d["engine_reason"]


@pytest.mark.parametrize(
    "lines, code",
    [([], 400), ([{"item": "x", "part_type": "carpet", "amount_inr": 10}], 400), ([{"item": "x", "part_type": "metal", "amount_inr": 0}], 400)],
)
def test_bad_pricing_lines(api, lines, code):
    assert api.surveyor.post("/api/claims/CL-0115/estimate", {"estimate": lines}).status_code == code


# ---------- a person decides ----------


def test_a_rejection_needs_a_written_reason(api):
    url = "/api/claims/CL-0115/status"
    assert api.surveyor.post(url, {"status": "REJECTED", "decision": 0}).status_code == 400
    assert api.surveyor.post(url, {"status": "REJECTED", "decision": 1, "comment": "no"}).status_code == 400
    d = api.surveyor.post(url, {"status": "REJECTED", "decision": 0, "comment": "Damage is older than the policy"}).json()
    assert d["status"] == "REJECTED" and d["events"][-1]["actor"] == "ops:Aarushi"
    message = api.ops_lead.get("/api/notifications?claim_id=CL-0115").json()["notifications"][0]["message"]
    assert "Reason from Aarushi: Damage is older than the policy" in message


def test_an_approval_needs_the_decision_flag(api):
    url = "/api/claims/CL-0115/status"
    assert api.surveyor.post(url, {"status": "APPROVED"}).status_code == 400
    d = api.surveyor.post(url, {"status": "APPROVED", "decision": 1, "approved_amount_inr": 21600}).json()
    assert (d["status"], d["approved_amount_inr"]) == ("APPROVED", 21600)
    assert templates(api, "CL-0115") == ["APPROVED"]


def test_a_note_lands_in_the_audit_trail(api):
    d = api.surveyor.post("/api/claims/CL-0115/note", {"comment": "Called the garage"}).json()
    assert (d["events"][-1]["actor"], d["events"][-1]["note"]) == ("ops:Aarushi", "Called the garage")


def test_payout_preview_matches_the_engine(api):
    body = {"policy_no": "MP-1004", "claim_type": "accident", "incident_date": "2026-12-10", "estimate": LINES}
    assert api.customer("MP-1004").post("/api/payout-preview", body).json()["payable_inr"] == 13000
    theft = api.ops_lead.post("/api/payout-preview", {"policy_no": "MP-1010", "claim_type": "theft", "incident_date": "2026-12-05"}).json()
    assert theft["payable_inr"] == 1_599_000
    assert api.ops_lead.post("/api/payout-preview", {**body, "policy_no": "MP-0"}).status_code == 404


@pytest.mark.parametrize("claim_id", ["CL-0101", "CL-0102", "CL-0103", "CL-0104", "CL-0106", "CL-0110"])
def test_the_breakdown_of_an_approved_claim_adds_up_to_what_was_approved(api, claim_id):
    """Both pages show "how we got this" for paid claims too. MP-1008 has two of them: counted as a third claim,
    they would lose their zero-dep cover and show less than was paid."""
    c = api.ops_lead.get(f"/api/claims/{claim_id}").json()
    body = {k: c[k] for k in ("policy_no", "claim_id", "claim_type", "incident_date", "estimate")}
    assert api.ops_lead.post("/api/payout-preview", body).json()["payable_inr"] == c["approved_amount_inr"]


def test_a_new_claim_still_counts_every_approved_one(api):
    """Zero-dep covers two approved claims a year, so on MP-1008 the next one loses it."""
    body = {"policy_no": "MP-1008", "claim_type": "accident", "incident_date": "2026-12-10", "estimate": LINES}
    assert api.ops_lead.post("/api/payout-preview", body).json()["zero_dep_applied"] is False


def test_the_queue_shows_the_payout_of_the_claim_page(api):
    """It used to show the whole repair bill for claims the engine hadn't described: CL-0115 had 33,000 in the queue and 21,600 on its page."""
    rows = {c["claim_id"]: c for c in api.viewer.get("/api/claims").json()["claims"]}
    assert rows["CL-0115"]["payout_inr"] == 21_600
    for c in rows.values():
        if c["status"] in ("REJECTED", "AUTO_CLOSED", "WITHDRAWN"):
            assert c["payout_inr"] == 0
        else:
            body = {k: c[k] for k in ("policy_no", "claim_id", "claim_type", "incident_date", "estimate")}
            assert c["payout_inr"] == api.viewer.post("/api/payout-preview", body).json()["payable_inr"], c["claim_id"]


def test_the_queue_has_no_payout_before_the_quotation_is_priced(api):
    filed = api.customer("MP-1004").post("/api/claims", ui_claim("MP-1004", "G-05", DOCS, QUOTE)).json()
    rows = {c["claim_id"]: c for c in api.surveyor.get("/api/claims").json()["claims"]}
    assert rows[filed["claim_id"]]["payout_inr"] is None


def test_a_customer_never_gets_the_queue_s_payout(api):
    """₹0 on a claim "in review" would give away that the engine recommends a rejection."""
    no_licence = {**ui_claim("MP-1004", "G-05", DOCS, QUOTE), "driver_had_valid_licence": False}
    filed = api.customer("MP-1004").post("/api/claims", no_licence).json()
    queue = {c["claim_id"]: c for c in api.surveyor.get("/api/claims").json()["claims"]}
    assert (queue[filed["claim_id"]]["status"], queue[filed["claim_id"]]["payout_inr"]) == ("REJECT_RECOMMENDED", 0)
    mine = api.customer("MP-1004").get("/api/claims").json()["claims"]
    assert filed["claim_id"] in [c["claim_id"] for c in mine] and all("payout_inr" not in c for c in mine)


def test_the_activity_list_is_every_claim_s_history_newest_first(api):
    api.surveyor.post("/api/claims/CL-0115/note", {"comment": "Called the garage"})
    events = api.viewer.get("/api/events").json()["events"]
    first = {k: events[0][k] for k in ("claim_id", "holder_first_name", "actor", "note")}
    assert first == {"claim_id": "CL-0115", "holder_first_name": "Sneha", "actor": "ops:Aarushi", "note": "Called the garage"}
    assert [e["at"] for e in events] == sorted((e["at"] for e in events), reverse=True)
    claims = api.viewer.get("/api/claims").json()["claims"]
    assert len(events) == sum(len(api.viewer.get(f"/api/claims/{c['claim_id']}").json()["events"]) for c in claims)
    assert len(api.viewer.get("/api/events?limit=2").json()["events"]) == 2
    assert api.viewer.get("/api/events?limit=0").status_code == 422


def test_the_preview_only_takes_a_claim_of_the_same_policy(api):
    body = {"policy_no": "MP-1004", "claim_id": "CL-0101", "claim_type": "accident", "incident_date": "2026-12-10", "estimate": LINES}
    assert api.customer("MP-1004").post("/api/payout-preview", body).status_code == 404


# ---------- bugs found before the upgrade ----------


def test_the_surveyor_s_own_text_is_sent_when_no_document_is_missing(api):
    """B2: it used to be replaced by a standard sentence."""
    body = {"status": "DOCS_PENDING", "comment": "blurry photo", "customer_message": "Hi Rahul, could you send a sharper photo?"}
    api.surveyor.post("/api/claims/CL-0115/status", body)
    assert api.ops_lead.get("/api/notifications?claim_id=CL-0115").json()["notifications"][0]["message"] == body["customer_message"]


@pytest.mark.parametrize(
    "claim_id, comment, expected",
    [
        ("CL-0112", "", "We still need your"),
        ("CL-0115", "a sharper photo", "needs more from you: a sharper photo"),
        ("CL-0115", "", "one more thing"),
    ],
)
def test_standard_text_when_the_surveyor_wrote_none(api, claim_id, comment, expected):
    api.surveyor.post(f"/api/claims/{claim_id}/status", {"status": "DOCS_PENDING", "comment": comment})
    assert expected in api.ops_lead.get(f"/api/notifications?claim_id={claim_id}").json()["notifications"][0]["message"]


@pytest.mark.parametrize(
    "change",
    [
        {"incident_date": "10/12/2026"},
        {"incident_date": "2026-02-30"},
        {"incident_date": "20261210"},
        {"claim_type": "alien"},
        {"reported_at": "yesterday"},
        {"reported_at": "2026-12-12T18:00:00+05:30"},
    ],
)
def test_bad_claim_details_are_refused(api, change):
    """B3 and B6: a bad date was a server error, and any claim type was accepted."""
    assert api.ops_lead.post("/api/claims", {**BASIC, **change}).status_code == 422


def test_sorting(api):
    """B4: sort=events and sort=approved_amount_inr were server errors."""
    claims = api.ops_lead.get("/api/claims?sort=approved_amount_inr").json()["claims"]
    amounts = [c["approved_amount_inr"] for c in claims]
    paid = [a for a in amounts if a is not None]
    assert paid and amounts == sorted(paid, reverse=True) + [None] * (len(amounts) - len(paid))
    dates = [c["reported_at"] for c in api.ops_lead.get("/api/claims").json()["claims"]]
    assert dates == sorted(dates, reverse=True)
    assert api.ops_lead.get("/api/claims?sort=events").status_code == 400


def test_filters(api):
    claims = api.ops_lead.get("/api/claims?status=DOCS_PENDING&policy_no=mp-1001").json()["claims"]
    assert [c["claim_id"] for c in claims] == ["CL-0112"]


def test_an_unknown_status_is_refused(api):
    """B5: any text was accepted, e.g. BANANA."""
    assert api.surveyor.post("/api/claims/CL-0115/status", {"status": "BANANA"}).status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"description": "a\x00b"},
        {"estimate": [{"item": "x", "part_type": "glass", "amount_inr": 3_000_000_000}], "claim_id": "BIG", "incident_date": "2026-12-10"},
    ],
)
def test_values_the_database_cannot_store(api, change):
    r = api.ops_lead.post("/api/claims", {**BASIC, **change})
    assert r.status_code in (201, 400)  # a clear answer, never a server error
    if r.status_code == 400:
        assert "can't be stored" in r.json()["detail"]


def test_unknown_things_are_404(api):
    assert api.ops_lead.post("/api/claims", {**BASIC, "policy_no": "MP-0"}).status_code == 404
    for path in ("/api/claims/CL-0", "/api/policies/MP-0", "/api/attachments/999", "/api/agent/runs/999"):
        assert api.ops_lead.get(path).status_code == 404


def test_foreign_keys_are_enforced(session):
    with pytest.raises(Exception, match="fk_claims_policy_no_policies"):
        session.execute(
            text(
                "INSERT INTO claims (claim_id, policy_no, claim_type, incident_date, reported_at, garage_id, status, status_updated_at, created_at) "
                "VALUES ('Z', 'nobody', 'glass', '', '', '', 'NEW', '', '')"
            )
        )


def test_the_list_can_come_one_page_at_a_time(api):
    whole = api.viewer.get("/api/claims?sort=claim_id").json()
    assert "total" not in whole  # without paging the answer is as before
    page = api.viewer.get("/api/claims?sort=claim_id&limit=5&offset=5").json()
    assert page["total"] == len(whole["claims"]) and [c["claim_id"] for c in page["claims"]] == [c["claim_id"] for c in whole["claims"][5:10]]
    assert api.viewer.get("/api/claims?limit=0").status_code == 422 and api.viewer.get("/api/claims?offset=-1").status_code == 422
    mine = api.customer("MP-1004").get("/api/claims?limit=1").json()
    assert mine["total"] == 2 and len(mine["claims"]) == 1  # a customer's pages hold only their own claims

"""The outbox by email (CP-20), with a stand-in mail server: nothing leaves the machine."""

from dataclasses import replace

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend import mail, models, seed, worker
from backend.sla import run_sla

FAST_TRACK = {
    "policy_no": "MP-1004",
    "claim_type": "glass",
    "incident_date": "2026-12-10",
    "garage_id": "G-07",
    "documents_submitted": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "estimate": [{"item": "Windscreen", "part_type": "glass", "amount_inr": 9000}],
}


@pytest.fixture
def smtp(monkeypatch):
    """smtp.sent: the emails it took. smtp.down = True: it refuses connections."""

    class Server:
        sent: list = []
        down = False
        seen_hosts: list = []

        def __init__(self, host, port, timeout):
            if Server.down:
                raise ConnectionRefusedError("Mailpit is stopped")
            Server.seen_hosts.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def send_message(self, m):
            Server.sent.append(m)

    Server.sent, Server.down, Server.seen_hosts = [], False, []
    monkeypatch.setattr(mail.smtplib, "SMTP", Server)
    monkeypatch.setattr(mail, "settings", replace(mail.settings, smtp_host="mailpit", smtp_port=1025))
    return Server


def outbox(api, claim_id):
    return api.viewer.get(f"/api/notifications?claim_id={claim_id}").json()["notifications"]


def due_now(session):
    session.execute(update(models.Job).where(models.Job.status == "queued").values(run_at=func.now()))
    session.commit()


@pytest.mark.usefixtures("filed_on_12_dec")
def test_a_fast_track_claim_is_emailed_by_the_worker(api, smtp):
    claim = api.customer("MP-1004").post("/api/claims", FAST_TRACK).json()
    assert claim["status"] == "FAST_TRACK_APPROVED"
    assert {n["delivery_status"] for n in outbox(api, claim["claim_id"])} == {"pending"}  # the request sends nothing
    worker.drain()
    sent = {m["Subject"]: m for m in smtp.sent}
    assert set(sent) == {f"We have your claim {claim['claim_id']}", f"Claim {claim['claim_id']} is approved"}
    m = sent[f"Claim {claim['claim_id']} is approved"]
    assert (
        m["To"] == "mp-1004@example.test" and m["Message-ID"].startswith("<notification-") and "₹8,000" in m.get_content()
    )  # ₹9,000 of glass less the ₹1,000 share
    rows = outbox(api, claim["claim_id"])
    assert {(n["delivery_status"], n["attempts"]) for n in rows} == {("sent", 1)} and all(n["sent_at"] for n in rows)
    assert smtp.seen_hosts == [("mailpit", 1025)] * 2


def test_the_customers_real_email_is_never_used(api, smtp):
    claim = api.customer("MP-1004").post("/api/claims", FAST_TRACK).json()
    worker.drain()
    assert all(m["To"].endswith("@example.test") for m in smtp.sent)
    assert "kavya@gmail.com" not in str([n["to_address"] for n in outbox(api, claim["claim_id"])])


def test_a_message_and_its_email_are_saved_together(session):
    mail.notify(session, "CL-0115", "MP-1010", "ACK", "customer", "hello", "2026-12-17T10:00:00")
    session.rollback()
    assert session.scalar(select(func.count()).select_from(models.Notification)) == 0
    assert session.scalar(select(func.count()).select_from(models.Job)) == 0


def test_after_a_reset_emails_still_go_out(api, smtp):
    api.customer("MP-1004").post("/api/claims", FAST_TRACK)
    seed.reset()  # message ids start at 1 again; the old "outbox:1" job must not swallow the new message 1
    claim = api.customer("MP-1004").post("/api/claims", FAST_TRACK).json()
    worker.drain()
    assert {n["delivery_status"] for n in outbox(api, claim["claim_id"])} == {"sent"}


def test_with_the_mail_server_down_filing_works_and_the_email_follows_later(api, smtp, session):
    smtp.down = True
    claim = api.customer("MP-1004").post("/api/claims", FAST_TRACK)
    assert claim.status_code == 201
    worker.drain()
    rows = outbox(api, claim.json()["claim_id"])
    assert {n["delivery_status"] for n in rows} == {"failed"} and "Mailpit is stopped" in str(
        session.scalars(select(models.Notification.last_error)).all()
    )
    smtp.down = False
    due_now(session)  # instead of waiting for the retry
    worker.drain()
    assert {(n["delivery_status"], n["attempts"]) for n in outbox(api, claim.json()["claim_id"])} == {("sent", 2)}


def test_an_email_that_never_goes_out_is_marked_dead(api, smtp, session):
    smtp.down = True
    claim = api.customer("MP-1004").post("/api/claims", FAST_TRACK).json()
    for _ in range(mail.TRIES):
        due_now(session)
        worker.drain()
    rows = outbox(api, claim["claim_id"])
    assert {(n["delivery_status"], n["attempts"]) for n in rows} == {("dead", mail.TRIES)}


def test_a_sent_or_deleted_message_is_not_sent_again(api, smtp, session):
    claim = api.customer("MP-1004").post("/api/claims", FAST_TRACK).json()
    worker.drain()
    first = len(smtp.sent)
    ids = [n["id"] for n in outbox(api, claim["claim_id"])]
    with Session(models.engine) as s, s.begin():
        for n_id in ids:  # the same jobs again, as after a worker that died before it could say "done"
            mail.queue.enqueue(s, mail.KIND, {"notification_id": n_id})
        mail.queue.enqueue(s, mail.KIND, {"notification_id": 999})
    worker.drain()
    assert len(smtp.sent) == first


def test_a_recommended_rejection_sends_only_the_acknowledgement(api, smtp):
    r = api.ops_lead.post(
        "/api/claims",
        {**FAST_TRACK, "policy_no": "MP-1004", "claim_id": "RJ-1", "reported_at": "2026-12-10T12:00:00", "declarations": {"alcohol_involved": True}},
    ).json()
    assert r["status"] == "REJECT_RECOMMENDED"
    worker.drain()
    assert [m["Subject"] for m in smtp.sent] == ["We have your claim RJ-1"]


def test_messages_for_the_ops_lead_go_to_the_team_address(api, smtp, session):
    with Session(models.engine) as s:
        run_sla(s, "2026-12-12T18:00:00")
    worker.drain()
    breach = [m for m in smtp.sent if m["Subject"].startswith("Overdue")]
    assert breach and {m["To"] for m in breach} == {"ops-team@example.test"}


@pytest.mark.parametrize(
    "host, to, allowed, refused",
    [
        ("mailpit", "mp-1001@example.test", False, None),
        ("localhost", "ops-team@example.test", False, None),
        ("smtp.gmail.com", "mp-1001@example.test", False, "mail server smtp.gmail.com"),
        ("smtp.gmail.com", "mp-1001@example.test", True, None),
        ("mailpit", "kavya@gmail.com", True, "made-up @example.test"),
    ],
)
def test_only_safe_servers_and_made_up_addresses(monkeypatch, host, to, allowed, refused):
    monkeypatch.setattr(mail, "settings", replace(mail.settings, allow_external_smtp=allowed))
    if refused:
        with pytest.raises(mail.MailRefused, match=refused):
            mail.check_allowed(host, to)
    else:
        mail.check_allowed(host, to)

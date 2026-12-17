"""The SLA job (S1-S3) just under and exactly at each limit."""

import pytest
from sqlalchemy import delete, select

from backend import models
from backend.sla import run_sla

NOW = "2026-12-12T18:00:00"


@pytest.fixture
def one_claim(session):
    """Keep a single claim and set its clock."""

    def make(status, since, reminders=0, last=None):
        session.execute(delete(models.ClaimEvent).where(models.ClaimEvent.claim_id != "CL-0111"))
        session.execute(delete(models.Claim).where(models.Claim.claim_id != "CL-0111"))
        c = session.get(models.Claim, "CL-0111")
        c.status, c.status_updated_at, c.reminders_sent, c.last_reminder_at = status, since, reminders, last
        session.commit()
        return c

    return make


def actions(session, now=NOW):
    return [a["action"] for a in run_sla(session, now)]


def test_seed_data_at_the_brief_s_time(api):
    result = api.ops_lead.post("/api/admin/run-sla", {"now": NOW}).json()["actions"]
    assert {(a["claim_id"], a["action"]) for a in result} == {("CL-0111", "REMINDER_SENT"), ("CL-0113", "AUTO_CLOSED"), ("CL-0115", "SLA_BREACH")}
    assert api.ops_lead.post("/api/admin/run-sla", {"now": NOW}).json()["actions"] == []  # never twice


@pytest.mark.parametrize("since, expected", [("2026-12-09T18:00:01", []), ("2026-12-09T18:00:00", ["REMINDER_SENT"])])
def test_s1_reminder_after_72_hours(session, one_claim, since, expected):
    one_claim("DOCS_PENDING", since)
    assert actions(session) == expected


def test_s1_counts_from_the_last_reminder(session, one_claim):
    c = one_claim("DOCS_PENDING", "2026-12-01T00:00:00", reminders=1, last="2026-12-10T00:00:00")
    assert actions(session) == []
    assert actions(session, "2026-12-13T00:00:00") == ["REMINDER_SENT"]
    session.refresh(c)
    assert (c.reminders_sent, c.last_reminder_at) == (2, "2026-12-13T00:00:00")


@pytest.mark.parametrize("since, expected", [("2026-11-27T18:00:01", []), ("2026-11-27T18:00:00", ["AUTO_CLOSED"])])
def test_s2_auto_close_after_3_reminders_and_15_days(session, one_claim, since, expected):
    one_claim("DOCS_PENDING", since, reminders=3, last="2026-12-12T00:00:00")
    assert actions(session) == expected


def test_s2_needs_all_three_reminders(session, one_claim):
    one_claim("DOCS_PENDING", "2026-11-01T00:00:00", reminders=2, last="2026-12-12T00:00:00")
    assert actions(session) == []


@pytest.mark.parametrize("status", ["MANUAL_REVIEW", "SENIOR_REVIEW"])
def test_s3_alert_after_more_than_48_hours_and_only_once(session, one_claim, status):
    one_claim(status, "2026-12-10T18:00:00")
    assert actions(session) == []  # exactly 48 hours is still in time
    assert actions(session, "2026-12-12T18:00:01") == ["SLA_BREACH"]
    assert actions(session, "2026-12-12T19:00:00") == []
    alert = session.execute(select(models.Notification)).scalar_one()
    assert (alert.template, alert.to_role) == ("SLA_BREACH", "ops_lead")


def test_s3_starts_again_after_a_status_change(session, one_claim):
    c = one_claim("MANUAL_REVIEW", "2026-12-01T00:00:00")
    assert actions(session) == ["SLA_BREACH"]
    c.status_updated_at = "2026-12-13T00:00:00"
    session.commit()
    assert actions(session, "2026-12-16T00:00:00") == ["SLA_BREACH"]


def test_decided_claims_are_left_alone(session, one_claim):
    one_claim("APPROVED", "2026-01-01T00:00:00")
    assert actions(session) == []


@pytest.mark.parametrize("now", ["tomorrow", "2026-13-01T00:00:00", "2026-12-12T18:00:00Z"])
def test_a_bad_time_is_refused(api, now):
    assert api.ops_lead.post("/api/admin/run-sla", {"now": now}).status_code == 422


def test_without_a_time_it_uses_the_real_clock(api):
    assert "actions" in api.ops_lead.post("/api/admin/run-sla").json()

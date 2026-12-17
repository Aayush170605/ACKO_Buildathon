"""SLA job (B5): reminders, auto-close and breach alerts. Plain Python, no LLM."""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models

IST = timedelta(hours=5, minutes=30)


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace(" ", "T"))


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def run_sla(session: Session, now: str) -> list[dict]:
    """Run rules S1–S3 against every open claim. `now` is IST, no tz suffix.

    Returns [{"claim_id", "action": "REMINDER_SENT"|"AUTO_CLOSED"|"SLA_BREACH"}]
    Mutations (reminders_sent, last_reminder_at, status) are committed by the caller.
    """
    now_dt = _parse(now)
    actions: list[dict] = []
    claims = session.execute(select(models.Claim).order_by(models.Claim.claim_id)).scalars().all()

    for c in claims:
        since = now_dt - _parse(c.status_updated_at)

        # S3: MANUAL_REVIEW or SENIOR_REVIEW, more than 48 hours since status_updated_at.
        # Alert the ops lead once per review period — the hourly schedule must not repeat it.
        # Only alerts dated between the status change and `now` count, so an alert the real-time
        # scheduler wrote "later" never hides the result of an on-demand run with an earlier now.
        # Compared as datetimes, not strings ("T" vs space separators).
        already_alerted = any(
            _parse(c.status_updated_at) <= _parse(at) <= now_dt
            for at in session.execute(
                select(models.Notification.created_at).where(
                    models.Notification.claim_id == c.claim_id,
                    models.Notification.template == "SLA_BREACH",
                )
            ).scalars()
        )
        if c.status in ("MANUAL_REVIEW", "SENIOR_REVIEW") and since > timedelta(hours=48) and not already_alerted:
            actions.append({"claim_id": c.claim_id, "action": "SLA_BREACH"})
            session.add(
                models.Notification(
                    claim_id=c.claim_id,
                    template="SLA_BREACH",
                    to_role="ops_lead",
                    message=f"Claim {c.claim_id} in {c.status} for over 48 hours — review overdue.",
                    created_at=now,
                )
            )
            session.add(
                models.ClaimEvent(
                    claim_id=c.claim_id,
                    at=now,
                    actor="sla",
                    action="SLA_BREACH",
                    note="More than 48 hours in review — ops lead alerted.",
                )
            )

        if c.status != "DOCS_PENDING":
            continue

        last = c.last_reminder_at or c.status_updated_at
        since_last = now_dt - _parse(last)

        # S2: 3 reminders already sent and at least 15 days since status_updated_at
        if c.reminders_sent >= 3 and since >= timedelta(days=15):
            c.status = "AUTO_CLOSED"
            c.status_updated_at = now
            actions.append({"claim_id": c.claim_id, "action": "AUTO_CLOSED"})
            session.add(
                models.Notification(
                    claim_id=c.claim_id,
                    template="AUTO_CLOSED",
                    to_role="customer",
                    message=f"We didn't receive the documents for claim {c.claim_id}, so it's been closed. You can reply here to reopen it any time.",
                    created_at=now,
                )
            )
            session.add(
                models.ClaimEvent(
                    claim_id=c.claim_id,
                    at=now,
                    actor="sla",
                    action="STATUS_CHANGE",
                    from_status="DOCS_PENDING",
                    to_status="AUTO_CLOSED",
                    note="S2: 3 reminders sent and 15 days passed → auto-closed.",
                )
            )
            continue

        # S1: fewer than 3 reminders, at least 72 hours since the last one
        # (or since status_updated_at if no reminder has been sent)
        if c.reminders_sent < 3 and since_last >= timedelta(hours=72):
            c.reminders_sent += 1
            c.last_reminder_at = now
            actions.append({"claim_id": c.claim_id, "action": "REMINDER_SENT"})
            session.add(
                models.Notification(
                    claim_id=c.claim_id,
                    template="REMINDER",
                    to_role="customer",
                    message=f"Friendly reminder {c.reminders_sent} of 3: we still need documents for claim {c.claim_id} before we can pay out.",
                    created_at=now,
                )
            )
            session.add(
                models.ClaimEvent(
                    claim_id=c.claim_id,
                    at=now,
                    actor="sla",
                    action="REMINDER_SENT",
                    note=f"S1: reminder {c.reminders_sent} of 3 sent.",
                )
            )

    session.commit()
    return actions

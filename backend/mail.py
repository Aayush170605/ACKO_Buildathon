"""The outbox by email (CP-20).

notify() is the one way to write a message: the notification row and its email job go into the caller's
transaction, so a message exists exactly when the change behind it was saved, and an email job exists
exactly when the message does. The worker sends it (job outbox_dispatch); the request never waits for mail.

Safety: email only goes to made-up addresses ending in @example.test (the policy number for customers,
one team address for the ops lead), and only to Mailpit or this machine unless ALLOW_EXTERNAL_SMTP=true.
A customer's real email address is never used here.
"""

import smtplib
from email.message import EmailMessage

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from . import models, queue
from .models import engine
from .settings import settings
from .worker import handles

KIND = "outbox_dispatch"
DOMAIN = "@example.test"
TEAM = "ops-team" + DOMAIN
SENDER = "ClaimDesk <claims@claimdesk.example.test>"
LOCAL_HOSTS = ("mailpit", "localhost", "127.0.0.1")
TRIES = 10  # with the queue's backoff: about an hour and a half before it gives up
SUBJECTS = {
    "ACK": "We have your claim {claim}",
    "DOCS_MISSING": "Claim {claim}: we need a document from you",
    "APPROVED": "Claim {claim} is approved",
    "REJECTED": "About your claim {claim}",
    "NCB_ADVISORY": "Claim {claim}: is it worth claiming?",
    "REMINDER": "Reminder: claim {claim} is waiting for your documents",
    "AUTO_CLOSED": "Claim {claim} is closed",
    "SLA_BREACH": "Overdue: claim {claim} has waited more than 48 hours",
}


class MailRefused(Exception):
    """An address or a mail server we must not use."""


def address_for(policy_no: str, to_role: str) -> str:
    return f"{policy_no.lower()}{DOMAIN}" if to_role == "customer" else TEAM


def notify(s: Session, claim_id: str, policy_no: str, template: str, to_role: str, message: str, created_at: str) -> models.Notification:
    """Write a message and its email job in the caller's transaction."""
    n = models.Notification(
        claim_id=claim_id, template=template, to_role=to_role, message=message, created_at=created_at, to_address=address_for(policy_no, to_role)
    )
    s.add(n)
    s.flush()  # its id, for the job
    queue.enqueue(s, KIND, {"notification_id": n.id}, dedupe_key=f"outbox:{n.id}", max_attempts=TRIES)
    return n


def check_allowed(host: str, to: str) -> None:
    if host not in LOCAL_HOSTS and not settings.allow_external_smtp:
        raise MailRefused(f"Not sending to the mail server {host}: only {', '.join(LOCAL_HOSTS)} unless ALLOW_EXTERNAL_SMTP=true.")
    if not to.endswith(DOMAIN):
        raise MailRefused(f"Not sending to {to}: only made-up {DOMAIN} addresses.")


def email(n_id: int, to: str, template: str, claim_id: str, message: str) -> EmailMessage:
    m = EmailMessage()
    m["From"], m["To"] = SENDER, to
    m["Subject"] = SUBJECTS.get(template, "About your claim {claim}").format(claim=claim_id)
    m["Message-ID"] = f"<notification-{n_id}@claimdesk.local>"  # the same for every try, so a repeat is easy to spot
    m.set_content(f"{message}\n\nClaim {claim_id}\n\nClaimDesk is a demo. The people, policies and garages in it are made up.\n")
    return m


def _record(n_id: int, **values: object) -> None:
    with Session(engine) as s, s.begin():
        s.execute(update(models.Notification).where(models.Notification.id == n_id).values(attempts=models.Notification.attempts + 1, **values))


@handles(KIND, on_dead=lambda job, error: _gave_up(job))
def dispatch(job: queue.Claimed) -> None:
    """Send one message. Safe to run twice: a message that is gone (a reset) or already sent is skipped."""
    with Session(engine) as s:
        n = s.get(models.Notification, job.payload["notification_id"])
        if n is None or n.delivery_status == "sent":
            return
        n_id, to, mail = n.id, n.to_address or "", email(n.id, n.to_address or "", n.template, n.claim_id, n.message)
    # no transaction is open while the mail server answers
    try:
        check_allowed(settings.smtp_host, to)
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            smtp.send_message(mail)
    except Exception as e:
        _record(n_id, delivery_status="failed", last_error=f"{type(e).__name__}: {e}"[:2000])
        raise  # the queue tries again later
    _record(n_id, delivery_status="sent", sent_at=func.now(), last_error=None)


def _gave_up(job: queue.Claimed) -> None:
    with Session(engine) as s, s.begin():
        s.execute(update(models.Notification).where(models.Notification.id == job.payload["notification_id"]).values(delivery_status="dead"))

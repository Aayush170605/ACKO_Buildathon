"""Seed the database from the data kit in backend/data, and reset it back to exactly that.

Run once after the migrations:  python -m backend.seed
It fills an empty database and creates the staff logins and the customer accounts of customers.json.
Running it again changes nothing.
"""

import functools
import json
import re
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import models
from .settings import SettingsError, settings

DATA_DIR = Path(__file__).parent / "data"
# What a reset empties. Everything else stays: the copilot's run log is an audit record, and the logins
# are not claim data. Named one by one and without CASCADE, so a reset can never reach another table.
# idempotency_keys too: after a reset a saved answer could name a claim that no longer exists
RESET_TABLES = ("attachments", "notifications", "claim_events", "claims", "garages", "policies", "customers", "idempotency_keys")
RESET_LOCK_TIMEOUT = "10s"
SEED_LOCK = 170605  # any fixed number: two processes seeding at the same time wait for each other

STAFF = [  # username, display name, role. More logins: python -m backend.users (see docs/users.md)
    ("aayush", "Aayush", "ops_lead"),  # the admin; car insurance, so he can also decide claims
    ("aarushi", "Aarushi", "surveyor"),  # car insurance
    ("avinash", "Avinash", "viewer"),  # life insurance: can look at car claims, can't change them
]
PLACEHOLDER_PASSWORD = "change-me"  # noqa: S105 (refused outside dev and test)
MIN_PASSWORD = 8  # outside dev and test; a short demo password such as 123 is allowed on your own machine


def _add_claim(session: Session, c: dict) -> None:
    """Insert one claim (data-kit shape) plus its history events."""
    session.add(
        models.Claim(
            claim_id=c["claim_id"],
            policy_no=c["policy_no"],
            claim_type=c["claim_type"],
            incident_date=c["incident_date"],
            reported_at=c["reported_at"],
            garage_id=c["garage_id"],
            description=c.get("description", ""),
            declarations_json=c.get("declarations", {}),
            documents_json=c.get("documents_submitted", []),
            estimate_json=c.get("estimate", []),
            status=c["status"],
            status_updated_at=c["status_updated_at"],
            reminders_sent=c.get("reminders_sent", 0),
            last_reminder_at=c.get("last_reminder_at"),
            approved_amount_inr=c.get("approved_amount_inr"),
            flags_json=c.get("flags", []),
            engine_reason=c.get("engine_reason", ""),
            created_at=c["reported_at"],
        )
    )
    # history: the customer's CREATED event, then either the claim's own events
    # (demo claims carry a story) or one STATUS event if seeded mid-flight
    session.add(
        models.ClaimEvent(
            claim_id=c["claim_id"],
            at=c["reported_at"],
            actor="customer",
            action="CREATED",
            to_status="NEW",
            note=c.get("description", ""),
        )
    )
    if "events" in c:
        for e in c["events"]:
            session.add(models.ClaimEvent(claim_id=c["claim_id"], **{"note": "", **e}))
    elif c["status"] != "NEW":
        session.add(
            models.ClaimEvent(
                claim_id=c["claim_id"],
                at=c["status_updated_at"],
                actor="seed",
                action="STATUS_CHANGE",
                from_status="NEW",
                to_status=c["status"],
                note="seeded state",
            )
        )


def seed_password() -> str:
    """The password of the seeded staff and customer logins, SEED_USER_PASSWORD. Refused when it isn't safe."""
    password = settings.seed_user_password
    if not password or (password == PLACEHOLDER_PASSWORD and not settings.is_dev_or_test):
        raise SettingsError("Set SEED_USER_PASSWORD in .env to a real password (change-me is for dev and test only).")
    if len(password) < MIN_PASSWORD and not settings.is_dev_or_test:
        raise SettingsError(f"SEED_USER_PASSWORD must have at least {MIN_PASSWORD} characters outside dev and test.")
    return password


@functools.lru_cache(maxsize=4)
def _hash_once(password: str) -> str:
    """argon2 is slow on purpose. Every seeded customer has the same demo password, so one hash per
    run serves them all (each hash carries its own salt), and a reset stays fast."""
    from .auth import hasher

    return hasher.hash(password)


def customers_file() -> list[dict]:
    """backend/data/customers.json (ours): the account behind each policy holder of the data kit."""
    return json.loads((DATA_DIR / "customers.json").read_text())["customers"]


def _add_customers(session: Session, wanted: list[dict]) -> None:
    password_hash = _hash_once(seed_password())
    for c in wanted:
        session.add(
            models.Customer(customer_id=c["customer_id"], name=c["name"], email=c["email"].lower(), phone=c.get("phone"), password_hash=password_hash)
        )


def seed(session: Session) -> None:
    """Fill the empty tables from the JSON data kit and customers.json. The caller commits."""
    customers = customers_file()
    _add_customers(session, customers)
    session.flush()  # policies point at customers
    owner = {policy_no: c["customer_id"] for c in customers for policy_no in c["policies"]}
    pol = json.loads((DATA_DIR / "policies.json").read_text())
    for p in pol["policies"]:
        session.add(
            models.Policy(
                policy_no=p["policy_no"],
                customer_id=owner.get(p["policy_no"]),
                holder_first_name=p["holder_first_name"],
                city=p["city"],
                make_model=p["vehicle"]["make_model"],
                reg_no=p["vehicle"]["reg_no"],
                first_registration_date=p["vehicle"]["first_registration_date"],
                idv_inr=p["idv_inr"],
                start_date=p["start_date"],
                end_date=p["end_date"],
                zero_dep_addon=p["zero_dep_addon"],
                ncb_percent=p["ncb_percent"],
                base_od_premium_inr=p["base_od_premium_inr"],
            )
        )
    session.flush()  # claims point at policies, so the policies have to be in first

    gar = json.loads((DATA_DIR / "garages.json").read_text())
    for g in gar["garages"]:
        session.add(models.Garage(garage_id=g["garage_id"], name=g["name"], city=g["city"], network=g["network"]))

    seed_claims = json.loads((DATA_DIR / "seed_claims.json").read_text())
    for c in seed_claims["claims"]:
        _add_claim(session, c)
    session.flush()
    _restart_numbers(session)


NUMBERS = (  # sequence, the column it numbers, its format, the first number when the table is empty
    ("claim_id_seq", models.Claim.claim_id, r"CL-(\d+)", 101),
    ("customer_id_seq", models.Customer.customer_id, r"CU-(\d+)", 1),
    ("policy_no_seq", models.Policy.policy_no, r"MP-(\d+)", 1001),
)


def _restart_numbers(session: Session) -> None:
    """The next new claim, customer and policy follow the highest number in the data:
    CL-0116 → CL-0117, CU-0012 → CU-0013, MP-1012 → MP-1013."""
    for seq, column, pattern, first in NUMBERS:
        ids = session.execute(select(column)).scalars()
        highest = max((int(m[1]) for i in ids if (m := re.fullmatch(pattern, i))), default=first - 1)
        # ALTER SEQUENCE, not setval(): this one is undone if the transaction fails
        session.execute(text(f"ALTER SEQUENCE {seq} RESTART WITH {highest + 1:d}"))


def reset() -> None:
    """Back to exactly the data kit (POST /api/admin/reset). One transaction: if anything fails,
    the old data is still there."""
    with Session(models.engine) as session, session.begin():
        # a reset needs the tables to itself. Give up after a while instead of holding up everyone else
        session.execute(text(f"SET LOCAL lock_timeout = '{RESET_LOCK_TIMEOUT}'"))
        session.execute(text(f"TRUNCATE {', '.join(RESET_TABLES)} RESTART IDENTITY"))
        # message ids start at 1 again, so an old "outbox:1" job would swallow the new message 1 (W13)
        session.execute(text("DELETE FROM jobs WHERE kind = 'outbox_dispatch'"))
        seed(session)


def seed_users(session: Session) -> list[str]:
    """Create the staff logins that don't exist yet. Existing ones are never changed."""
    from .auth import hasher

    have = set(session.execute(select(models.User.username)).scalars())
    new = [u for u in STAFF if u[0] not in have]
    if not new:
        return []
    password = seed_password()
    for username, name, role in new:
        session.add(models.User(username=username, display_name=name, role=role, password_hash=hasher.hash(password)))
    return [u[0] for u in new]


def seed_if_empty() -> None:
    """The set-up step that runs after the migrations. Never touches data that is already there,
    and never adds the synthetic claims."""
    with Session(models.engine) as session, session.begin():
        session.execute(text("SELECT pg_advisory_xact_lock(:n)"), {"n": SEED_LOCK})
        if session.execute(select(models.Policy.policy_no).limit(1)).first() is None:
            seed(session)
            print("Seeded the data kit.")
        added = seed_users(session)
        if added:
            print(f"Created staff logins: {', '.join(added)}")
        linked = seed_customers(session)
        if linked:
            print(f"Created customer accounts: {', '.join(linked)}")


def seed_customers(session: Session) -> list[str]:
    """For a database from before 17 Dec: create the customers of customers.json that are missing and
    link their policies. Existing customers and policies that already have an owner are never changed."""
    have = set(session.execute(select(models.Customer.customer_id)).scalars())
    emails = set(session.execute(select(models.Customer.email)).scalars())
    new = [c for c in customers_file() if c["customer_id"] not in have and c["email"].lower() not in emails]
    if not new:
        return []
    _add_customers(session, new)
    session.flush()
    for c in new:
        for policy_no in c["policies"]:
            p = session.get(models.Policy, policy_no)
            if p and p.customer_id is None:
                p.customer_id = c["customer_id"]
    _restart_numbers(session)
    return [c["customer_id"] for c in new]


# ---------- demo claims (synthetic, for the customer-app walkthrough) ----------


def demo_claims() -> list[dict]:
    return json.loads((DATA_DIR / "demo_claims.json").read_text())["claims"]


def insert_synthetic_once(filename: str) -> list[str]:
    """One-off helper: insert the synthetic claims in data/<filename> that aren't in the DB.
    Nothing calls this automatically (not startup, not reset). It was run by hand once
    on 12 Dec 2026 to give the demo something to show."""
    added = []
    with Session(models.engine) as session:
        for c in json.loads((DATA_DIR / filename).read_text())["claims"]:
            if session.get(models.Claim, c["claim_id"]) or not session.get(models.Policy, c["policy_no"]):
                continue
            _add_claim(session, {k: v for k, v in c.items() if k != "demo_label"})
            added.append(c["claim_id"])
        session.commit()
    return added


if __name__ == "__main__":
    seed_if_empty()

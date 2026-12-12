"""Seed the SQLite DB from backend/data JSON files. `reset` = drop + reseed."""
import json
from pathlib import Path

from sqlalchemy.orm import Session

from . import models

DATA_DIR = Path(__file__).parent / "data"
KEEP_ON_RESET = {"agent_runs", "agent_steps"}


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
            declarations_json=json.dumps(c.get("declarations", {})),
            documents_json=json.dumps(c.get("documents_submitted", [])),
            estimate_json=json.dumps(c.get("estimate", [])),
            status=c["status"],
            status_updated_at=c["status_updated_at"],
            reminders_sent=c.get("reminders_sent", 0),
            last_reminder_at=c.get("last_reminder_at"),
            approved_amount_inr=c.get("approved_amount_inr"),
            flags_json=json.dumps(c.get("flags", [])),
            engine_reason=c.get("engine_reason", ""),
            created_at=c["reported_at"],
        )
    )
    # history: the customer's CREATED event, then either the claim's own events
    # (demo claims carry a story) or one STATUS event if seeded mid-flight
    session.add(
        models.ClaimEvent(
            claim_id=c["claim_id"], at=c["reported_at"], actor="customer",
            action="CREATED", to_status="NEW", note=c.get("description", ""),
        )
    )
    if "events" in c:
        for e in c["events"]:
            session.add(models.ClaimEvent(claim_id=c["claim_id"], **{"note": "", **e}))
    elif c["status"] != "NEW":
        session.add(
            models.ClaimEvent(
                claim_id=c["claim_id"], at=c["status_updated_at"], actor="seed",
                action="STATUS_CHANGE", from_status="NEW", to_status=c["status"],
                note="seeded state",
            )
        )


def seed(session: Session) -> None:
    """Rebuild all tables from the JSON data kit. Assumes tables are empty."""
    pol = json.loads((DATA_DIR / "policies.json").read_text())
    for p in pol["policies"]:
        session.add(
            models.Policy(
                policy_no=p["policy_no"],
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

    gar = json.loads((DATA_DIR / "garages.json").read_text())
    for g in gar["garages"]:
        session.add(models.Garage(garage_id=g["garage_id"], name=g["name"], city=g["city"], network=g["network"]))

    seed_claims = json.loads((DATA_DIR / "seed_claims.json").read_text())
    for c in seed_claims["claims"]:
        _add_claim(session, c)
    session.commit()


def reset() -> None:
    """Drop all rows and reseed — used by POST /api/admin/reset and app startup."""
    from .models import Base, engine

    # the copilot's run log is an audit record, not claim data: keep it across resets
    Base.metadata.drop_all(engine, tables=[t for t in Base.metadata.sorted_tables if t.name not in KEEP_ON_RESET])
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed(session)


# ---------- demo claims (synthetic, for the customer-app walkthrough) ----------

def demo_claims() -> list[dict]:
    return json.loads((DATA_DIR / "demo_claims.json").read_text())["claims"]


def insert_synthetic_once(filename: str) -> list[str]:
    """One-off helper: insert the synthetic claims in data/<filename> that aren't in the DB.
    Nothing calls this automatically (not startup, not reset). It was run by hand once
    on 12 Dec 2026 to give the demo something to show."""
    from .models import engine

    added = []
    with Session(engine) as session:
        for c in json.loads((DATA_DIR / filename).read_text())["claims"]:
            if session.get(models.Claim, c["claim_id"]) or not session.get(models.Policy, c["policy_no"]):
                continue
            _add_claim(session, {k: v for k, v in c.items() if k != "demo_label"})
            added.append(c["claim_id"])
        session.commit()
    return added


def ensure_seeded() -> None:
    """On server start: seed an empty DB (fresh clone) from the data kit only.
    No synthetic/demo claims are ever created here. Existing data is never wiped —
    only POST /api/admin/reset does that."""
    from .models import engine

    with Session(engine) as session:
        empty = session.query(models.Policy).first() is None
    if empty:
        reset()

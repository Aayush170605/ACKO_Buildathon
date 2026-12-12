"""SQLAlchemy models for ClaimDesk."""
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

import os
from pathlib import Path

# Always the repo-root claims.db, whatever folder uvicorn is started from
# (a relative path would silently create a second, empty DB elsewhere).
# CLAIMDESK_DB can point at another file (e.g. a scratch copy for testing).
DB_FILE = Path(os.environ.get("CLAIMDESK_DB") or Path(__file__).resolve().parent.parent / "claims.db").resolve()
DB_PATH = f"sqlite:///{DB_FILE}"
engine = create_engine(DB_PATH, connect_args={"check_same_thread": False})


class Base(DeclarativeBase):
    pass


class Policy(Base):
    __tablename__ = "policies"
    policy_no: Mapped[str] = mapped_column(String, primary_key=True)
    holder_first_name: Mapped[str] = mapped_column(String)
    city: Mapped[str] = mapped_column(String)
    make_model: Mapped[str] = mapped_column(String)
    reg_no: Mapped[str] = mapped_column(String, index=True)
    first_registration_date: Mapped[str] = mapped_column(String)  # YYYY-MM-DD
    idv_inr: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[str] = mapped_column(String)
    end_date: Mapped[str] = mapped_column(String)
    zero_dep_addon: Mapped[bool] = mapped_column()
    ncb_percent: Mapped[int] = mapped_column(Integer)
    base_od_premium_inr: Mapped[int] = mapped_column(Integer)


class Garage(Base):
    __tablename__ = "garages"
    garage_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    city: Mapped[str] = mapped_column(String)
    network: Mapped[bool] = mapped_column()


class Claim(Base):
    __tablename__ = "claims"
    claim_id: Mapped[str] = mapped_column(String, primary_key=True)
    policy_no: Mapped[str] = mapped_column(ForeignKey("policies.policy_no"), index=True)
    claim_type: Mapped[str] = mapped_column(String)  # accident|theft|flood|glass|fire
    incident_date: Mapped[str] = mapped_column(String)  # YYYY-MM-DD
    reported_at: Mapped[str] = mapped_column(String)  # IST, no tz suffix
    garage_id: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text, default="")
    # declarations stored as JSON text
    declarations_json: Mapped[str] = mapped_column(Text, default="{}")
    documents_json: Mapped[str] = mapped_column(Text, default="[]")  # list of doc codes
    estimate_json: Mapped[str] = mapped_column(Text, default="[]")  # [{item, part_type, amount_inr}]
    status: Mapped[str] = mapped_column(String, index=True)
    status_updated_at: Mapped[str] = mapped_column(String)
    reminders_sent: Mapped[int] = mapped_column(Integer, default=0)
    last_reminder_at: Mapped[str | None] = mapped_column(String, nullable=True)
    approved_amount_inr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    flags_json: Mapped[str] = mapped_column(Text, default="[]")
    engine_reason: Mapped[str] = mapped_column(Text, default="")  # e.g. "R7: ..."
    created_at: Mapped[str] = mapped_column(String)

    events: Mapped[list["ClaimEvent"]] = relationship(
        back_populates="claim", cascade="all, delete-orphan", order_by="ClaimEvent.id"
    )


class ClaimEvent(Base):
    """Audit trail + timeline. Every status change or note lands here."""
    __tablename__ = "claim_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.claim_id"), index=True)
    at: Mapped[str] = mapped_column(String)  # IST timestamp
    actor: Mapped[str] = mapped_column(String)  # "customer" | "ops:<name>" | "engine" | "sla"
    action: Mapped[str] = mapped_column(String)  # CREATED | STATUS_CHANGE | NOTE | ENGINE ...
    from_status: Mapped[str | None] = mapped_column(String, nullable=True)
    to_status: Mapped[str | None] = mapped_column(String, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")

    claim: Mapped[Claim] = relationship(back_populates="events")


class Notification(Base):
    """Outbox (B4). Never auto-send rejections."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(String, index=True)
    template: Mapped[str] = mapped_column(String)  # ACK|DOCS_MISSING|APPROVED|...
    to_role: Mapped[str] = mapped_column(String)  # customer|ops_lead
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String)


class Attachment(Base):
    """A file the customer uploaded — today only the garage's quotation (PDF or image).
    Kept in the DB so it survives restarts and goes away with a reset, like every claim row."""
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(String, index=True)
    kind: Mapped[str] = mapped_column(String, default="QUOTATION")
    filename: Mapped[str] = mapped_column(String)
    content_type: Mapped[str] = mapped_column(String)   # application/pdf | image/png | image/jpeg | image/webp
    size_bytes: Mapped[int] = mapped_column(Integer)
    issuer: Mapped[str] = mapped_column(String, default="")  # garage name printed on the quotation
    data: Mapped[bytes] = mapped_column(LargeBinary)
    uploaded_at: Mapped[str] = mapped_column(String)


class AgentRun(Base):
    """Level 3B: one review by the claims copilot. The agent itself never writes here —
    the server logs what it did. Kept across resets (see seed.KEEP_ON_RESET)."""
    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(String, index=True)
    surveyor: Mapped[str] = mapped_column(String)
    instruction: Mapped[str] = mapped_column(Text, default="")
    provider: Mapped[str] = mapped_column(String, default="")
    model: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="running")  # running | done | error
    started_at: Mapped[str] = mapped_column(String)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)
    messages_json: Mapped[str] = mapped_column(Text, default="[]")      # full LLM conversation
    recommendation_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    guardrails_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String, nullable=True)  # accepted | edited | discarded
    outcome_by: Mapped[str | None] = mapped_column(String, nullable=True)
    outcome_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens: Mapped[int] = mapped_column(Integer, default=0)


class AgentStep(Base):
    """Every LLM turn and every tool call of a copilot run, in order — the visible log."""
    __tablename__ = "agent_steps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(Integer, index=True)
    seq: Mapped[int] = mapped_column(Integer)
    at: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)      # start | llm | tool | answer | recommendation | guardrails | error | human
    name: Mapped[str] = mapped_column(String, default="")
    args_json: Mapped[str] = mapped_column(Text, default="{}")
    result_json: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    ms: Mapped[int] = mapped_column(Integer, default=0)


def init_db() -> None:
    Base.metadata.create_all(engine)

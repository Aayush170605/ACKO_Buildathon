"""SQLAlchemy models for GlassBox. The schema itself is owned by the migrations in backend/migrations:
change a model here, then add a migration (alembic revision --autogenerate) and read it before using it."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    PrimaryKeyConstraint,
    Sequence,
    String,
    Text,
    create_engine,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship

from .settings import settings

# One engine per process. pool_pre_ping replaces connections that died while idle (e.g. a database restart).
engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow)


class Base(DeclarativeBase):
    # fixed names, so every migration can refer to a constraint by name
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


# Claim numbers come from the database, so two claims filed at the same moment never get the same one.
claim_id_seq = Sequence("claim_id_seq", start=101, metadata=Base.metadata)
# The same for customers (CU-0013) and for policies a customer adds (MP-1013). Seeding moves both past the data.
customer_id_seq = Sequence("customer_id_seq", start=1, metadata=Base.metadata)
policy_no_seq = Sequence("policy_no_seq", start=1001, metadata=Base.metadata)

EMPTY_OBJECT = text("'{}'::jsonb")
EMPTY_LIST = text("'[]'::jsonb")


class Customer(Base):
    """A customer's account. One customer can insure several cars, so policies point here, and claims
    point at a policy. Logs in with email and password. No foreign key to anything else."""

    __tablename__ = "customers"
    customer_id: Mapped[str] = mapped_column(String, primary_key=True)  # CU-0001
    name: Mapped[str] = mapped_column(String)
    email: Mapped[str] = mapped_column(String, unique=True)  # lower case, the login
    password_hash: Mapped[str] = mapped_column(String)
    phone: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Policy(Base):
    __tablename__ = "policies"
    policy_no: Mapped[str] = mapped_column(String, primary_key=True)
    # whose car it is. Empty only between the migration of 17 Dec and the set-up step that fills it
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.customer_id"), index=True, nullable=True)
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
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    declarations_json: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=EMPTY_OBJECT)
    documents_json: Mapped[list] = mapped_column(JSONB, default=list, server_default=EMPTY_LIST)  # list of doc codes
    estimate_json: Mapped[list] = mapped_column(JSONB, default=list, server_default=EMPTY_LIST)  # [{item, part_type, amount_inr}]
    status: Mapped[str] = mapped_column(String, index=True)
    status_updated_at: Mapped[str] = mapped_column(String)
    reminders_sent: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_reminder_at: Mapped[str | None] = mapped_column(String, nullable=True)
    approved_amount_inr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    flags_json: Mapped[list] = mapped_column(JSONB, default=list, server_default=EMPTY_LIST)
    engine_reason: Mapped[str] = mapped_column(Text, default="", server_default="")  # e.g. "R7: ..."
    created_at: Mapped[str] = mapped_column(String)
    # Goes up by one with every change to this row (status, estimate, documents, SLA ...), never for a note.
    # A change sent with an older number gets 409 instead of overwriting what someone else just did.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

    events: Mapped[list["ClaimEvent"]] = relationship(back_populates="claim", cascade="all, delete-orphan", order_by="ClaimEvent.id")


@event.listens_for(Session, "before_flush")
def _raise_claim_versions(session: Session, flush_context: object, instances: object) -> None:
    """Every change to a claim row raises its version, once per transaction however many flushes it takes.
    New events, notes and copilot drafts are other rows, so they leave it alone."""
    raised = session.info.setdefault("claims_raised", set())
    for obj in session.dirty:
        if isinstance(obj, Claim) and obj.claim_id not in raised and session.is_modified(obj, include_collections=False):
            obj.version = (obj.version or 1) + 1
            raised.add(obj.claim_id)


@event.listens_for(Session, "after_transaction_end")
def _forget_raised_versions(session: Session, transaction: object) -> None:
    if getattr(transaction, "parent", None) is None:
        session.info.pop("claims_raised", None)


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
    note: Mapped[str] = mapped_column(Text, default="", server_default="")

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
    # Email delivery, done by the worker (job outbox_dispatch). Only to made-up @example.test addresses.
    to_address: Mapped[str | None] = mapped_column(String, nullable=True)
    delivery_status: Mapped[str] = mapped_column(String, default="pending", server_default="pending")  # pending|sent|failed|dead
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Attachment(Base):
    """A file the customer uploaded — today only the garage's quotation (PDF or image).
    Kept in the DB so it survives restarts and goes away with a reset, like every claim row."""

    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(String, index=True)
    kind: Mapped[str] = mapped_column(String, default="QUOTATION", server_default="QUOTATION")
    filename: Mapped[str] = mapped_column(String)
    content_type: Mapped[str] = mapped_column(String)  # application/pdf | image/png | image/jpeg | image/webp
    size_bytes: Mapped[int] = mapped_column(Integer)
    issuer: Mapped[str] = mapped_column(String, default="", server_default="")  # garage name printed on the quotation
    data: Mapped[bytes] = mapped_column(LargeBinary)
    uploaded_at: Mapped[str] = mapped_column(String)


class AgentRun(Base):
    """Level 3B: one review by the claims copilot. The agent itself never writes here —
    the server logs what it did. Kept across resets (see seed.KEEP_ON_RESET)."""

    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(String, index=True)
    surveyor: Mapped[str] = mapped_column(String)
    instruction: Mapped[str] = mapped_column(Text, default="", server_default="")
    provider: Mapped[str] = mapped_column(String, default="", server_default="")
    model: Mapped[str] = mapped_column(String, default="", server_default="")
    status: Mapped[str] = mapped_column(String, default="running", server_default="running")  # running | done | error
    started_at: Mapped[str] = mapped_column(String)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)
    messages_json: Mapped[list] = mapped_column(JSONB, default=list, server_default=EMPTY_LIST)  # full LLM conversation
    recommendation_json: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    guardrails_json: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String, nullable=True)  # accepted | edited | discarded
    outcome_by: Mapped[str | None] = mapped_column(String, nullable=True)
    outcome_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # tokens sent to the model, all turns
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # tokens it wrote back
    prompt_hash: Mapped[str] = mapped_column(String, default="", server_default="")  # which instructions (agent.PROMPT_HASH)
    temperature: Mapped[float | None] = mapped_column(Float, nullable=True)
    job_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # the queue job working on it; no foreign key (W14)

    # one review at a time per claim, kept by the database, not by a read before a write
    __table_args__ = (Index("uq_agent_runs_one_running", "claim_id", unique=True, postgresql_where=text("status = 'running'")),)


class AgentStep(Base):
    """Every LLM turn and every tool call of a copilot run, in order — the visible log."""

    __tablename__ = "agent_steps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(Integer, index=True)
    seq: Mapped[int] = mapped_column(Integer)
    at: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)  # start | llm | tool | answer | recommendation | guardrails | error | human
    name: Mapped[str] = mapped_column(String, default="", server_default="")
    args_json: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=EMPTY_OBJECT)
    result_json: Mapped[dict | list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="", server_default="")
    ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class User(Base):
    """Staff logins. Customers log in with their email and have their own table, `customers`.
    No foreign key to policies on purpose: a data reset must never touch the logins."""

    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String, unique=True)  # lower case
    display_name: Mapped[str] = mapped_column(String)  # shown in the audit trail and in customer messages
    password_hash: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)  # surveyor | viewer | ops_lead
    policy_no: Mapped[str | None] = mapped_column(String, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserEvent(Base):
    """Who changed which staff login, and when: the history on the Admin page. Kept on a data reset,
    like the logins. Stores the username as text, so the history stays when a login is removed."""

    __tablename__ = "user_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor: Mapped[str] = mapped_column(String)  # the admin's name, or "terminal" for python -m backend.users
    action: Mapped[str] = mapped_column(String)  # ADDED | ROLE | PASSWORD | OFF | ON | REMOVED
    username: Mapped[str] = mapped_column(String)
    note: Mapped[str] = mapped_column(Text, default="", server_default="")  # in words: "added meera (Meera) as car surveyor"


JOB_STATES = ("queued", "running", "succeeded", "failed", "dead")


class Job(Base):
    """Work for the worker (backend/queue.py): a copilot review, an email, the hourly SLA run.
    A job is written in the same transaction as the change that needs it, so it exists exactly when
    that change does. No foreign keys, so a data reset never touches it by accident."""

    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=EMPTY_OBJECT)
    status: Mapped[str] = mapped_column(String, default="queued", server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, default=5, server_default="5")
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)  # a second job with the same key is dropped
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint(f"status IN {JOB_STATES}", name="status"),
        Index("ix_jobs_status_run_at", "status", "run_at"),
    )


class Worker(Base):
    """The workers that are running, so the ops app can say when none is. Each one refreshes seen_at."""

    __tablename__ = "workers"
    worker_id: Mapped[str] = mapped_column(String, primary_key=True)  # host-pid
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IdempotencyKey(Base):
    """The answer to a change sent with an Idempotency-Key header, so the same request sent again
    (a double click, a retry after a lost answer) gets the same answer instead of doing it twice.
    Saved in the same transaction as the change. Kept for 24 hours."""

    __tablename__ = "idempotency_keys"
    key: Mapped[str] = mapped_column(String)
    subject: Mapped[str] = mapped_column(String)  # who sent it: a username or a customer id
    method: Mapped[str] = mapped_column(String)
    path: Mapped[str] = mapped_column(String)
    request_hash: Mapped[str] = mapped_column(String)  # sha256 of the body as canonical JSON
    status_code: Mapped[int] = mapped_column(Integer)
    response_body: Mapped[dict | list] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    __table_args__ = (PrimaryKeyConstraint("key", "subject", name="pk_idempotency_keys"),)

"""SQLAlchemy models for ClaimDesk. The schema itself is owned by the migrations in backend/migrations:
change a model here, then add a migration (alembic revision --autogenerate) and read it before using it."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, LargeBinary, MetaData, Sequence, String, Text, create_engine, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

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

    events: Mapped[list["ClaimEvent"]] = relationship(back_populates="claim", cascade="all, delete-orphan", order_by="ClaimEvent.id")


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

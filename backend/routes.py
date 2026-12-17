"""ClaimDesk API routes: policies, garages, claims CRUD, status updates with audit trail."""

import base64
import binascii
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, rules, seed
from .auth import AnyUser, Customer, Filer, Principal, Staff, Surveyor, acting_name
from .idempotency import Idempotency
from .mail import notify
from .models import engine

router = APIRouter(prefix="/api")

SURVEYORS = [
    {"name": "Aayush", "line": "Car insurance, ops lead (admin)"},
    {"name": "Aarushi", "line": "Car insurance surveyor"},
    {"name": "Avinash", "line": "Life insurance only: can look at car claims but not change them"},
]
IST = timezone(timedelta(hours=5, minutes=30))


def now_ist() -> str:
    """Current IST time, no timezone suffix (e.g. 2026-12-12T18:00:00)."""
    return datetime.now(IST).strftime("%Y-%m-%dT%H:%M:%S")


def db() -> Session:
    return Session(engine)


# ---------- checked input types ----------


def _iso_date(v: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise ValueError("use the format YYYY-MM-DD, e.g. 2026-12-10")
    date.fromisoformat(v)  # also refuses dates that don't exist, like 2026-02-30
    return v


def _iso_timestamp(v: str) -> str:
    """IST without a timezone suffix, e.g. 2026-12-12T18:00:00. Kept exactly as it was sent."""
    if not re.match(r"\d{4}-\d{2}-\d{2}", v) or datetime.fromisoformat(v).tzinfo:
        raise ValueError("use IST without a timezone, e.g. 2026-12-12T18:00:00")
    return v


IsoDate = Annotated[str, AfterValidator(_iso_date)]
IsoTimestamp = Annotated[str, AfterValidator(_iso_timestamp)]
ClaimType = Literal["accident", "theft", "flood", "glass", "fire"]
Status = Literal[
    "NEW",
    "DOCS_PENDING",
    "MANUAL_REVIEW",
    "SENIOR_REVIEW",
    "CUSTOMER_CONFIRMATION_PENDING",
    "FAST_TRACK_APPROVED",
    "APPROVED",
    "SETTLED",
    "REJECT_RECOMMENDED",
    "REJECTED",
    "AUTO_CLOSED",
    "WITHDRAWN",
]
# the columns the claims list can be sorted by
SORT_COLUMNS = (
    "reported_at",
    "claim_id",
    "policy_no",
    "claim_type",
    "incident_date",
    "status",
    "status_updated_at",
    "created_at",
    "approved_amount_inr",
    "reminders_sent",
    "garage_id",
)


# ---------- who may see which claim ----------


def load_claim(s: Session, claim_id: str, user: Principal) -> models.Claim:
    """The claim, or 404. A customer asking for someone else's claim gets the same 404 as for a claim
    that doesn't exist, so the answer never confirms that it does."""
    c = s.get(models.Claim, claim_id)
    if not c or (user.is_customer and c.policy_no not in user.policies):
        raise HTTPException(404, "claim not found")
    return c


class VersionConflict(Exception):
    """The claim changed since the caller loaded it. main.py turns this into a 409 the apps understand."""

    def __init__(self, current: int):
        self.current = current


def expected_version(request: Request) -> int | None:
    """If-Match: 3, "3" or W/"3". None when the caller didn't send one (then the change goes through as before)."""
    raw = (request.headers.get("If-Match") or "").strip()
    if not raw:
        return None
    raw = raw.removeprefix("W/").strip('"').strip()
    if not raw.isdigit():
        raise HTTPException(400, "If-Match must be the claim's version number, for example 3.")
    return int(raw)


def lock_claim(s: Session, claim_id: str, user: Principal, request: Request) -> models.Claim:
    """The claim, locked until this transaction ends, so two changes take turns instead of overwriting each
    other. With If-Match, a claim that changed since the caller looked at it is refused."""
    c = s.get(models.Claim, claim_id, with_for_update=True)
    if not c or (user.is_customer and c.policy_no not in user.policies):
        raise HTTPException(404, "claim not found")
    wanted = expected_version(request)
    if wanted is not None and wanted != c.version:
        raise VersionConflict(c.version)
    return c


def check_policy(user: Principal, policy_no: str) -> None:
    """A customer may only use their own policies. Someone else's answers like one that doesn't exist."""
    if user.is_customer and policy_no.strip().upper() not in user.policies:
        raise HTTPException(404, "policy not found")


# What a customer may see of a claim. Fraud flags, the engine's reasoning and "reject recommended" are
# for the ops team: only a person decides a rejection, and the customer hears it from them.
CUSTOMER_FLAGS = {"NCB_ADVISORY", "ZERO_DEP_EXHAUSTED"}


def _customer_status(status: str | None) -> str | None:
    return "MANUAL_REVIEW" if status == "REJECT_RECOMMENDED" else status


def customer_view(d: dict) -> dict:
    """The same fields as for staff, with the internal parts blanked."""
    d = {**d, "status": _customer_status(d["status"]), "flags": [f for f in d["flags"] if f in CUSTOMER_FLAGS]}
    if "engine_reason" in d:
        d["engine_reason"] = ""
    if "events" in d:
        d["events"] = [
            {
                **e,
                "from_status": _customer_status(e["from_status"]),
                "to_status": _customer_status(e["to_status"]),
                # R1, R2, R4 and R5 are suspicions; the other rules only explain documents and amounts
                "note": "" if e["actor"] == "engine" and re.search(r"\bR[1245]: ", e["note"]) else e["note"],
            }
            for e in d["events"]
            if e["action"] != "SLA_BREACH" and e["actor"] != "copilot" and not e["note"].startswith("Copilot run #")
        ]
    return d


def present(d: dict, user: Principal) -> dict:
    return customer_view(d) if user.is_customer else d


def event_to_dict(e: models.ClaimEvent) -> dict:
    return {"at": e.at, "actor": e.actor, "action": e.action, "from_status": e.from_status, "to_status": e.to_status, "note": e.note}


def claim_to_dict(c: models.Claim, with_events: bool = False) -> dict:
    d = {
        "claim_id": c.claim_id,
        "policy_no": c.policy_no,
        "claim_type": c.claim_type,
        "incident_date": c.incident_date,
        "reported_at": c.reported_at,
        "garage_id": c.garage_id,
        "description": c.description,
        "declarations": c.declarations_json,
        "documents_submitted": c.documents_json,
        "estimate": c.estimate_json,
        "status": c.status,
        "status_updated_at": c.status_updated_at,
        "reminders_sent": c.reminders_sent,
        "last_reminder_at": c.last_reminder_at,
        "approved_amount_inr": c.approved_amount_inr,
        "flags": c.flags_json,
        "engine_reason": c.engine_reason,
        "version": c.version,
    }
    if with_events:
        d["events"] = [event_to_dict(e) for e in c.events]
    return d


# ---------- policies & garages ----------


def policy_to_dict(p: models.Policy) -> dict:
    return {
        "policy_no": p.policy_no,
        "holder_first_name": p.holder_first_name,
        "city": p.city,
        "vehicle": {
            "make_model": p.make_model,
            "reg_no": p.reg_no,
            "first_registration_date": p.first_registration_date,
        },
        "idv_inr": p.idv_inr,
        "start_date": p.start_date,
        "end_date": p.end_date,
        "zero_dep_addon": p.zero_dep_addon,
        "ncb_percent": p.ncb_percent,
        "base_od_premium_inr": p.base_od_premium_inr,
    }


@router.get("/policies/{policy_no}")
def get_policy(policy_no: str, user: AnyUser) -> dict:
    check_policy(user, policy_no)
    with db() as s:
        p = s.get(models.Policy, policy_no)
        if not p:
            raise HTTPException(404, "policy not found")
        return policy_to_dict(p)


def _garage_contacts() -> dict:
    """Synthetic address/phone per garage (data/garage_contacts.json, ours — garages.json stays as the kit gave it)."""
    f = seed.DATA_DIR / "garage_contacts.json"
    return json.loads(f.read_text())["contacts"] if f.exists() else {}


@router.get("/garages")
def list_garages(user: AnyUser) -> dict:
    contacts = _garage_contacts()
    with db() as s:
        gs = s.execute(select(models.Garage).order_by(models.Garage.garage_id)).scalars().all()
        return {
            "garages": [{"garage_id": g.garage_id, "name": g.name, "city": g.city, "network": g.network, **contacts.get(g.garage_id, {})} for g in gs]
        }


# ---------- claims ----------


@router.get("/claims")
def list_claims(
    user: AnyUser,
    status: str | None = None,
    policy_no: str | None = None,
    sort: str = "reported_at",
    limit: Annotated[int | None, Query(ge=1, le=1000)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Every claim the caller may see, newest first by `sort`. limit and offset give one page (CP-21);
    without them the answer is the whole list, as before."""
    if sort not in SORT_COLUMNS:
        raise HTTPException(400, f"sort must be one of: {', '.join(SORT_COLUMNS)}")
    if user.is_customer and policy_no:  # only their own cars, whatever the query asks for
        check_policy(user, policy_no)
    with db() as s:
        column = getattr(models.Claim, sort)
        # newest first, claims without a value last, equal values in claim order (as the old in-memory sort did)
        q = select(models.Claim).order_by(column.desc().nulls_last(), models.Claim.claim_id)
        if user.is_customer:
            q = q.where(models.Claim.policy_no.in_(user.policies))
        if status:
            q = q.where(models.Claim.status == status)
        if policy_no:
            q = q.where(models.Claim.policy_no == policy_no.strip().upper())
        total = s.scalar(select(func.count()).select_from(q.order_by(None).subquery())) if limit or offset else None
        claims = list(s.execute(q.offset(offset).limit(limit)).scalars())
        # add who/what car to each row so the ops queue can show and search it
        pols = {p.policy_no: p for p in s.execute(select(models.Policy)).scalars()}
        with_quote = set(s.execute(select(models.Attachment.claim_id)).scalars())
        approved = defaultdict(list)
        for c in s.execute(select(models.Claim).where(models.Claim.status.in_(APPROVE_STATUSES))).scalars():
            approved[c.policy_no].append(c)
        out = []
        for c in claims:
            d = claim_to_dict(c)
            p = pols.get(c.policy_no)
            d["holder_first_name"] = p.holder_first_name if p else ""
            d["make_model"] = p.make_model if p else ""
            d["has_quotation"] = c.claim_id in with_quote
            if p and not user.is_customer:  # ₹0 would tell a customer that a rejection is being considered
                d["payout_inr"] = payout_now(s, p, c, approved[c.policy_no])
            out.append(present(d, user))
        return {"claims": out, "total": total} if limit or offset else {"claims": out}


@router.get("/events")
def list_events(user: Staff, limit: Annotated[int, Query(ge=1, le=1000)] = 300) -> dict:
    """The audit trail of all claims in one list, newest first."""
    with db() as s:
        q = (
            select(models.ClaimEvent, models.Policy)
            .join(models.Claim, models.Claim.claim_id == models.ClaimEvent.claim_id)
            .join(models.Policy, models.Policy.policy_no == models.Claim.policy_no)
            .order_by(models.ClaimEvent.at.desc(), models.ClaimEvent.id.desc())
            .limit(limit)
        )
        return {
            "events": [
                {"claim_id": e.claim_id, "holder_first_name": p.holder_first_name, "make_model": p.make_model, **event_to_dict(e)}
                for e, p in s.execute(q)
            ]
        }


@router.get("/claims/{claim_id}")
def get_claim(claim_id: str, user: AnyUser) -> dict:
    with db() as s:
        return claim_detail(s, load_claim(s, claim_id, user), user)


def claim_detail(s: Session, c: models.Claim, user: Principal) -> dict:
    """A claim with its history, files and customer, as this caller may see it."""
    s.flush()
    d = claim_to_dict(c, with_events=True)
    d["attachments"] = _attachments(s, c.claim_id)
    d["customer"] = customer_contact(s, c.policy_no)  # how the ops team reaches them. Not among the copilot's tools
    return present(d, user)


def customer_contact(s: Session, policy_no: str) -> dict | None:
    p = s.get(models.Policy, policy_no)
    cu = s.get(models.Customer, p.customer_id) if p and p.customer_id else None
    return {"customer_id": cu.customer_id, "name": cu.name, "email": cu.email, "phone": cu.phone} if cu else None


def _attachments(s, claim_id: str) -> list[dict]:
    rows = s.execute(select(models.Attachment).where(models.Attachment.claim_id == claim_id).order_by(models.Attachment.id)).scalars()
    return [
        {
            "id": a.id,
            "kind": a.kind,
            "filename": a.filename,
            "content_type": a.content_type,
            "size_bytes": a.size_bytes,
            "issuer": a.issuer,
            "uploaded_at": a.uploaded_at,
            "url": f"/api/attachments/{a.id}",
        }
        for a in rows
    ]


class EstimateLine(BaseModel):
    item: str
    part_type: str
    amount_inr: int


class Declarations(BaseModel):
    driver_had_valid_licence: bool = True
    alcohol_involved: bool = False
    commercial_use: bool = False
    cause: str | None = None


class QuotationIn(BaseModel):
    """The garage's quotation as the customer uploaded it (PDF or image, base64)."""

    filename: str
    content_type: str = ""
    data_base64: str
    issuer: str  # the garage whose name is on the quotation


MAX_QUOTE_BYTES = 5 * 1024 * 1024
# magic bytes → type: we look at the file itself, not just its name
FILE_SIGNATURES = [
    (b"%PDF", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
]


def _decode_quotation(q: QuotationIn) -> tuple[bytes, str]:
    """Checks the upload really is a PDF or image (≤ 5 MB) naming a garage. Returns (bytes, type)."""
    if not q.issuer.strip():
        raise HTTPException(400, "Tell us which garage gave you this quotation (its name should be on it).")
    try:
        data = base64.b64decode(q.data_base64.split(",")[-1], validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "We couldn't read that file. Please upload it again.") from None
    if not data:
        raise HTTPException(400, "That file is empty. Please upload the quotation again.")
    if len(data) > MAX_QUOTE_BYTES:
        raise HTTPException(400, "That file is over 5 MB. A phone photo or a PDF of the quotation is plenty.")
    kind = next((t for sig, t in FILE_SIGNATURES if data.startswith(sig)), None)
    if not kind and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = "image/webp"
    if not kind:
        raise HTTPException(400, "The quotation must be a PDF or a photo (JPG, PNG or WEBP).")
    return data, kind


def _save_quotation(s, claim_id: str, q: QuotationIn, data: bytes, kind: str, at: str) -> None:
    name = "".join(ch for ch in q.filename if ch.isprintable())[:120] or "quotation"
    s.add(
        models.Attachment(
            claim_id=claim_id,
            kind="QUOTATION",
            filename=name,
            content_type=kind,
            size_bytes=len(data),
            issuer=q.issuer.strip()[:120],
            data=data,
            uploaded_at=at,
        )
    )


class NewClaim(BaseModel):
    claim_id: str | None = None  # present in practice/judge payloads
    reported_at: IsoTimestamp | None = None  # present in practice/judge payloads
    policy_no: str
    claim_type: ClaimType
    incident_date: IsoDate
    garage_id: str
    description: str = ""
    documents_submitted: list[str] = []
    estimate: list[EstimateLine] = []
    declarations: Declarations | None = None  # practice/judge payload shape
    driver_had_valid_licence: bool = True
    alcohol_involved: bool = False
    commercial_use: bool = False
    cause: str = "collision"
    # Customer app only: the customer never prices repairs. True = "my garage prices it"
    # (quotation uploaded, or garage still to quote). API/judge payloads never send it,
    # so the documented rules apply to them unchanged.
    quote_pending: bool = False
    quotation: "QuotationIn | None" = None

    def effective_declarations(self) -> dict:
        d = self.declarations.model_dump(exclude_none=True) if self.declarations else {}
        d.setdefault("driver_had_valid_licence", self.driver_had_valid_licence)
        d.setdefault("alcohol_involved", self.alcohol_involved)
        d.setdefault("commercial_use", self.commercial_use)
        d.setdefault("cause", self.cause)
        return d


APPROVE_STATUSES = {"APPROVED", "FAST_TRACK_APPROVED", "SETTLED"}
REJECT_STATUSES = {"REJECTED", "REJECT_RECOMMENDED"}


def approved_count_this_year(s, p: models.Policy, claim: models.Claim | None = None, approved: list[models.Claim] | None = None) -> int:
    """Approved claims (FAST_TRACK_APPROVED/APPROVED/SETTLED) within this policy year (M-5).
    With `claim`, the count as it was for that claim: an approved claim doesn't count against itself,
    and neither do the ones filed after it. `approved` is the policy's approved claims, if the caller has them already."""
    if approved is None:
        q = select(models.Claim).where(models.Claim.policy_no == p.policy_no, models.Claim.status.in_(APPROVE_STATUSES))
        approved = list(s.execute(q).scalars())
    if claim and claim in approved:
        approved = [c for c in approved if c is not claim and c.reported_at < claim.reported_at]
    return len([c for c in approved if p.start_date <= c.incident_date <= p.end_date])


def payout_for(
    s,
    p: models.Policy,
    claim_type: str,
    incident_date: str,
    estimate: list[dict],
    claim: models.Claim | None = None,
    approved: list[models.Claim] | None = None,
):
    """Part A payout, the single path used by triage, the customer preview, the queue and the NCB re-check.
    Returns (rules.PayoutResult-like object, approved claims this policy year)."""
    approved_n = approved_count_this_year(s, p, claim, approved)
    if claim_type == "theft":  # theft: IDV − deductible, no estimate lines
        payable = max(0, p.idv_inr - rules.DEDUCTIBLE)
        r = rules.PayoutResult(
            [],
            rules.DEDUCTIBLE,
            p.idv_inr,
            payable,
            p.idv_inr,
            False,
            False,
            f"Theft: IDV {rules.inr(p.idv_inr)} − deductible ₹1,000 = {rules.inr(payable)}",
        )
        return r, approved_n
    zero_dep_applies = p.zero_dep_addon and approved_n < 2
    r = rules.calculate_payout(estimate, p.idv_inr, p.first_registration_date, incident_date, zero_dep_applies)
    return r, approved_n


def payout_now(s, p: models.Policy, c: models.Claim, approved: list[models.Claim]) -> int | None:
    """What a claim pays as things stand, for the queue: the approved amount, or the engine's figure until
    someone decides. None while the garage's quotation isn't priced."""
    if c.status in REJECT_STATUSES or c.status in ("AUTO_CLOSED", "WITHDRAWN"):
        return 0
    if c.status in APPROVE_STATUSES and c.approved_amount_inr is not None:
        return c.approved_amount_inr
    if c.claim_type != "theft" and not c.estimate_json:
        return None
    return payout_for(s, p, c.claim_type, c.incident_date, c.estimate_json, c, approved)[0].payable_inr


def run_engine(
    s,
    p: models.Policy,
    *,
    claim_id: str,
    claim_type: str,
    incident_date: str,
    reported_at: str,
    garage_id: str,
    documents: list[str],
    estimate: list[dict],
    declarations: dict,
    quote_pending: bool,
) -> dict:
    """Level 2 in one place: documents (B1) → payout (Part A) → flags (B2) → triage R1–R8 (B3).
    Used when a claim is filed and when it is re-checked (documents arrive, quotation priced)."""
    policy_d = {
        "policy_no": p.policy_no,
        "start_date": p.start_date,
        "end_date": p.end_date,
        "idv_inr": p.idv_inr,
        "ncb_percent": p.ncb_percent,
        "base_od_premium_inr": p.base_od_premium_inr,
        "zero_dep_addon": p.zero_dep_addon,
    }
    missing = rules.missing_documents(claim_type, documents)
    r, approved_n = payout_for(s, p, claim_type, incident_date, estimate)
    payout_inr, gross_inr = r.payable_inr, r.gross_inr
    siblings = [  # other claims on this policy (never the claim itself when it is re-checked)
        {"incident_date": c.incident_date, "status": c.status}
        for c in s.execute(select(models.Claim).where(models.Claim.policy_no == p.policy_no, models.Claim.claim_id != claim_id)).scalars().all()
    ]
    claim_d = {"claim_id": claim_id, "claim_type": claim_type, "incident_date": incident_date, "reported_at": reported_at}
    flags = rules.compute_flags(policy_d, claim_d, siblings, payout_inr, gross_inr, approved_n)
    garage = s.get(models.Garage, garage_id)
    status, engine_reason = rules.triage(policy_d, claim_d, declarations, payout_inr, flags, missing, garage.network if garage else False)
    if status == "REJECT_RECOMMENDED":  # R1/R2: payout 0 and say why as a flag
        payout_inr = 0
        flags.append("POLICY_INACTIVE" if engine_reason.startswith("R1:") else "EXCLUSION")
    if status == "CUSTOMER_CONFIRMATION_PENDING":
        flags.append("NCB_ADVISORY")
    # Customer-app claims are priced by the garage, not the customer. Until a surveyor
    # enters the quotation's lines the payout is unknown, so R6/R7/R8 (which compare the
    # payout) can't be judged yet: hold it for a surveyor instead of deciding on ₹0.
    if quote_pending and claim_type != "theft" and not estimate:
        if status in ("CUSTOMER_CONFIRMATION_PENDING", "FAST_TRACK_APPROVED") or engine_reason.startswith("R8:"):
            status = "MANUAL_REVIEW"
            if "NCB_ADVISORY" in flags:
                flags.remove("NCB_ADVISORY")
            engine_reason = (
                "Waiting for prices: the documents are complete, the repair has no prices yet → manual review. "
                "A surveyor enters the quotation's lines, then the engine runs R4–R8 again."
            )
        elif engine_reason.startswith("R5:"):  # payout unknown yet, so don't print "₹0"
            engine_reason = engine_reason.replace(" · payout ₹0", "") + " · quotation still to price"
    notifications = rules.build_notifications(claim_d, status, missing, payout_inr, rules.ncb_at_stake(policy_d))
    return {
        "status": status,
        "engine_reason": engine_reason,
        "flags": flags,
        "payout_inr": payout_inr,
        "missing": missing,
        "notifications": notifications,
    }


def next_claim_id(s: Session) -> str:
    """CL-0117, CL-0118 ... from a database sequence, so two claims filed at once never share a number.
    A number someone already used by hand (a posted id, or the database page) is skipped."""
    while True:
        claim_id = f"CL-{s.scalar(models.claim_id_seq):04d}"
        if not s.get(models.Claim, claim_id):
            return claim_id


@router.post("/claims", status_code=201)
def create_claim(body: NewClaim, user: Filer, request: Request) -> Any:
    check_policy(user, body.policy_no)
    if user.is_customer and (body.claim_id or body.reported_at):
        # posting an existing id replaces that claim, so a customer can't choose one
        raise HTTPException(422, "claim_id and reported_at are set by ClaimDesk. Leave them out.")
    idem = Idempotency(request, user, body)
    with db() as s:
        if seen := idem.replay(s):
            return seen
        p = s.get(models.Policy, body.policy_no)
        if not p:
            raise HTTPException(404, "policy not found")
        quote = _decode_quotation(body.quotation) if body.quotation else None  # reject a bad file before filing
        # next sequential claim id: CL-01xx (honour a given id for judge/practice payloads)
        if body.claim_id:
            claim_id = body.claim_id
            # two posts of the same id take turns, so the second one replaces the first completely
            s.execute(select(func.pg_advisory_xact_lock(func.hashtext(claim_id))))
            # re-filing the same id (e.g. a test script without a reset) replaces the old claim
            # instead of crashing on the primary key
            old = s.get(models.Claim, claim_id)
            version = old.version + 1 if old else 1  # a re-posted claim goes on counting, so an open page sees it changed
            if old:
                s.execute(delete(models.Notification).where(models.Notification.claim_id == claim_id))
                s.execute(delete(models.Attachment).where(models.Attachment.claim_id == claim_id))
                s.delete(old)  # its events go with it (cascade)
                s.flush()
        else:
            claim_id, version = next_claim_id(s), 1
        at = body.reported_at or now_ist()
        documents = list(body.documents_submitted)
        if quote and body.claim_type != "theft" and "REPAIR_ESTIMATE" not in documents:
            documents.append("REPAIR_ESTIMATE")  # the garage's quotation is the repair estimate
        estimate = [e.model_dump() for e in body.estimate]
        declarations = body.effective_declarations()
        res = run_engine(
            s,
            p,
            claim_id=claim_id,
            claim_type=body.claim_type,
            incident_date=body.incident_date,
            reported_at=at,
            garage_id=body.garage_id,
            documents=documents,
            estimate=estimate,
            declarations=declarations,
            quote_pending=body.quote_pending,
        )
        status, engine_reason, payout_inr = res["status"], res["engine_reason"], res["payout_inr"]
        c = models.Claim(
            claim_id=claim_id,
            policy_no=body.policy_no,
            claim_type=body.claim_type,
            incident_date=body.incident_date,
            reported_at=at,
            garage_id=body.garage_id,
            description=body.description,
            declarations_json=declarations,
            documents_json=documents,
            estimate_json=estimate,
            status=status,
            status_updated_at=at,
            created_at=at,
            flags_json=res["flags"],
            engine_reason=engine_reason,
            # fast track is an approval by rule R7, so the amount is fixed now
            approved_amount_inr=payout_inr if status == "FAST_TRACK_APPROVED" else None,
            version=version,
        )
        s.add(c)
        if quote and body.quotation:
            _save_quotation(s, claim_id, body.quotation, quote[0], quote[1], at)
        s.add(
            models.ClaimEvent(
                claim_id=claim_id,
                at=at,
                actor="customer",
                action="CREATED",
                to_status=status,
                note=body.description,
            )
        )
        s.add(
            models.ClaimEvent(
                claim_id=claim_id,
                at=at,
                actor="engine",
                action="TRIAGED",
                from_status="NEW",
                to_status=status,
                note=engine_reason,
            )
        )
        for n in res["notifications"]:
            notify(s, claim_id, body.policy_no, n["template"], n["to_role"], n["message"], at)
        # Part C contract shape
        answer = present(
            {
                "claim_id": claim_id,
                "status": status,
                "flags": res["flags"],
                "estimated_payable_inr": payout_inr,
                "missing_documents": res["missing"],
                "notifications": [n["template"] for n in res["notifications"]],
            },
            user,
        )
        idem.remember(s, answer, 201)
        try:
            s.commit()
        except IntegrityError:  # someone took this number by hand between our check and now
            raise HTTPException(409, f"Claim {claim_id} is being filed by another request. Try again.") from None
        return answer


def recheck(s, c: models.Claim, why: str) -> None:
    """Run the engine again on an open claim after new facts arrive (documents, priced quotation).
    Only moves the claim if the engine now lands somewhere else; a person's decision is never undone
    because callers only re-check claims that are still waiting on documents or on pricing."""
    p = s.get(models.Policy, c.policy_no)
    estimate = c.estimate_json
    res = run_engine(
        s,
        p,
        claim_id=c.claim_id,
        claim_type=c.claim_type,
        incident_date=c.incident_date,
        reported_at=c.reported_at,
        garage_id=c.garage_id,
        documents=c.documents_json,
        estimate=estimate,
        declarations=c.declarations_json,
        quote_pending=c.claim_type != "theft" and not estimate,
    )
    at = now_ist()
    old = c.status
    c.flags_json = res["flags"]
    c.engine_reason = res["engine_reason"]
    if res["status"] == old:
        s.add(models.ClaimEvent(claim_id=c.claim_id, at=at, actor="engine", action="NOTE", note=f"Re-checked after {why}: {res['engine_reason']}"))
        return
    c.status, c.status_updated_at = res["status"], at
    if res["status"] == "DOCS_PENDING":
        c.reminders_sent, c.last_reminder_at = 0, None
    if res["status"] == "FAST_TRACK_APPROVED":
        c.approved_amount_inr = res["payout_inr"]
    s.add(
        models.ClaimEvent(
            claim_id=c.claim_id,
            at=at,
            actor="engine",
            action="STATUS_CHANGE",
            from_status=old,
            to_status=res["status"],
            note=f"Re-checked after {why}: {res['engine_reason']}",
        )
    )
    for n in res["notifications"]:
        if n["template"] != "ACK":  # the claim was acknowledged when it was filed
            notify(s, c.claim_id, c.policy_no, n["template"], n["to_role"], n["message"], at)


OPEN_FOR_CUSTOMER = {"NEW", "DOCS_PENDING", "MANUAL_REVIEW", "SENIOR_REVIEW", "CUSTOMER_CONFIRMATION_PENDING", "REJECT_RECOMMENDED"}


class DocumentsBody(BaseModel):
    documents: list[str]


@router.post("/claims/{claim_id}/documents")
def add_documents(claim_id: str, body: DocumentsBody, user: Customer, request: Request) -> dict:
    """Customer sends documents they were missing. If the claim was waiting on documents and
    nothing is missing any more, the engine carries on from R4."""
    with db() as s:
        c = lock_claim(s, claim_id, user, request)
        if c.status not in OPEN_FOR_CUSTOMER:
            raise HTTPException(409, "This claim is already decided, so it can't take new documents.")
        allowed = set(rules.DOCS_BY_TYPE.get(c.claim_type, []))
        have = c.documents_json
        new = [d for d in body.documents if d in allowed and d not in have]
        if not new:
            raise HTTPException(400, "Pick at least one of the documents we asked for.")
        c.documents_json = have + new
        s.add(models.ClaimEvent(claim_id=claim_id, at=now_ist(), actor="customer", action="NOTE", note=f"Sent documents: {', '.join(new)}"))
        if c.status == "DOCS_PENDING" and not rules.missing_documents(c.claim_type, have + new):
            recheck(s, c, "the missing documents arrived")
        answer = claim_detail(s, c, user)
        s.commit()
        return answer


@router.post("/claims/{claim_id}/quotation")
def upload_quotation(claim_id: str, body: QuotationIn, user: Customer, request: Request) -> dict:
    """Customer uploads the garage's quotation after filing (e.g. they picked a garage first)."""
    data, kind = _decode_quotation(body)
    with db() as s:
        c = lock_claim(s, claim_id, user, request)
        if c.status not in OPEN_FOR_CUSTOMER:
            raise HTTPException(409, "This claim is already decided, so it can't take a new quotation.")
        at = now_ist()
        _save_quotation(s, claim_id, body, data, kind, at)
        have = c.documents_json
        if c.claim_type != "theft" and "REPAIR_ESTIMATE" not in have:
            have = [*have, "REPAIR_ESTIMATE"]
            c.documents_json = have
        s.add(
            models.ClaimEvent(
                claim_id=claim_id, at=at, actor="customer", action="NOTE", note=f"Uploaded the quotation from {body.issuer.strip()} ({body.filename})"
            )
        )
        if c.status == "DOCS_PENDING" and not rules.missing_documents(c.claim_type, have):
            recheck(s, c, "the quotation arrived")
        answer = claim_detail(s, c, user)
        s.commit()
        return answer


@router.get("/attachments/{attachment_id}")
def get_attachment(attachment_id: int, user: AnyUser) -> Response:
    """The uploaded file itself, shown inline (ops opens the garage's quotation to price it)."""
    with db() as s:
        a = s.get(models.Attachment, attachment_id)
        owner = s.get(models.Claim, a.claim_id) if a else None
        if not a or (user.is_customer and (not owner or owner.policy_no not in user.policies)):
            raise HTTPException(404, "file not found")
        safe = "".join(ch for ch in a.filename if ch.isalnum() or ch in "._- ") or "quotation"
        return Response(a.data, media_type=a.content_type, headers={"Content-Disposition": f'inline; filename="{safe}"'})


class PriceBody(BaseModel):
    surveyor: str | None = None  # optional: the login says who it is
    estimate: list[EstimateLine]
    comment: str = Field(default="", max_length=350)


DECIDED = {"APPROVED", "FAST_TRACK_APPROVED", "SETTLED", "REJECTED", "AUTO_CLOSED", "WITHDRAWN"}


@router.post("/claims/{claim_id}/estimate")
def price_quotation(claim_id: str, body: PriceBody, user: Surveyor, request: Request) -> Any:
    """A surveyor types the garage quotation's lines (the customer never prices repairs).
    The first time a claim is priced, the engine runs again so R4–R8 judge the real payout
    (fast track, NCB advice to the customer, senior or manual review)."""
    surveyor = acting_name(user, body.surveyor)
    lines = [x.model_dump() for x in body.estimate if x.amount_inr > 0]
    if not lines:
        raise HTTPException(400, "Add at least one line with an amount.")
    if any(x["part_type"] not in rules.DEPRECIATION and x["part_type"] != "metal" for x in lines):
        raise HTTPException(400, "Part type must be plastic, rubber, fibreglass, glass, paint, metal or labour.")
    idem = Idempotency(request, user, body)
    with db() as s:
        if seen := idem.replay(s):
            return seen
        c = lock_claim(s, claim_id, user, request)
        if c.status in DECIDED:
            raise HTTPException(409, "This claim is already decided; its estimate is locked.")
        first_pricing = not c.estimate_json
        c.estimate_json = lines
        gross = sum(x["amount_inr"] for x in lines)
        s.add(
            models.ClaimEvent(
                claim_id=claim_id,
                at=now_ist(),
                actor=f"ops:{surveyor}",
                action="NOTE",
                note=f"{surveyor} priced the quotation: {len(lines)} line(s), gross {rules.inr(gross)}"
                + (f" | {body.comment.strip()}" if body.comment.strip() else ""),
            )
        )
        if first_pricing and c.status in ("NEW", "MANUAL_REVIEW", "DOCS_PENDING"):
            recheck(s, c, f"{surveyor} priced the quotation")
        answer = claim_detail(s, c, user)
        idem.remember(s, answer)
        s.commit()
        return answer


class StatusUpdate(BaseModel):
    status: Status
    surveyor: str | None = None  # optional: the login says who it is
    # decision: 1 = approved, 0 = rejected (required for APPROVED/REJECTED-style statuses)
    decision: int | None = Field(default=None, ge=0, le=1)
    comment: str = Field(default="", max_length=350)  # ~50 words
    approved_amount_inr: int | None = None
    # Level 3B: the copilot's draft, after the surveyor reviewed/edited it. Used as the outbox text.
    customer_message: str | None = Field(default=None, max_length=1200)
    copilot_run_id: int | None = None


@router.post("/claims/{claim_id}/status")
def update_status(claim_id: str, body: StatusUpdate, user: Surveyor, request: Request) -> Any:
    surveyor = acting_name(user, body.surveyor)
    idem = Idempotency(request, user, body)
    with db() as s:
        if seen := idem.replay(s):
            return seen
        c = lock_claim(s, claim_id, user, request)
        if body.status in REJECT_STATUSES and (body.decision != 0 or not body.comment.strip()):
            raise HTTPException(400, "A rejection requires decision=0 and a written reason.")
        if body.status in APPROVE_STATUSES:
            if body.decision != 1:
                raise HTTPException(400, "An approval requires decision=1.")
            if body.approved_amount_inr is not None:
                c.approved_amount_inr = body.approved_amount_inr
        at = now_ist()
        old = c.status
        custom_msg = (body.customer_message or "").strip()
        c.status = body.status
        c.status_updated_at = at
        if body.status == "DOCS_PENDING":  # new request → S1/S2 count from now
            c.reminders_sent, c.last_reminder_at = 0, None
            miss = rules.missing_documents(c.claim_type, c.documents_json)
            if miss:
                ask = f"{surveyor} reviewed your claim. We still need your {rules.name_documents(miss)}. Send them and we'll carry on."
            elif body.comment.strip():
                ask = f"{surveyor} needs more from you: {body.comment.strip()}"
            else:
                ask = f"{surveyor} needs to check one more thing on your claim. We'll be in touch shortly."
            notify(s, claim_id, c.policy_no, "DOCS_MISSING", "customer", custom_msg or ask, at)  # the text the surveyor edited always wins
        # B4: the engine never sends a rejection; when a *person* decides, the customer is told
        # (B4: FAST_TRACK_APPROVED → APPROVED with the amount, also when a person sets it)
        if body.status in ("APPROVED", "FAST_TRACK_APPROVED", "REJECTED"):
            approved = body.status != "REJECTED"
            msg = (
                f"Your claim {claim_id} is approved" + (f" for {rules.inr(c.approved_amount_inr)}" if c.approved_amount_inr else "") + "."
                if approved
                else f"We couldn't approve claim {claim_id}. Reason from {surveyor}: {body.comment.strip()}"
            )
            notify(s, claim_id, c.policy_no, "APPROVED" if approved else "REJECTED", "customer", custom_msg or msg, at)
        # audit line: "<Surveyor> - Claim Verified <claim_id>, Decision made <1|0>"
        verdict = "" if body.decision is None else f", Decision made {body.decision}"
        s.add(
            models.ClaimEvent(
                claim_id=claim_id,
                at=at,
                actor=f"ops:{surveyor}",
                action="STATUS_CHANGE",
                from_status=old,
                to_status=body.status,
                note=f"{surveyor} - Claim Verified {claim_id}{verdict}" + (f" | {body.comment}" if body.comment else ""),
            )
        )
        if body.copilot_run_id:
            from .agent import record_decision

            record_decision(body.copilot_run_id, claim_id, surveyor, body.status, body.approved_amount_inr, custom_msg, s)
        s.flush()
        s.expire(c, ["events"])  # with the copilot's line, if there is one
        answer = claim_to_dict(c, with_events=True)
        idem.remember(s, answer)
        s.commit()
        return answer


class NoteBody(BaseModel):
    surveyor: str | None = None  # optional: the login says who it is
    comment: str = Field(max_length=350)
    copilot_run_id: int | None = None


@router.post("/claims/{claim_id}/note")
def add_note(claim_id: str, body: NoteBody, user: Surveyor) -> dict:
    surveyor = acting_name(user, body.surveyor)
    with db() as s:
        load_claim(s, claim_id, user)
        s.add(
            models.ClaimEvent(
                claim_id=claim_id,
                at=now_ist(),
                actor=f"ops:{surveyor}",
                action="NOTE",
                note=body.comment,
            )
        )
        s.commit()
    if body.copilot_run_id:
        from .agent import record_decision

        record_decision(body.copilot_run_id, claim_id, surveyor, "NOTE", None, "")
    return get_claim(claim_id, user)


class CustomerDecision(BaseModel):
    decision: str  # "proceed" | "withdraw"


@router.post("/claims/{claim_id}/customer-decision")
def customer_decision(claim_id: str, body: CustomerDecision, user: Customer, request: Request) -> dict:
    """Customer answers the honest NCB advisory (R6). Proceed → triage continues at R7/R8
    (fast track if payout ≤ ₹25,000 at a network garage, else manual review);
    withdraw → claim closed, NCB kept. Either way it lands in the audit trail."""
    if body.decision not in ("proceed", "withdraw"):
        raise HTTPException(400, "decision must be 'proceed' or 'withdraw'")
    with db() as s:
        c = lock_claim(s, claim_id, user, request)
        if c.status != "CUSTOMER_CONFIRMATION_PENDING":
            raise HTTPException(409, "This claim isn't waiting for your confirmation any more.")
        at = now_ist()
        old_status = c.status
        if body.decision == "withdraw":
            new_status, reason = "WITHDRAWN", "Customer withdrew the claim to keep their no-claim bonus."
            s.add(
                models.ClaimEvent(
                    claim_id=claim_id, at=at, actor="customer", action="STATUS_CHANGE", from_status=old_status, to_status=new_status, note=reason
                )
            )
        else:
            p = s.get_one(models.Policy, c.policy_no)
            r, _ = payout_for(s, p, c.claim_type, c.incident_date, c.estimate_json)
            garage = s.get(models.Garage, c.garage_id)
            new_status, reason = rules.after_customer_ok(r.payable_inr, bool(garage and garage.network))
            s.add(
                models.ClaimEvent(
                    claim_id=claim_id, at=at, actor="customer", action="NOTE", note="Customer chose to go ahead despite the no-claim bonus advice."
                )
            )
            s.add(
                models.ClaimEvent(
                    claim_id=claim_id, at=at, actor="engine", action="STATUS_CHANGE", from_status=old_status, to_status=new_status, note=reason
                )
            )
            c.engine_reason = reason
            if new_status == "FAST_TRACK_APPROVED":
                c.approved_amount_inr = r.payable_inr
                notify(
                    s,
                    claim_id,
                    c.policy_no,
                    "APPROVED",
                    "customer",
                    f"Good news: your claim is approved for {rules.inr(r.payable_inr)}. The cashless repair can start.",
                    at,
                )
        c.status = new_status
        c.status_updated_at = at
        s.flush()
        answer = present(claim_to_dict(c, with_events=True), user)
        s.commit()
        return answer


@router.get("/notifications")
def list_notifications(user: Staff, claim_id: str | None = None) -> dict:
    """Outbox (B4): every message the system queued, newest first. Filter by claim_id."""
    with db() as s:
        q = select(models.Notification).order_by(models.Notification.id.desc())
        if claim_id:
            q = q.where(models.Notification.claim_id == claim_id)
        return {
            "notifications": [
                {
                    "id": n.id,
                    "claim_id": n.claim_id,
                    "template": n.template,
                    "to_role": n.to_role,
                    "message": n.message,
                    "created_at": n.created_at,
                    # the email (CP-20): pending, sent, failed (tried again later) or dead (given up)
                    "to_address": n.to_address,
                    "delivery_status": n.delivery_status,
                    "attempts": n.attempts,
                    "sent_at": n.sent_at.astimezone(IST).strftime("%Y-%m-%dT%H:%M:%S") if n.sent_at else None,
                }
                for n in s.execute(q).scalars()
            ]
        }


@router.get("/surveyors")
def list_surveyors(user: Staff) -> dict:
    return {"surveyors": SURVEYORS}


# ---------- payout preview (customer form, live breakdown) ----------


class PreviewLine(BaseModel):
    item: str
    part_type: str
    amount_inr: int


class PreviewBody(BaseModel):
    policy_no: str
    claim_id: str | None = None  # when it is about a claim that exists, so an approved one isn't counted against itself
    claim_type: ClaimType
    incident_date: IsoDate
    estimate: list[PreviewLine] = []


@router.post("/payout-preview")
def payout_preview(body: PreviewBody, user: AnyUser) -> dict:
    check_policy(user, body.policy_no)
    with db() as s:
        p = s.get(models.Policy, body.policy_no)
        if not p:
            raise HTTPException(404, "policy not found")
        c = s.get(models.Claim, body.claim_id) if body.claim_id else None
        if body.claim_id and (not c or c.policy_no != p.policy_no):
            raise HTTPException(404, "claim not found")
        r, _ = payout_for(s, p, body.claim_type, body.incident_date, [e.model_dump() for e in body.estimate], c)
        return {
            "lines": [vars(x) for x in r.lines],
            "deductible": r.deductible,
            "gross_inr": r.gross_inr,
            "payable_inr": r.payable_inr,
            "idv_inr": r.idv_inr,
            "capped": r.capped,
            "zero_dep_applied": r.zero_dep_applied,
            "why_summary": r.why_summary,
        }

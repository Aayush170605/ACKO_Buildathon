"""Login and roles.

Staff log in with a username and password, customers with their email and password.
Both get a signed token that lasts 30 minutes. The role rule for every endpoint is the type of its
`user` parameter (AnyUser, Staff, Surveyor ...), and docs/rbac.md shows them all in one table.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models
from .models import engine
from .settings import settings

router = APIRouter(prefix="/api/auth")

ALGORITHM = "HS256"
TOKEN_MINUTES = 30
CUSTOMER, VIEWER, SURVEYOR, OPS_LEAD = "customer", "viewer", "surveyor", "ops_lead"
STAFF_ROLES = (VIEWER, SURVEYOR, OPS_LEAD)

hasher = PasswordHasher()
# checked when the username doesn't exist, so a wrong name takes as long as a wrong password
DUMMY_HASH = hasher.hash("no such user")


@dataclass(frozen=True)
class Principal:
    """Who is calling. It always comes from the token, never from the request body."""

    role: str
    name: str  # display name, e.g. "Aayush" (used in the audit trail)
    username: str | None = None  # staff only
    customer_id: str | None = None  # customers only
    policies: frozenset[str] = frozenset()  # customers only: the policies they own, read from the database on every call
    auth_off: bool = False  # AUTH_ENFORCE=false and no token was sent

    @property
    def is_customer(self) -> bool:
        return self.role == CUSTOMER


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(401, message, headers={"WWW-Authenticate": "Bearer"})


def make_token(sub: str, role: str, minutes: int = TOKEN_MINUTES) -> str:
    """sub is the staff username, or the customer id (CU-0003)."""
    now = datetime.now(UTC)
    claims = {"sub": sub, "role": role, "iat": now, "exp": now + timedelta(minutes=minutes)}
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def read_token(token: str) -> Principal:
    """Token → caller. Both are looked up again each time, so a deactivated login stops working at once,
    and a car a customer adds counts on their next call."""
    try:
        data = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM], options={"require": ["exp", "sub", "role"]})
    except jwt.PyJWTError:
        raise _unauthorized("Your session has ended. Please log in again.") from None
    with Session(engine) as s:
        if data["role"] == CUSTOMER:
            customer = s.get(models.Customer, data["sub"])
            if customer:
                owned = s.execute(select(models.Policy.policy_no).where(models.Policy.customer_id == customer.customer_id)).scalars()
                return Principal(CUSTOMER, customer.name, customer_id=customer.customer_id, policies=frozenset(owned))
        else:
            user = s.execute(select(models.User).where(models.User.username == data["sub"])).scalar_one_or_none()
            if user and user.is_active and user.role in STAFF_ROLES:
                return Principal(user.role, user.display_name, username=user.username)
    raise _unauthorized("Your session has ended. Please log in again.")


bearer = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def require_role(*roles: str) -> Callable[..., Principal]:
    """The one permission check: use it through the types below, on every endpoint."""

    def check(token: Annotated[str | None, Depends(bearer)]) -> Principal:
        if not token:
            if not settings.auth_enforce:  # settings.check_api() allows this in dev and test only
                return Principal(OPS_LEAD, "Local", auth_off=True)
            raise _unauthorized("Please log in first.")
        user = read_token(token)
        if user.role not in roles:
            raise HTTPException(403, f"{user.name} has {user.role.replace('_', ' ')} access, which doesn't allow this.")
        return user

    check.roles = roles  # type: ignore[attr-defined]  # read by the test that looks for unprotected routes
    return check


def public() -> None:
    """Marks an endpoint that is open on purpose."""


def dev_only() -> None:
    """Endpoints that must not exist outside development."""
    if not settings.is_dev:
        raise HTTPException(404, "Not Found")


Public = Depends(public)
DevOnly = Depends(dev_only)
AnyUser = Annotated[Principal, Depends(require_role(CUSTOMER, *STAFF_ROLES))]
Customer = Annotated[Principal, Depends(require_role(CUSTOMER))]
Filer = Annotated[Principal, Depends(require_role(CUSTOMER, OPS_LEAD))]
Staff = Annotated[Principal, Depends(require_role(*STAFF_ROLES))]
Surveyor = Annotated[Principal, Depends(require_role(SURVEYOR, OPS_LEAD))]
OpsLead = Annotated[Principal, Depends(require_role(OPS_LEAD))]


def acting_name(user: Principal, claimed: str | None) -> str:
    """The name for the audit trail. Older clients still send "surveyor" in the body: it has to match
    the token, so nobody can act under someone else's name."""
    claimed = (claimed or "").strip()
    if user.auth_off:
        return claimed or user.name
    if claimed and claimed.lower() not in (user.name.lower(), (user.username or "").lower()):
        raise HTTPException(403, f"You are logged in as {user.name}, not {claimed}.")
    return user.name


def norm_reg(reg: str) -> str:
    """'ka 03 lm 4321', 'KA-03-LM-4321' and 'KA03LM4321' are the same car."""
    return "".join(ch for ch in reg.upper() if ch.isalnum())


# ---------- endpoints ----------


def _token_response(token: str) -> dict:
    return {"access_token": token, "token_type": "bearer", "expires_in": TOKEN_MINUTES * 60}


@router.post("/login", dependencies=[Public])
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()]) -> dict:
    """Staff login (a form with username and password)."""
    with Session(engine) as s:
        user = s.execute(select(models.User).where(models.User.username == form.username.strip().lower())).scalar_one_or_none()
        refused = _unauthorized("That username and password don't match.")
        try:
            hasher.verify(user.password_hash if user else DUMMY_HASH, form.password)
        except (VerificationError, InvalidHashError):
            raise refused from None
        if not user or not user.is_active:
            raise refused
        return _token_response(make_token(user.username, user.role))


class CustomerLogin(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


@router.post("/customer", dependencies=[Public])
def customer_login(body: CustomerLogin) -> dict:
    """Customer login with email and password. A wrong email takes as long as a wrong password,
    and both get the same answer, so the login doesn't tell who has an account."""
    with Session(engine) as s:
        c = s.execute(select(models.Customer).where(models.Customer.email == body.email.strip().lower())).scalar_one_or_none()
        try:
            hasher.verify(c.password_hash if c else DUMMY_HASH, body.password)
        except (VerificationError, InvalidHashError):
            raise _unauthorized("That email and password don't match.") from None
        if not c:
            raise _unauthorized("That email and password don't match.")
        return _token_response(make_token(c.customer_id, CUSTOMER))


@router.get("/me")
def me(user: AnyUser) -> dict:
    out: dict[str, object] = {
        "role": user.role,
        "name": user.name,
        "username": user.username,
        "customer_id": user.customer_id,
        "database_page": settings.is_dev and user.role == OPS_LEAD,  # whether to show the link
    }
    if user.is_customer:
        with Session(engine) as s:
            c = s.get_one(models.Customer, user.customer_id)
            out |= {"email": c.email, "phone": c.phone, "policies": sorted(user.policies)}
    return out

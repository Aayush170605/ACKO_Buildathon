"""Customer accounts: sign up together with the first car's insurance, see your own cars, add another car.

A customer never exists without a car: signing up creates the account and its first policy in one
transaction. Every later car is added to the same account, so one customer can have several cars,
and each claim leads back to its policy and from there to one customer.
New customers are numbered like claims: CU-0013 follows CU-0012. Policies a customer adds get the
next MP- number (MP-1013 follows the data kit's MP-1012).
"""

import re
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, rules, seed, users
from .auth import CUSTOMER, TOKEN_MINUTES, Customer, DevOnly, Public, hasher, make_token, norm_reg
from .idempotency import Idempotency
from .models import engine
from .routes import now_ist, policy_to_dict
from .settings import settings

router = APIRouter(prefix="/api")

NCB_STEPS = (0, 20, 25, 35, 45, 50)  # the no-claim bonus slabs of Indian motor insurance
ZERO_DEP_MAX_MONTHS = 60  # zero-dep cover is sold for cars up to 5 years old
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
REG = re.compile(r"[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}|\d{2}BH\d{4}[A-Z]{1,2}")  # MH12AB1234, DL8CJK9090, 22BH1234AA
WAITING_ON_CUSTOMER = {"DOCS_PENDING", "CUSTOMER_CONFIRMATION_PENDING"}
FINAL = {"SETTLED", "REJECTED", "AUTO_CLOSED", "WITHDRAWN"}


class NewCar(BaseModel):
    """A car and its insurance, as the customer reads it off the RC and the policy schedule."""

    make_model: str = Field(max_length=60)
    reg_no: str = Field(max_length=20)
    first_registration_date: date
    city: str = Field(max_length=40)
    start_date: date
    idv_inr: int
    base_od_premium_inr: int
    ncb_percent: int
    zero_dep_addon: bool


class Signup(BaseModel):
    name: str = Field(max_length=60)
    email: str = Field(max_length=120)
    password: str = Field(max_length=200)
    phone: str | None = Field(default=None, max_length=20)
    car: NewCar


def bad(message: str, status: int = 400) -> HTTPException:
    return HTTPException(status, message)


def today() -> date:
    return date.fromisoformat(now_ist()[:10])


def inr(n: int) -> str:
    """₹1,00,00,000: Indian grouping, as on a policy schedule."""
    s = str(n)
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        tail = f"{head[-2:]},{tail}"
        head = head[:-2]
    return f"₹{head},{tail}" if head else f"₹{tail}"


def nice(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def format_reg(raw: str) -> str:
    """'mh 12 ab 1234', 'MH12AB1234' → 'MH-12-AB-1234'. Spaces, dots or dashes the customer typed keep their places."""
    reg = re.sub(r"[\s.\-]+", "-", raw.strip().upper()).strip("-")
    if "-" not in reg and (m := re.fullmatch(r"([A-Z]{2})(\d{1,2})([A-Z]{0,3})(\d{4})", reg)):
        reg = "-".join(part for part in m.groups() if part)
    return reg


def end_of(start: date) -> date:
    """A policy runs one year: 10 Aug 2026 → 9 Aug 2027."""
    try:
        return start.replace(year=start.year + 1) - timedelta(days=1)
    except ValueError:  # 29 Feb
        return start.replace(year=start.year + 1, day=28)


def check_car(s: Session, car: NewCar, customer_id: str | None) -> dict:
    """The columns of the new policy, or a 400 that says what to fix. A 409 if the car is already insured."""
    now = today()
    make_model, city, reg = car.make_model.strip(), car.city.strip(), format_reg(car.reg_no)
    if len(make_model) < 2:
        raise bad("Type the car's make and model, for example Maruti Swift.")
    if not REG.fullmatch(norm_reg(reg)):
        raise bad("That registration number doesn't look right. Type it as on the number plate, for example MH-12-AB-1234.")
    if car.first_registration_date > now:
        raise bad("The first registration date can't be in the future. It's on the car's RC.")
    if car.first_registration_date < date(1990, 1, 1):
        raise bad("Check the first registration date. It's on the car's RC.")
    if len(city) < 2:
        raise bad("Add the city where the car is usually kept, for example Pune.")
    if car.start_date < now - timedelta(days=364):
        raise bad("That policy has already ended. Add a policy that runs today or starts soon.")
    if car.start_date > now + timedelta(days=90):
        raise bad("A policy can start at most 90 days from today.")
    if car.start_date < car.first_registration_date:
        raise bad("The policy can't start before the car was first registered.")
    if not 50_000 <= car.idv_inr <= 10_000_000:
        raise bad("The insured value (IDV) is usually between ₹50,000 and ₹1,00,00,000. It's on your policy schedule.")
    if not 1_000 <= car.base_od_premium_inr <= 500_000:
        raise bad("The own-damage premium is usually between ₹1,000 and ₹5,00,000. It's on your policy schedule.")
    if car.ncb_percent not in NCB_STEPS:
        raise bad("The no-claim bonus is one of 0, 20, 25, 35, 45 or 50%.")
    age = rules.months_between(car.first_registration_date.isoformat(), car.start_date.isoformat())
    if car.zero_dep_addon and age > ZERO_DEP_MAX_MONTHS:
        raise bad(f"Zero-dep cover is sold for cars up to 5 years old. This car was {age // 12} years old when the policy started.")
    end = end_of(car.start_date)
    for p in s.execute(
        select(models.Policy).where(models.Policy.start_date <= end.isoformat(), models.Policy.end_date >= car.start_date.isoformat())
    ).scalars():
        if norm_reg(p.reg_no) == norm_reg(reg):
            if customer_id and p.customer_id == customer_id:
                raise bad(f"This car is already in your account: policy {p.policy_no}, until {nice(date.fromisoformat(p.end_date))}.", 409)
            # someone else's car: say nothing about their policy
            raise bad("This car already has a policy with us for those dates. If it's your car, contact us.", 409)
    return {
        "make_model": make_model,
        "reg_no": reg,
        "first_registration_date": car.first_registration_date.isoformat(),
        "city": city,
        "start_date": car.start_date.isoformat(),
        "end_date": end.isoformat(),
        "idv_inr": car.idv_inr,
        "base_od_premium_inr": car.base_od_premium_inr,
        "ncb_percent": car.ncb_percent,
        "zero_dep_addon": car.zero_dep_addon,
    }


def add_policy(s: Session, customer: models.Customer, values: dict) -> models.Policy:
    p = models.Policy(
        policy_no=f"MP-{s.scalar(models.policy_no_seq):04d}", customer_id=customer.customer_id, holder_first_name=customer.name.split()[0], **values
    )
    s.add(p)
    return p


def check_phone(raw: str | None) -> str | None:
    """Optional. '98765 43210', '+91-98765-43210', '098765 43210' → '+91 98765 43210'."""
    digits = re.sub(r"\D", "", raw or "")
    if not digits:
        return None
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if not re.fullmatch(r"[6-9]\d{9}", digits):
        raise bad("A mobile number has 10 digits and starts with 6, 7, 8 or 9, for example 98765 43210. You can also leave it empty.")
    return f"+91 {digits[:5]} {digits[5:]}"


@router.post("/auth/signup", dependencies=[Public])
def signup(body: Signup) -> dict:
    """A new account and the insurance of its first car, both or neither. Logs the customer in."""
    name, email = " ".join(body.name.split()), body.email.strip().lower()
    if len(name) < 2:
        raise bad("Add your full name, for example Imran Khan.")
    if not EMAIL.fullmatch(email):
        raise bad("That email doesn't look right. It looks like imran@gmail.com.")
    try:
        users.check_password(body.password)
    except users.UserError as e:
        raise bad(str(e)) from None
    phone = check_phone(body.phone)
    try:
        with Session(engine) as s, s.begin():
            if s.execute(select(models.Customer.customer_id).where(models.Customer.email == email)).first():
                raise bad("There's already an account with this email. Log in instead.", 409)
            car = check_car(s, body.car, None)
            customer = models.Customer(
                customer_id=f"CU-{s.scalar(models.customer_id_seq):04d}",
                name=name,
                email=email,
                phone=phone,
                password_hash=hasher.hash(body.password),
            )
            s.add(customer)
            s.flush()
            policy = add_policy(s, customer, car)
            ids = customer.customer_id, policy.policy_no
    except IntegrityError:  # the same email at the same moment: the unique rule decides
        raise bad("There's already an account with this email. Log in instead.", 409) from None
    return {
        "access_token": make_token(ids[0], CUSTOMER),
        "token_type": "bearer",
        "expires_in": TOKEN_MINUTES * 60,
        "customer_id": ids[0],
        "policy_no": ids[1],
    }


@router.get("/my/policies")
def my_policies(user: Customer) -> dict:
    """The customer's cars in the order they were added, each with how many claims it has and how many wait on them."""
    with Session(engine) as s:
        c = s.get_one(models.Customer, user.customer_id)
        policies = (
            s.execute(select(models.Policy).where(models.Policy.customer_id == c.customer_id).order_by(models.Policy.policy_no)).scalars().all()
        )
        claims = s.execute(
            select(models.Claim.policy_no, models.Claim.status).where(models.Claim.policy_no.in_([p.policy_no for p in policies]))
        ).all()

        def counts(policy_no: str) -> dict:
            mine = [st for no, st in claims if no == policy_no]
            return {"total": len(mine), "open": sum(st not in FINAL for st in mine), "needs_you": sum(st in WAITING_ON_CUSTOMER for st in mine)}

        return {
            "customer": {"customer_id": c.customer_id, "name": c.name, "email": c.email, "phone": c.phone},
            "policies": [{**policy_to_dict(p), "claims": counts(p.policy_no)} for p in policies],
        }


@router.post("/my/policies")
def add_my_policy(body: NewCar, user: Customer, request: Request) -> Any:
    """Add Vehicle Insurance: another car on the same account."""
    idem = Idempotency(request, user, body)
    with Session(engine) as s, s.begin():
        if seen := idem.replay(s):
            return seen
        c = s.get_one(models.Customer, user.customer_id)
        p = add_policy(s, c, check_car(s, body, c.customer_id))
        s.flush()
        answer = policy_to_dict(p)
        idem.remember(s, answer)
        return answer


@router.get("/demo-customers", dependencies=[DevOnly, Public])
def demo_customers() -> dict:
    """Development only: the customers of customers.json, so a demo needs no typing. Their password is
    the demo password SEED_USER_PASSWORD, which this answer also gives. Anywhere else: 404."""
    wanted = {c["customer_id"] for c in seed.customers_file()}
    with Session(engine) as s:
        rows = s.execute(select(models.Customer).where(models.Customer.customer_id.in_(wanted)).order_by(models.Customer.customer_id)).scalars().all()
        cars = s.execute(select(models.Policy.customer_id, models.Policy.make_model, models.Policy.policy_no)).all()
        claims = s.execute(
            select(models.Policy.customer_id, models.Claim.status).join(models.Claim, models.Claim.policy_no == models.Policy.policy_no)
        ).all()
        return {
            "password": settings.seed_user_password,
            "customers": [
                {
                    "name": c.name,
                    "email": c.email,
                    "cars": [m for cid, m, _ in cars if cid == c.customer_id],
                    "claims": sum(cid == c.customer_id for cid, _ in claims),
                    "needs_you": sum(cid == c.customer_id and st in WAITING_ON_CUSTOMER for cid, st in claims),
                }
                for c in rows
            ],
        }

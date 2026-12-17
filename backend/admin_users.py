"""The Admin page of the ops app (localhost:3001/admin): the staff logins and their history.
Only the ops lead may call these. The rules themselves live in users.py, shared with the command
`python -m backend.users`, so both refuse the same things (for example removing the last ops lead)."""

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models, users
from .auth import OpsLead, Principal
from .models import engine

router = APIRouter(prefix="/api/admin/users")
Role = Literal["viewer", "surveyor", "ops_lead"]


class NewUser(BaseModel):
    username: str = Field(max_length=32)
    name: str = Field(max_length=60)
    role: Role
    password: str = Field(max_length=200)


class UserChange(BaseModel):
    """Exactly one of the three."""

    role: Role | None = None
    active: bool | None = None
    password: str | None = Field(default=None, max_length=200)


def page(s: Session, me: Principal) -> dict:
    """Everything the page shows. Never a password hash."""
    rows = s.execute(select(models.User).order_by(models.User.display_name)).scalars()
    events = s.execute(select(models.UserEvent).order_by(models.UserEvent.id.desc()).limit(50)).scalars()
    return {
        "users": [
            {
                "username": u.username,
                "name": u.display_name,
                "role": u.role,
                "active": u.is_active,
                "since": u.created_at.isoformat(),
                "you": u.username == me.username,
            }
            for u in rows
        ],
        "events": [{"at": e.at.isoformat(), "actor": e.actor, "action": e.action, "username": e.username, "note": e.note} for e in events],
    }


def change(me: Principal, do: Callable[[Session], str]) -> dict:
    """Run one change in one transaction and answer with the message and the page as it is now."""
    try:
        with Session(engine) as s, s.begin():
            message = do(s)
    except users.UserError as e:
        raise HTTPException(e.status, str(e)) from None
    with Session(engine) as s:
        return {"message": message, **page(s, me)}


def not_yourself(me: Principal, username: str, what: str) -> None:
    """An admin who switches off, removes or demotes their own login loses the page mid-click."""
    if username.strip().lower() == me.username:
        raise HTTPException(409, f"You can't {what} your own login. Ask another ops lead.")


@router.get("")
def list_users(user: OpsLead) -> dict:
    with Session(engine) as s:
        return page(s, user)


@router.post("")
def add_user(body: NewUser, user: OpsLead) -> dict:
    return change(user, lambda s: users.add(s, body.username, body.name, body.role, body.password, by=user.name))


@router.post("/{username}")
def change_user(username: str, body: UserChange, user: OpsLead) -> dict:
    given = [k for k in ("role", "active", "password") if getattr(body, k) is not None]
    if len(given) != 1:
        raise HTTPException(422, "Change one thing at a time: the role, whether they can log in, or the password.")
    role, active, password = body.role, body.active, body.password
    if role is not None:
        if role != "ops_lead":
            not_yourself(user, username, "change the role of")
        return change(user, lambda s: users.set_role(s, username, role, by=user.name))
    if active is not None:
        if not active:
            not_yourself(user, username, "switch off")
        return change(user, lambda s: users.set_active(s, username, active, by=user.name))
    return change(user, lambda s: users.set_password(s, username, password or "", by=user.name))


@router.post("/{username}/remove")
def remove_user(username: str, user: OpsLead) -> dict:
    not_yourself(user, username, "remove")
    return change(user, lambda s: users.remove(s, username, by=user.name))

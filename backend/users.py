"""Staff logins from the command line: list them, add one, change a role or a password,
switch a login off or on again, or remove it.

    python -m backend.users list
    python -m backend.users add meera "Meera" surveyor
    python -m backend.users role meera viewer
    python -m backend.users password meera
    python -m backend.users off meera          (on: the opposite)
    python -m backend.users remove meera

In Docker put `docker compose exec api` in front. Roles: viewer (can look, not decide), surveyor
(car claims: decides and prices), ops_lead (the admin: also resets the demo data and opens /database).
The password is asked for, never written on the command line, so it can't end up in the shell history.
A change counts at once: the role is read from the database on every call, and a login that is off
is refused even with a token it got earlier. More in docs/users.md.
"""

import argparse
import getpass
import re
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models
from .auth import OPS_LEAD, STAFF_ROLES, hasher
from .seed import MIN_PASSWORD
from .settings import settings

USERNAME = re.compile(r"[a-z][a-z0-9._-]{1,31}")
ROLE_WORDS = {"viewer": "can look, not decide", "surveyor": "car surveyor", "ops_lead": "ops lead (admin)"}


class UserError(Exception):
    """Something the person can fix. The command prints it, the API answers with it and `status`."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


TERMINAL = "terminal"  # the name in the history for changes made with this command


def check_password(password: str) -> None:
    if not password:
        raise UserError("The password is empty.")
    if len(password) < MIN_PASSWORD and not settings.is_dev_or_test:
        raise UserError(f"Use at least {MIN_PASSWORD} characters (short passwords are allowed only in dev and test).")


def _role(role: str) -> str:
    if role not in STAFF_ROLES:
        raise UserError(f"Unknown role {role!r}. Use one of: {', '.join(STAFF_ROLES)}.")
    return role


def _find(s: Session, username: str) -> models.User:
    user = s.execute(select(models.User).where(models.User.username == username.strip().lower())).scalar_one_or_none()
    if user is None:
        raise UserError(f"There is no login called {username!r}.", 404)
    return user


def _keep_an_ops_lead(s: Session, user: models.User, role: str, active: bool) -> None:
    """Refuse a change that would leave nobody who can reset the data or open the database."""
    if user.role != OPS_LEAD or not user.is_active or (role == OPS_LEAD and active):
        return
    others = s.execute(
        select(func.count()).select_from(models.User).where(models.User.role == OPS_LEAD, models.User.is_active, models.User.id != user.id)
    ).scalar_one()
    if not others:
        raise UserError(f"{user.display_name} is the only ops lead. Make someone else ops lead first.", 409)


def _log(s: Session, by: str, action: str, username: str, note: str) -> None:
    s.add(models.UserEvent(actor=by, action=action, username=username, note=note))


def add(s: Session, username: str, name: str, role: str, password: str, by: str = TERMINAL) -> str:
    username, name = username.strip().lower(), name.strip()
    if not USERNAME.fullmatch(username):
        raise UserError("A username is 2 to 32 characters: small letters, digits, dot, dash or underscore, starting with a letter.")
    if not name:
        raise UserError('Give the name to show in the app, for example "Meera".')
    _role(role)
    check_password(password)
    if s.execute(select(models.User.id).where(models.User.username == username)).first():
        raise UserError(f"{username} already exists. Pick another username.", 409)
    s.add(models.User(username=username, display_name=name, role=role, password_hash=hasher.hash(password)))
    _log(s, by, "ADDED", username, f"added {name} ({username}) as {ROLE_WORDS[role]}")
    return f"Added {username} ({name}) as {ROLE_WORDS[role]}."


def set_role(s: Session, username: str, role: str, by: str = TERMINAL) -> str:
    user = _find(s, username)
    _keep_an_ops_lead(s, user, _role(role), user.is_active)
    if user.role != role:
        _log(s, by, "ROLE", user.username, f"made {user.display_name} {ROLE_WORDS[role]} (was {ROLE_WORDS.get(user.role, user.role)})")
    user.role = role
    return f"{user.username} is now {ROLE_WORDS[role]}."


def set_password(s: Session, username: str, password: str, by: str = TERMINAL) -> str:
    user = _find(s, username)
    check_password(password)
    user.password_hash = hasher.hash(password)
    _log(s, by, "PASSWORD", user.username, f"set a new password for {user.display_name}")
    return f"New password saved for {user.username}."


def set_active(s: Session, username: str, active: bool, by: str = TERMINAL) -> str:
    user = _find(s, username)
    _keep_an_ops_lead(s, user, user.role, active)
    if user.is_active != active:
        _log(
            s,
            by,
            "ON" if active else "OFF",
            user.username,
            f"{'let' if active else 'stopped'} {user.display_name} log in{' again' if active else ''}",
        )
    user.is_active = active
    return f"{user.username} can log in again." if active else f"{user.username} can't log in any more."


def remove(s: Session, username: str, by: str = TERMINAL) -> str:
    user = _find(s, username)
    _keep_an_ops_lead(s, user, user.role, False)
    _log(s, by, "REMOVED", user.username, f"removed {user.display_name} ({user.username})")
    s.delete(user)
    return f"Removed {user.username}. Their name stays in the history of the claims they worked on."


def table(s: Session) -> str:
    users = s.execute(select(models.User).order_by(models.User.username)).scalars().all()
    if not users:
        return "No staff logins yet."
    lines = [f"{'username':<16}{'name':<16}{'role':<24}can log in"]
    lines += [f"{u.username:<16}{u.display_name:<16}{ROLE_WORDS.get(u.role, u.role):<24}{'yes' if u.is_active else 'no'}" for u in users]
    return "\n".join(lines)


def ask_password() -> str:
    """Typed twice and not shown. Without a terminal (a script) it is the first line of standard input."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("New password: ")
    if first != getpass.getpass("Same password again: "):
        raise UserError("The two passwords are different. Nothing was changed.")
    return first


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m backend.users", description="Manage the staff logins of ClaimDesk.")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show every login")
    a = sub.add_parser("add", help="add a login (asks for the password)")
    a.add_argument("username")
    a.add_argument("name", help="the name shown in the app and in the history")
    a.add_argument("role", choices=STAFF_ROLES)
    r = sub.add_parser("role", help="give a login another role")
    r.add_argument("username")
    r.add_argument("role", choices=STAFF_ROLES)
    for command, text in (
        ("password", "set a new password (asks for it)"),
        ("off", "stop a login from logging in"),
        ("on", "let it log in again"),
        ("remove", "delete a login"),
    ):
        sub.add_parser(command, help=text).add_argument("username")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        password = ask_password() if args.command in ("add", "password") else ""
        with Session(models.engine) as s, s.begin():
            if args.command == "list":
                message = table(s)
            elif args.command == "add":
                message = add(s, args.username, args.name, args.role, password)
            elif args.command == "role":
                message = set_role(s, args.username, args.role)
            elif args.command == "password":
                message = set_password(s, args.username, password)
            elif args.command in ("on", "off"):
                message = set_active(s, args.username, args.command == "on")
            else:
                message = remove(s, args.username)
    except UserError as e:
        print(e, file=sys.stderr)
        return 1
    print(message)
    return 0


if __name__ == "__main__":
    sys.exit(main())

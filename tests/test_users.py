"""The staff logins: the command that manages them (backend/users.py) and the migration of 17 Dec."""

import io
from dataclasses import replace

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from backend import auth, seed, users
from backend import settings as settings_module

from .conftest import Api

NEW_PASSWORD = "meera-password"


def run(monkeypatch, capsys, *argv, password=NEW_PASSWORD):
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    code = users.main(list(argv))
    out = capsys.readouterr()
    return code, (out.out + out.err).strip()


def login(client, username, password):
    return client.post("/api/auth/login", data={"username": username, "password": password})


def test_the_seeded_staff(monkeypatch, capsys):
    code, out = run(monkeypatch, capsys, "list")
    assert code == 0
    rows = [line.split()[:2] for line in out.splitlines()[1:]]
    assert rows == [["aarushi", "Aarushi"], ["aayush", "Aayush"], ["avinash", "Avinash"]]
    assert "ops lead (admin)" in out and "car surveyor" in out and "can look, not decide" in out


def test_add_a_login_change_it_and_remove_it(client, session, monkeypatch, capsys):
    assert run(monkeypatch, capsys, "add", " Meera ", "Meera", "viewer") == (0, "Added meera (Meera) as can look, not decide.")
    token = login(client, "meera", NEW_PASSWORD).json()["access_token"]
    me = Api(client, token)
    assert me.get("/api/auth/me").json()["role"] == "viewer"
    assert me.post("/api/claims/CL-0115/note", {"comment": "x"}).status_code == 403

    assert run(monkeypatch, capsys, "role", "meera", "surveyor") == (0, "meera is now car surveyor.")
    d = me.post("/api/claims/CL-0115/note", {"comment": "x"}).json()  # the same token: the role is read on every call
    assert d["events"][-1]["actor"] == "ops:Meera"

    assert run(monkeypatch, capsys, "password", "meera", password="another-one")[0] == 0
    assert login(client, "meera", NEW_PASSWORD).status_code == 401
    assert login(client, "meera", "another-one").status_code == 200

    assert run(monkeypatch, capsys, "off", "meera")[0] == 0
    assert me.get("/api/claims").status_code == 401
    assert run(monkeypatch, capsys, "on", "meera") == (0, "meera can log in again.")
    assert me.get("/api/claims").status_code == 200

    assert run(monkeypatch, capsys, "remove", "meera")[0] == 0
    assert me.get("/api/claims").status_code == 401
    assert run(monkeypatch, capsys, "list")[1].count("meera") == 0
    history = session.execute(text("SELECT actor, action FROM user_events ORDER BY id")).all()
    assert history == [("terminal", a) for a in ("ADDED", "ROLE", "PASSWORD", "OFF", "ON", "REMOVED")]


@pytest.mark.parametrize(
    "argv, message",
    [
        (("add", "1meera", "Meera", "viewer"), "A username is 2 to 32 characters"),
        (("add", "meera", " ", "viewer"), "Give the name"),
        (("add", "aarushi", "Aarushi", "viewer"), "aarushi already exists"),
        (("role", "nobody", "viewer"), "There is no login called 'nobody'"),
        (("role", "aayush", "surveyor"), "Aayush is the only ops lead"),
        (("off", "aayush"), "Aayush is the only ops lead"),
        (("remove", "aayush"), "Aayush is the only ops lead"),
    ],
)
def test_mistakes_change_nothing(monkeypatch, capsys, argv, message):
    code, out = run(monkeypatch, capsys, *argv)
    assert code == 1 and out.startswith(message)
    assert run(monkeypatch, capsys, "list")[1].count("ops lead (admin)") == 1


def test_the_ops_lead_can_hand_over(monkeypatch, capsys):
    assert run(monkeypatch, capsys, "role", "aarushi", "ops_lead")[0] == 0
    assert run(monkeypatch, capsys, "role", "aayush", "surveyor") == (0, "aayush is now car surveyor.")


def test_passwords(monkeypatch, capsys):
    assert run(monkeypatch, capsys, "add", "meera", "Meera", "viewer", password="") == (1, "The password is empty.")
    monkeypatch.setattr(users, "settings", replace(users.settings, app_env="prod"))
    code, out = run(monkeypatch, capsys, "password", "aarushi", password="123")
    assert code == 1 and "at least 8 characters" in out
    users.check_password("long-enough")


def test_a_typed_password_is_asked_twice(monkeypatch):
    monkeypatch.setattr("sys.stdin", type("Tty", (), {"isatty": lambda self: True})())
    typed = iter(["first", "second", "same", "same"])
    monkeypatch.setattr(users.getpass, "getpass", lambda prompt: next(typed))
    with pytest.raises(users.UserError, match="different"):
        users.ask_password()
    assert users.ask_password() == "same"


def test_list_with_no_logins(session):
    session.execute(text("DELETE FROM users"))
    assert users.table(session) == "No staff logins yet."
    session.rollback()


def test_the_migration_replaces_the_logins_of_16_dec(session):
    cfg = Config(str(settings_module.ROOT / "alembic.ini"))
    command.downgrade(cfg, "0002")
    session.execute(text("DELETE FROM users"))
    for username, role in (("aayush", "surveyor"), ("vaibhav", "surveyor"), ("trisha", "viewer"), ("priya", "ops_lead"), ("meera", "viewer")):
        session.execute(
            text("INSERT INTO users (username, display_name, role, password_hash) VALUES (:u, :u, :r, :h)"),
            {"u": username, "r": role, "h": auth.hasher.hash("old")},
        )
    session.commit()
    command.upgrade(cfg, "head")
    assert set(session.execute(text("SELECT username FROM users")).scalars()) == {"meera"}  # logins added later stay
    assert seed.seed_users(session) == ["aayush", "aarushi", "avinash"]
    session.commit()
    assert session.execute(text("SELECT role FROM users WHERE username = 'aayush'")).scalar_one() == "ops_lead"

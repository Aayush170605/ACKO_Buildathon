"""Login, tokens and names (backend/auth.py)."""

import base64
import json
import logging
import os
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import text

from backend import auth, seed
from backend.settings import ROOT, SettingsError

from .conftest import PASSWORD, Api


def login(client, username, password):
    return client.post("/api/auth/login", data={"username": username, "password": password})


def test_staff_login_and_me(client):
    r = login(client, " Aarushi ", PASSWORD)
    body = r.json()
    assert (r.status_code, body["token_type"], body["expires_in"]) == (200, "bearer", 1800)
    me = Api(client, body["access_token"]).get("/api/auth/me").json()
    assert me == {"role": "surveyor", "name": "Aarushi", "username": "aarushi", "customer_id": None, "database_page": False}


def test_only_the_ops_lead_gets_the_database_link_and_only_in_development(api, monkeypatch):
    def shown(client):
        return client.get("/api/auth/me").json()["database_page"]

    assert [shown(api.ops_lead), shown(api.surveyor), shown(api.viewer), shown(api.customer("MP-1001"))] == [True, False, False, False]
    monkeypatch.setattr(auth, "settings", replace(auth.settings, app_env="prod"))
    assert shown(api.ops_lead) is False


def test_wrong_password_and_unknown_user_look_the_same(client, monkeypatch):
    checked = []
    real = auth.hasher

    class Spy:
        def verify(self, h, p):
            checked.append(h)
            return real.verify(h, p)

    monkeypatch.setattr(auth, "hasher", Spy())
    wrong, unknown = login(client, "aayush", "nope"), login(client, "nobody", "nope")
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json()) == (401, {"detail": "That username and password don't match."})
    assert len(checked) == 2  # a password was checked both times, so the answers also take as long


def test_customer_login_with_email_and_password(client):
    r = client.post("/api/auth/customer", json={"email": " Imran@Gmail.com ", "password": PASSWORD})
    me = Api(client, r.json()["access_token"]).get("/api/auth/me").json()
    assert me == {
        "role": "customer",
        "name": "Imran",
        "username": None,
        "customer_id": "CU-0003",
        "database_page": False,
        "email": "imran@gmail.com",
        "phone": None,
        "policies": ["MP-1003"],
    }


def test_a_wrong_customer_password_and_an_unknown_email_look_the_same(client, monkeypatch):
    checked = []
    real = auth.hasher

    class Spy:
        def verify(self, h, p):
            checked.append(h)
            return real.verify(h, p)

    monkeypatch.setattr(auth, "hasher", Spy())
    wrong = client.post("/api/auth/customer", json={"email": "imran@gmail.com", "password": "nope"})
    unknown = client.post("/api/auth/customer", json={"email": "nobody@gmail.com", "password": "nope"})
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json()) == (401, {"detail": "That email and password don't match."})
    assert len(checked) == 2
    # the stand-in hash checked for an unknown email can't be used to get in
    assert client.post("/api/auth/customer", json={"email": "nobody@gmail.com", "password": "no such user"}).status_code == 401


def test_a_customer_token_follows_the_database(client, session):
    """A car added to the account counts on the next call; a removed account stops working at once."""
    token = auth.make_token("CU-0003", "customer")
    session.execute(text("UPDATE policies SET customer_id = 'CU-0003' WHERE policy_no = 'MP-1004'"))
    session.commit()
    assert Api(client, token).get("/api/auth/me").json()["policies"] == ["MP-1003", "MP-1004"]
    session.execute(text("UPDATE policies SET customer_id = NULL WHERE customer_id = 'CU-0003'"))
    session.execute(text("DELETE FROM customers WHERE customer_id = 'CU-0003'"))
    session.commit()
    assert Api(client, token).get("/api/auth/me").status_code == 401


def signed(key=None, alg="HS256", **change):
    claims = {"sub": "aayush", "role": "surveyor", "exp": datetime.now(UTC) + timedelta(minutes=5), **change}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key or auth.settings.jwt_secret, algorithm=alg)


def none_token():
    def part(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none', 'typ': 'JWT'})}.{part({'sub': 'aayush', 'role': 'ops_lead', 'exp': 4102444800})}."


@pytest.mark.parametrize(
    "token",
    [
        lambda: signed(exp=datetime.now(UTC) - timedelta(seconds=1)),
        lambda: signed(key="another-secret-" + "y" * 32),
        lambda: signed() + "x",
        none_token,
        lambda: signed(alg="HS512"),
        lambda: signed(exp=None),
        lambda: signed(sub="ghost"),
        lambda: "not-a-token",
        lambda: signed(role="customer", sub="CU-9999"),
    ],
    ids=["expired", "other key", "tampered", "alg none", "other algorithm", "no expiry", "unknown user", "nonsense", "unknown customer"],
)
def test_bad_tokens_are_refused(client, token):
    r = Api(client, token()).get("/api/claims")
    assert (r.status_code, r.headers["www-authenticate"]) == (401, "Bearer")


def test_the_role_comes_from_the_database_not_the_token(client):
    assert Api(client, auth.make_token("avinash", "ops_lead")).post("/api/admin/reset").status_code == 403


def test_a_deactivated_login_stops_at_once(client, session):
    token = login(client, "aarushi", PASSWORD).json()["access_token"]
    session.execute(text("UPDATE users SET is_active = false WHERE username = 'aarushi'"))
    session.commit()
    assert Api(client, token).get("/api/claims").status_code == 401
    assert login(client, "aarushi", PASSWORD).status_code == 401


def test_nobody_can_act_under_another_name(api):
    note = "/api/claims/CL-0115/note"
    assert api.surveyor.post(note, {"comment": "x", "surveyor": "Aayush"}).status_code == 403
    assert api.surveyor.post(note, {"comment": "x", "surveyor": "Aarushi"}).status_code == 200
    assert api.ops_lead.post(note, {"comment": "x"}).json()["events"][-1]["actor"] == "ops:Aayush"


def test_passwords_and_tokens_stay_out_of_the_log(client, caplog):
    with caplog.at_level(logging.DEBUG):
        token = login(client, "aayush", PASSWORD).json()["access_token"]
        login(client, "aayush", "a-wrong-password")
        Api(client, token).get("/api/claims")
    assert PASSWORD not in caplog.text and "a-wrong-password" not in caplog.text and token not in caplog.text


def test_login_switched_off_for_the_practice_checker(api, monkeypatch):
    monkeypatch.setattr(auth, "settings", replace(auth.settings, auth_enforce=False))
    assert api.nobody.post("/api/admin/reset").status_code == 200
    d = api.nobody.post("/api/claims/CL-0115/note", {"comment": "x", "surveyor": "Aarushi"}).json()
    assert d["events"][-1]["actor"] == "ops:Aarushi"
    assert api.viewer.post("/api/admin/reset").status_code == 403  # a token that is sent still counts


@pytest.mark.parametrize("env, message", [({"JWT_SECRET": ""}, "JWT_SECRET"), ({"APP_ENV": "prod", "AUTH_ENFORCE": "false"}, "AUTH_ENFORCE")])
def test_the_api_refuses_to_start_unsafely(env, message):
    run = subprocess.run([sys.executable, "-c", "import backend.main"], cwd=ROOT, env={**os.environ, **env}, capture_output=True, text=True)  # noqa: S603
    assert run.returncode != 0 and message in run.stderr


def test_the_placeholder_password_is_refused_outside_dev(session, monkeypatch):
    session.execute(text("DELETE FROM users WHERE username = 'avinash'"))
    for app_env, password in (("prod", "change-me"), ("prod", "123"), ("dev", "")):
        monkeypatch.setattr(seed, "settings", replace(seed.settings, app_env=app_env, seed_user_password=password))
        with pytest.raises(SettingsError, match="SEED_USER_PASSWORD"):
            seed.seed_users(session)
    session.rollback()

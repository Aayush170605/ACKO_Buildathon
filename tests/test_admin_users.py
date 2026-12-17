"""The Admin page's API (backend/admin_users.py): only the ops lead manages the staff logins."""

import json
from dataclasses import replace

import pytest

from backend import auth, users

from .conftest import Api

URL = "/api/admin/users"
MEERA = {"username": " Meera ", "name": "Meera", "role": "surveyor", "password": "meera-password"}


def login(client, username, password):
    return client.post("/api/auth/login", data={"username": username, "password": password})


def names(page):
    return [u["username"] for u in page["users"]]


def test_the_list_shows_who_can_log_in_and_never_a_password(api):
    page = api.ops_lead.get(URL).json()
    assert names(page) == ["aarushi", "aayush", "avinash"]  # by name
    assert [u["you"] for u in page["users"]] == [False, True, False]
    assert {u["role"] for u in page["users"]} == {"ops_lead", "surveyor", "viewer"}
    assert "argon2" not in json.dumps(page) and "password" not in json.dumps(page)
    assert page["events"] == []


def test_add_change_and_remove_a_person(client, api):
    page = api.ops_lead.post(URL, MEERA).json()
    assert names(page) == ["aarushi", "aayush", "avinash", "meera"] and page["message"].startswith("Added meera")
    token = login(client, "meera", "meera-password").json()["access_token"]
    meera = Api(client, token)
    assert meera.post("/api/claims/CL-0115/note", {"comment": "x"}).json()["events"][-1]["actor"] == "ops:Meera"

    api.ops_lead.post(f"{URL}/meera", {"role": "viewer"})
    assert meera.post("/api/claims/CL-0115/note", {"comment": "x"}).status_code == 403  # counts at once

    api.ops_lead.post(f"{URL}/meera", {"active": False})
    assert meera.get("/api/claims").status_code == 401
    page = api.ops_lead.post(f"{URL}/meera", {"active": True}).json()
    assert [u["active"] for u in page["users"] if u["username"] == "meera"] == [True]

    api.ops_lead.post(f"{URL}/meera", {"password": "a-new-one"})
    assert login(client, "meera", "meera-password").status_code == 401
    assert login(client, "meera", "a-new-one").status_code == 200

    page = api.ops_lead.post(f"{URL}/meera/remove").json()
    assert "meera" not in names(page)
    assert [(e["actor"], e["action"]) for e in page["events"]] == [("Aayush", a) for a in ("REMOVED", "PASSWORD", "ON", "OFF", "ROLE", "ADDED")]
    assert page["events"][-1]["note"] == "added Meera (meera) as car surveyor"
    assert page["events"][0]["note"] == "removed Meera (meera)"


@pytest.mark.parametrize(
    "path, body, code, message",
    [
        (URL, {**MEERA, "username": "aarushi"}, 409, "aarushi already exists"),
        (URL, {**MEERA, "username": "M"}, 400, "A username is 2 to 32 characters"),
        (URL, {**MEERA, "name": "  "}, 400, "Give the name"),
        (URL, {**MEERA, "password": ""}, 400, "The password is empty"),
        (f"{URL}/nobody", {"role": "viewer"}, 404, "There is no login called 'nobody'"),
        (f"{URL}/nobody/remove", None, 404, "There is no login called 'nobody'"),
        (f"{URL}/aarushi", {}, 422, "Change one thing at a time"),
        (f"{URL}/aarushi", {"role": "viewer", "active": False}, 422, "Change one thing at a time"),
        (f"{URL}/aayush", {"active": False}, 409, "You can't switch off your own login"),
        (f"{URL}/aayush", {"role": "surveyor"}, 409, "You can't change the role of your own login"),
        (f"{URL}/Aayush/remove", None, 409, "You can't remove your own login"),
    ],
)
def test_mistakes_are_refused_and_change_nothing(api, path, body, code, message):
    r = api.ops_lead.post(path, body)
    assert (r.status_code, r.json()["detail"][: len(message)]) == (code, message)
    page = api.ops_lead.get(URL).json()
    assert names(page) == ["aarushi", "aayush", "avinash"] and page["events"] == []
    assert all(u["active"] for u in page["users"])


def test_an_unknown_role_is_refused(api):
    assert api.ops_lead.post(URL, {**MEERA, "role": "god"}).status_code == 422


def test_an_admin_may_keep_their_own_role_and_change_their_password(client, api):
    page = api.ops_lead.post(f"{URL}/aayush", {"role": "ops_lead"}).json()
    assert page["events"] == []  # nothing changed, nothing to record
    api.ops_lead.post(f"{URL}/aayush", {"password": "my-own-new-one"})
    assert login(client, "aayush", "my-own-new-one").status_code == 200


def test_a_second_admin_and_handing_over(client, api):
    api.ops_lead.post(f"{URL}/aarushi", {"role": "ops_lead"})
    aarushi = Api(client, auth.make_token("aarushi", "ops_lead"))
    page = aarushi.post(f"{URL}/aayush", {"role": "surveyor"}).json()
    assert [u["role"] for u in page["users"] if u["username"] == "aayush"] == ["surveyor"]
    assert page["events"][0] == {**page["events"][0], "actor": "Aarushi", "note": "made Aayush car surveyor (was ops lead (admin))"}
    assert api.ops_lead.get(URL).status_code == 403  # the role is read on every call


def test_short_passwords_only_in_development(api, monkeypatch):
    monkeypatch.setattr(users, "settings", replace(users.settings, app_env="prod"))
    r = api.ops_lead.post(URL, {**MEERA, "password": "123"})
    assert r.status_code == 400 and "at least 8 characters" in r.json()["detail"]


def test_changes_from_the_terminal_show_up_too(api, session):
    users.set_role(session, "avinash", "surveyor")
    session.commit()
    event = api.ops_lead.get(URL).json()["events"][0]
    assert (event["actor"], event["note"]) == ("terminal", "made Avinash car surveyor (was can look, not decide)")

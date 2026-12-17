"""Customer accounts: sign up with the first car, see your cars, add another, and what reset rebuilds."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, text

from backend import accounts, auth, models, seed

from .conftest import PASSWORD, Api

TODAY = date.today()
CAR = {
    "make_model": "Maruti Swift",
    "reg_no": "mh 14 xy 4321",
    "first_registration_date": "2024-03-10",
    "city": "Pune",
    "start_date": TODAY.isoformat(),
    "idv_inr": 520000,
    "base_od_premium_inr": 9000,
    "ncb_percent": 20,
    "zero_dep_addon": True,
}
NEW = {"name": "  Meera   Joshi ", "email": "Meera@Example.test", "password": "a-good-password", "phone": "098765 43210", "car": CAR}


def sign_up(client, **change):
    return client.post("/api/auth/signup", json={**NEW, **change})


def me(client, token):
    return Api(client, token)


# ---------- signing up ----------


def test_signing_up_creates_the_account_and_its_first_car(client, session):
    r = sign_up(client)
    assert r.status_code == 200
    body = r.json()
    assert (body["customer_id"], body["policy_no"]) == ("CU-0013", "MP-1013")  # after the 12 seeded customers and policies
    mine = me(client, body["access_token"]).get("/api/my/policies").json()
    assert mine["customer"] == {"customer_id": "CU-0013", "name": "Meera Joshi", "email": "meera@example.test", "phone": "+91 98765 43210"}
    [p] = mine["policies"]
    assert p["vehicle"] == {"make_model": "Maruti Swift", "reg_no": "MH-14-XY-4321", "first_registration_date": "2024-03-10"}
    assert (p["holder_first_name"], p["city"], p["start_date"]) == ("Meera", "Pune", TODAY.isoformat())
    assert p["end_date"] == accounts.end_of(TODAY).isoformat()
    assert p["claims"] == {"total": 0, "open": 0, "needs_you": 0}
    stored = session.get(models.Customer, "CU-0013")
    assert stored.password_hash.startswith("$argon2") and "a-good-password" not in stored.password_hash


def test_the_new_customer_can_log_in_and_file_on_their_car(client):
    sign_up(client)
    token = client.post("/api/auth/customer", json={"email": "meera@example.test", "password": "a-good-password"}).json()["access_token"]
    claim = {
        "policy_no": "MP-1013",
        "claim_type": "glass",
        "incident_date": TODAY.isoformat(),
        "garage_id": "G-01",
        "documents_submitted": ["RC", "PHOTOS"],
    }
    r = me(client, token).post("/api/claims", claim)
    assert r.status_code == 201
    assert me(client, token).get("/api/my/policies").json()["policies"][0]["claims"] == {"total": 1, "open": 1, "needs_you": 1}


def test_an_email_has_one_account(client):
    assert sign_up(client).status_code == 200
    again = sign_up(client, email="MEERA@example.test", car={**CAR, "reg_no": "MH-14-XY-0001"})
    assert (again.status_code, again.json()["detail"]) == (409, "There's already an account with this email. Log in instead.")
    seeded = sign_up(client, email="imran@gmail.com")
    assert seeded.status_code == 409


def test_two_signups_with_the_same_email_at_the_same_moment(client, session):
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(lambda reg: sign_up(client, car={**CAR, "reg_no": reg}).status_code, ["MH-14-AA-1111", "MH-14-AA-2222"]))
    assert codes == [200, 409]
    assert session.scalar(select(func.count()).select_from(models.Customer).where(models.Customer.email == "meera@example.test")) == 1


def test_no_account_without_a_car(client, session):
    """The car is checked inside the same transaction: a bad car means no account either."""
    r = sign_up(client, car={**CAR, "reg_no": "12345"})
    assert r.status_code == 400
    assert session.scalar(select(func.count()).select_from(models.Customer)) == 12
    assert sign_up(client, car=None).status_code == 422


@pytest.mark.parametrize(
    "change, says",
    [
        ({"name": " x "}, "full name"),
        ({"email": "meera.example.test"}, "email doesn't look right"),
        ({"email": "meera@example"}, "email doesn't look right"),
        ({"password": ""}, "password is empty"),
        ({"phone": "12345"}, "mobile number has 10 digits"),
        ({"phone": "+91 58765 43210"}, "starts with 6, 7, 8 or 9"),
    ],
)
def test_signup_says_what_to_fix(client, change, says):
    r = sign_up(client, **change)
    assert r.status_code == 400
    assert says in r.json()["detail"]


@pytest.mark.parametrize("phone, stored", [("", None), (None, None), ("9876543210", "+91 98765 43210"), ("+91-98765-43210", "+91 98765 43210")])
def test_the_phone_is_optional_and_tidied(client, phone, stored):
    token = sign_up(client, phone=phone).json()["access_token"]
    assert me(client, token).get("/api/my/policies").json()["customer"]["phone"] == stored


def test_outside_dev_a_password_needs_eight_characters(client, monkeypatch):
    from backend import users

    monkeypatch.setattr(users, "settings", replace(users.settings, app_env="prod"))
    assert "8" in sign_up(client, password="1234567").json()["detail"]


# ---------- the car ----------


@pytest.mark.parametrize(
    "change, says",
    [
        ({"make_model": "x"}, "make and model"),
        ({"reg_no": "MH-12-AB-12"}, "MH-12-AB-1234"),
        ({"reg_no": "HELLO"}, "MH-12-AB-1234"),
        ({"first_registration_date": (TODAY + timedelta(days=1)).isoformat()}, "can't be in the future"),
        ({"first_registration_date": "1980-01-01"}, "Check the first registration date"),
        ({"city": " "}, "city"),
        ({"start_date": (TODAY - timedelta(days=400)).isoformat()}, "already ended"),
        ({"start_date": (TODAY + timedelta(days=120)).isoformat()}, "90 days"),
        (
            {"first_registration_date": TODAY.isoformat(), "start_date": (TODAY - timedelta(days=10)).isoformat()},
            "before the car was first registered",
        ),
        ({"idv_inr": 10_000}, "IDV"),
        ({"base_od_premium_inr": 50}, "own-damage premium"),
        ({"ncb_percent": 30}, "0, 20, 25, 35, 45 or 50"),
        ({"first_registration_date": "2018-01-01"}, "up to 5 years old"),
    ],
)
def test_the_car_must_add_up(api, change, says):
    r = api.customer("MP-1003").post("/api/my/policies", {**CAR, **change})
    assert r.status_code == 400
    assert says in r.json()["detail"]


@pytest.mark.parametrize(
    "typed, stored",
    [("mh 14 xy 4321", "MH-14-XY-4321"), ("MH14XY4321", "MH-14-XY-4321"), ("dl.8c.ab.7788", "DL-8C-AB-7788"), ("22 BH 1234 AA", "22-BH-1234-AA")],
)
def test_the_registration_is_stored_like_a_number_plate(api, typed, stored):
    assert api.customer("MP-1003").post("/api/my/policies", {**CAR, "reg_no": typed}).json()["vehicle"]["reg_no"] == stored


def test_a_policy_runs_one_year():
    assert accounts.end_of(date(2026, 8, 10)) == date(2027, 8, 9)
    assert accounts.end_of(date(2028, 2, 29)) == date(2029, 2, 28)


def test_indian_rupees():
    assert [accounts.inr(n) for n in (500, 52000, 1_150_000, 10_000_000)] == ["₹500", "₹52,000", "₹11,50,000", "₹1,00,00,000"]


# ---------- Add Vehicle Insurance ----------


def test_add_vehicle_insurance_adds_to_the_same_account(api, session):
    imran = api.customer("MP-1003")
    r = imran.post("/api/my/policies", CAR)
    assert r.status_code == 200
    assert r.json()["policy_no"] == "MP-1013"
    mine = imran.get("/api/my/policies").json()
    assert [p["policy_no"] for p in mine["policies"]] == ["MP-1003", "MP-1013"]
    assert mine["customer"]["customer_id"] == "CU-0003"
    assert session.scalar(select(func.count()).select_from(models.Customer)) == 12  # no second Imran
    assert session.get(models.Policy, "MP-1013").holder_first_name == "Imran"


def test_a_car_is_insured_once_at_a_time(api):
    imran, kavya = api.customer("MP-1003"), api.customer("MP-1004")
    imran.post("/api/my/policies", CAR)
    mine = imran.post("/api/my/policies", {**CAR, "reg_no": "MH14XY4321"})
    assert (mine.status_code, mine.json()["detail"].split(":")[0]) == (409, "This car is already in your account")
    theirs = kavya.post("/api/my/policies", CAR)
    assert theirs.status_code == 409
    assert "MP-1013" not in theirs.text and "Imran" not in theirs.text  # nothing about someone else's policy
    # a seeded car, typed another way
    assert kavya.post("/api/my/policies", {**CAR, "reg_no": "ka 01 ab 1234"}).status_code == 409


def test_a_car_can_be_insured_again_once_its_policy_has_ended(api, session):
    session.execute(text("UPDATE policies SET start_date = '2024-01-01', end_date = '2024-12-31' WHERE policy_no = 'MP-1001'"))
    session.commit()
    assert api.customer("MP-1003").post("/api/my/policies", {**CAR, "reg_no": "KA-01-AB-1234"}).status_code == 200


def test_every_car_of_the_account_is_theirs_and_nothing_else(api):
    imran = api.customer("MP-1003")
    imran.post("/api/my/policies", CAR)
    claim = {
        "claim_type": "glass",
        "incident_date": TODAY.isoformat(),
        "garage_id": "G-01",
        "documents_submitted": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    }
    assert imran.post("/api/claims", {**claim, "policy_no": "MP-1013"}).status_code == 201
    assert imran.post("/api/claims", {**claim, "policy_no": "MP-1003"}).status_code == 201
    assert imran.post("/api/claims", {**claim, "policy_no": "MP-1004"}).status_code == 404
    assert {c["policy_no"] for c in imran.get("/api/claims").json()["claims"]} == {"MP-1003", "MP-1013"}
    assert [c["policy_no"] for c in imran.get("/api/claims?policy_no=MP-1013").json()["claims"]] == ["MP-1013"]
    assert imran.get("/api/claims?policy_no=MP-1004").status_code == 404
    assert imran.get("/api/policies/MP-1013").status_code == 200
    assert imran.get("/api/policies/MP-1004").status_code == 404


def test_staff_have_no_car_list(api):
    for role in ("viewer", "surveyor", "ops_lead"):
        assert getattr(api, role).get("/api/my/policies").status_code == 403
        assert getattr(api, role).post("/api/my/policies", CAR).status_code == 403


def test_staff_see_who_the_customer_is(api):
    sneha = {"customer_id": "CU-0002", "name": "Sneha", "email": "sneha@gmail.com", "phone": None}
    assert api.surveyor.get("/api/claims/CL-0103").json()["customer"] == sneha
    assert api.customer("MP-1002").get("/api/claims/CL-0103").json()["customer"] == sneha  # only ever their own


def test_a_policy_without_a_customer_has_no_contact(api, session):
    session.execute(text("UPDATE policies SET customer_id = NULL WHERE policy_no = 'MP-1002'"))
    session.commit()
    assert api.surveyor.get("/api/claims/CL-0103").json()["customer"] is None


# ---------- the seeded customers ----------


def test_every_policy_holder_of_the_kit_is_a_customer(session):
    rows = session.execute(select(models.Policy.policy_no, models.Customer.name, models.Customer.email).join(models.Customer)).all()
    assert len(rows) == 12
    assert ("MP-1003", "Imran", "imran@gmail.com") in rows
    holders = json.loads((seed.DATA_DIR / "policies.json").read_text())["policies"]
    assert {(p["policy_no"], p["holder_first_name"]) for p in holders} == {(no, name) for no, name, _ in rows}


def test_reset_puts_the_customers_back_exactly(api, session):
    api.customer("MP-1003").post("/api/my/policies", CAR)
    sign_up(api.nobody.client, car={**CAR, "reg_no": "MH-14-AA-9999"})
    api.ops_lead.post("/api/admin/reset")
    assert session.scalar(select(func.count()).select_from(models.Customer)) == 12
    assert session.scalar(select(func.count()).select_from(models.Policy)) == 12
    assert session.get(models.Customer, "CU-0013") is None
    # numbering starts over after the seeded ones
    assert sign_up(api.nobody.client).json()["customer_id"] == "CU-0013"
    assert api.customer("MP-1003").post("/api/my/policies", {**CAR, "reg_no": "MH-14-AA-0002"}).json()["policy_no"] == "MP-1014"


def test_seeded_customers_share_one_hash_per_run(session):
    hashes = set(session.execute(select(models.Customer.password_hash)).scalars())
    assert len(hashes) == 1
    assert auth.hasher.verify(hashes.pop(), PASSWORD)


def test_an_older_database_gets_its_customers(session):
    """A database from before 17 Dec has policies but no customers: the set-up step adds and links them."""
    session.execute(text("UPDATE policies SET customer_id = NULL"))
    session.execute(text("DELETE FROM customers"))
    session.execute(text("UPDATE policies SET customer_id = NULL WHERE policy_no = 'MP-1005'"))
    session.commit()
    assert seed.seed_customers(session) == [f"CU-{i:04d}" for i in range(1, 13)]
    session.commit()
    assert session.scalar(select(func.count()).select_from(models.Policy).where(models.Policy.customer_id.is_(None))) == 0
    assert seed.seed_customers(session) == []


def test_an_older_database_keeps_an_owner_it_already_has(session):
    session.execute(text("UPDATE policies SET customer_id = 'CU-0001' WHERE policy_no = 'MP-1002'"))
    session.execute(text("DELETE FROM customers WHERE customer_id = 'CU-0002'"))
    session.commit()
    assert seed.seed_customers(session) == ["CU-0002"]
    session.commit()
    assert session.get(models.Policy, "MP-1002").customer_id == "CU-0001"


def test_the_demo_customer_list(api):
    d = api.nobody.get("/api/demo-customers").json()
    assert d["password"] == PASSWORD
    imran = next(c for c in d["customers"] if c["name"] == "Imran")
    assert imran == {"name": "Imran", "email": "imran@gmail.com", "cars": ["Honda City"], "claims": 0, "needs_you": 0}
    assert sum(c["claims"] for c in d["customers"]) == 13
    assert "password_hash" not in json.dumps(d)


def test_the_database_page_checks_customers_json(api, session):
    check = {c["file"]: c for c in api.ops_lead.get("/api/db/data-check").json()["checks"]}
    assert check["customers.json"]["ok"] and check["policies.json"]["ok"]
    session.execute(text("UPDATE customers SET email = 'imran@example.test' WHERE customer_id = 'CU-0003'"))
    session.execute(text("UPDATE policies SET customer_id = 'CU-0001' WHERE policy_no = 'MP-1004'"))
    session.commit()
    check = {c["file"]: c for c in api.ops_lead.get("/api/db/data-check").json()["checks"]}
    assert check["customers.json"]["changed"] == [
        {"id": "CU-0003", "diffs": [{"column": "email", "file": "imran@gmail.com", "db": "imran@example.test"}]}
    ]
    assert check["policies.json"]["changed"][0]["id"] == "MP-1004"


def test_the_database_page_never_shows_a_customer_password(api):
    rows = api.ops_lead.get("/api/db/table/customers").json()["rows"]
    assert {r["password_hash"] for r in rows} == {"<hidden>"}
    r = api.ops_lead.post("/api/db/sql", {"sql": "SELECT password_hash FROM customers"})
    assert "$argon2" not in r.text


def test_a_customer_with_cars_cannot_be_deleted_on_the_database_page(api):
    r = api.ops_lead.post("/api/db/table/customers/delete", {"pk": {"customer_id": "CU-0003"}})
    assert r.status_code == 400
    assert "CU-0003" in r.json()["detail"]

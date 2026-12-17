"""docs/rbac.md against the code: every endpoint, with every role."""

import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import date

import pytest
from fastapi.routing import APIRoute

from backend import auth
from backend.main import app
from backend.settings import ROOT

from .conftest import PASSWORD

COLUMNS = ("public", "customer", "viewer", "surveyor", "ops_lead")
LINE = re.compile(r"\| `(GET|POST) (\S+)` \| " + r" \| ".join([r"(\S+)"] * 5) + r" \|")
MATRIX = {(m[1], m[2]): dict(zip(COLUMNS, m.groups()[2:], strict=True)) for m in LINE.finditer((ROOT / "docs/rbac.md").read_text())}

# a body that gets past validation, so the answer is about the role and not about the body
BODIES = {
    "/api/auth/customer": {"email": "arjun@gmail.com", "password": PASSWORD},
    "/api/payout-preview": {"policy_no": "MP-1001", "claim_type": "glass", "incident_date": "2026-12-10"},
    "/api/claims": {"policy_no": "MP-1001", "claim_type": "glass", "incident_date": "2026-12-10", "garage_id": "G-01"},
    "/api/claims/{claim_id}/documents": {"documents": ["PHOTOS"]},
    "/api/claims/{claim_id}/quotation": {"filename": "q.pdf", "data_base64": "JVBERg==", "issuer": "Garage"},
    "/api/claims/{claim_id}/customer-decision": {"decision": "proceed"},
    "/api/claims/{claim_id}/estimate": {"estimate": [{"item": "x", "part_type": "glass", "amount_inr": 5000}]},
    "/api/claims/{claim_id}/status": {"status": "MANUAL_REVIEW"},
    "/api/claims/{claim_id}/note": {"comment": "x"},
    "/api/agent/review": {"claim_id": "CL-0115"},
    "/api/agent/runs/{run_id}/ask": {"question": "why?"},
    "/api/agent/runs/{run_id}/outcome": {"outcome": "discarded"},
    "/api/db/table/{table}/update": {"pk": {"garage_id": "G-01"}, "values": {"city": "Pune"}},
    "/api/db/table/{table}/insert": {"values": {"garage_id": "G-99", "name": "x", "city": "x", "network": 1}},
    "/api/db/table/{table}/delete": {"pk": {"garage_id": "G-11"}},
    "/api/db/sql": {"sql": "SELECT 1"},
    "/api/admin/users": {"username": "meera", "name": "Meera", "role": "viewer", "password": "meera-password"},
    "/api/admin/users/{username}": {"password": "a-new-password"},
}
CAR = {
    "make_model": "Maruti Swift",
    "reg_no": "MH-14-ZZ-0001",
    "first_registration_date": "2024-03-10",
    "city": "Pune",
    "start_date": date.today().isoformat(),
    "idv_inr": 520000,
    "base_od_premium_inr": 9000,
    "ncb_percent": 20,
    "zero_dep_addon": False,
}
BODIES |= {"/api/my/policies": CAR, "/api/auth/signup": {"name": "Meera Joshi", "email": "meera@example.test", "password": PASSWORD, "car": CAR}}


COPILOT_STARTS = {("POST", "/api/agent/review"), ("POST", "/api/agent/runs/{run_id}/ask")}


def api_routes() -> Iterator[APIRoute]:
    def walk(routes):
        for r in routes:
            if isinstance(r, APIRoute):
                yield r
            elif hasattr(r, "original_router"):  # an included router
                yield from walk(r.original_router.routes)

    yield from walk(app.routes)


def role_rules(route: APIRoute) -> list:
    """The role rules and the public marker among a route's dependencies, however deep."""
    found, todo = [], [route.dependant]
    while todo:
        d = todo.pop()
        if hasattr(d.call, "roles"):
            found.append(set(d.call.roles))
        elif d.call is auth.public:
            found.append({"public"})
        todo += d.dependencies
    return found


ROUTES = {(next(iter(r.methods - {"HEAD"})), r.path): r for r in api_routes()}


def test_every_endpoint_is_in_the_table():
    assert len(ROUTES) >= 39
    assert set(ROUTES) == set(MATRIX)


@pytest.mark.parametrize("endpoint", sorted(MATRIX), ids=" ".join)
def test_every_endpoint_has_exactly_the_rule_in_the_table(endpoint):
    row = MATRIX[endpoint]
    expected = {"public"} if row["public"] != "-" else {c for c in COLUMNS[1:] if row[c] != "-"}
    assert role_rules(ROUTES[endpoint]) == [expected]


def call(api, role, endpoint):
    method, path = endpoint
    claim = "CL-0115" if "estimate" in path else "CL-0112"
    url = (
        path.replace("{policy_no}", "MP-1001")
        .replace("{claim_id}", claim)
        .replace("{attachment_id}", "1")
        .replace("{run_id}", "1")
        .replace("{table}", "garages")
    )
    client = {"public": api.nobody, "customer": api.customer("MP-1001")}.get(role) or getattr(api, role)
    return client.get(url) if method == "GET" else client.post(url, BODIES.get(path))


@pytest.mark.parametrize("role", COLUMNS)
@pytest.mark.parametrize("endpoint", sorted(MATRIX), ids=" ".join)
def test_every_role_on_every_endpoint(api, endpoint, role):
    code = call(api, role, endpoint).status_code
    if endpoint == ("POST", "/api/auth/login"):  # it needs a form; tests/test_auth.py covers it
        assert code == 422
    elif MATRIX[endpoint][role] == "-":
        assert code == (401 if role == "public" else 403)
    elif endpoint in COPILOT_STARTS:  # allowed, but the tests run without a Groq key
        assert code == 503
    else:
        assert code not in (401, 403) and code < 500


@pytest.mark.parametrize("endpoint", sorted(k for k, row in MATRIX.items() if row["ops_lead"] == "dev"), ids=" ".join)
@pytest.mark.parametrize("app_env", ["test", "prod"])
def test_dev_endpoints_do_not_exist_elsewhere(api, monkeypatch, endpoint, app_env):
    monkeypatch.setattr(auth, "settings", replace(auth.settings, app_env=app_env))
    assert call(api, "ops_lead", endpoint).status_code == 404


# ---------- another customer's data ----------


@pytest.mark.parametrize("endpoint", sorted(k for k, row in MATRIX.items() if row["customer"] == "own" and k[1] != "/api/claims"), ids=" ".join)
def test_another_customer_s_data_is_404(api, endpoint):
    quote = BODIES["/api/claims/{claim_id}/quotation"]
    assert api.customer("MP-1001").post("/api/claims/CL-0112/quotation", quote).status_code == 200  # so attachment 1 exists
    method, path = endpoint
    url = path.replace("{policy_no}", "MP-1001").replace("{claim_id}", "CL-0112").replace("{attachment_id}", "1")
    other = api.customer("MP-1002")
    r = other.get(url) if method == "GET" else other.post(url, BODIES.get(path))
    assert r.status_code == 404
    assert "MP-1001" not in r.text


def test_a_customer_lists_and_files_only_on_their_own_policy(api):
    me = api.customer("MP-1001")
    assert {c["policy_no"] for c in me.get("/api/claims").json()["claims"]} == {"MP-1001"}
    assert me.get("/api/claims?policy_no=MP-1002").status_code == 404
    assert me.post("/api/claims", {**BODIES["/api/claims"], "policy_no": "MP-1002"}).status_code == 404


@pytest.mark.parametrize("extra", [{"claim_id": "CL-0101"}, {"reported_at": "2026-12-10T10:00:00"}])
def test_a_customer_cannot_choose_the_claim_id_or_the_time(api, extra):
    before = api.ops_lead.get("/api/claims/CL-0101").json()
    assert api.customer("MP-1001").post("/api/claims", {**BODIES["/api/claims"], **extra}).status_code == 422
    assert api.ops_lead.get("/api/claims/CL-0101").json() == before


# ---------- what a customer sees ----------


def test_internal_details_never_reach_the_customer(api):
    late = {
        "policy_no": "MP-1011",
        "claim_type": "accident",
        "incident_date": "2026-12-11",
        "garage_id": "G-10",
        "alcohol_involved": True,
        "documents_submitted": ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
        "estimate": [{"item": "Bumper", "part_type": "plastic", "amount_inr": 6000}],
    }
    me = api.customer("MP-1011")
    filed = me.post("/api/claims", late).json()
    assert (filed["status"], filed["flags"]) == ("MANUAL_REVIEW", [])
    api.surveyor.post(f"/api/claims/{filed['claim_id']}/note", {"comment": "Copilot run #1 draft discarded"})

    url = f"/api/claims/{filed['claim_id']}"
    staff, mine = api.surveyor.get(url).json(), me.get(url).json()
    assert (staff["status"], staff["flags"]) == ("REJECT_RECOMMENDED", ["EXCLUSION"])
    assert set(mine) == set(staff)  # the same fields, so the page keeps working
    for hidden in ("REJECT_RECOMMENDED", "EXCLUSION", "R2:", "Copilot"):
        assert hidden in api.surveyor.get(url).text
        assert hidden not in me.get(url).text
        assert hidden not in me.get("/api/claims").text


def test_the_customer_does_not_see_the_sla_alert(api):
    api.ops_lead.post("/api/admin/run-sla", {"now": "2026-12-12T18:00:00"})
    policy = api.ops_lead.get("/api/claims/CL-0115").json()["policy_no"]
    assert "SLA_BREACH" in api.surveyor.get("/api/claims/CL-0115").text
    assert "SLA_BREACH" not in api.customer(policy).get("/api/claims/CL-0115").text

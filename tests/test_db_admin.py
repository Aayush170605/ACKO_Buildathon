"""The /database page's API (backend/db_admin.py)."""

import re

import pytest
from sqlalchemy import text

from backend import auth

from .conftest import PDF, b64


def test_tables_show_where_the_data_lives_but_never_the_password(api):
    d = api.ops_lead.get("/api/db/tables").json()
    assert d["db_file"].startswith("postgresql://") and "@" not in d["db_file"]
    tables = {t["name"]: t for t in d["tables"]}
    assert {
        "policies",
        "customers",
        "garages",
        "claims",
        "claim_events",
        "notifications",
        "attachments",
        "agent_runs",
        "agent_steps",
        "users",
    } <= set(tables)
    assert (tables["policies"]["count"], tables["policies"]["pk"]) == (12, ["policy_no"])


def test_the_form_learns_what_each_column_takes(api):
    tables = {t["name"]: {c["name"]: c for c in t["columns"]} for t in api.ops_lead.get("/api/db/tables").json()["tables"]}
    claims, users = tables["claims"], tables["users"]
    assert claims["status"] == {"name": "status", "type": "VARCHAR", "nullable": False, "default": False}  # must be filled in
    assert claims["approved_amount_inr"] == {"name": "approved_amount_inr", "type": "INTEGER", "nullable": True, "default": False}
    assert (claims["flags_json"]["type"], claims["flags_json"]["default"]) == ("JSONB", True)  # the database fills it in
    assert users["id"]["default"] and tables["attachments"]["data"]["type"] == "BYTEA"


def test_search_ignores_case_and_treats_percent_as_text(api):
    assert (
        api.ops_lead.get("/api/db/table/policies?q=BENGALURU").json()["total"]
        == api.ops_lead.get("/api/db/table/policies?q=bengaluru").json()["total"]
        > 0
    )
    assert api.ops_lead.get("/api/db/table/policies?q=%25").json()["total"] < 12
    assert api.ops_lead.get("/api/db/table/claims?limit=2&offset=1").json()["rows"][0]["claim_id"] == "CL-0102"
    assert api.ops_lead.get("/api/db/table/nope").status_code == 404


def test_sorting_by_any_column(api):
    def first(query):
        return api.ops_lead.get(f"/api/db/table/{query}").json()["rows"][0]

    assert first("policies?sort=idv_inr&desc=1")["idv_inr"] == 1_900_000
    assert first("policies?sort=idv_inr")["idv_inr"] == 180_000
    assert first("claims?sort=approved_amount_inr&desc=1")["approved_amount_inr"] is not None  # NULL comes last either way
    assert first("claims?desc=1")["claim_id"] == "CL-0116"
    assert api.ops_lead.get("/api/db/table/policies?sort=nope").status_code == 400


def test_the_list_can_be_brief_but_one_row_is_always_complete(api):
    long = "Scratched. " * 40
    api.ops_lead.post("/api/db/table/claims/update", {"pk": {"claim_id": "CL-0115"}, "values": {"description": long}})
    listed = next(r for r in api.ops_lead.get("/api/db/table/claims?brief=1").json()["rows"] if r["claim_id"] == "CL-0115")
    assert listed["description"] == long[:200] + "…"
    assert api.ops_lead.get("/api/db/table/claims/row?key=CL-0115").json()["description"] == long


@pytest.mark.parametrize(
    "query, status",
    [("claims/row?key=CL-9999", 404), ("claims/row?key=", 404), ("claims/row", 422), ("nope/row?key=1", 404), ("users/row?key=x", 400)],
)
def test_a_row_that_is_not_there(api, query, status):
    r = api.ops_lead.get(f"/api/db/table/{query}")
    assert r.status_code == status and r.json()["detail"]


def test_one_row_hides_the_password_too(api, session):
    key = session.execute(text("SELECT id FROM users WHERE username = 'aayush'")).scalar_one()
    assert api.ops_lead.get(f"/api/db/table/users/row?key={key}").json()["password_hash"] == "<hidden>"


def test_edit_add_and_delete_a_row(api):
    change = {"pk": {"garage_id": "G-01"}, "values": {"network": 0, "city": "Pune"}}  # the page sends 0 and 1 for yes/no
    assert api.ops_lead.post("/api/db/table/garages/update", change).json() == {"updated": 1}
    row = api.ops_lead.get("/api/db/table/garages").json()["rows"][0]
    assert (row["network"], row["city"]) == (False, "Pune")
    assert api.ops_lead.get("/api/db/data-check").json()["checks"][2]["changed"] == [
        {"id": "G-01", "diffs": [{"column": "city", "file": "Bengaluru", "db": "Pune"}, {"column": "network", "file": True, "db": False}]}
    ]
    assert api.ops_lead.post(
        "/api/db/table/garages/insert", {"values": {"garage_id": "G-99", "name": "New", "city": "Pune", "network": "yes"}}
    ).json() == {"inserted": 1}
    assert api.ops_lead.post("/api/db/table/garages/delete", {"pk": {"garage_id": "G-99"}}).json() == {"deleted": 1}


def test_json_and_number_cells(api):
    pk = {"claim_id": "CL-0115"}
    assert (
        api.ops_lead.post(
            "/api/db/table/claims/update", {"pk": pk, "values": {"flags_json": '["LATE_INTIMATION"]', "reminders_sent": "2"}}
        ).status_code
        == 200
    )
    row = next(r for r in api.ops_lead.get("/api/db/table/claims").json()["rows"] if r["claim_id"] == "CL-0115")
    assert (row["flags_json"], row["reminders_sent"]) == ('["LATE_INTIMATION"]', 2)
    assert api.ops_lead.get("/api/claims/CL-0115").json()["flags"] == ["LATE_INTIMATION"]


@pytest.mark.parametrize(
    "table, action, body",
    [
        ("claims", "update", {"pk": {"claim_id": "CL-0115"}, "values": {"flags_json": "not json"}}),
        ("claims", "update", {"pk": {"claim_id": "CL-0115"}, "values": {"policy_no": "MP-0"}}),  # breaks a foreign key
        ("claims", "update", {"pk": {"claim_id": "CL-0115"}, "values": {"reminders_sent": "many"}}),
        ("claims", "update", {"pk": {"claim_id": "CL-0115"}, "values": {"nope": 1}}),
        ("claims", "update", {"pk": {"claim_id": "CL-0115"}, "values": {}}),
        ("claims", "update", {"pk": {}, "values": {"status": "NEW"}}),
        ("garages", "update", {"pk": {"garage_id": "G-01"}, "values": {"network": "perhaps"}}),
        ("garages", "insert", {"values": {}}),
        ("garages", "insert", {"values": {"garage_id": "G-01"}}),
        ("policies", "delete", {"pk": {"policy_no": "MP-1001"}}),  # it still has claims
        ("users", "update", {"pk": {"id": 1}, "values": {"password_hash": "x"}}),
    ],
)
def test_bad_edits_are_explained_not_crashed(api, table, action, body):
    r = api.ops_lead.post(f"/api/db/table/{table}/{action}", body)
    assert r.status_code == 400 and r.json()["detail"]


@pytest.mark.parametrize(
    "table, pk, values, said",
    [
        ("claims", {"claim_id": "CL-0115"}, {"reminders_sent": "many"}, "reminders_sent needs a whole number, not “many”."),
        ("garages", {"garage_id": "G-01"}, {"network": "perhaps"}, "network needs true or false, not “perhaps”."),
        ("claims", {"claim_id": "CL-0115"}, {"flags_json": '["A"'}, "flags_json isn't valid JSON: Expecting ',' delimiter (line 1, column 5)."),
        ("claims", {"claim_id": "CL-0115"}, {"policy_no": "MP-0"}, 'Key (policy_no)=(MP-0) is not present in table "policies".'),
    ],
)
def test_a_value_that_does_not_fit_is_explained_in_plain_words(api, table, pk, values, said):
    assert api.ops_lead.post(f"/api/db/table/{table}/update", {"pk": pk, "values": values}).json()["detail"] == said


def test_a_broken_rule_never_quotes_the_whole_row(api):
    r = api.ops_lead.post("/api/db/sql", {"sql": "UPDATE users SET role = NULL"})  # PostgreSQL's detail would hold the password hash
    assert r.status_code == 400 and "role" in r.json()["detail"] and "Failing row" not in r.text and "argon2" not in r.text


def test_deleting_a_claim_takes_its_history_messages_and_files_along(api):
    api.customer("MP-1001").post("/api/claims/CL-0112/quotation", {"filename": "q.pdf", "data_base64": b64(PDF), "issuer": "Garage"})
    assert "<file," in api.ops_lead.get("/api/db/table/attachments").text
    message = {"claim_id": "CL-0112", "template": "ACK", "to_role": "customer", "message": "Hello", "created_at": "2026-12-12T10:00:00"}
    assert api.ops_lead.post("/api/db/table/notifications/insert", {"values": message}).json() == {"inserted": 1}
    assert api.ops_lead.post("/api/db/table/claims/delete", {"pk": {"claim_id": "CL-0112"}}).json() == {"deleted": 1}
    assert api.ops_lead.get("/api/db/table/claim_events?q=CL-0112").json()["total"] == 0
    assert api.ops_lead.get("/api/db/table/notifications?q=CL-0112").json()["total"] == 0
    assert api.ops_lead.get("/api/db/table/attachments").json()["total"] == 0


def test_the_sql_box(api):
    def run(sql):
        return api.ops_lead.post("/api/db/sql", {"sql": sql})

    assert run("SELECT claim_id FROM claims WHERE claim_id LIKE 'CL-011%' ORDER BY 1 LIMIT 1;").json()["rows"] == [{"claim_id": "CL-0110"}]
    assert run("SELECT '{\"a\": 1}'::jsonb AS j, '12:30' AS t").json()["rows"] == [{"j": '{"a": 1}', "t": "12:30"}]
    assert run("UPDATE garages SET city = 'Pune' WHERE garage_id = 'G-01'").json() == {"rowcount": 1}
    assert run("SELEC 1").status_code == 400
    assert run(" ; ").status_code == 400


def test_password_hashes_never_leave_the_server(api):
    assert "$argon2" not in api.ops_lead.get("/api/db/table/users").text
    for sql in (
        "SELECT * FROM users",
        "SELECT password_hash AS x FROM users",
        "SELECT to_jsonb(u) FROM users u",
        "SELECT array_agg(password_hash) FROM users",
    ):
        assert "$argon2" not in api.ops_lead.post("/api/db/sql", {"sql": sql}).text


def test_data_check_after_a_reset(api):
    d = api.ops_lead.get("/api/db/data-check").json()
    assert [(c["table"], c["in_file"], c["ok"]) for c in d["checks"]] == [
        ("policies", 12, True),
        ("customers", 12, True),
        ("garages", 11, True),
        ("claims", 13, True),
    ]
    api.ops_lead.post("/api/db/table/claims/delete", {"pk": {"claim_id": "CL-0116"}})
    assert api.ops_lead.get("/api/db/data-check").json()["checks"][3]["missing"] == ["CL-0116"]


def test_the_page_itself_has_no_data(api):
    page = api.nobody.get("/database")
    assert "<html" in page.text.lower() and page.headers["cache-control"] == "no-cache"
    assert auth.settings.is_dev


def test_the_page_s_colours_and_scripts_come_with_it(api):
    page = api.nobody.get("/database").text
    files = re.findall(r'(?:href|src)="(/shared/[^"]+)"', page)
    assert len(files) == 5
    for f in files:
        r = api.nobody.get(f)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", f  # a rebuild shows up on the next load

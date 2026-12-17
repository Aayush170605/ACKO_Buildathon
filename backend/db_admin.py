"""/database: a live view and editor of the PostgreSQL database, for demos and debugging.

Lets you browse every table, edit/insert/delete rows, run SQL, and check that the DB
still matches the data kit in backend/data. Every change goes straight into the same
database the apps use, so you can edit here and see the apps react on the spot.

Development only (APP_ENV=dev), and the data needs an ops lead login: this page can run any SQL.
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Float,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    and_,
    cast,
    delete,
    func,
    insert,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from .auth import DevOnly, OpsLead, Public
from .models import engine
from .seed import DATA_DIR
from .settings import settings

router = APIRouter(dependencies=[DevOnly])
PAGE = Path(__file__).parent / "static" / "database.html"
PASSWORD_COLUMN = "password_hash"  # noqa: S105 (a column name)
HIDDEN = "<hidden>"
BRIEF = 200  # characters of a long text that the list shows. One row on its own is always complete


@router.get("/database", include_in_schema=False, dependencies=[Public])
def database_page() -> FileResponse:
    """Only the empty page. Every row it shows comes from /api/db/*, which needs a login.
    Its colours and scripts are the ops app's, under /shared."""
    return FileResponse(PAGE, headers={"Cache-Control": "no-cache"})


def _tables() -> dict[str, Table]:
    """Read live from PostgreSQL, so tables and columns added by a migration show up by themselves."""
    meta = MetaData()
    meta.reflect(bind=engine)
    return dict(sorted(meta.tables.items()))


def _table(name: str, columns: list[str] | None = None) -> Table:
    """Only real tables and columns get through."""
    t = _tables().get(name)
    if t is None:
        raise HTTPException(404, f"unknown table {name}")
    bad = [c for c in (columns or []) if c not in t.c]
    if bad:
        raise HTTPException(400, f"unknown column(s): {', '.join(bad)}")
    return t


def _describe(t: Table) -> dict:
    """default: the database fills the column in when a new row leaves it out."""
    columns = [
        {"name": c.name, "type": str(c.type), "nullable": bool(c.nullable), "default": c.server_default is not None or c.identity is not None}
        for c in t.c
    ]
    return {"columns": columns, "pk": [c.name for c in t.primary_key]}


def _cell(column: str, v: Any) -> Any:
    """JSON-safe value: files are shown as a size, JSON as text, and password hashes never leave the server."""
    if isinstance(v, (bytes, memoryview)):
        return f"<file, {len(v):,} bytes>"
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    if column == PASSWORD_COLUMN or (isinstance(v, str) and "$argon2" in v):
        return HIDDEN
    return v


def _row(r: Any, longest: int | None = None) -> dict:
    row = {k: _cell(k, v) for k, v in r._mapping.items()}
    if longest:
        row = {k: v[:longest] + "…" if isinstance(v, str) and len(v) > longest else v for k, v in row.items()}
    return row


def _value(col: Column, v: Any) -> Any:
    """What the page sent (text, or 0/1 for yes/no columns) → what the column stores."""
    if col.name == PASSWORD_COLUMN:
        raise HTTPException(400, "Passwords can't be edited here.")
    if v is None:
        return None
    try:
        if isinstance(col.type, Boolean):
            if str(v).strip().lower() in ("1", "true", "t", "yes"):
                return True
            if str(v).strip().lower() in ("0", "false", "f", "no"):
                return False
            raise ValueError
        if isinstance(col.type, Integer):
            return int(v)
        if isinstance(col.type, Float):
            return float(v)
        if isinstance(col.type, JSON):
            return json.loads(v) if isinstance(v, str) else v
        if isinstance(col.type, String):
            return str(v)
    except json.JSONDecodeError as e:
        raise HTTPException(400, f"{col.name} isn't valid JSON: {e.msg} (line {e.lineno}, column {e.colno}).") from None
    except ValueError:
        needs = "true or false" if isinstance(col.type, Boolean) else "a whole number" if isinstance(col.type, Integer) else "a number"
        raise HTTPException(400, f"{col.name} needs {needs}, not “{v}”.") from None
    if isinstance(col.type, LargeBinary):
        raise HTTPException(400, "Files can't be edited here.")
    return v


@contextmanager
def _write() -> Iterator[Connection]:
    """One transaction. Database errors (a broken rule, a wrong type) are shown: that's the point of the page.
    PostgreSQL's detail is easier to read than its message, but only a detail about a key is safe to show: others quote the whole row."""
    try:
        with engine.begin() as conn:
            yield conn
    except SQLAlchemyError as e:
        said = str(e.__cause__ or e).splitlines()
        detail = next((line.removeprefix("DETAIL:").strip() for line in said if line.startswith("DETAIL:  Key (")), "")
        raise HTTPException(400, detail or said[0]) from None


@router.get("/api/db/tables")
def db_tables(user: OpsLead) -> dict:
    with engine.connect() as conn:
        return {
            "db_file": settings.database_label,
            "tables": [{"name": name, **_describe(t), "count": conn.scalar(select(func.count()).select_from(t))} for name, t in _tables().items()],
        }


@router.get("/api/db/table/{table}")
def db_rows(
    table: str, user: OpsLead, limit: int = 200, offset: int = 0, q: str = "", sort: str = "", desc: bool = False, brief: bool = False
) -> dict:
    """Sorted by the key, or by the column named in sort. brief=1 cuts long texts, so a live list stays small."""
    t = _table(table, [sort] if sort else [])
    columns = list(t.c)
    rows, total = select(t), select(func.count()).select_from(t)
    if q:  # search every column as text, ignoring case. % and _ are ordinary characters here
        found = or_(
            *[cast(c, String).icontains(q, autoescape=True) for c in columns if c.name != PASSWORD_COLUMN and not isinstance(c.type, LargeBinary)]
        )
        rows, total = rows.where(found), total.where(found)
    order = [c.desc().nulls_last() if desc else c.asc().nulls_last() for c in ([t.c[sort]] if sort else []) + (list(t.primary_key) or columns)]
    rows = rows.order_by(*order).limit(max(0, min(limit, 1000))).offset(max(0, offset))
    with engine.connect() as conn:
        return {
            "table": table,
            "columns": [c.name for c in columns],
            "pk": [c.name for c in t.primary_key],
            "total": conn.scalar(total),
            "rows": [_row(r, BRIEF if brief else None) for r in conn.execute(rows)],
        }


@router.get("/api/db/table/{table}/row")
def db_row(table: str, user: OpsLead, key: Annotated[list[str], Query()]) -> dict:
    """One row, complete. key: its primary key, once per key column."""
    t = _table(table)
    where = _this_row(t, dict(zip((c.name for c in t.primary_key), key, strict=False)))
    with engine.connect() as conn:
        row = conn.execute(select(t).where(where)).first()
    if row is None:
        raise HTTPException(404, f"There is no {' / '.join(key)} in {table}.")
    return _row(row)


class RowChange(BaseModel):
    pk: dict = {}  # primary-key values identifying the row (update/delete)
    values: dict = {}  # column -> new value (update/insert)


def _this_row(t: Table, pk: dict) -> Any:
    if not pk or set(pk) != {c.name for c in t.primary_key}:
        raise HTTPException(400, "send the full primary key")
    return and_(*[t.c[k] == _value(t.c[k], v) for k, v in pk.items()])


@router.post("/api/db/table/{table}/update")
def db_update(table: str, body: RowChange, user: OpsLead) -> dict:
    t = _table(table, [*body.values, *body.pk])
    if not body.values:
        raise HTTPException(400, "send the full primary key and at least one value")
    where = _this_row(t, body.pk)
    values = {k: _value(t.c[k], v) for k, v in body.values.items()}
    with _write() as conn:
        return {"updated": conn.execute(update(t).where(where).values(values)).rowcount}


@router.post("/api/db/table/{table}/insert")
def db_insert(table: str, body: RowChange, user: OpsLead) -> dict:
    t = _table(table, list(body.values))
    if not body.values:
        raise HTTPException(400, "no values")
    values = {k: _value(t.c[k], v) for k, v in body.values.items()}
    with _write() as conn:
        conn.execute(insert(t).values(values))
    return {"inserted": 1}


@router.post("/api/db/table/{table}/delete")
def db_delete(table: str, body: RowChange, user: OpsLead) -> dict:
    t = _table(table, list(body.pk))
    where = _this_row(t, body.pk)
    with _write() as conn:
        if table == "claims":  # nothing of a claim stays behind: its history, its messages and its files go with it
            for child in ("claim_events", "notifications", "attachments"):
                c = _table(child)
                conn.execute(delete(c).where(c.c.claim_id == body.pk["claim_id"]))
        return {"deleted": conn.execute(delete(t).where(where)).rowcount}


class SqlBody(BaseModel):
    sql: str


@router.post("/api/db/sql")
def db_sql(body: SqlBody, user: OpsLead) -> dict:
    """Run one SQL statement. A query returns rows (at most 1000); anything else the number of rows changed."""
    sql = body.sql.strip().rstrip(";")
    if not sql:
        raise HTTPException(400, "empty SQL")
    with _write() as conn:
        res = conn.execute(text(sql.replace(":", "\\:")))  # a colon is plain text here, not a parameter
        if res.returns_rows:
            return {"columns": list(res.keys()), "rows": [_row(r) for r in res.fetchmany(1000)]}
        return {"rowcount": res.rowcount}


@router.get("/api/db/data-check")
def data_check(user: OpsLead) -> dict:
    """Is the DB still built from backend/data? Compares every data-kit record with its DB row."""

    def load(name: str, key: str) -> list[dict]:
        return json.loads((DATA_DIR / name).read_text())[key]

    checks = []
    customers = load("customers.json", "customers")
    owner = {policy_no: c["customer_id"] for c in customers for policy_no in c["policies"]}
    with engine.connect() as conn:

        def compare(file: str, records: list[dict], table: str, pk: str, fields: Callable[[dict], dict]) -> None:
            t = _table(table)
            rows = {r[pk]: r for r in conn.execute(select(t)).mappings()}
            missing, changed = [], []
            for rec in records:
                row = rows.get(rec[pk])
                if not row:
                    missing.append(rec[pk])
                    continue
                diffs = [{"column": col, "file": want, "db": row[col]} for col, want in fields(rec).items() if row[col] != want]
                if diffs:
                    changed.append({"id": rec[pk], "diffs": diffs})
            checks.append(
                {
                    "file": file,
                    "table": table,
                    "in_file": len(records),
                    "in_db": len(rows),
                    "missing": missing,
                    "changed": changed,
                    "ok": not missing and not changed,
                }
            )

        compare(
            "policies.json",
            load("policies.json", "policies"),
            "policies",
            "policy_no",
            lambda p: {
                "holder_first_name": p["holder_first_name"],
                "city": p["city"],
                "make_model": p["vehicle"]["make_model"],
                "reg_no": p["vehicle"]["reg_no"],
                "first_registration_date": p["vehicle"]["first_registration_date"],
                "idv_inr": p["idv_inr"],
                "start_date": p["start_date"],
                "end_date": p["end_date"],
                "zero_dep_addon": p["zero_dep_addon"],
                "ncb_percent": p["ncb_percent"],
                "base_od_premium_inr": p["base_od_premium_inr"],
                "customer_id": owner.get(p["policy_no"]),
            },
        )
        compare(
            "customers.json",
            customers,
            "customers",
            "customer_id",
            lambda c: {"name": c["name"], "email": c["email"].lower(), "phone": c.get("phone")},
        )
        compare(
            "garages.json",
            load("garages.json", "garages"),
            "garages",
            "garage_id",
            lambda g: {"name": g["name"], "city": g["city"], "network": g["network"]},
        )
        compare(
            "seed_claims.json",
            load("seed_claims.json", "claims"),
            "claims",
            "claim_id",
            lambda c: {
                "policy_no": c["policy_no"],
                "claim_type": c["claim_type"],
                "incident_date": c["incident_date"],
                "reported_at": c["reported_at"],
                "garage_id": c["garage_id"],
            },
        )
    # status of seed claims is expected to move once ops act on them, so it isn't compared
    return {"db_file": settings.database_label, "data_dir": str(DATA_DIR), "checks": checks}

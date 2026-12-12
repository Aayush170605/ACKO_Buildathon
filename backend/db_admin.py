"""/database — live view and editor for claims.db, for demos and debugging.

Lets you browse every table, edit/insert/delete rows, run SQL, and check that the DB
still matches the data kit in backend/data. Every change goes straight into the same
claims.db the apps use, so you can edit here and see the apps react on the spot.
Local demo tool: no auth, so don't expose the backend publicly.
"""
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import inspect, text

from .models import DB_FILE, engine
from .seed import DATA_DIR

router = APIRouter()
PAGE = Path(__file__).parent / "static" / "database.html"


@router.get("/database", include_in_schema=False)
def database_page() -> FileResponse:
    return FileResponse(PAGE)


def _tables() -> dict[str, dict]:
    """table -> {columns: [...], pk: [...]} read live from SQLite (so new columns show up too)."""
    insp = inspect(engine)
    out = {}
    for t in insp.get_table_names():
        cols = insp.get_columns(t)
        out[t] = {
            "columns": [{"name": c["name"], "type": str(c["type"])} for c in cols],
            "pk": insp.get_pk_constraint(t)["constrained_columns"],
        }
    return out


def _row(r) -> dict:
    """Row as JSON-safe dict: file bytes (attachments.data) are shown as a size, never dumped."""
    return {k: (f"<file, {len(v):,} bytes>" if isinstance(v, (bytes, memoryview)) else v)
            for k, v in dict(r._mapping).items()}


def _check(table: str, cols: list[str] | None = None) -> dict:
    """Only real table/column names ever reach the SQL string (values always go as parameters)."""
    tables = _tables()
    if table not in tables:
        raise HTTPException(404, f"unknown table {table}")
    names = {c["name"] for c in tables[table]["columns"]}
    bad = [c for c in (cols or []) if c not in names]
    if bad:
        raise HTTPException(400, f"unknown column(s): {', '.join(bad)}")
    return tables[table]


@router.get("/api/db/tables")
def db_tables() -> dict:
    with engine.connect() as conn:
        return {
            "db_file": str(DB_FILE),
            "tables": [
                {"name": t, **meta, "count": conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar()}
                for t, meta in _tables().items()
            ],
        }


@router.get("/api/db/table/{table}")
def db_rows(table: str, limit: int = 200, offset: int = 0, q: str = "") -> dict:
    meta = _check(table)
    cols = [c["name"] for c in meta["columns"]]
    where, params = "", {"limit": min(limit, 1000), "offset": offset}
    if q:  # search every column as text
        where = "WHERE " + " OR ".join(f'CAST("{c}" AS TEXT) LIKE :q' for c in cols)
        params["q"] = f"%{q}%"
    order = ", ".join(f'"{c}"' for c in meta["pk"]) or "rowid"
    with engine.connect() as conn:
        rows = conn.execute(text(f'SELECT * FROM "{table}" {where} ORDER BY {order} LIMIT :limit OFFSET :offset'), params)
        total = conn.execute(text(f'SELECT COUNT(*) FROM "{table}" {where}'), params).scalar()
        return {"table": table, "columns": cols, "pk": meta["pk"], "total": total, "rows": [_row(r) for r in rows]}


class RowChange(BaseModel):
    pk: dict = {}       # primary-key values identifying the row (update/delete)
    values: dict = {}   # column -> new value (update/insert)


@router.post("/api/db/table/{table}/update")
def db_update(table: str, body: RowChange) -> dict:
    meta = _check(table, list(body.values) + list(body.pk))
    if not body.values or set(body.pk) != set(meta["pk"]):
        raise HTTPException(400, "send the full primary key and at least one value")
    sets = ", ".join(f'"{c}" = :v_{c}' for c in body.values)
    where = " AND ".join(f'"{c}" = :k_{c}' for c in body.pk)
    params = {**{f"v_{k}": v for k, v in body.values.items()}, **{f"k_{k}": v for k, v in body.pk.items()}}
    with engine.begin() as conn:
        n = conn.execute(text(f'UPDATE "{table}" SET {sets} WHERE {where}'), params).rowcount
    return {"updated": n}


@router.post("/api/db/table/{table}/insert")
def db_insert(table: str, body: RowChange) -> dict:
    _check(table, list(body.values))
    if not body.values:
        raise HTTPException(400, "no values")
    cols = ", ".join(f'"{c}"' for c in body.values)
    vals = ", ".join(f":{c}" for c in body.values)
    try:
        with engine.begin() as conn:
            conn.execute(text(f'INSERT INTO "{table}" ({cols}) VALUES ({vals})'), body.values)
    except Exception as e:  # constraint errors etc. — show them, that's the point of the page
        raise HTTPException(400, str(e.__cause__ or e).splitlines()[0])
    return {"inserted": 1}


@router.post("/api/db/table/{table}/delete")
def db_delete(table: str, body: RowChange) -> dict:
    meta = _check(table, list(body.pk))
    if set(body.pk) != set(meta["pk"]):
        raise HTTPException(400, "send the full primary key")
    where = " AND ".join(f'"{c}" = :{c}' for c in body.pk)
    with engine.begin() as conn:
        if table == "claims":  # keep the audit trail consistent: a claim's events go with it
            conn.execute(text("DELETE FROM claim_events WHERE claim_id = :claim_id"), body.pk)
            conn.execute(text("DELETE FROM attachments WHERE claim_id = :claim_id"), body.pk)
        n = conn.execute(text(f'DELETE FROM "{table}" WHERE {where}'), body.pk).rowcount
    return {"deleted": n}


class SqlBody(BaseModel):
    sql: str


@router.post("/api/db/sql")
def db_sql(body: SqlBody) -> dict:
    """Run one SQL statement. SELECT/PRAGMA return rows; anything else returns rows changed."""
    sql = body.sql.strip().rstrip(";")
    if not sql:
        raise HTTPException(400, "empty SQL")
    try:
        with engine.begin() as conn:
            res = conn.execute(text(sql))
            if res.returns_rows:
                rows = [_row(r) for r in res.fetchmany(1000)]
                return {"columns": list(res.keys()), "rows": rows}
            return {"rowcount": res.rowcount}
    except Exception as e:
        raise HTTPException(400, str(e.__cause__ or e).splitlines()[0])


@router.get("/api/db/data-check")
def data_check() -> dict:
    """Is the DB still built from backend/data? Compares every data-kit record with its DB row."""
    def load(name: str, key: str) -> list[dict]:
        return json.loads((DATA_DIR / name).read_text())[key]

    checks = []
    with engine.connect() as conn:
        def compare(file, records, table, pk, fields):
            missing, changed = [], []
            for r in records:
                row = conn.execute(text(f'SELECT * FROM "{table}" WHERE "{pk}" = :id'), {"id": r[pk]}).mappings().first()
                if not row:
                    missing.append(r[pk])
                    continue
                diffs = [f"{col}: file={want!r} db={row[col]!r}" for col, want in fields(r).items()
                         if (int(row[col]) if isinstance(want, bool) else row[col]) != (int(want) if isinstance(want, bool) else want)]
                if diffs:
                    changed.append({"id": r[pk], "diffs": diffs})
            total = conn.execute(text(f'SELECT COUNT(*) FROM "{table}"')).scalar()
            checks.append({"file": file, "table": table, "in_file": len(records), "in_db": total,
                           "missing": missing, "changed": changed, "ok": not missing and not changed})

        compare("policies.json", load("policies.json", "policies"), "policies", "policy_no", lambda p: {
            "holder_first_name": p["holder_first_name"], "city": p["city"], "make_model": p["vehicle"]["make_model"],
            "reg_no": p["vehicle"]["reg_no"], "first_registration_date": p["vehicle"]["first_registration_date"],
            "idv_inr": p["idv_inr"], "start_date": p["start_date"], "end_date": p["end_date"],
            "zero_dep_addon": p["zero_dep_addon"], "ncb_percent": p["ncb_percent"], "base_od_premium_inr": p["base_od_premium_inr"]})
        compare("garages.json", load("garages.json", "garages"), "garages", "garage_id", lambda g: {
            "name": g["name"], "city": g["city"], "network": g["network"]})
        compare("seed_claims.json", load("seed_claims.json", "claims"), "claims", "claim_id", lambda c: {
            "policy_no": c["policy_no"], "claim_type": c["claim_type"], "incident_date": c["incident_date"],
            "reported_at": c["reported_at"], "garage_id": c["garage_id"]})
    # status of seed claims is expected to move once ops act on them, so it isn't compared
    return {"db_file": str(DB_FILE), "data_dir": str(DATA_DIR), "checks": checks}

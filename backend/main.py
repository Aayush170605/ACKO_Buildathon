"""GlassBox backend API.

With Docker: ./start.sh. Without: alembic upgrade head, python -m backend.seed, then
uvicorn backend.main:app --port 8000
"""

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import DataError, OperationalError
from sqlalchemy.orm import Session

from . import metrics, models, seed
from .accounts import router as accounts_router
from .admin_users import router as admin_users_router
from .agent import router as agent_router
from .auth import OpsLead, Public
from .auth import router as auth_router
from .db_admin import router as db_router
from .models import engine
from .routes import IsoTimestamp, VersionConflict, now_ist
from .routes import router as api_router
from .settings import ROOT, settings
from .sla import run_sla

log = logging.getLogger("claimdesk")
settings.check_api()  # refuse to start without a login secret, or with login switched off outside dev and test


# The tables and the first data are not made here: the migrations and `python -m backend.seed` do that.
# Background work (copilot reviews, emails, the hourly SLA run) is done by the worker: python -m backend.worker
app = FastAPI(title="GlassBox API")
app.add_middleware(
    CORSMiddleware,
    # both apps, whether opened as localhost or 127.0.0.1 (they normally go through their own /api proxy)
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):300[01]",
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def count_requests(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """CP-25: time and count every request by its route template, never by its raw path."""
    t0 = time.perf_counter()
    code = 500
    try:
        response = await call_next(request)
        code = response.status_code
        return response
    finally:
        route = getattr(request.scope.get("route"), "path", metrics.UNMATCHED)
        metrics.observe_request(request.method, route, code, time.perf_counter() - t0)


app.include_router(auth_router)  # login: /api/auth/*
app.include_router(api_router)
app.include_router(db_router)  # /database live DB page + /api/db/*
app.include_router(agent_router)  # Level 3B claims reviewer copilot: /api/agent/*
app.include_router(admin_users_router)  # the Admin page: staff logins, /api/admin/users
app.include_router(accounts_router)  # customer accounts: /api/auth/signup, /api/my/policies


class Shared(StaticFiles):
    """The colours, icons and scripts of the pages. The browser asks each time whether a file changed."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        r = super().file_response(*args, **kwargs)
        r.headers["Cache-Control"] = "no-cache"
        return r


if settings.is_dev:  # nginx and the two server.js files have their own copy. This one is for :8000/database
    app.mount("/shared", Shared(directory=ROOT / "shared"), name="shared")


@app.exception_handler(VersionConflict)
def claim_changed(request: Request, exc: VersionConflict) -> JSONResponse:
    """CP-19: someone else changed the claim since this page loaded it. Nothing was saved."""
    return JSONResponse(
        {
            "error": "version_conflict",
            "current_version": exc.current,
            "detail": "This claim changed while you were looking at it. Reload to see the latest.",
        },
        status_code=409,
    )


@app.exception_handler(DataError)
def value_not_storable(request: Request, exc: DataError) -> JSONResponse:
    """A value PostgreSQL can't store, e.g. an amount above 2,147,483,647 or a NUL character."""
    return JSONResponse({"detail": "One of the values can't be stored. Check the numbers and the text."}, status_code=400)


@app.exception_handler(OperationalError)
def database_away(request: Request, exc: OperationalError) -> JSONResponse:
    """The database is stopped or restarting. Nothing was saved; the pool reconnects by itself once it is back."""
    log.warning("database not answering on %s %s: %s", request.method, request.url.path, type(exc.orig).__name__)
    return JSONResponse({"detail": "The database is not answering. Try again in a moment."}, status_code=503, headers={"Retry-After": "5"})


# ---------- metrics ----------


@app.get("/metrics", dependencies=[Public], include_in_schema=False)
def prometheus_metrics() -> Response:
    """For Prometheus, inside the Compose network. nginx never forwards it, so it isn't on :3000 or :3001."""
    body, content_type = metrics.exposition()
    return Response(body, media_type=content_type)


# ---------- health ----------


@app.get("/api/health", dependencies=[Public])
def health() -> dict:
    """Used by both apps to show a 'backend not connected' banner. db_file says which database is live:
    host and name only (the field kept its name from the SQLite days)."""
    with Session(engine) as s:
        return {
            "ok": True,
            "db_file": settings.database_label,
            "policies": s.scalar(select(func.count()).select_from(models.Policy)),
            "claims": s.scalar(select(func.count()).select_from(models.Claim)),
        }


# ---------- admin ----------


@app.post("/api/admin/reset")
def admin_reset(user: OpsLead) -> dict:
    try:
        seed.reset()
    except OperationalError:
        raise HTTPException(503, "The database is busy, so nothing was reset. Try again in a moment.") from None
    return {}


class SlaBody(BaseModel):
    now: IsoTimestamp | None = None


@app.post("/api/admin/run-sla")
def admin_run_sla(body: SlaBody, user: OpsLead) -> dict:
    """B5: SLA job on demand with a given now (IST, no tz suffix); real time if omitted."""
    with Session(engine) as session:
        return {"actions": run_sla(session, body.now or now_ist())}

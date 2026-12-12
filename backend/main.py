"""ClaimDesk backend API. Run: ./venv/bin/uvicorn backend.main:app --port 8000"""
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import models, seed
from .models import engine
from .db_admin import router as db_router
from .routes import router as api_router
from .agent import router as agent_router

app = FastAPI(title="ClaimDesk API")
app.add_middleware(
    CORSMiddleware,
    # both apps, whether opened as localhost or 127.0.0.1 (the customer app also proxies /api)
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):300[01]",
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)
app.include_router(db_router)  # /database live DB page + /api/db/*
app.include_router(agent_router)  # Level 3B claims reviewer copilot: /api/agent/*



@app.on_event("startup")
def startup() -> None:
    models.init_db()
    seed.ensure_seeded()  # fresh DB → seed from the data kit; never adds synthetic claims


# ---------- helpers ----------

def db() -> Session:
    return Session(engine)


# ---------- health ----------

@app.get("/api/health")
def health() -> dict:
    """Used by both apps to show a 'backend not connected' banner; also says which DB file is live."""
    with Session(engine) as s:
        return {
            "ok": True,
            "db_file": str(models.DB_FILE),
            "policies": s.query(models.Policy).count(),
            "claims": s.query(models.Claim).count(),
        }


# ---------- admin ----------

class ResetBody(BaseModel):
    pass


@app.post("/api/admin/reset")
def admin_reset() -> dict:
    seed.reset()
    return {}


class SlaBody(BaseModel):
    now: str | None = None


@app.post("/api/admin/run-sla")
def admin_run_sla(body: SlaBody) -> dict:
    """B5: SLA job on demand with a given now (IST, no tz suffix); real time if omitted."""
    from .routes import now_ist
    from .sla import run_sla

    now = body.now or now_ist()
    with Session(engine) as session:
        actions = run_sla(session, now)
    return {"actions": actions}


@app.on_event("startup")
async def start_sla_scheduler() -> None:
    """Run the SLA job every hour with real IST time (B5: runs on a schedule).
    Demo switch: CLAIMDESK_SLA_SCHEDULER=off keeps the live DB still while presenting;
    POST /api/admin/run-sla still works on demand."""
    import asyncio
    import os
    if os.environ.get("CLAIMDESK_SLA_SCHEDULER", "on").lower() == "off":
        return
    from .routes import now_ist
    from .sla import run_sla

    async def loop() -> None:
        while True:
            await asyncio.sleep(3600)
            try:
                with Session(engine) as session:
                    run_sla(session, now_ist())
            except Exception:
                pass

    asyncio.create_task(loop())

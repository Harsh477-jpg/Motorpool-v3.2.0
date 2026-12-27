"""Puts the application together. The endpoints are in app/api, one file per area."""

import asyncio
import contextlib
import logging
from datetime import timedelta

from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import delete, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from . import audit, features, notify
from .api import alerts, approvals, auth, devices, documents, drivers, fuel, hours, imports, launch, maintenance, reports, setup, trips, users, vehicles, zones
from .config import INSECURE_SECRET, get_settings
from .db import SessionLocal, get_db, utcnow
from .migrate import migrate
from .models import User
from .seed import seed
from .telemetry import periodic_checks, purge_positions

log = logging.getLogger("motorpool")
logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
settings = get_settings()


def _setup() -> None:
    migrate()
    with SessionLocal() as db:
        seed(db)


def _run_checks() -> None:
    with SessionLocal() as db:
        periodic_checks(db)
        db.commit()


def _run_purge() -> None:
    with SessionLocal() as db:
        # Sign-ups whose address was never confirmed
        db.execute(delete(User).where(User.approved.is_(False), User.email_verified_at.is_(None), User.created_at < utcnow() - timedelta(days=2)))
        db.commit()
        purge_positions(db)
        notify.purge(db)
        audit.purge(db)


async def _background() -> None:
    # Give trackers time to report after a restart before calling any of them silent.
    await asyncio.sleep(120)
    minutes = 0
    while True:
        try:
            await run_in_threadpool(_run_checks)
            if minutes % 1440 == 0:
                await run_in_threadpool(_run_purge)
        except Exception:
            log.exception("Background checks failed")
        minutes += 1
        await asyncio.sleep(60)


async def _messages() -> None:
    while True:
        try:
            await run_in_threadpool(notify.run_once)
        except Exception:
            log.exception("Sending messages failed")
        await asyncio.sleep(5)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.secret_key == INSECURE_SECRET:
        log.warning("This is the demo, with a key and a password that everyone knows. Do not put real details in it.")
    await run_in_threadpool(_setup)
    tasks = [asyncio.create_task(_background()), asyncio.create_task(_messages())] if settings.background_tasks else []
    yield
    for task in tasks:
        task.cancel()


# The list of endpoints helps developers, and attackers. Only the demo shows it.
app = FastAPI(title="Motorpool API", version="3.2.0", lifespan=lifespan, docs_url="/api/docs" if settings.demo_data else None, openapi_url="/api/openapi.json" if settings.demo_data else None, redoc_url=None)


@app.middleware("http")
async def _headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers.setdefault("Cache-Control", "no-store")  # positions and papers do not belong in a shared computer's cache
    return response


@app.exception_handler(IntegrityError)
def _conflict(_: Request, exc: IntegrityError):
    code = exc.orig.args[0] if exc.orig and exc.orig.args else 0
    if code == 1062:
        return JSONResponse({"detail": "That value is already in use by another record"}, 409)
    if code == 1451:
        return JSONResponse({"detail": "Other records still use this"}, 409)
    if code == 1452:
        return JSONResponse({"detail": "A linked record does not exist"}, 422)
    log.error("Integrity error", exc_info=exc)
    return JSONResponse({"detail": "Could not save"}, 500)


@app.exception_handler(OperationalError)
def _db_down(_: Request, exc: OperationalError):
    log.error("Database error: %s", exc.orig)
    return JSONResponse({"detail": "The database is not reachable right now"}, 503)


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    return {"ok": True}


for area in (auth, users, vehicles, devices, trips, alerts, drivers, documents, imports, reports, setup, launch):
    app.include_router(area.router, prefix="/api")
for area in (zones, maintenance, fuel, hours):  # not in the launch version
    app.include_router(area.router, prefix="/api", dependencies=[Depends(features.later)])
app.include_router(approvals.router, prefix="/api")  # last, because its addresses begin with any kind of record

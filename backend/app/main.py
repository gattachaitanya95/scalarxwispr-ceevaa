"""Ceevaa backend entry point."""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from .api import business, demo, documents, voice
from .api.common import capabilities, publish_alerts
from .business_data.base import BusinessDataError
from .config import settings
from .deps import get_services
from .monitoring.checks import check_due_commitments

# App loggers ("ceevaa.*") at INFO on stdout, so `docker compose logs backend` shows voice tool calls.
_app_log = logging.getLogger("ceevaa")
if not _app_log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    _app_log.addHandler(_handler)
    _app_log.setLevel(logging.INFO)
    _app_log.propagate = False

log = logging.getLogger("ceevaa")
CHECK_INTERVAL_SECONDS = float(os.environ.get("CHECK_INTERVAL_SECONDS", "5"))


async def monitoring_loop() -> None:
    """Scheduled checker: evaluates commitments against the demo clock and pushes new alerts."""
    svc = get_services()
    while True:
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
        try:
            report = check_due_commitments(svc)
            if report.alerts:
                await publish_alerts(svc, report.alerts)
                await svc.hub.publish({"type": "state.changed", "reason": "scheduled_check"})
        except Exception:  # keep the loop alive; log and retry next tick
            log.exception("scheduled monitoring check failed")


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_services()  # opens SQLite and seeds the CSV snapshot on first boot
    task = asyncio.create_task(monitoring_loop())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


app = FastAPI(
    title="Ceevaa",
    version="0.2.0",
    lifespan=lifespan,
    # Served under /api so the interactive docs are reachable through Nginx at :3000/api/docs
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)
app.include_router(demo.router)
app.include_router(business.router)
app.include_router(voice.router)
app.include_router(documents.router)


@app.exception_handler(BusinessDataError)
async def business_error(_: Request, exc: BusinessDataError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "mode": "live_voice" if settings.voice_configured else "keyless_demo",
        **capabilities(),
    }


@app.websocket("/api/events")
async def events(ws: WebSocket) -> None:
    """App-level event stream (alerts, state changes). Separate from the voice socket."""
    svc = get_services()
    await ws.accept()
    await svc.hub.connect(ws)
    await ws.send_json({"type": "hello", "mode": health()["mode"]})
    try:
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        svc.hub.disconnect(ws)

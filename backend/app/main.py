"""Ceevaa backend entry point."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .config import settings
from .deps import get_repo


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_repo()  # opens SQLite and seeds the CSV snapshot on first boot
    yield


app = FastAPI(title="Ceevaa", version="0.1.0", lifespan=lifespan)


def capabilities() -> dict:
    return {
        "business_data_provider": settings.business_data_provider,
        "voice": {
            "stack": "gemini_live",
            "configured": settings.voice_configured,
            "reason": None if settings.voice_configured else "GEMINI_API_KEY not set",
        },
        "google_sheets": {"configured": settings.sheets_configured},
    }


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
    await ws.accept()
    await ws.send_json({"type": "hello", "mode": health()["mode"]})
    try:
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        return

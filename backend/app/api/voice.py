"""Live voice endpoints: issue a short-lived token, then relay the WebSocket to Gemini Live."""
from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, WebSocket
from pydantic import BaseModel, Field

from ..config import settings
from ..deps import Services, get_services
from ..voice.gemini_live import LiveRelay, live_config, pump_alerts, pump_browser, pump_gemini
from ..voice.prompt import build_system_prompt
from ..voice.romanize import Romanizer
from ..voice.tokens import TokenError, VoiceTokens
from .common import after_change

log = logging.getLogger("ceevaa.voice")
router = APIRouter(prefix="/api/voice", tags=["voice"])


@lru_cache(maxsize=1)
def get_tokens() -> VoiceTokens:
    return VoiceTokens(settings.session_secret)


class SessionRequest(BaseModel):
    conversation_id: str | None = Field(None, max_length=64)
    resume: bool = False


def caption_names(svc: Services) -> list[str]:
    """Product and item names, plain ("Red Velvet Cake", "Cupcake Liners"), for correcting misheard captions."""
    import re
    names = [p.name for p in svc.repo.list_products()] + [i.name for i in svc.repo.list_ingredients()]
    return sorted({re.sub(r"\s*\(.*?\)", "", n).strip() for n in names})


@router.post("/session")
def create_session(body: SessionRequest) -> dict:
    """Short-lived, single-use token for the voice WebSocket. The Gemini key never leaves the server."""
    if not settings.voice_configured:
        raise HTTPException(status_code=503, detail="Live voice is not configured (GEMINI_API_KEY not set)")
    return {"token": get_tokens().issue(body.conversation_id, body.resume), "model": settings.gemini_live_model}


def same_origin(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if not origin:
        return True  # non-browser client (tests, curl); the token still has to be valid
    host = (ws.headers.get("host") or "").split(":")[0]
    return urlparse(origin).hostname == host


@router.websocket("/ws")
async def voice_ws(ws: WebSocket, token: str = "", svc: Services = Depends(get_services)) -> None:
    await ws.accept()
    if not settings.voice_configured:
        await ws.send_json({"type": "error", "message": "Live voice is not configured"})
        await ws.close(code=4403)
        return
    if not same_origin(ws):
        await ws.close(code=4403)
        return
    try:
        claims = get_tokens().redeem(token)
    except TokenError as exc:
        await ws.send_json({"type": "error", "message": f"Voice session rejected: {exc}"})
        await ws.close(code=4401)
        return

    conversation, created = svc.resolve_conversation(claims.get("conversation_id"))
    if claims.get("resume") and not created:
        svc.actions.expire_all()

    from google import genai  # lazy: keyless startup never imports the SDK

    client = genai.Client(api_key=settings.gemini_api_key, http_options={"api_version": "v1beta"})
    queue = svc.hub.subscribe()
    reason = "ended"
    try:
        async with client.aio.live.connect(
            model=settings.gemini_live_model, config=live_config(svc, build_system_prompt(svc, conversation.id))
        ) as session:
            relay = LiveRelay(svc, session, conversation, ws.send_json, ws.send_bytes,
                              on_change=lambda why: after_change(svc, why),
                              romanize=Romanizer(settings.gemini_api_key, settings.gemini_text_model,
                                                 names=caption_names(svc)),
                              tool_batch_seconds=0.25)
            await ws.send_json({"type": "session.ready", "conversation_id": conversation.id,
                                "conversation_created": created, "model": settings.gemini_live_model})
            tasks = {
                asyncio.create_task(pump_gemini(relay), name="gemini"),
                asyncio.create_task(pump_browser(relay, ws.receive), name="browser"),
                asyncio.create_task(pump_alerts(relay, queue), name="alerts"),
            }
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                if task.exception():
                    raise task.exception()  # type: ignore[misc]
                reason = task.result() or reason
    except Exception as exc:  # network / API errors: tell the browser instead of dying silently
        log.exception("voice session failed")
        reason = "error"
        try:
            await ws.send_json({"type": "error", "message": f"Live voice error: {type(exc).__name__}: {exc}"[:300]})
        except Exception:
            pass
    finally:
        svc.hub.unsubscribe(queue)
        if reason != "owner_ended":  # dropped, not ended by the owner: nothing half-agreed stays confirmable
            expired = svc.actions.expire_conversation(conversation.id)
            if expired:
                log.info("voice session %s (%s): %d open proposal(s) expired", conversation.id, reason, expired)
                await svc.hub.publish({"type": "state.changed", "reason": "proposal_expired"})
        try:
            await ws.send_json({"type": "session.ended", "reason": reason})
            await ws.close()
        except Exception:
            pass

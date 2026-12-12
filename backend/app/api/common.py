"""Shared API helpers: capability report, change notification, error mapping."""
from __future__ import annotations

from fastapi import HTTPException

from ..agent.tools import ToolResult
from ..config import settings
from ..deps import Services
from ..monitoring.checks import run_monitoring


def capabilities() -> dict:
    return {
        "business_data_provider": settings.business_data_provider,
        "voice": {
            "stack": "gemini_live",
            "configured": settings.voice_configured,
            "reason": None if settings.voice_configured else "GEMINI_API_KEY not set",
        },
        "google_sheets": {"configured": settings.sheets_configured},
        "documents": {
            "provider": "sarvam_document_ai" if settings.sarvam_configured else "sample_extraction",
            "configured": settings.sarvam_configured,
            "reason": None if settings.sarvam_configured else "SARVAM_API_KEY not set: scanned notes use a labelled sample",
        },
        "keyless_demo": True,
    }


async def publish_alerts(svc: Services, alerts) -> None:
    for alert in alerts:
        await svc.hub.publish({"type": "alert.created", "alert": alert.model_dump(mode="json")})


async def after_change(svc: Services, reason: str) -> list[dict]:
    """Run every check right away (a receipt may satisfy a commitment; any change may create a shortfall)
    and tell browsers to refresh. Changes made in a conversation already told the owner the risk in the reply."""
    events = svc.outbox.drain()
    for event in events:  # recorded after commit; pushed now
        await svc.hub.publish({"type": "business.event", "event": event.model_dump(mode="json")})
    told = reason == "voice_tool" or reason.startswith("chat:") or reason == "confirmed"
    report = run_monitoring(svc, told_in_reply=told)
    await publish_alerts(svc, report.alerts)
    await svc.hub.publish({"type": "state.changed", "reason": reason})
    return [a.model_dump(mode="json") for a in report.alerts]


def ok_or_422(result: ToolResult) -> ToolResult:
    if not result.ok:
        raise HTTPException(status_code=422, detail=result.summary)
    return result

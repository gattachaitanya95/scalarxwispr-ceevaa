"""Shared API helpers: capability report, change notification, error mapping."""
from __future__ import annotations

from fastapi import HTTPException

from ..agent.tools import ToolResult
from ..config import settings
from ..deps import Services
from ..monitoring.checks import check_due_commitments


def capabilities() -> dict:
    return {
        "business_data_provider": settings.business_data_provider,
        "voice": {
            "stack": "gemini_live",
            "configured": settings.voice_configured,
            "reason": None if settings.voice_configured else "GEMINI_API_KEY not set",
        },
        "google_sheets": {"configured": settings.sheets_configured},
        "keyless_demo": True,
    }


async def publish_alerts(svc: Services, alerts) -> None:
    for alert in alerts:
        await svc.hub.publish({"type": "alert.created", "alert": alert.model_dump(mode="json")})


async def after_change(svc: Services, reason: str) -> list[dict]:
    """Run due checks right away (a receipt may satisfy a commitment) and tell browsers to refresh."""
    for event in svc.outbox.drain():  # recorded after commit; pushed now
        await svc.hub.publish({"type": "business.event", "event": event.model_dump(mode="json")})
    report = check_due_commitments(svc)
    await publish_alerts(svc, report.alerts)
    await svc.hub.publish({"type": "state.changed", "reason": reason})
    return [a.model_dump(mode="json") for a in report.alerts]


def ok_or_422(result: ToolResult) -> ToolResult:
    if not result.ok:
        raise HTTPException(status_code=422, detail=result.summary)
    return result

"""Demo state, developer clock, monitoring checks and sandbox reset."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..agent.tools import declarations
from ..deps import Services, get_services
from ..domain.briefing import tomorrow_outlook
from ..agent.format import qty
from ..monitoring.checks import run_monitoring
from ..monitoring.risk_watch import risk_status
from ..storage.state import IST
from .common import capabilities, publish_alerts

router = APIRouter(prefix="/api", tags=["demo"])

def business(svc: Services) -> dict:
    s = svc.repo.settings()
    return {"name": s.get("business_name", "Sweet Crumbs Bakery"), "city": s.get("city", "Hyderabad"),
            "type": s.get("business_type"), "currency": s.get("currency", "INR"),
            "tax_profile": s.get("tax_profile", "not_configured"), "owner_language": "Telugu / Hindi / English"}


@router.get("/demo/state")
def demo_state(svc: Services = Depends(get_services)) -> dict:
    repo = svc.repo
    today = svc.clock.today()
    tomorrow = today + timedelta(days=1)
    alerts = svc.alerts.list()
    return {
        "business": business(svc),
        "clock": {"now": svc.clock.now().isoformat(), "today": today.isoformat(),
                  "mode": "simulated" if svc.clock.simulated else "real",
                  "simulated": svc.clock.simulated or svc.clock.offset().total_seconds() > 0,
                  "jumped": svc.clock.offset().total_seconds() > 0, "label": svc.clock.label()},
        "capabilities": capabilities(),
        "products": [p.model_dump(mode="json") for p in repo.list_products()],
        "inventory": [i.model_dump(mode="json") for i in repo.list_ingredients()],
        "orders_today": [o.model_dump(mode="json") for o in repo.list_orders(today) if o.status != "cancelled"],
        "orders_tomorrow": [o.model_dump(mode="json") for o in repo.list_orders(tomorrow, "confirmed")],
        "outlook": [p.model_dump(mode="json") for p in tomorrow_outlook(repo, today)],
        "purchases": [p.model_dump(mode="json") | {"outstanding_g": p.outstanding_g} for p in repo.list_purchases()],
        "movements": [m.model_dump(mode="json") for m in repo.list_movements()][-20:],
        "invoices": [i.model_dump(mode="json") for i in repo.list_invoices()],
        "supplier_draft": svc.supplier_draft,
        "commitments": [c.model_dump(mode="json") for c in svc.commitments.list()],
        "risks": [{"item": r["ingredient_id"], "short": qty(svc.repo, r["ingredient_id"], r["short"]),
                   "target_date": r["target_date"]} for r in risk_status(svc)],
        "alerts": [a.model_dump(mode="json") for a in alerts],
        "unread_alerts": sum(1 for a in alerts if a.read_at is None),
        "pending_actions": [a.model_dump(mode="json") for a in svc.actions.list_pending()],
    }


@router.get("/tools")
def list_tools() -> list[dict]:
    return declarations()


class ClockRequest(BaseModel):
    advance_minutes: int | None = Field(None, gt=0, le=60 * 24 * 7)
    set_to: datetime | None = None
    past_deadline: bool = False  # jump 10 minutes past the next monitored (or promised) delivery time


def next_deadline(svc: Services) -> datetime | None:
    """Earliest active commitment deadline, else the earliest open purchase's promised time."""
    deadlines = [c.deadline for c in svc.commitments.list(status="active")]
    if not deadlines:
        deadlines = [p.expected_at for p in svc.repo.list_purchases(open_only=True)]
    return min(deadlines) if deadlines else None


@router.post("/demo/clock")
async def move_clock(body: ClockRequest, svc: Services = Depends(get_services)) -> dict:
    """Developer-only simulated time jump. Runs due checks immediately afterwards."""
    if body.past_deadline:
        deadline = next_deadline(svc)
        if deadline is None:
            raise HTTPException(422, "There is no open delivery to jump past")
        target = deadline + timedelta(minutes=10)
        now = svc.clock.set(target) if target > svc.clock.now() else svc.clock.now()
    elif body.set_to is not None:
        target = body.set_to if body.set_to.tzinfo else body.set_to.replace(tzinfo=IST)
        if target < svc.clock.now():
            raise HTTPException(422, "The demo clock can only move forward (use reset to start over)")
        now = svc.clock.set(target)
    elif body.advance_minutes:
        now = svc.clock.advance(body.advance_minutes)
    else:
        raise HTTPException(422, "Provide advance_minutes or set_to")
    report = run_monitoring(svc, now)
    await publish_alerts(svc, report.alerts)
    await svc.hub.publish({"type": "clock.changed", "now": now.isoformat()})
    return {"now": now.isoformat(), "check": report.model_dump(mode="json")}


class CheckRequest(BaseModel):
    as_of: datetime | None = None


@router.post("/demo/checks")
async def run_checks(body: CheckRequest | None = None, svc: Services = Depends(get_services)) -> dict:
    as_of = body.as_of if body and body.as_of else None
    if as_of is not None and as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=IST)
    report = run_monitoring(svc, as_of)
    await publish_alerts(svc, report.alerts)
    if report.alerts or report.satisfied:
        await svc.hub.publish({"type": "state.changed", "reason": "checks"})
    return report.model_dump(mode="json")


@router.post("/demo/reset")
async def reset(svc: Services = Depends(get_services)) -> dict:
    svc.reset_demo()
    await svc.hub.publish({"type": "state.changed", "reason": "reset"})
    return {"ok": True, "clock": svc.clock.now().isoformat()}


@router.get("/alerts")
def list_alerts(unread_only: bool = False, svc: Services = Depends(get_services)) -> list[dict]:
    return [a.model_dump(mode="json") for a in svc.alerts.list(unread_only)]


@router.post("/alerts/{alert_id}/read")
async def read_alert(alert_id: int, svc: Services = Depends(get_services)) -> dict:
    changed = svc.alerts.mark_read(alert_id, svc.clock.now())
    if changed:
        await svc.hub.publish({"type": "state.changed", "reason": "alert_read"})
    return {"ok": changed}

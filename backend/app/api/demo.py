"""Demo state, developer clock, monitoring checks and sandbox reset."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..agent.tools import declarations
from ..deps import Services, get_services
from ..agent.situation import situation
from ..domain.forecast import weekday_baseline
from ..domain.fulfilment import assess_fulfilment
from ..agent.format import qty
from ..monitoring.checks import run_monitoring
from ..monitoring.risk_watch import risk_status
from ..storage.state import IST
from .common import capabilities, publish_alerts

router = APIRouter(prefix="/api", tags=["demo"])


def outlook(svc: Services) -> tuple[list[dict], dict]:
    """Tomorrow per product from the fulfilment engine (today's unmade orders and every product's demand share
    the stock), plus the engine's own risk sentence. The screen shows these numbers, never its own."""
    repo, today = svc.repo, svc.clock.today()
    risk = assess_fulfilment(repo, today, today + timedelta(days=1))
    rows = []
    for p in risk.products:
        base = weekday_baseline(repo, p.product_id, risk.target_date)
        rows.append({
            "product_id": p.product_id, "target_date": risk.target_date.isoformat(),
            "booked_units": p.booked, "baseline_units": p.typical,
            "baseline": {"weekday": base.weekday, "samples": [s.model_dump(mode="json") for s in base.samples]},
            "capacity_now": p.capacity_now, "capacity_if_pending_arrives": p.capacity_if_arrives,
            "binding_ingredient": p.binding_ingredient,
            "booked_covered": p.capacity_now >= p.booked, "booked_shortfall": max(0, p.booked - p.capacity_now),
            "booked_covered_if_pending_arrives": p.capacity_if_arrives >= p.booked,
            "gap_now": p.gap_now, "gap_if_pending_arrives": p.gap_if_arrives,
            "status": "bookings_at_risk" if p.capacity_now < p.booked else "baseline_at_risk" if p.gap_now else "ok",
        })
    said = situation(svc, risk)
    points, fixes = risk_points(svc, risk)
    return rows, {"level": said.level, "text": said.say_first if said.level != "ok" else "",
                  "points": points, "fixes": fixes, "short_items": [s.ingredient_id for s in risk.shortfalls],
                  "ok_text": "" if said.level != "ok" else
                  f"Tomorrow is on track: every booked order and a typical {risk.target_date:%A} can be made."}


def risk_points(svc: Services, risk) -> tuple[list[str], list[str]]:
    """The banner's bullets, from the same engine result the voice reads: what is at risk, then what averts it
    (deliveries on the way, else a backup order for the owner to place). Ceevaa never orders anything."""
    from ..agent.format import clock_time, day_name, ingredient_name, join_list, product_name
    from ..agent.tools import item_amount, money
    from ..business_data.base import BusinessDataError
    from ..domain.procurement import plan_purchase

    repo, today, now = svc.repo, svc.clock.today(), svc.clock.now()
    day = day_name(risk.target_date, today)
    points: list[str] = []
    for s in risk.shortfalls:
        if s.short_today:
            points.append(f"Today's orders: {ingredient_name(repo, s.ingredient_id)} {qty(repo, s.ingredient_id, s.short_today)} short")
    for p in risk.products:
        if p.capacity_now < p.booked:
            points.append(f"{day.capitalize()}: {p.booked} {product_name(repo, p.product_id, plural=p.booked != 1)} "
                          f"booked, only {p.capacity_now} can be made")
    typical = [p for p in risk.products if p.gap_now and p.capacity_now >= p.booked]
    if typical:
        causes = sorted({p.binding_ingredient for p in typical if p.binding_ingredient})
        points.append(f"Walk-in {day}: a typical {risk.target_date:%A} needs more "
                      + join_list([ingredient_name(repo, i) for i in causes]) + f" ({len(typical)} products)")
    if risk.shortfalls:
        points.append("Short now: " + join_list([f"{ingredient_name(repo, s.ingredient_id)} {qty(repo, s.ingredient_id, s.short)}"
                                                 for s in risk.shortfalls]))
    fixes: list[str] = []
    for s in risk.shortfalls:
        late = [po for po in s.pending_purchases if po.expected_at <= now]
        coming = [po for po in s.pending_purchases if po.expected_at > now]
        for po in late:  # a late delivery is never counted as cover
            fixes.append(f"{po.supplier_name}'s {item_amount(repo, po.ingredient_id, po.outstanding_g)} was due "
                         f"{clock_time(po.expected_at)} and is not received: ask if it came")
        left = max(0, s.short - sum(po.outstanding_g for po in coming))
        if coming:
            names = join_list([f"{po.supplier_name}'s {item_amount(repo, po.ingredient_id, po.outstanding_g)} (due "
                               f"{clock_time(po.expected_at)} {day_name(po.expected_at.date(), today)})" for po in coming])
            both = len(coming) > 1
            fixes.append(f"{names} " + ((("together cover" if both else "covers") + " it") if not left else
                                        f"{'leave' if both else 'leaves'} {qty(repo, s.ingredient_id, left)} short"))
        if left:
            try:
                plan = plan_purchase(repo, today, risk.target_date, s.ingredient_id, now)
            except BusinessDataError:
                continue
            c = plan.chosen
            fixes.append(f"Backup {ingredient_name(repo, s.ingredient_id)}: {c.supplier_name}, {c.packs} × "
                         f"{qty(repo, s.ingredient_id, c.pack_size)} = {qty(repo, s.ingredient_id, c.quantity)}, "
                         f"{money(c.total)}. You place it; ask Ceevaa for the WhatsApp text")
    return points, fixes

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
    products, risk = outlook(svc)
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
        "outlook": products,
        "risk": risk,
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

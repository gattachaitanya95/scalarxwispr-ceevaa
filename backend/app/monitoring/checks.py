"""Purchase-linked monitoring commitments and the scheduled due-check.

A missing receipt is reported as "unconfirmed", never as a failed delivery.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING

from pydantic import BaseModel

from ..agent import hinglish
from ..agent.speech import to_speech
from ..agent.format import clock_time, ingredient_name, product_name, qty
from ..business_data.base import BusinessDataError
from ..business_data.models import Purchase
from ..agent.situation import situation
from ..domain.fulfilment import assess_fulfilment
from ..domain.impact import assess_inventory_impact
from .risk_watch import check_risk
from ..storage.state import IST, Alert, Commitment

if TYPE_CHECKING:
    from ..deps import Services

_TIME = re.compile(r"^(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?$")


def resolve_deadline(value: str | None, purchase: Purchase, now: datetime, day: "date | None" = None) -> datetime:
    """Accepts ISO datetimes, '18:00', '6 pm', or '6' (a bare small hour means evening; '07:00' is 24-hour).
    Defaults to the PO's promise. A time without a day falls on `day`, else on the delivery's own day when that
    is still ahead, else today."""
    if not value or not value.strip():
        return purchase.expected_at
    text = value.strip().lower()
    try:
        parsed = datetime.fromisoformat(text.upper() if "t" in text else text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=IST)
    except ValueError:
        pass
    match = _TIME.match(text)
    if not match:
        raise BusinessDataError(f"Could not understand the deadline '{value}'. Use a time like 18:00.")
    hour, minute, meridiem = int(match.group(1)), int(match.group(2) or 0), match.group(3)
    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    elif meridiem is None and 1 <= hour <= 7 and match.group(2) is None and not match.group(1).startswith("0"):
        hour += 12  # "six ki" in a shop context means 6 PM; "07:00" / "7:30" are taken as written
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise BusinessDataError(f"Invalid time '{value}'")
    local_now = now.astimezone(IST)
    expected = purchase.expected_at.astimezone(IST)
    base = day or (expected.date() if expected > local_now else local_now.date())
    return datetime.combine(base, time(hour, minute), IST)  # a time already passed is refused by the caller


def create_purchase_watch(
    svc: "Services", purchase_id: str, deadline: str | None, note: str | None, day: "date | None" = None
) -> tuple[Commitment, bool]:
    purchase = svc.repo.get_purchase(purchase_id)
    if purchase is None:
        raise BusinessDataError(f"Unknown purchase '{purchase_id}'")
    if purchase.status in ("received", "cancelled"):
        raise BusinessDataError(f"{purchase_id} is already {purchase.status}; nothing to monitor")
    now = svc.clock.now()
    due = resolve_deadline(deadline, purchase, now, day)
    if deadline and due <= now:
        promise = (
            f" or leave it out to use {purchase.supplier_name}'s promised time ({clock_time(purchase.expected_at)})"
            if purchase.expected_at > now else ""
        )
        raise BusinessDataError(
            f"{clock_time(due)} has already passed (it is {clock_time(now)} now). "
            f"Ask the owner for a later time{promise}."
        )
    return svc.commitments.create_purchase_watch(
        purchase.id, purchase.supplier_name, purchase.ingredient_id, due, note, now, move=deadline is not None
    )


class CheckReport(BaseModel):
    as_of: datetime
    checked: int
    satisfied: list[str]
    waiting: list[str]
    alerts: list[Alert]


def alert_severity(worst) -> str:
    """critical: bookings cannot be met; warning: short of typical demand; info: no shortfall."""
    if worst is None:
        return "info"
    if not worst.booked_covered:
        return "critical"
    return "warning" if worst.gap_now > 0 else "info"


def _missed_delivery_alert(svc: "Services", commitment: Commitment, purchase: Purchase, as_of: datetime) -> Alert | None:
    repo = svc.repo
    target = commitment.deadline.astimezone(IST).date() + timedelta(days=1)
    assessment = assess_inventory_impact(repo, purchase.ingredient_id, target)
    # Unmet bookings outrank a gap against typical demand.
    worst = max(assessment.products, key=lambda p: (not p.booked_covered, p.gap_now), default=None)

    item = ingredient_name(repo, purchase.ingredient_id)
    q = lambda value: qty(repo, purchase.ingredient_id, value)  # noqa: E731
    partial = (
        f" (only {q(purchase.received_g)} of {q(purchase.ordered_g)} recorded)"
        if purchase.received_g else ""
    )
    parts = [
        f"The {q(purchase.outstanding_g)} {item} delivery from {purchase.supplier_name} "
        f"({purchase.id}, due {clock_time(commitment.deadline.astimezone(IST))}) is still unconfirmed{partial}."
    ]
    if worst is not None:
        booked = f"{worst.booked_units} booked {product_name(repo, worst.product_id, plural=worst.booked_units != 1)}"
        if not worst.booked_covered:
            parts.append(
                f"URGENT: current stock makes only {worst.capacity_now} of tomorrow's {booked} "
                f"({worst.booked_shortfall} short)."
            )
            parts.append("If it arrives, all bookings are covered." if worst.booked_covered_if_pending_arrives
                         else "Even if it arrives, bookings are not covered; more stock is needed.")
        elif worst.gap_now > 0:
            parts.append(
                f"Your current stock covers tomorrow's {booked}, but could leave you around "
                f"{worst.gap_now} {product_name(repo, worst.product_id, plural=True)} short of a typical "
                f"{worst.baseline.weekday}."
            )
        else:
            parts.append(f"Current stock still covers tomorrow's typical {product_name(repo, worst.product_id)} demand.")
    # The facts for the voice model come from the fulfilment engine: it counts every open delivery,
    # including a backup order, and today's unmade orders first.
    risk = assess_fulfilment(repo, svc.clock.today(), target)
    parts = [parts[0], situation(svc, risk).say_first, "Has it arrived?"]
    # Owner-facing text is Hindi-English; the English fact sentence is kept for the AI model.
    title, message = hinglish.missed_delivery_alert(
        repo, commitment, purchase, worst.model_dump(mode="json") if worst else None
    )

    return svc.alerts.create_once(
        alert_key=f"commitment:{commitment.id}:unconfirmed",
        commitment_id=commitment.id,
        severity=alert_severity(worst),
        title=title,
        message=message,
        data={
            "message_en": " ".join(parts),
            "speech": to_speech(message),
            "language": hinglish.LANGUAGE,
            "purchase_id": purchase.id,
            "outstanding_g": purchase.outstanding_g,
            "deadline": commitment.deadline.isoformat(),
            "impact": worst.model_dump(mode="json") if worst else None,
            "source_refs": [f"purchases:{purchase.id}", f"commitments:{commitment.id}",
                            f"inventory_items:{purchase.ingredient_id}"],
        },
        at=as_of,
    )


def check_due_commitments(svc: "Services", as_of: datetime | None = None) -> CheckReport:
    """Re-query receipts for every active commitment; alert once per missed deadline."""
    as_of = as_of or svc.clock.now()
    report = CheckReport(as_of=as_of, checked=0, satisfied=[], waiting=[], alerts=[])
    for commitment in svc.commitments.list(status="active"):
        report.checked += 1
        purchase = svc.repo.get_purchase(commitment.purchase_id)
        if purchase is None or purchase.status == "cancelled":
            svc.commitments.resolve(commitment.id, "cancelled", as_of)
            continue
        if purchase.status == "received":
            svc.commitments.resolve(commitment.id, "satisfied", as_of)
            report.satisfied.append(commitment.id)
            continue
        if as_of < commitment.deadline:
            report.waiting.append(commitment.id)
            continue
        alert = _missed_delivery_alert(svc, commitment, purchase, as_of)
        svc.commitments.resolve(commitment.id, "alerted", as_of)
        if alert is not None:
            report.alerts.append(alert)
    return report


def run_monitoring(svc: "Services", as_of: datetime | None = None, told_in_reply: bool = False) -> CheckReport:
    """Every check, after every change and clock move: delivery watches, then the risk watch."""
    as_of = as_of or svc.clock.now()
    report = check_due_commitments(svc, as_of)
    report.alerts += check_risk(svc, as_of, told_in_reply=told_in_reply)
    for alert in report.alerts:
        if alert.data.get("told_in_reply"):
            continue
        # Log it in the conversation that is active right now (if any), so its history replays in
        # true order. Otherwise it waits in the inbox and opens the next conversation.
        active = svc.conversations.latest_active(svc.clock.now_fn())
        if active:
            svc.messages.add(active.id, "alert", alert.message, "alert", as_of, hinglish.LANGUAGE,
                             [f"alert:{alert.id}"])
    return report

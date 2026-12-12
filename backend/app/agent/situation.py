"""What Ceevaa says about fulfilment risk, decided by the engine rather than the voice model.

Every tool result that touches risk (stock used, a delivery received, an order created / changed /
cancelled, a supplier order recorded, a risk check or what-if) is rendered the same way:

    DONE: <what was recorded, if anything>
    SAY FIRST: <the one or two sentences that matter most, in a fixed priority order>
    NEXT STEP: <what to offer next, computed from the data, or nothing>
    DETAILS (only if asked): <everything else>

Priority for SAY FIRST: today's unmade orders that are short; booked orders that cannot be made (and
whether the expected deliveries fix that); typical demand that cannot be met; otherwise that all is
covered. The voice model retells two short things instead of choosing among ten facts.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from ..domain.fulfilment import FulfilmentRisk, ProductRisk
from .format import clock_time, day_name, ingredient_name, join_list, product_name, qty

if TYPE_CHECKING:
    from ..deps import Services


class Situation(BaseModel):
    level: str  # ok | typical_short | booked_short | urgent
    say_first: str
    next_step: str | None
    details: str


def amount(svc: "Services", item_id: str, value: int) -> str:
    """'butter 280 g', but '2 eggs' (a count already names the item)."""
    item = svc.repo.get_ingredient(item_id)
    text = qty(svc.repo, item_id, value)
    return text if item and item.base_unit == "piece" else f"{ingredient_name(svc.repo, item_id)} {text}"


def _deliveries(svc: "Services", purchases: list[Any]) -> str:
    repo, today = svc.repo, svc.clock.today()
    return join_list([
        f"{p.supplier_name}'s {qty(repo, p.ingredient_id, p.outstanding_g)} {ingredient_name(repo, p.ingredient_id)} "
        f"(due {clock_time(p.expected_at)} {day_name(p.expected_at.date(), today)})"
        for p in purchases
    ])


def _arrive(purchases: list[Any]) -> str:
    return "arrive" if len(purchases) > 1 else "arrives"


def _product_line(svc: "Services", risk: FulfilmentRisk, p: ProductRisk, pending: list[Any]) -> str:
    repo = svc.repo
    day = day_name(risk.target_date, svc.clock.today()).capitalize()
    pl = product_name(repo, p.product_id, plural=True)
    weekday = f"{risk.target_date:%A}"
    booked = p.booked
    scenario = " in this scenario" if risk.hypothetical and p.booked != p.booked_actual else ""
    helps = bool(pending) and p.capacity_if_arrives > p.capacity_now
    if p.capacity_now < booked:
        line = (f"{day}: only {p.capacity_now} of the {booked} booked {pl}{scenario} can be made now "
                f"({booked - p.capacity_now} short).")
        if helps and p.capacity_if_arrives >= p.demand:
            line += f" If {_deliveries(svc, pending)} {_arrive(pending)}, all {booked} can be made."
        elif helps and p.capacity_if_arrives >= booked:
            line += (f" If {_deliveries(svc, pending)} {_arrive(pending)}, all {booked} booked can be made, but not "
                     f"the typical {weekday} demand of {p.typical} (only {p.capacity_if_arrives}).")
        elif helps:
            line += (f" Even if {_deliveries(svc, pending)} {_arrive(pending)}, only {p.capacity_if_arrives} can be "
                     f"made ({booked - p.capacity_if_arrives} short).")
        else:
            line += " No expected delivery fixes this."
        return line
    if p.gap_now > 0:
        line = (f"{day}: all {booked} booked {pl}{scenario} can be made, but a typical {weekday} sells {p.typical} "
                f"and only {p.capacity_now} can be made ({p.gap_now} short of that).")
        if helps and p.capacity_if_arrives >= p.demand:
            line += f" If {_deliveries(svc, pending)} {_arrive(pending)}, that is covered too."
        return line
    if p.typical:
        return (f"{day}: all {booked} booked {pl}{scenario} and the typical {weekday} demand of {p.typical} can be "
                f"made (up to {p.capacity_now}).")
    return f"{day}: all {booked} booked {pl}{scenario} can be made (up to {p.capacity_now})."


def situation(svc: "Services", risk: FulfilmentRisk, details: str = "") -> Situation:
    repo = svc.repo
    pending = list({p.id: p for s in risk.shortfalls for p in s.pending_purchases}.values())
    first: list[str] = []
    if risk.hypothetical:
        first.append(f"WHAT-IF ONLY ({risk.hypothetical}); nothing was recorded or changed.")

    urgent = [s for s in risk.shortfalls if s.short_today]
    if urgent:
        first.append("Today's orders still to be made are short: " + join_list([
            amount(svc, s.ingredient_id, s.short_today) for s in urgent
        ]) + ".")

    products = [p for p in risk.products if p.booked or p.demand]
    affected = [p for p in products if p.gap_now > 0] or products
    first += [_product_line(svc, risk, p, pending) for p in affected]
    if risk.shortfalls:
        first.append("Short now: " + join_list([
            amount(svc, s.ingredient_id, s.short) for s in risk.shortfalls
        ]) + ".")
    for product_id in risk.needs_config:
        first.append(f"{product_name(repo, product_id).capitalize()} has no recipe set up, so it is left out of "
                     "this check; ask the owner to add its recipe.")

    level = ("urgent" if urgent else "booked_short" if any(p.capacity_now < p.booked for p in products)
             else "typical_short" if any(p.gap_now for p in products) else "ok")

    residual = [s for s in risk.shortfalls if s.short_if_pending_arrives > 0]
    next_step: str | None = None
    if risk.hypothetical:
        next_step = "Nothing: this was only a scenario. Offer to record it only if the owner asks to."
    elif residual:
        still = join_list([amount(svc, s.ingredient_id, s.short_if_pending_arrives) for s in residual])
        next_step = (f"Still short even with the expected deliveries: {still}. Offer to work out a backup order; "
                     f"if the owner agrees or asks what to do, call recommend_purchase for "
                     + join_list([s.ingredient_id for s in residual]) + ".")
    elif pending:
        watched = {c.purchase_id for c in svc.commitments.list("active")}
        unwatched = [p for p in pending if p.id not in watched]
        if unwatched:
            next_step = (f"The expected deliveries cover it. Offer to watch {_deliveries(svc, unwatched)}; if yes, "
                         f"call create_monitoring_commitment for " + join_list([p.id for p in unwatched]) + ".")
        else:
            next_step = "The expected deliveries cover it and are already watched; nothing else to do now."
    return Situation(level=level, say_first=" ".join(first), next_step=next_step, details=details)


def render(s: Situation, done: str | None = None) -> str:
    parts = [f"DONE: {done}"] if done else []
    parts.append(f"SAY FIRST: {s.say_first}")
    if s.next_step:
        parts.append(f"NEXT STEP: {s.next_step}")
    if s.details:
        parts.append(f"DETAILS (only if asked): {s.details}")
    return " ".join(parts)

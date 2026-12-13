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
    how: str = ""  # the arithmetic behind each shortfall, for "explain the calculation"


def amount(svc: "Services", item_id: str, value: int) -> str:
    """'butter 280 g', but '2 eggs' (a count already names the item)."""
    item = svc.repo.get_ingredient(item_id)
    text = qty(svc.repo, item_id, value)
    return text if item and item.base_unit == "piece" else f"{ingredient_name(svc.repo, item_id)} {text}"


def _deliveries(svc: "Services", purchases: list[Any]) -> str:
    from .tools import item_amount

    repo, today = svc.repo, svc.clock.today()
    return join_list([
        f"{p.supplier_name}'s {item_amount(repo, p.ingredient_id, p.outstanding_g)} "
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
        opening = f"{day}: all {booked} booked {pl}{scenario} can be made, but" if booked else f"{day}: no {pl} are booked, but"
        line = (f"{opening} a typical {weekday} sells {p.typical} "
                f"and only {p.capacity_now} can be made ({p.gap_now} short of that).")
        if helps and p.capacity_if_arrives >= p.demand:
            line += f" If {_deliveries(svc, pending)} {_arrive(pending)}, that is covered too."
        return line
    if p.typical and not booked:
        return f"{day}: no {pl} are booked; the typical {weekday} demand of {p.typical} can be made (up to {p.capacity_now})."
    if p.typical:
        return (f"{day}: all {booked} booked {pl}{scenario} and the typical {weekday} demand of {p.typical} can be "
                f"made (up to {p.capacity_now}).")
    return f"{day}: all {booked} booked {pl}{scenario} can be made (up to {p.capacity_now})."


MAX_LINES = 3  # products read out one by one; beyond that the rest are summed up in one sentence


def _product_lines(svc: "Services", risk: FulfilmentRisk, products: list[ProductRisk], pending: list[Any]) -> list[str]:
    """Booked orders that cannot be made come first, one product per sentence (up to three); typical walk-in
    gaps follow, one sentence each when there are one or two, else one sentence for all of them; when nothing
    is short, one sentence (per product only for one or two products)."""
    repo = svc.repo
    day = day_name(risk.target_date, svc.clock.today()).capitalize()
    booked_short = sorted((p for p in products if p.capacity_now < p.booked),
                          key=lambda p: p.booked - p.capacity_now, reverse=True)
    typical_short = sorted((p for p in products if p.gap_now > 0 and p.capacity_now >= p.booked),
                           key=lambda p: p.gap_now, reverse=True)
    lines = [_product_line(svc, risk, p, pending) for p in booked_short[:MAX_LINES]]
    if len(booked_short) > MAX_LINES:
        rest = booked_short[MAX_LINES:]
        lines.append(f"{day}, booked orders are also short for " + join_list(
            [f"{product_name(repo, p.product_id, plural=True)} ({p.booked - p.capacity_now} short)" for p in rest]) + ".")
    if 0 < len(typical_short) <= 2:
        lines += [_product_line(svc, risk, p, pending) for p in typical_short]
    elif typical_short:
        weekday = f"{risk.target_date:%A}"
        named = typical_short[:MAX_LINES]
        # Many small gaps usually share one cause: name the ingredient, then the products hit hardest.
        causes = join_list(sorted({ingredient_name(repo, p.binding_ingredient) for p in typical_short
                                   if p.binding_ingredient}))
        opening = (f"{day}: walk-in demand is also short" if booked_short else
                   f"{day}: every booked order can be made, but not a typical {weekday}")
        listed = [f"{product_name(repo, p.product_id, plural=True)} {p.gap_now}" for p in named]
        verb = "run" if (" and " in causes or causes.endswith("s")) else "runs"
        line = (f"{opening}: {causes or 'stock'} {verb} short across {len(typical_short)} products (most: "
                + join_list(listed) + ").")
        helps = bool(pending) and all(p.capacity_if_arrives >= p.demand for p in typical_short)
        if helps:
            line += f" If {_deliveries(svc, pending)} {_arrive(pending)}, all of that is covered."
        lines.append(line)
    if lines:
        return lines
    if len(products) <= 2:
        return [_product_line(svc, risk, p, pending) for p in products]
    return [f"{day}: every booked order and a typical {risk.target_date:%A} can be made for all {len(products)} "
            f"products."] if products else []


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
    first += _product_lines(svc, risk, products, pending)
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
    late = [p for p in pending if p.expected_at <= svc.clock.now()]
    if risk.hypothetical:
        next_step = "Nothing: this was only a scenario. Offer to record it only if the owner asks to."
    elif late and risk.shortfalls:
        next_step = (f"{_deliveries(svc, late)} is past its due time and not received, so the cover "
                     f"is uncertain. Ask whether it has arrived; if not, offer a backup order and, if the owner "
                     f"agrees, call recommend_purchase for " + join_list(sorted({p.ingredient_id for p in late}))
                     + " (it does not count late deliveries).")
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
    return Situation(level=level, say_first=" ".join(first), next_step=next_step, details=details,
                     how=how_lines(svc, risk))


HOW_TOP = 3  # products named per item; the rest are summed


def how_lines(svc: "Services", risk: FulfilmentRisk) -> str:
    """The calculation behind each shortfall, so "explain it" is answered with the engine's own figures:
    'Walnuts: needed 1.5 kg = walnut brownies 150 × 10 g; on hand 682 g; short 818 g.'"""
    import math
    from decimal import Decimal

    repo = svc.repo
    demand = {p.product_id: p.demand for p in risk.products}
    lines = []
    # First: booked (or what-if) orders that cannot all be made, and the division that sets the number.
    for p in risk.products:
        if p.capacity_now >= p.booked or not p.binding_ingredient or p.limit_available is None:
            continue
        recipe = [r for r in repo.get_recipe(p.product_id) if r.qty_per_unit > 0]
        per = next((r.qty_per_unit for r in recipe if r.ingredient_id == p.binding_ingredient), None)
        if not per:
            continue
        item = repo.get_ingredient(p.binding_ingredient)
        shared = item is not None and p.limit_available < item.on_hand
        name = product_name(repo, p.product_id, plural=True)
        lines.append(
            f"{name.capitalize()}: only {p.capacity_now} of {p.booked} can be made. Each one needs "
            + join_list([qty(repo, r.ingredient_id, r.qty_per_unit) + ("" if repo.get_ingredient(r.ingredient_id).base_unit == "piece"
                         else f" {ingredient_name(repo, r.ingredient_id)}") for r in recipe])
            + f". The limit is {ingredient_name(repo, p.binding_ingredient)}: {qty(repo, p.binding_ingredient, p.limit_available)} "
            + ("available for these orders (after today's orders and orders due earlier)" if shared else "on hand")
            + f" ÷ {qty(repo, p.binding_ingredient, per)} each = {p.capacity_now}.")
    for s in risk.shortfalls:
        parts: list[tuple[Decimal, str]] = []
        today = Decimal(0)
        for product_id, units in risk.today_orders.items():
            for r in repo.get_recipe(product_id):
                if r.ingredient_id == s.ingredient_id:
                    today += r.qty_per_unit * units
        for product_id, units in demand.items():
            for r in repo.get_recipe(product_id):
                if r.ingredient_id == s.ingredient_id and units:
                    total = r.qty_per_unit * units
                    parts.append((total, f"{product_name(repo, product_id, plural=units != 1)} {units} × "
                                  f"{qty(repo, s.ingredient_id, r.qty_per_unit)} = "
                                  f"{qty(repo, s.ingredient_id, math.ceil(total))}"))
        parts.sort(key=lambda x: -x[0])
        shown = [text for _, text in parts[:HOW_TOP]]
        rest = parts[HOW_TOP:]
        if rest:
            shown.append(f"{len(rest)} more products {qty(repo, s.ingredient_id, math.ceil(sum(v for v, _ in rest)))}")
        if today:
            shown.append(f"today's orders {qty(repo, s.ingredient_id, math.ceil(today))}")
        name = ingredient_name(repo, s.ingredient_id).capitalize()
        # The shortage leads: asked "how much is short", the model said the on-hand figure when it came last.
        lines.append(f"{name} is short {qty(repo, s.ingredient_id, s.short)}. Needed {qty(repo, s.ingredient_id, s.required)}: "
                     + "; ".join(shown) + f"; on hand {qty(repo, s.ingredient_id, s.on_hand)}.")
    if not lines:
        return ""
    limits = [l for l in lines if " can be made. Each one needs " in l]
    rest = [l for l in lines if l not in limits]
    rule = "Each product counts its booked orders or a typical day, whichever is larger."
    return " ".join(limits + ([rule] + rest if rest else []))


def render(s: Situation, done: str | None = None) -> str:
    parts = [f"DONE: {done}"] if done else []
    parts.append(f"SAY FIRST: {s.say_first}")
    if s.next_step:
        parts.append(f"NEXT STEP: {s.next_step}")
    if s.how:
        parts.append(f"HOW (only when asked to explain a number; use these figures, never work one out): {s.how}")
    if s.details:
        parts.append(f"DETAILS (only if asked): {s.details}")
    return " ".join(parts)

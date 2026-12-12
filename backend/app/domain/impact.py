"""Impact assessment: after any stock change, recompute demand vs. capacity from live data."""
from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel

from ..business_data.base import BusinessDataError, BusinessRepository
from ..business_data.models import Purchase
from .capacity import production_capacity
from .forecast import DEFAULT_WEEKS, WeekdayBaseline, weekday_baseline


class ProductImpact(BaseModel):
    product_id: str
    target_date: date
    booked_units: int
    baseline: WeekdayBaseline
    baseline_units: int
    capacity_now: int
    capacity_if_pending_arrives: int
    binding_ingredient: str
    booked_covered: bool
    booked_shortfall: int  # booked units that cannot be made with current stock
    booked_covered_if_pending_arrives: bool
    gap_now: int
    gap_if_pending_arrives: int
    status: str  # ok | baseline_at_risk | bookings_at_risk


class ImpactAssessment(BaseModel):
    ingredient_id: str
    target_date: date
    stock: int  # on hand, in the item's base unit
    base_unit: str
    pending_purchases: list[Purchase]
    pending: int  # ordered but not received, same unit; never counted as stock
    products: list[ProductImpact]

    @property
    def at_risk(self) -> bool:
        return any(p.status != "ok" for p in self.products)


def todays_reserve(repo: BusinessRepository, today: date) -> dict[str, int]:
    """Negative stock adjustments for orders due `today` that are confirmed but not yet made."""
    units: dict[str, int] = {}
    for o in repo.list_orders(fulfilment_date=today, status="confirmed"):
        units[o.product_id] = units.get(o.product_id, 0) + o.quantity
    return {i: -math.ceil(q) for i, q in _requirements(repo, units).items()}


def assess_product(
    repo: BusinessRepository,
    product_id: str,
    ingredient_id: str,
    target_date: date,
    pending: int,
    weeks: int = DEFAULT_WEEKS,
) -> ProductImpact:
    baseline = weekday_baseline(repo, product_id, target_date, weeks)
    # Round the heuristic up: being short by a fraction of a unit is still short.
    baseline_units = math.ceil(baseline.mean_units)
    booked = sum(
        o.quantity
        for o in repo.list_orders(fulfilment_date=target_date, status="confirmed")
        if o.product_id == product_id
    )
    # Stock still owed to today's unmade orders is not available for the next day.
    reserve = todays_reserve(repo, target_date - timedelta(days=1))
    now = production_capacity(repo, product_id, reserve)
    with_pending = dict(reserve)
    with_pending[ingredient_id] = with_pending.get(ingredient_id, 0) + pending
    if_arrives = production_capacity(repo, product_id, with_pending)
    cap_now, cap_if = max(0, now.units), max(0, if_arrives.units)  # today's orders may use it all
    # Historical totals already include advance bookings: demand = max(booked, baseline), never the sum.
    demand = max(booked, baseline_units)
    gap_now = max(0, demand - cap_now)
    gap_if = max(0, demand - cap_if)
    booked_covered = cap_now >= booked
    if not booked_covered:
        status = "bookings_at_risk"
    elif gap_now > 0:
        status = "baseline_at_risk"
    else:
        status = "ok"
    return ProductImpact(
        product_id=product_id,
        target_date=target_date,
        booked_units=booked,
        baseline=baseline,
        baseline_units=baseline_units,
        capacity_now=cap_now,
        capacity_if_pending_arrives=cap_if,
        binding_ingredient=now.binding_ingredient,
        booked_covered=booked_covered,
        booked_shortfall=max(0, booked - cap_now),
        booked_covered_if_pending_arrives=cap_if >= booked,
        gap_now=gap_now,
        gap_if_pending_arrives=gap_if,
        status=status,
    )


class Shortfall(BaseModel):
    """An ingredient that cannot cover today's unmade orders plus the next day's demand. Base units."""
    ingredient_id: str
    required: int  # today + next day, rounded up
    required_today: int
    on_hand: int
    short: int
    short_today: int  # short for today's unmade orders alone: the urgent part
    pending_purchases: list[Purchase]  # open deliveries of this item, never counted as stock
    pending: int
    short_if_pending_arrives: int


class DemandCheck(BaseModel):
    today: date
    target_date: date
    today_orders: dict[str, int]  # product_id -> units still to make today (confirmed, not ready/fulfilled)
    demand: dict[str, int]  # product_id -> next-day units: max(booked, typical)
    shortfalls: list[Shortfall]
    capacity_if_pending_arrives: dict[str, int]  # next-day units after today's orders, with deliveries in


def _requirements(repo: BusinessRepository, units_by_product: dict[str, int]) -> dict[str, Decimal]:
    required: dict[str, Decimal] = {}
    for product_id, units in units_by_product.items():
        for line in repo.get_recipe(product_id):
            required[line.ingredient_id] = required.get(line.ingredient_id, Decimal(0)) + line.qty_per_unit * units
    return required


def demand_check(repo: BusinessRepository, today: date, target_date: date, weeks: int = DEFAULT_WEEKS) -> DemandCheck:
    """Every ingredient against today's unmade orders plus the next day's demand, for every product.

    Today's confirmed orders still have to be made from the same stock, so they come first. Orders that are
    ready or fulfilled are already made. The next day's demand is max(confirmed bookings, typical sales).
    Products sharing an ingredient add up. Only items that fall short are reported.
    """
    today_orders: dict[str, int] = {}
    if today != target_date:
        for o in repo.list_orders(fulfilment_date=today, status="confirmed"):
            today_orders[o.product_id] = today_orders.get(o.product_id, 0) + o.quantity
    demand: dict[str, int] = {}
    for product in repo.list_products():
        booked = sum(o.quantity for o in repo.list_orders(fulfilment_date=target_date, status="confirmed")
                     if o.product_id == product.id)
        baseline = weekday_baseline(repo, product.id, target_date, weeks)
        units = max(booked, math.ceil(baseline.mean_units) if baseline.weeks_found else 0)
        if units:
            demand[product.id] = units
    need_today = _requirements(repo, today_orders)
    need_next = _requirements(repo, demand)
    shortfalls: list[Shortfall] = []
    for item in repo.list_ingredients():
        today_need = math.ceil(need_today.get(item.id, 0))
        need = math.ceil(need_today.get(item.id, 0) + need_next.get(item.id, 0))
        if need <= item.on_hand:
            continue
        purchases = repo.list_purchases(ingredient_id=item.id, open_only=True)
        pending = sum(p.outstanding_g for p in purchases)
        shortfalls.append(Shortfall(
            ingredient_id=item.id, required=need, required_today=today_need, on_hand=item.on_hand,
            short=need - item.on_hand, short_today=max(0, today_need - item.on_hand),
            pending_purchases=purchases, pending=pending,
            short_if_pending_arrives=max(0, need - item.on_hand - pending),
        ))
    # Next-day capacity: stock minus what today's orders use, plus deliveries of the short items.
    extra = {i: -math.ceil(q) for i, q in need_today.items()}
    for s in shortfalls:
        extra[s.ingredient_id] = extra.get(s.ingredient_id, 0) + s.pending
    after = {pid: max(0, production_capacity(repo, pid, extra).units) for pid in demand}
    return DemandCheck(today=today, target_date=target_date, today_orders=today_orders, demand=demand,
                       shortfalls=shortfalls, capacity_if_pending_arrives=after)


def assess_inventory_impact(
    repo: BusinessRepository,
    ingredient_id: str,
    target_date: date,
    weeks: int = DEFAULT_WEEKS,
) -> ImpactAssessment:
    """Check every product that uses `ingredient_id` and has demand signals for `target_date`.

    Pending purchases are shown as a contingency only; they never count as stock
    until a receipt is recorded.
    """
    ingredient = repo.get_ingredient(ingredient_id)
    if ingredient is None:
        raise BusinessDataError(f"Unknown ingredient '{ingredient_id}'")
    pending = repo.list_purchases(ingredient_id=ingredient_id, open_only=True)
    pending_qty = sum(p.outstanding_g for p in pending)
    products: list[ProductImpact] = []
    for product_id in repo.products_using(ingredient_id):
        impact = assess_product(repo, product_id, ingredient_id, target_date, pending_qty, weeks)
        if impact.baseline.weeks_found == 0 and impact.booked_units == 0:
            continue  # no demand signal for this product on that day
        products.append(impact)
    return ImpactAssessment(
        ingredient_id=ingredient_id,
        target_date=target_date,
        stock=ingredient.on_hand,
        base_unit=ingredient.base_unit,
        pending_purchases=pending,
        pending=pending_qty,
        products=products,
    )

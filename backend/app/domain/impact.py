"""Impact assessment: after any stock change, recompute demand vs. capacity from live data."""
from __future__ import annotations

import math
from datetime import date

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
    stock_g: int
    pending_purchases: list[Purchase]
    pending_g: int
    products: list[ProductImpact]

    @property
    def at_risk(self) -> bool:
        return any(p.status != "ok" for p in self.products)


def assess_product(
    repo: BusinessRepository,
    product_id: str,
    ingredient_id: str,
    target_date: date,
    pending_g: int,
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
    now = production_capacity(repo, product_id)
    if_arrives = production_capacity(repo, product_id, {ingredient_id: pending_g})
    # Historical totals already include advance bookings: demand = max(booked, baseline), never the sum.
    demand = max(booked, baseline_units)
    gap_now = max(0, demand - now.units)
    gap_if = max(0, demand - if_arrives.units)
    booked_covered = now.units >= booked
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
        capacity_now=now.units,
        capacity_if_pending_arrives=if_arrives.units,
        binding_ingredient=now.binding_ingredient,
        booked_covered=booked_covered,
        booked_shortfall=max(0, booked - now.units),
        booked_covered_if_pending_arrives=if_arrives.units >= booked,
        gap_now=gap_now,
        gap_if_pending_arrives=gap_if,
        status=status,
    )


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
    pending_g = sum(p.outstanding_g for p in pending)
    products: list[ProductImpact] = []
    for product_id in repo.products_using(ingredient_id):
        impact = assess_product(repo, product_id, ingredient_id, target_date, pending_g, weeks)
        if impact.baseline.weeks_found == 0 and impact.booked_units == 0:
            continue  # no demand signal for this product on that day
        products.append(impact)
    return ImpactAssessment(
        ingredient_id=ingredient_id,
        target_date=target_date,
        stock_g=ingredient.stock_g,
        pending_purchases=pending,
        pending_g=pending_g,
        products=products,
    )

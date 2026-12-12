"""Fulfilment risk over every product and ingredient, for real data or a labelled what-if.

Demand for a day = max(confirmed bookings, typical weekday sales) per product: typical totals already
include pre-orders, so the two are never added. Today's confirmed (not yet made) orders are served first
from the same stock. Products that share an ingredient add up, and each product's capacity is what is
left after the other products' demand, so no two products claim the same stock. Open deliveries are a
contingency ("if it arrives"), never stock.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from ..business_data.base import BusinessRepository
from ..business_data.models import Purchase
from .forecast import DEFAULT_WEEKS, weekday_baseline


class Hypothetical(BaseModel):
    """A what-if applied in memory only. Nothing is written."""
    label: str
    stock_delta: dict[str, int] = Field(default_factory=dict)  # item -> base units (negative = used)
    order_quantity: dict[str, int] = Field(default_factory=dict)  # order id -> new quantity (single-line orders)
    extra_demand: dict[str, int] = Field(default_factory=dict)  # product -> extra booked units on the target day


class ProductRisk(BaseModel):
    product_id: str
    booked: int  # in a what-if: booked under the scenario
    booked_actual: int  # confirmed orders in the data, without any what-if
    typical: int  # rounded up; 0 when there is no history
    weeks_found: int
    demand: int  # max(booked, typical)
    capacity_now: int
    capacity_if_arrives: int
    binding_ingredient: str | None
    gap_now: int
    gap_if_arrives: int
    booked_covered: bool


class Shortfall(BaseModel):
    ingredient_id: str
    required: int  # today's unmade orders + the target day's demand, rounded up
    required_today: int
    on_hand: int  # after any what-if stock change
    short: int
    short_today: int
    pending_purchases: list[Purchase]
    pending: int
    short_if_pending_arrives: int


class FulfilmentRisk(BaseModel):
    today: date
    target_date: date
    hypothetical: str | None  # label when this is a what-if; None for real data
    today_orders: dict[str, int]  # product -> units still to make today
    products: list[ProductRisk]
    shortfalls: list[Shortfall]
    needs_config: list[str]  # products with demand but no recipe: their needs are unknown, not zero

    @property
    def demand(self) -> dict[str, int]:
        return {p.product_id: p.demand for p in self.products}

    @property
    def capacity_if_pending_arrives(self) -> dict[str, int]:
        return {p.product_id: p.capacity_if_arrives for p in self.products}

    @property
    def at_risk(self) -> bool:
        return bool(self.shortfalls) or any(p.gap_now for p in self.products)


def _orders(repo: BusinessRepository, day: date, what_if: Hypothetical | None) -> dict[str, int]:
    units: dict[str, int] = {}
    for o in repo.list_orders(fulfilment_date=day, status="confirmed"):
        quantity = (what_if.order_quantity.get(o.id, o.quantity) if what_if else o.quantity)
        units[o.product_id] = units.get(o.product_id, 0) + quantity
    return units


def _needs(repo: BusinessRepository, units_by_product: dict[str, int]) -> dict[str, Decimal]:
    need: dict[str, Decimal] = {}
    for product_id, units in units_by_product.items():
        for line in repo.get_recipe(product_id):
            need[line.ingredient_id] = need.get(line.ingredient_id, Decimal(0)) + line.qty_per_unit * units
    return need


def _capacity(repo: BusinessRepository, product_id: str, available: dict[str, Decimal]) -> tuple[int, str | None]:
    best: tuple[int, str | None] = (0, None)
    first = True
    for line in repo.get_recipe(product_id):
        if line.qty_per_unit <= 0:
            continue
        units = max(0, math.floor(available.get(line.ingredient_id, Decimal(0)) / line.qty_per_unit))
        if first or units < best[0]:
            best, first = (units, line.ingredient_id), False
    return best


def assess_fulfilment(
    repo: BusinessRepository, today: date, target_date: date, what_if: Hypothetical | None = None,
    weeks: int = DEFAULT_WEEKS,
) -> FulfilmentRisk:
    today_orders = _orders(repo, today, what_if) if today != target_date else {}
    booked = _orders(repo, target_date, what_if)
    booked_actual = _orders(repo, target_date, None)
    for product_id, extra in (what_if.extra_demand.items() if what_if else ()):
        booked[product_id] = booked.get(product_id, 0) + extra

    typical: dict[str, tuple[int, int]] = {}
    demand: dict[str, int] = {}
    for product in repo.list_products():
        baseline = weekday_baseline(repo, product.id, target_date, weeks)
        mean = math.ceil(baseline.mean_units) if baseline.weeks_found else 0
        typical[product.id] = (mean, baseline.weeks_found)
        units = max(booked.get(product.id, 0), mean)
        if units:
            demand[product.id] = units

    needs_config = sorted(p for p in {*demand, *today_orders} if not repo.get_recipe(p))
    need_today = _needs(repo, {p: n for p, n in today_orders.items() if p not in needs_config})
    need_by_product = {p: _needs(repo, {p: n}) for p, n in demand.items() if p not in needs_config}

    stock: dict[str, Decimal] = {}
    pending_by_item: dict[str, list[Purchase]] = {}
    for item in repo.list_ingredients():
        delta = what_if.stock_delta.get(item.id, 0) if what_if else 0
        stock[item.id] = Decimal(item.on_hand + delta)
        pending_by_item[item.id] = repo.list_purchases(ingredient_id=item.id, open_only=True)
    pending = {i: sum(p.outstanding_g for p in ps) for i, ps in pending_by_item.items()}

    products: list[ProductRisk] = []
    for product_id, units in demand.items():
        if product_id in needs_config:
            continue
        # What this product can use: stock minus today's orders and the other products' demand.
        available = {i: s - need_today.get(i, 0)
                     - sum(n.get(i, 0) for p, n in need_by_product.items() if p != product_id)
                     for i, s in stock.items()}
        cap_now, binding = _capacity(repo, product_id, available)
        cap_if, _ = _capacity(repo, product_id, {i: a + pending.get(i, 0) for i, a in available.items()})
        mean, weeks_found = typical[product_id]
        b = booked.get(product_id, 0)
        products.append(ProductRisk(
            product_id=product_id, booked=b, booked_actual=booked_actual.get(product_id, 0), typical=mean, weeks_found=weeks_found, demand=units,
            capacity_now=cap_now, capacity_if_arrives=cap_if, binding_ingredient=binding,
            gap_now=max(0, units - cap_now), gap_if_arrives=max(0, units - cap_if), booked_covered=cap_now >= b,
        ))

    shortfalls: list[Shortfall] = []
    for item in repo.list_ingredients():
        today_need = math.ceil(need_today.get(item.id, 0))
        need = math.ceil(need_today.get(item.id, 0) + sum(n.get(item.id, 0) for n in need_by_product.values()))
        have = int(stock[item.id])
        if need <= have:
            continue
        shortfalls.append(Shortfall(
            ingredient_id=item.id, required=need, required_today=today_need, on_hand=have,
            short=need - have, short_today=max(0, today_need - have),
            pending_purchases=pending_by_item[item.id], pending=pending[item.id],
            short_if_pending_arrives=max(0, need - have - pending[item.id]),
        ))
    return FulfilmentRisk(
        today=today, target_date=target_date, hypothetical=what_if.label if what_if else None,
        today_orders=today_orders, products=products, shortfalls=shortfalls, needs_config=needs_config,
    )

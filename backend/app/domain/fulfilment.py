"""Fulfilment risk over every product and ingredient, for real data or a labelled what-if.

Demand for a day = max(confirmed bookings, typical weekday sales) per product: typical totals already
include pre-orders, so the two are never added. Shared stock is allocated the way a bakery plans the day:
today's confirmed (not yet made) orders first, then the target day's booked orders, each in the order they
are due, then the typical walk-in demand on top, sharing what is left in proportion. No two products claim
the same stock, and a shortage of one shared ingredient only cuts what it really cannot cover. Open
deliveries are a contingency ("if it arrives"), never stock.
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
    # When booked orders cannot all be made: how much of the limiting ingredient these orders could have
    # (what they used + the remainder too small for one more), so "682 g ÷ 10 g = 68" can be shown.
    limit_available: int | None = None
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


def _lines(repo: BusinessRepository, day: date, what_if: Hypothetical | None) -> list[tuple[str, int]]:
    """(product, units) per confirmed order line in the order they are due (untimed last)."""
    rows = sorted(repo.list_orders(fulfilment_date=day, status="confirmed"),
                  key=lambda o: (o.fulfilment_time or "99:99", o.id, o.line_no))
    return [(o.product_id, what_if.order_quantity.get(o.id, o.quantity) if what_if else o.quantity) for o in rows]


def _make(repo: BusinessRepository, product_id: str, units: int, stock: dict[str, Decimal],
          cut: dict[str, str] | None = None, used: dict[tuple[str, str], Decimal] | None = None,
          remainder: dict[str, Decimal] | None = None) -> int:
    """Make up to `units` of a product from `stock` (consumed in place); returns how many were made. When fewer
    can be made, `cut[product]` records the ingredient that ran out."""
    recipe = [l for l in repo.get_recipe(product_id) if l.qty_per_unit > 0]
    fits = {l.ingredient_id: math.floor(max(Decimal(0), stock.get(l.ingredient_id, Decimal(0))) / l.qty_per_unit)
            for l in recipe}
    made = min([units, *fits.values()])
    if made < units and cut is not None and fits:
        cut.setdefault(product_id, min(fits, key=fits.get))
    for l in recipe:
        stock[l.ingredient_id] = stock.get(l.ingredient_id, Decimal(0)) - l.qty_per_unit * made
        if used is not None:
            used[(product_id, l.ingredient_id)] = used.get((product_id, l.ingredient_id), Decimal(0)) + l.qty_per_unit * made
    if made < units and remainder is not None and cut is not None and product_id in cut:
        remainder[product_id] = max(Decimal(0), stock.get(cut[product_id], Decimal(0)))
    return made


def _allocate(repo: BusinessRepository, stock: dict[str, Decimal], today_lines: list[tuple[str, int]],
              booked_lines: list[tuple[str, int]], extra: dict[str, int],
              ) -> tuple[dict[str, int], dict[str, str | None], dict[str, int]]:
    """Per product: units that can be made for the target day (booked, then typical, then spare), and the
    ingredient that limits it."""
    left = dict(stock)
    cut: dict[str, str] = {}  # product -> the ingredient that cut it short
    for product_id, units in today_lines:
        _make(repo, product_id, units, left)
    made: dict[str, int] = {}
    used: dict[tuple[str, str], Decimal] = {}
    remainder: dict[str, Decimal] = {}
    for product_id, units in booked_lines:
        made[product_id] = made.get(product_id, 0) + _make(repo, product_id, units, left, cut, used, remainder)
    # For booked orders cut short: the limiting ingredient they had = what they used + the unusable remainder.
    available = {p: math.floor(used.get((p, cut[p]), Decimal(0)) + r) for p, r in remainder.items() if p in cut}
    # Typical demand on top of bookings: what is left of each ingredient is shared in proportion to need.
    want = {p: n for p, n in extra.items() if n > 0}
    need = _needs(repo, want)
    share = {i: min(Decimal(1), max(Decimal(0), left.get(i, Decimal(0))) / n) for i, n in need.items() if n > 0}
    used: dict[str, Decimal] = {}
    for product_id, units in want.items():
        recipe = [l for l in repo.get_recipe(product_id) if l.qty_per_unit > 0]
        fits = {l.ingredient_id: math.floor(units * share.get(l.ingredient_id, Decimal(1))) for l in recipe}
        extra_made = min([units, *fits.values()])
        if extra_made < units and fits:
            cut.setdefault(product_id, min(fits, key=fits.get))
        made[product_id] = made.get(product_id, 0) + extra_made
        for l in recipe:
            used[l.ingredient_id] = used.get(l.ingredient_id, Decimal(0)) + l.qty_per_unit * extra_made
    for i, amount in used.items():
        left[i] = left.get(i, Decimal(0)) - amount
    # Spare: what this product alone could still make from the leftovers ("up to N").
    capacity: dict[str, int] = {}
    binding: dict[str, str | None] = {}
    wanted = {p: n for p, n in booked_lines}
    for p, n in booked_lines:
        wanted[p] = 0
    for p, n in booked_lines:
        wanted[p] += n
    for p, n in want.items():
        wanted[p] = wanted.get(p, 0) + n
    for product_id in {*made, *extra}:
        spare, limit = _capacity(repo, product_id, {i: max(Decimal(0), v) for i, v in left.items()})
        short = made.get(product_id, 0) < wanted.get(product_id, 0)
        # A product whose own demand was cut has no spare; the leftovers belong to no one in particular.
        capacity[product_id] = made.get(product_id, 0) + (0 if short else spare)
        binding[product_id] = cut.get(product_id, limit) if short else limit
    return capacity, binding, available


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

    ok = lambda lines: [(p, n) for p, n in lines if p not in needs_config]  # noqa: E731
    today_lines = ok(_lines(repo, today, what_if)) if today != target_date else []
    booked_lines = ok(_lines(repo, target_date, what_if))
    booked_lines += [(p, n) for p, n in (what_if.extra_demand.items() if what_if else ()) if p not in needs_config]
    extra = {p: units - booked.get(p, 0) for p, units in demand.items() if p not in needs_config}
    cap_now_by, binding_by, available_by = _allocate(repo, stock, today_lines, booked_lines, extra)
    cap_if_by, _, _ = _allocate(repo, {i: s + pending.get(i, 0) for i, s in stock.items()}, today_lines, booked_lines, extra)

    products: list[ProductRisk] = []
    for product_id, units in demand.items():
        if product_id in needs_config:
            continue
        cap_now, binding = cap_now_by.get(product_id, 0), binding_by.get(product_id)
        cap_if = cap_if_by.get(product_id, 0)
        mean, weeks_found = typical[product_id]
        b = booked.get(product_id, 0)
        products.append(ProductRisk(
            product_id=product_id, booked=b, booked_actual=booked_actual.get(product_id, 0), typical=mean, weeks_found=weeks_found, demand=units,
            capacity_now=cap_now, capacity_if_arrives=cap_if, binding_ingredient=binding,
            limit_available=available_by.get(product_id),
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

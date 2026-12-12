"""Morning briefing: today's orders, tomorrow's bookings, stock, incoming purchases, risks."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from pydantic import BaseModel

from ..business_data.base import BusinessRepository
from ..business_data.models import Ingredient, Order, Purchase
from .capacity import production_capacity
from .impact import ProductImpact, assess_inventory_impact, assess_product


class Briefing(BaseModel):
    date: date
    today_orders: list[Order]  # every non-cancelled order due today, whatever its status
    today_status: dict[str, int]  # e.g. {"fulfilled": 2, "ready": 1}
    tomorrow_booked: dict[str, int]
    inventory: list[Ingredient]
    low_stock: list[str]
    incoming: list[Purchase]
    risks: list[ProductImpact]


def tomorrow_outlook(repo: BusinessRepository, today: date) -> list[ProductImpact]:
    """Per product with a demand signal tomorrow: demand vs capacity on its binding ingredient."""
    tomorrow = today + timedelta(days=1)
    outlook: list[ProductImpact] = []
    for product in repo.list_products():
        if not repo.get_recipe(product.id):
            continue
        binding = production_capacity(repo, product.id).binding_ingredient
        pending = sum(p.outstanding_g for p in repo.list_purchases(ingredient_id=binding, open_only=True))
        impact = assess_product(repo, product.id, binding, tomorrow, pending)
        if impact.baseline.weeks_found or impact.booked_units:
            outlook.append(impact)
    return outlook


def build_briefing(repo: BusinessRepository, today: date) -> Briefing:
    tomorrow = today + timedelta(days=1)
    today_orders = [o for o in repo.list_orders(fulfilment_date=today) if o.status != "cancelled"]
    status: dict[str, int] = defaultdict(int)
    for order in today_orders:
        status[order.status] += 1
    booked: dict[str, int] = defaultdict(int)
    for order in repo.list_orders(fulfilment_date=tomorrow, status="confirmed"):
        booked[order.product_id] += order.quantity

    inventory = repo.list_ingredients()
    low_stock = [i.id for i in inventory if i.on_hand < i.reorder_level]
    incoming = [
        p for p in repo.list_purchases(open_only=True) if p.expected_at.date() <= tomorrow
    ]

    # Risk scan for tomorrow across every ingredient; keep the worst finding per product.
    worst: dict[str, ProductImpact] = {}
    for ingredient in inventory:
        for impact in assess_inventory_impact(repo, ingredient.id, tomorrow).products:
            if impact.status == "ok":
                continue
            current = worst.get(impact.product_id)
            if current is None or impact.gap_now > current.gap_now:
                worst[impact.product_id] = impact

    return Briefing(
        date=today,
        today_orders=today_orders,
        today_status=dict(status),
        tomorrow_booked=dict(booked),
        inventory=inventory,
        low_stock=low_stock,
        incoming=incoming,
        risks=list(worst.values()),
    )

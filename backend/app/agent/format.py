"""Human-friendly formatting for tool summaries and keyless replies.

Numbers are always computed by domain code; these helpers only phrase them.
"""
from __future__ import annotations

from datetime import date, datetime

from decimal import Decimal

from ..business_data.base import BusinessRepository
from ..domain.units import format_quantity


def grams(value: int) -> str:
    """1200 -> '1.2 kg', 400 -> '400 g'."""
    return format_quantity(None, value, "g")


def qty(repo: BusinessRepository, ingredient_id: str, amount: int | Decimal) -> str:
    """An amount in the item's base unit, phrased for people: '2.4 kg', '8 litres', '140 eggs'."""
    return format_quantity(repo.get_ingredient(ingredient_id), amount)


def stock_phrase(repo: BusinessRepository, item) -> str:
    """'butter 2.4 kg', 'milk 8 litres', '140 eggs' (a count already names the item)."""
    amount = format_quantity(item, item.on_hand)
    return amount if item.base_unit == "piece" else f"{item.name.split(' (')[0].lower()} {amount}"


def clock_time(value: datetime) -> str:
    """18:00 -> '6:00 PM'."""
    return value.strftime("%I:%M %p").lstrip("0")


def day_name(target: date, today: date) -> str:
    delta = (target - today).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    return target.strftime("%A, %d %b")


def product_name(repo: BusinessRepository, product_id: str, plural: bool = False) -> str:
    product = repo.get_product(product_id)
    name = (product.name if product else product_id).lower()
    short = {"vanilla butter cupcake": "cupcake", "butter cookie": "cookie", "chocolate cake (1 kg)": "chocolate cake"}
    name = short.get(name, name)
    return name + "s" if plural and not name.endswith("s") else name


def ingredient_name(repo: BusinessRepository, ingredient_id: str) -> str:
    ingredient = repo.get_ingredient(ingredient_id)
    return ingredient.name.lower() if ingredient else ingredient_id


def counted(repo: BusinessRepository, product_id: str, units: int) -> str:
    return f"{units} {product_name(repo, product_id, plural=units != 1)}"


def join_list(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]

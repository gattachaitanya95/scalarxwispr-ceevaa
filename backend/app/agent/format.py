"""Human-friendly formatting for tool summaries and keyless replies.

Numbers are always computed by domain code; these helpers only phrase them.
"""
from __future__ import annotations

from datetime import date, datetime

from ..business_data.base import BusinessRepository


def grams(value: int) -> str:
    """1200 -> '1.2 kg', 400 -> '400 g'."""
    if abs(value) >= 1000:
        kg = value / 1000
        return f"{kg:g} kg"
    return f"{value} g"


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
    short = {"vanilla butter cupcake": "cupcake", "butter cookie": "cookie", "celebration cake (1 kg)": "cake"}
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

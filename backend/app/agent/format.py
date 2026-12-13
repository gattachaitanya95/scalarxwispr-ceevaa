"""Human-friendly formatting for tool summaries and keyless replies.

Numbers are always computed by domain code; these helpers only phrase them.
"""
from __future__ import annotations

import re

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


def due_phrase(day: date, hhmm: str | None, today: date) -> str:
    """'9:00 AM tomorrow', 'tomorrow' (no time), or 'Thursday, 10 Dec at 9:00 AM'. Always 12-hour with AM/PM, the
    form the reply-language guide turns into the owner's own words (a bare '09:00' left the model guessing)."""
    words = day_name(day, today)
    if not hhmm:
        return words
    try:
        hour, minute = (int(x) for x in str(hhmm).split(":")[:2])
        clock = clock_time(datetime(2000, 1, 1, hour, minute))
    except (TypeError, ValueError):
        return f"{words} at {hhmm}"
    return f"{clock} {words}" if words in ("today", "tomorrow") else f"{words} at {clock}"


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


SHORT_NAMES = {"vanilla butter cupcake": "cupcake", "butter cookie": "cookie"}


def product_name(repo: BusinessRepository, product_id: str, plural: bool = False) -> str:
    """'red velvet cake' for "Red Velvet Cake (1 kg)": the size in brackets is dropped. The two long story names
    are shortened ("cupcake", "cookie") only while no other product shares that word."""
    product = repo.get_product(product_id)
    name = re.sub(r"\s*\(.*?\)", "", (product.name if product else product_id)).strip().lower()
    short = SHORT_NAMES.get(name)
    if short and not any(short in p.name.lower() for p in repo.list_products() if p.id != product_id):
        name = short
    if not plural or name.endswith("s"):
        return name
    return name[:-4] + "loaves" if name.endswith("loaf") else name + "s"


def ingredient_name(repo: BusinessRepository, ingredient_id: str) -> str:
    ingredient = repo.get_ingredient(ingredient_id)
    return ingredient.name.lower() if ingredient else ingredient_id


def counted(repo: BusinessRepository, product_id: str, units: int) -> str:
    return f"{units} {product_name(repo, product_id, plural=units != 1)}"


def join_list(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]

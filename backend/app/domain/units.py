"""Quantities with dimensions: normalise what the owner says into an item's base unit, and back.

Every inventory item declares a dimension (mass, volume or count) and a base unit (g, ml, piece).
Conversions only happen within a dimension; packaging units ("tray", "pack") need an
owner-approved `item_packs` row. Nothing is ever guessed: an unknown pack asks the owner,
and a mass is never converted into a count of eggs.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ..business_data.base import BusinessDataError, BusinessRepository, NeedsClarification
from ..business_data.models import InventoryItem

# unit word -> (dimension, factor to base unit)
UNITS: dict[str, tuple[str, int]] = {
    "g": ("mass", 1), "gm": ("mass", 1), "gms": ("mass", 1), "gram": ("mass", 1), "grams": ("mass", 1),
    "gramme": ("mass", 1), "kg": ("mass", 1000), "kgs": ("mass", 1000), "kilo": ("mass", 1000),
    "kilos": ("mass", 1000), "kilogram": ("mass", 1000), "kilograms": ("mass", 1000),
    "ml": ("volume", 1), "millilitre": ("volume", 1), "milliliter": ("volume", 1), "millilitres": ("volume", 1),
    "l": ("volume", 1000), "litre": ("volume", 1000), "liter": ("volume", 1000), "litres": ("volume", 1000),
    "liters": ("volume", 1000), "ltr": ("volume", 1000),
    "piece": ("count", 1), "pieces": ("count", 1), "pc": ("count", 1), "pcs": ("count", 1), "nos": ("count", 1),
    "unit": ("count", 1), "units": ("count", 1),
}
BASE_UNIT = {"mass": "g", "volume": "ml", "count": "piece"}
MAX_SINGLE_ENTRY = {"mass": 100_000, "volume": 100_000, "count": 10_000}  # sanity caps for one entry


def _decimal(value: Decimal | float | int | str) -> Decimal:
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation as exc:
        raise BusinessDataError(f"'{value}' is not a number") from exc


def unit_dimension(unit: str) -> str | None:
    entry = UNITS.get(unit.strip().lower())
    return entry[0] if entry else None


def normalize_quantity(
    repo: BusinessRepository, item: InventoryItem, quantity: Decimal | float | int | str, unit: str | None
) -> int:
    """Owner quantity -> integer amount in the item's base unit.

    Raises BusinessDataError for a dimension mismatch or bad value, NeedsClarification for an
    unknown packaging unit (the owner must say how many base units it holds).
    """
    value = _decimal(quantity)
    if value <= 0:
        raise BusinessDataError("Quantity must be positive")
    word = (unit or item.base_unit).strip().lower()
    item_words = {item.id, item.id.rstrip("s"), item.name.lower(), item.name.lower().rstrip("s")}
    if item.dimension == "count" and word in item_words:
        word = "piece"  # "100 eggs" counts eggs
    if word in UNITS:
        dimension, factor = UNITS[word]
        if dimension != item.dimension:
            raise BusinessDataError(
                f"{item.name} is measured by {item.dimension} ({item.base_unit}); '{unit}' is a {dimension} unit. "
                f"Ask the owner for the amount in {item.base_unit}."
            )
    else:
        pack = repo.get_pack(item.id, word)
        if pack is None:
            raise NeedsClarification(
                f"How many {plural_base(item)} are in one {word.rstrip('s')} of {item.name.lower()}? "
                f"No {word.rstrip('s')} size is configured, so it cannot be converted."
            )
        factor = pack.pack_size
    amount = value * factor
    if item.dimension == "count":
        if amount != amount.to_integral_value():
            raise BusinessDataError(f"{item.name} are counted in whole pieces; {amount.normalize()} is not whole.")
        result = int(amount)
    else:
        result = int(amount.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if result <= 0:
        raise BusinessDataError("Quantity must be positive")
    if result > MAX_SINGLE_ENTRY[item.dimension]:
        raise BusinessDataError(f"{format_quantity(item, result)} looks too large for one entry; please check the unit")
    return result


def plural_base(item: InventoryItem) -> str:
    return {"g": "grams", "ml": "ml", "piece": "pieces"}[item.base_unit]


def format_quantity(item: InventoryItem | None, amount: int | Decimal, unit: str | None = None) -> str:
    """2400 g -> '2.4 kg', 400 g -> '400 g', 8000 ml -> '8 litres', 140 eggs -> '140 eggs'."""
    base = item.base_unit if item else (unit or "g")
    value = _decimal(amount)
    if base == "g":
        return f"{(value / 1000).normalize():f} kg" if abs(value) >= 1000 else f"{value.normalize():f} g"
    if base == "ml":
        if abs(value) >= 1000:
            litres = (value / 1000).normalize()
            return f"{litres:f} litre" + ("" if litres == 1 else "s")
        return f"{value.normalize():f} ml"
    noun = item.name.lower() if item else "pieces"
    if value == 1 and noun.endswith("s"):
        noun = noun[:-1]
    elif value != 1 and not noun.endswith("s"):  # "30 cake boxes", "328 cupcake liners"
        noun += "es" if noun.endswith(("x", "ch", "sh")) else "s"
    return f"{value.normalize():f} {noun}"

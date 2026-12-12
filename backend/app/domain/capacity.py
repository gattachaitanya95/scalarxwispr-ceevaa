"""Production capacity: how many units each ingredient allows, and which one binds.

Recipe quantities are exact Decimals per unit; capacity is floor(on_hand / qty_per_unit) over EVERY
requirement of the product, so any ingredient can be the limit, not just butter.
"""
from __future__ import annotations

from decimal import ROUND_FLOOR, Decimal

from pydantic import BaseModel

from ..business_data.base import BusinessDataError, BusinessRepository


class IngredientCapacity(BaseModel):
    ingredient_id: str
    stock: int  # on hand (plus any hypothetical extra), in the item's base unit
    base_unit: str
    qty_per_unit: Decimal
    units: int


class CapacityResult(BaseModel):
    product_id: str
    units: int
    binding_ingredient: str
    ingredients: list[IngredientCapacity]


def whole_units(stock: int, qty_per_unit: Decimal) -> int:
    return int((Decimal(stock) / qty_per_unit).to_integral_value(rounding=ROUND_FLOOR))


def production_capacity(
    repo: BusinessRepository,
    product_id: str,
    extra_stock: dict[str, int] | None = None,
) -> CapacityResult:
    """Minimum whole units across every recipe ingredient.

    `extra_stock` models a hypothetical (e.g. "if the pending butter arrives");
    it never changes stored inventory.
    """
    recipe = repo.get_recipe(product_id)
    if not recipe:
        raise BusinessDataError(f"No recipe for product '{product_id}'")
    extra_stock = extra_stock or {}
    lines: list[IngredientCapacity] = []
    for line in recipe:
        ingredient = repo.get_ingredient(line.ingredient_id)
        if ingredient is None:
            raise BusinessDataError(f"Recipe references unknown ingredient '{line.ingredient_id}'")
        stock = ingredient.on_hand + extra_stock.get(line.ingredient_id, 0)
        lines.append(
            IngredientCapacity(
                ingredient_id=line.ingredient_id,
                stock=stock,
                base_unit=ingredient.base_unit,
                qty_per_unit=line.qty_per_unit,
                units=whole_units(stock, line.qty_per_unit),
            )
        )
    binding = min(lines, key=lambda c: c.units)
    return CapacityResult(
        product_id=product_id,
        units=binding.units,
        binding_ingredient=binding.ingredient_id,
        ingredients=lines,
    )


def ingredient_requirements(repo: BusinessRepository, product_id: str, units: int) -> dict[str, Decimal]:
    """Exact amount of each ingredient (base unit) needed for `units` of a product."""
    if units < 0:
        raise BusinessDataError("Units must be zero or more")
    recipe = repo.get_recipe(product_id)
    if not recipe:
        raise BusinessDataError(f"No recipe for product '{product_id}'")
    return {line.ingredient_id: line.qty_per_unit * units for line in recipe}


def plain_number(value: Decimal) -> int | float:
    """Decimal -> int when whole (JSON-friendly), else float."""
    return int(value) if value == value.to_integral_value() else float(value)

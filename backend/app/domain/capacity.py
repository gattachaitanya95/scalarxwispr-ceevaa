"""Production capacity: how many units each ingredient allows, and which one binds."""
from __future__ import annotations

from pydantic import BaseModel

from ..business_data.base import BusinessDataError, BusinessRepository


class IngredientCapacity(BaseModel):
    ingredient_id: str
    stock_g: int
    grams_per_unit: int
    units: int


class CapacityResult(BaseModel):
    product_id: str
    units: int
    binding_ingredient: str
    ingredients: list[IngredientCapacity]


def production_capacity(
    repo: BusinessRepository,
    product_id: str,
    extra_stock_g: dict[str, int] | None = None,
) -> CapacityResult:
    """Minimum whole units across every recipe ingredient.

    `extra_stock_g` models a hypothetical (e.g. "if the pending butter arrives");
    it never changes stored inventory.
    """
    recipe = repo.get_recipe(product_id)
    if not recipe:
        raise BusinessDataError(f"No recipe for product '{product_id}'")
    extra_stock_g = extra_stock_g or {}
    lines: list[IngredientCapacity] = []
    for line in recipe:
        ingredient = repo.get_ingredient(line.ingredient_id)
        if ingredient is None:
            raise BusinessDataError(f"Recipe references unknown ingredient '{line.ingredient_id}'")
        stock = ingredient.stock_g + extra_stock_g.get(line.ingredient_id, 0)
        lines.append(
            IngredientCapacity(
                ingredient_id=line.ingredient_id,
                stock_g=stock,
                grams_per_unit=line.grams_per_unit,
                units=stock // line.grams_per_unit,
            )
        )
    binding = min(lines, key=lambda c: c.units)
    return CapacityResult(
        product_id=product_id,
        units=binding.units,
        binding_ingredient=binding.ingredient_id,
        ingredients=lines,
    )


def ingredient_requirements(repo: BusinessRepository, product_id: str, units: int) -> dict[str, int]:
    """Grams of each ingredient needed for `units` of a product."""
    if units < 0:
        raise BusinessDataError("Units must be zero or more")
    recipe = repo.get_recipe(product_id)
    if not recipe:
        raise BusinessDataError(f"No recipe for product '{product_id}'")
    return {line.ingredient_id: line.grams_per_unit * units for line in recipe}

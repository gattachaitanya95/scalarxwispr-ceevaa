"""Validated inventory consumption (the only write path for using up stock)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from ..business_data.base import BusinessDataError, BusinessRepository

MAX_SINGLE_CONSUMPTION_G = 100_000  # sanity cap: 100 kg in one entry is almost certainly a unit mistake


class ConsumptionResult(BaseModel):
    ingredient_id: str
    consumed_g: int
    stock_before_g: int
    stock_after_g: int
    applied: bool
    movement_id: int


def record_consumption(
    repo: BusinessRepository,
    ingredient_id: str,
    grams: int,
    reason: str,
    reference: str | None,
    idempotency_key: str,
    at: datetime,
) -> ConsumptionResult:
    if grams <= 0:
        raise BusinessDataError("Consumption must be a positive number of grams")
    if grams > MAX_SINGLE_CONSUMPTION_G:
        raise BusinessDataError(f"{grams} g looks too large for one entry; please check the unit")
    result = repo.apply_movement(ingredient_id, -grams, reason, reference, idempotency_key, at)
    after = result.movement.stock_after_g
    return ConsumptionResult(
        ingredient_id=ingredient_id,
        consumed_g=-result.movement.delta_g,
        stock_before_g=after - result.movement.delta_g,
        stock_after_g=after,
        applied=result.applied,
        movement_id=result.movement.id,
    )

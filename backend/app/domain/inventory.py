"""Validated inventory consumption (the only write path for using up stock)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from ..business_data.base import BusinessDataError, BusinessRepository

MAX_SINGLE_CONSUMPTION = 100_000  # sanity cap in base units: 100 kg / 100 L in one entry is a unit mistake


class ConsumptionResult(BaseModel):
    ingredient_id: str
    consumed: int  # base unit of the item
    stock_before: int
    stock_after: int
    applied: bool
    movement_id: int


def record_consumption(
    repo: BusinessRepository,
    ingredient_id: str,
    amount: int,
    reason: str,
    reference: str | None,
    idempotency_key: str,
    at: datetime,
) -> ConsumptionResult:
    if amount <= 0:
        raise BusinessDataError("Consumption must be a positive amount")
    if amount > MAX_SINGLE_CONSUMPTION:
        raise BusinessDataError(f"{amount} looks too large for one entry; please check the unit")
    result = repo.apply_movement(ingredient_id, -amount, reason, reference, idempotency_key, at)
    after = result.movement.stock_after
    return ConsumptionResult(
        ingredient_id=ingredient_id,
        consumed=-result.movement.delta,
        stock_before=after - result.movement.delta,
        stock_after=after,
        applied=result.applied,
        movement_id=result.movement.id,
    )

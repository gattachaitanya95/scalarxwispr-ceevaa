"""Logical business entities shared by every repository backend (SQLite, Google Sheets)."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class Product(BaseModel):
    id: str
    name: str
    unit: str
    active: bool = True


class Ingredient(BaseModel):
    id: str
    name: str
    stock_g: int = Field(ge=0)
    reorder_level_g: int = 0
    updated_at: datetime


class RecipeLine(BaseModel):
    product_id: str
    ingredient_id: str
    grams_per_unit: int = Field(gt=0)


class Order(BaseModel):
    id: str
    customer: str
    product_id: str
    quantity: int = Field(gt=0)
    order_date: date
    fulfilment_date: date
    channel: str
    status: str  # confirmed | fulfilled | cancelled


class Purchase(BaseModel):
    id: str
    supplier_id: str
    supplier_name: str
    ingredient_id: str
    ordered_g: int = Field(gt=0)
    received_g: int = Field(ge=0)
    expected_at: datetime
    status: str  # pending | partial | received | cancelled

    @property
    def outstanding_g(self) -> int:
        if self.status == "cancelled":
            return 0
        return max(0, self.ordered_g - self.received_g)


class SalesRecord(BaseModel):
    date: date
    product_id: str
    quantity: int = Field(ge=0)


class InventoryMovement(BaseModel):
    id: int
    ingredient_id: str
    delta_g: int
    reason: str
    reference: str | None
    created_at: datetime
    idempotency_key: str
    stock_after_g: int


class MovementResult(BaseModel):
    movement: InventoryMovement
    applied: bool  # False when the idempotency key was already used (no-op replay)

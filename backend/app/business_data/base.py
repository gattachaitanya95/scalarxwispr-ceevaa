"""BusinessRepository: the only way domain logic and tools touch business records.

Calculations never know whether data came from local SQLite or Google Sheets.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Protocol

from .models import (
    Ingredient,
    InventoryMovement,
    MovementResult,
    Order,
    Product,
    Purchase,
    RecipeLine,
    SalesRecord,
)


class BusinessDataError(ValueError):
    """Validation failure the caller can explain to the owner (unknown item, negative stock...)."""


class BusinessRepository(Protocol):
    name: str

    def get_product(self, product_id: str) -> Product | None: ...
    def list_products(self) -> list[Product]: ...
    def get_ingredient(self, ingredient_id: str) -> Ingredient | None: ...
    def list_ingredients(self) -> list[Ingredient]: ...
    def get_recipe(self, product_id: str) -> list[RecipeLine]: ...
    def products_using(self, ingredient_id: str) -> list[str]: ...
    def list_orders(self, fulfilment_date: date | None = None, status: str | None = None) -> list[Order]: ...
    def list_sales(self, product_id: str, before: date) -> list[SalesRecord]: ...
    def list_purchases(self, ingredient_id: str | None = None, open_only: bool = False) -> list[Purchase]: ...
    def get_purchase(self, purchase_id: str) -> Purchase | None: ...
    def record_receipt(
        self, purchase_id: str, received_g: int, at: datetime, idempotency_key: str | None = None
    ) -> Purchase: ...
    def apply_movement(
        self,
        ingredient_id: str,
        delta_g: int,
        reason: str,
        reference: str | None,
        idempotency_key: str,
        at: datetime,
    ) -> MovementResult: ...
    def list_movements(self, ingredient_id: str | None = None) -> list[InventoryMovement]: ...

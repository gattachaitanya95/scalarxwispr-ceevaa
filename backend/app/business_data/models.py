"""Canonical business entities shared by every repository backend.

Stock quantities are integers in the item's base unit (g, ml or piece); recipe requirements
are exact Decimals per produced unit (0.5 egg per cupcake). Field names follow the canonical
model, not any source file's column names; "ingredient" is the bakery profile's word for an
inventory item and is kept in ids (`ingredient_id`) and tool arguments.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

Dimension = Literal["mass", "volume", "count"]
BaseUnit = Literal["g", "ml", "piece"]


class Product(BaseModel):
    id: str
    name: str
    unit: str
    price: Decimal | None = None  # rupees per unit; None = not configured
    active: bool = True


class InventoryItem(BaseModel):
    id: str
    name: str
    dimension: Dimension
    base_unit: BaseUnit
    on_hand: int = Field(ge=0)
    reorder_level: int = 0
    updated_at: datetime


Ingredient = InventoryItem  # bakery profile name


class ProductRequirement(BaseModel):
    product_id: str
    ingredient_id: str
    qty_per_unit: Decimal = Field(gt=0)
    recipe_version: int = 1


RecipeLine = ProductRequirement  # bakery profile name


class ItemPack(BaseModel):
    ingredient_id: str
    pack_name: str
    pack_size: int = Field(gt=0)


class EntityAlias(BaseModel):
    entity_type: str  # item | product | supplier | customer
    alias: str
    entity_id: str
    source: str = "seed"
    approved_at: datetime | None = None


class Customer(BaseModel):
    id: str
    name: str
    phone: str | None = None
    preferred_contact: str | None = None
    source: str = "seed"


class Supplier(BaseModel):
    id: str
    name: str
    phone: str | None = None
    default_terms: str | None = None


class SupplierItem(BaseModel):
    supplier_id: str
    ingredient_id: str
    pack_size: int = Field(gt=0)  # in the item's base unit
    price_per_pack: Decimal | None = None  # None = price unknown


class Order(BaseModel):
    """One order line with its order's header: the view demand calculations read."""
    id: str  # sales order id
    customer: str
    product_id: str
    quantity: int = Field(gt=0)
    order_date: date
    fulfilment_date: date
    channel: str
    status: str  # confirmed | ready | fulfilled | cancelled
    line_no: int = 1
    customer_id: str | None = None
    fulfilment_time: str | None = None
    unit_price: Decimal | None = None


class OrderLine(BaseModel):
    line_no: int
    product_id: str
    quantity: int = Field(gt=0)
    unit_price: Decimal | None = None  # snapshot at order time

    @property
    def total(self) -> Decimal | None:
        return None if self.unit_price is None else self.unit_price * self.quantity


class SalesOrder(BaseModel):
    id: str
    customer_id: str | None
    customer_name: str
    order_date: date
    fulfilment_date: date
    fulfilment_time: str | None = None
    channel: str
    status: str  # confirmed | ready | fulfilled | cancelled
    notes: str | None = None
    source_document_id: str | None = None
    lines: list[OrderLine]


class Purchase(BaseModel):
    """One purchase-order line with its order's header: the view stock and risk calculations read."""
    id: str  # purchase order id
    line_no: int = 1
    supplier_id: str
    supplier_name: str
    ingredient_id: str
    ordered_g: int = Field(gt=0)  # in the item's base unit (name kept for the existing callers)
    received_g: int = Field(ge=0)
    expected_at: datetime
    status: str  # pending | partial | received | cancelled  (per line)
    pack_size: int | None = None
    price_per_pack: Decimal | None = None

    @property
    def outstanding_g(self) -> int:
        if self.status == "cancelled":
            return 0
        return max(0, self.ordered_g - self.received_g)


class PurchaseOrderLine(BaseModel):
    line_no: int
    item_id: str
    ordered_qty: int = Field(gt=0)  # base unit
    received_qty: int = Field(default=0, ge=0)
    pack_size: int | None = None
    price_per_pack: Decimal | None = None  # None = price unknown

    @property
    def packs(self) -> int | None:
        return self.ordered_qty // self.pack_size if self.pack_size else None

    @property
    def total(self) -> Decimal | None:
        if self.price_per_pack is None or not self.pack_size:
            return None
        return self.price_per_pack * self.ordered_qty / self.pack_size


class GoodsReceipt(BaseModel):
    id: int
    po_id: str
    line_no: int
    quantity: int
    received_at: datetime
    idempotency_key: str


class PurchaseOrder(BaseModel):
    id: str
    supplier_id: str
    supplier_name: str
    order_date: date
    expected_at: datetime
    status: str  # open | partial | received | cancelled
    terms: str | None = None
    notes: str | None = None
    source_action_id: str | None = None
    lines: list[PurchaseOrderLine]
    receipts: list[GoodsReceipt] = []

    @property
    def total(self) -> Decimal | None:
        totals = [line.total for line in self.lines]
        return None if any(t is None for t in totals) else sum(totals, Decimal(0))


class InvoiceLine(BaseModel):
    line_no: int
    product_id: str
    description: str
    quantity: int = Field(gt=0)
    unit_price: Decimal
    amount: Decimal


class Invoice(BaseModel):
    id: str
    sales_order_id: str
    customer_id: str | None = None
    customer_name: str
    invoice_date: date
    status: str  # draft | void
    subtotal: Decimal
    tax_note: str
    source_action_id: str | None = None
    lines: list[InvoiceLine]


class SalesRecord(BaseModel):
    date: date
    product_id: str
    quantity: int = Field(ge=0)
    source: str = "seed"


class InventoryMovement(BaseModel):
    id: int
    ingredient_id: str
    delta: int  # signed, in the item's base unit
    reason: str
    reference: str | None
    created_at: datetime
    idempotency_key: str
    stock_after: int


class MovementResult(BaseModel):
    movement: InventoryMovement
    applied: bool  # False when the idempotency key was already used (no-op replay)

"""Keyless business repository backed by the CSV-seeded SQLite database."""
from __future__ import annotations

from datetime import date, datetime

from ..storage.db import Database
from .base import BusinessDataError
from .models import (
    Customer,
    EntityAlias,
    Ingredient,
    InventoryMovement,
    ItemPack,
    MovementResult,
    Order,
    Product,
    Purchase,
    RecipeLine,
    SalesRecord,
    Supplier,
    SupplierItem,
)

OPEN_PURCHASE_STATUSES = ("pending", "partial")


class LocalSqliteRepository:
    name = "local"

    def __init__(self, db: Database):
        self.db = db

    # ---- reads -------------------------------------------------------------
    def get_product(self, product_id: str) -> Product | None:
        row = self.db.one("SELECT * FROM products WHERE id = ?", (product_id,))
        return Product(**dict(row)) if row else None

    def list_products(self) -> list[Product]:
        return [Product(**dict(r)) for r in self.db.query("SELECT * FROM products ORDER BY id")]

    def get_ingredient(self, ingredient_id: str) -> Ingredient | None:
        row = self.db.one("SELECT * FROM inventory_items WHERE id = ?", (ingredient_id,))
        return Ingredient(**dict(row)) if row else None

    def list_ingredients(self) -> list[Ingredient]:
        return [Ingredient(**dict(r)) for r in self.db.query("SELECT * FROM inventory_items ORDER BY rowid")]

    def get_recipe(self, product_id: str) -> list[RecipeLine]:
        rows = self.db.query(
            "SELECT * FROM product_requirements WHERE product_id = ? ORDER BY ingredient_id", (product_id,)
        )
        return [RecipeLine(**dict(r)) for r in rows]

    def products_using(self, ingredient_id: str) -> list[str]:
        rows = self.db.query(
            "SELECT product_id FROM product_requirements WHERE ingredient_id = ? ORDER BY product_id",
            (ingredient_id,),
        )
        return [r["product_id"] for r in rows]

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.db.one("SELECT value FROM settings WHERE key = ?", (key,))
        return row["value"] if row else default

    def settings(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.db.query("SELECT key, value FROM settings")}

    def get_pack(self, ingredient_id: str, pack_name: str) -> ItemPack | None:
        name = pack_name.strip().lower()
        row = self.db.one(
            "SELECT * FROM item_packs WHERE ingredient_id = ? AND pack_name IN (?, ?)",
            (ingredient_id, name, name.rstrip("s")),
        )
        return ItemPack(**dict(row)) if row else None

    def resolve_alias(self, entity_type: str, name: str) -> str | None:
        row = self.db.one(
            "SELECT entity_id FROM entity_aliases WHERE entity_type = ? AND alias = ?",
            (entity_type, name.strip().lower()),
        )
        return row["entity_id"] if row else None

    def list_aliases(self, entity_type: str | None = None) -> list[EntityAlias]:
        if entity_type:
            rows = self.db.query("SELECT * FROM entity_aliases WHERE entity_type = ? ORDER BY alias", (entity_type,))
        else:
            rows = self.db.query("SELECT * FROM entity_aliases ORDER BY entity_type, alias")
        return [EntityAlias(**dict(r)) for r in rows]

    def list_customers(self) -> list[Customer]:
        return [Customer(**dict(r)) for r in self.db.query("SELECT * FROM customers ORDER BY name")]

    def list_suppliers(self) -> list[Supplier]:
        return [Supplier(**dict(r)) for r in self.db.query("SELECT * FROM suppliers ORDER BY name")]

    def list_supplier_items(self, ingredient_id: str | None = None) -> list[SupplierItem]:
        if ingredient_id:
            rows = self.db.query(
                "SELECT * FROM supplier_items WHERE ingredient_id = ? ORDER BY supplier_id", (ingredient_id,)
            )
        else:
            rows = self.db.query("SELECT * FROM supplier_items ORDER BY supplier_id, ingredient_id")
        return [SupplierItem(**dict(r)) for r in rows]

    def list_orders(self, fulfilment_date: date | None = None, status: str | None = None) -> list[Order]:
        sql, params = "SELECT * FROM orders WHERE 1=1", []
        if fulfilment_date:
            sql += " AND fulfilment_date = ?"
            params.append(fulfilment_date.isoformat())
        if status:
            sql += " AND status = ?"
            params.append(status)
        return [Order(**dict(r)) for r in self.db.query(sql + " ORDER BY id", tuple(params))]

    def list_sales(self, product_id: str, before: date) -> list[SalesRecord]:
        rows = self.db.query(
            "SELECT * FROM sales_history WHERE product_id = ? AND date < ? ORDER BY date DESC",
            (product_id, before.isoformat()),
        )
        return [SalesRecord(**dict(r)) for r in rows]

    def list_purchases(self, ingredient_id: str | None = None, open_only: bool = False) -> list[Purchase]:
        sql, params = "SELECT * FROM purchases WHERE 1=1", []
        if ingredient_id:
            sql += " AND ingredient_id = ?"
            params.append(ingredient_id)
        if open_only:
            sql += f" AND status IN ({', '.join('?' for _ in OPEN_PURCHASE_STATUSES)})"
            params.extend(OPEN_PURCHASE_STATUSES)
        rows = self.db.query(sql + " ORDER BY expected_at", tuple(params))
        return [Purchase(**dict(r)) for r in rows]

    def get_purchase(self, purchase_id: str) -> Purchase | None:
        row = self.db.one("SELECT * FROM purchases WHERE id = ?", (purchase_id,))
        return Purchase(**dict(row)) if row else None

    def list_movements(self, ingredient_id: str | None = None) -> list[InventoryMovement]:
        if ingredient_id:
            rows = self.db.query(
                "SELECT * FROM inventory_movements WHERE ingredient_id = ? ORDER BY id",
                (ingredient_id,),
            )
        else:
            rows = self.db.query("SELECT * FROM inventory_movements ORDER BY id")
        return [InventoryMovement(**dict(r)) for r in rows]

    # ---- writes ------------------------------------------------------------
    def apply_movement(
        self,
        ingredient_id: str,
        delta: int,
        reason: str,
        reference: str | None,
        idempotency_key: str,
        at: datetime,
    ) -> MovementResult:
        """Append a movement and update stock atomically. Replaying a key is a no-op."""
        if not idempotency_key:
            raise BusinessDataError("idempotency_key is required for stock changes")
        if delta == 0:
            raise BusinessDataError("A stock movement must change the quantity")
        with self.db.transaction():
            return self._insert_movement(ingredient_id, delta, reason, reference, idempotency_key, at)

    def _insert_movement(
        self,
        ingredient_id: str,
        delta: int,
        reason: str,
        reference: str | None,
        idempotency_key: str,
        at: datetime,
    ) -> MovementResult:
        """Caller must hold a transaction."""
        conn = self.db.conn
        existing = conn.execute(
            "SELECT * FROM inventory_movements WHERE idempotency_key = ?", (idempotency_key,)
        ).fetchone()
        if existing:
            return MovementResult(movement=InventoryMovement(**dict(existing)), applied=False)
        row = conn.execute(
            "SELECT on_hand, base_unit FROM inventory_items WHERE id = ?", (ingredient_id,)
        ).fetchone()
        if row is None:
            raise BusinessDataError(f"Unknown ingredient '{ingredient_id}'")
        new_stock = row["on_hand"] + delta
        if new_stock < 0:
            unit = row["base_unit"]
            raise BusinessDataError(
                f"Cannot remove {-delta} {unit} of {ingredient_id}: only {row['on_hand']} {unit} in stock"
            )
        conn.execute(
            "UPDATE inventory_items SET on_hand = ?, updated_at = ? WHERE id = ?",
            (new_stock, at.isoformat(), ingredient_id),
        )
        cur = conn.execute(
            "INSERT INTO inventory_movements "
            "(ingredient_id, delta, reason, reference, created_at, idempotency_key, stock_after) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ingredient_id, delta, reason, reference, at.isoformat(), idempotency_key, new_stock),
        )
        saved = conn.execute(
            "SELECT * FROM inventory_movements WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return MovementResult(movement=InventoryMovement(**dict(saved)), applied=True)

    def record_receipt(
        self, purchase_id: str, received_g: int, at: datetime, idempotency_key: str | None = None
    ) -> Purchase:
        """Record goods received; received stock becomes available inventory immediately.

        Stock movement and purchase update happen in one transaction; replaying the
        same idempotency key returns the purchase unchanged.
        """
        with self.db.transaction():
            purchase = self.get_purchase(purchase_id)
            if purchase is None:
                raise BusinessDataError(f"Unknown purchase '{purchase_id}'")
            if idempotency_key and self.db.one(
                "SELECT 1 FROM inventory_movements WHERE idempotency_key = ?", (idempotency_key,)
            ):
                return purchase
            if received_g <= 0 or received_g > purchase.outstanding_g:
                raise BusinessDataError(
                    f"Receipt must be between 1 and {purchase.outstanding_g} for {purchase_id}"
                )
            total = purchase.received_g + received_g
            status = "received" if total >= purchase.ordered_g else "partial"
            self.db.execute(
                "UPDATE purchases SET received_g = ?, status = ? WHERE id = ?",
                (total, status, purchase_id),
            )
            self._insert_movement(
                purchase.ingredient_id,
                received_g,
                "purchase_receipt",
                purchase_id,
                idempotency_key or f"receipt:{purchase_id}:{total}",
                at,
            )
        updated = self.get_purchase(purchase_id)
        assert updated is not None
        return updated

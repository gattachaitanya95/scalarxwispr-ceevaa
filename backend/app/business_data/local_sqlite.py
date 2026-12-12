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
    OrderLine,
    Product,
    Purchase,
    RecipeLine,
    SalesOrder,
    SalesRecord,
    Supplier,
    SupplierItem,
)

OPEN_PURCHASE_STATUSES = ("pending", "partial")
# Orders in the order they fall due (untimed last), then by id.
ORDER_BY_DUE = " ORDER BY o.fulfilment_date, o.fulfilment_time IS NULL, o.fulfilment_time, o.id"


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
        sql = ("SELECT o.id, o.customer_name AS customer, o.customer_id, l.product_id, l.quantity, l.line_no, "
               "l.unit_price, o.order_date, o.fulfilment_date, o.fulfilment_time, o.channel, o.status "
               "FROM sales_orders o JOIN order_lines l ON l.order_id = o.id WHERE 1=1")
        params: list = []
        if fulfilment_date:
            sql += " AND o.fulfilment_date = ?"
            params.append(fulfilment_date.isoformat())
        if status:
            sql += " AND o.status = ?"
            params.append(status)
        return [Order(**dict(r)) for r in self.db.query(sql + ORDER_BY_DUE + ", l.line_no", tuple(params))]

    def get_sales_order(self, order_id: str) -> SalesOrder | None:
        row = self.db.one("SELECT * FROM sales_orders WHERE id = ?", (order_id,))
        if row is None:
            return None
        lines = self.db.query("SELECT * FROM order_lines WHERE order_id = ? ORDER BY line_no", (order_id,))
        header = {k: row[k] for k in row.keys() if k not in ("created_at", "updated_at")}
        return SalesOrder(**header, lines=[OrderLine(**{k: r[k] for k in r.keys() if k != "order_id"}) for r in lines])

    def list_sales_orders(
        self, fulfilment_date: date | None = None, status: str | None = None, customer_id: str | None = None
    ) -> list[SalesOrder]:
        sql, params = "SELECT id FROM sales_orders WHERE 1=1", []
        for column, value in (("fulfilment_date", fulfilment_date and fulfilment_date.isoformat()),
                              ("status", status), ("customer_id", customer_id)):
            if value:
                sql += f" AND {column} = ?"
                params.append(value)
        rows = self.db.query(sql + ORDER_BY_DUE.replace("o.", ""), tuple(params))
        return [o for r in rows if (o := self.get_sales_order(r["id"])) is not None]

    def find_customer(self, name: str) -> Customer | None:
        key = name.strip().lower()
        customer_id = self.resolve_alias("customer", key)
        row = (self.db.one("SELECT * FROM customers WHERE id = ?", (customer_id,)) if customer_id else
               self.db.one("SELECT * FROM customers WHERE lower(name) = ? OR lower(id) = ?", (key, key)))
        return Customer(**dict(row)) if row else None

    def next_order_id(self, customer_name: str) -> str:
        """SO-SUN-001: three letters of the customer's first word, numbered per prefix."""
        letters = "".join(ch for ch in customer_name.split()[0] if ch.isalpha()).upper()[:3] or "ORD"
        prefix = f"SO-{letters}-"
        rows = self.db.query("SELECT id FROM sales_orders WHERE id LIKE ?", (prefix + "%",))
        used = [int(r["id"][len(prefix):]) for r in rows if r["id"][len(prefix):].isdigit()]
        return f"{prefix}{max(used, default=0) + 1:03d}"

    def create_sales_order(self, order: SalesOrder, now: datetime) -> SalesOrder:
        if not order.lines:
            raise BusinessDataError("An order needs at least one line")
        with self.db.transaction() as conn:
            if conn.execute("SELECT 1 FROM sales_orders WHERE id = ?", (order.id,)).fetchone():
                raise BusinessDataError(f"Order {order.id} already exists")
            if order.customer_id and not conn.execute(
                    "SELECT 1 FROM customers WHERE id = ?", (order.customer_id,)).fetchone():
                conn.execute("INSERT INTO customers (id, name) VALUES (?, ?)", (order.customer_id, order.customer_name))
            stamp = now.isoformat()
            conn.execute(
                "INSERT INTO sales_orders (id, customer_id, customer_name, order_date, fulfilment_date, fulfilment_time, "
                "channel, status, notes, source_document_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (order.id, order.customer_id, order.customer_name, order.order_date.isoformat(),
                 order.fulfilment_date.isoformat(), order.fulfilment_time, order.channel, order.status, order.notes,
                 order.source_document_id, stamp, stamp),
            )
            self._insert_lines(conn, order.id, order.lines)
        return self.get_sales_order(order.id)  # type: ignore[return-value]

    def update_sales_order(
        self, order_id: str, now: datetime, lines: list[OrderLine] | None = None,
        fulfilment_date: date | None = None, fulfilment_time: str | None = None, status: str | None = None,
    ) -> SalesOrder:
        with self.db.transaction() as conn:
            if not conn.execute("SELECT 1 FROM sales_orders WHERE id = ?", (order_id,)).fetchone():
                raise BusinessDataError(f"Unknown order '{order_id}'")
            sets, params = ["updated_at = ?"], [now.isoformat()]
            for column, value in (("fulfilment_date", fulfilment_date and fulfilment_date.isoformat()),
                                  ("fulfilment_time", fulfilment_time), ("status", status)):
                if value is not None:
                    sets.append(f"{column} = ?")
                    params.append(value)
            conn.execute(f"UPDATE sales_orders SET {', '.join(sets)} WHERE id = ?", (*params, order_id))
            if lines is not None:
                conn.execute("DELETE FROM order_lines WHERE order_id = ?", (order_id,))
                self._insert_lines(conn, order_id, lines)
        return self.get_sales_order(order_id)  # type: ignore[return-value]

    @staticmethod
    def _insert_lines(conn, order_id: str, lines: list[OrderLine]) -> None:
        conn.executemany(
            "INSERT INTO order_lines (order_id, line_no, product_id, quantity, unit_price) VALUES (?,?,?,?,?)",
            [(order_id, line.line_no, line.product_id, line.quantity,
              None if line.unit_price is None else str(line.unit_price)) for line in lines],
        )

    def record_event(self, event_id: str, event_type: str, occurred_at: datetime, payload: str) -> bool:
        """Stores a business event once; False if this event id was already recorded."""
        cur = self.db.execute(
            "INSERT OR IGNORE INTO business_events (event_id, type, occurred_at, payload) VALUES (?,?,?,?)",
            (event_id, event_type, occurred_at.isoformat(), payload),
        )
        return cur.rowcount > 0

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

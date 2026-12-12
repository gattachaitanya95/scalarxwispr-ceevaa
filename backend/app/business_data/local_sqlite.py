"""Keyless business repository backed by the CSV-seeded SQLite database."""
from __future__ import annotations

from datetime import date, datetime

from ..storage.db import Database
from .base import BusinessDataError
from .models import (
    Customer,
    EntityAlias,
    GoodsReceipt,
    Ingredient,
    InventoryMovement,
    Invoice,
    InvoiceLine,
    ItemPack,
    MovementResult,
    Order,
    OrderLine,
    Product,
    Purchase,
    PurchaseOrder,
    PurchaseOrderLine,
    RecipeLine,
    SalesOrder,
    SalesRecord,
    Supplier,
    SupplierItem,
)

OPEN_PURCHASE_STATUSES = ("open", "partial")
# Purchase-order lines with their header; the line's own status is derived from what was received.
PURCHASE_LINES = """
    SELECT po.id, l.line_no, po.supplier_id, po.supplier_name, l.item_id AS ingredient_id,
           l.ordered_qty AS ordered_g, l.received_qty AS received_g, po.expected_at, l.pack_size, l.price_per_pack,
           CASE WHEN po.status = 'cancelled' THEN 'cancelled'
                WHEN l.received_qty >= l.ordered_qty THEN 'received'
                WHEN l.received_qty > 0 THEN 'partial' ELSE 'pending' END AS status
    FROM purchase_order_lines l JOIN purchase_orders po ON po.id = l.po_id WHERE 1=1"""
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
        sql, params = PURCHASE_LINES, []
        if ingredient_id:
            sql += " AND l.item_id = ?"
            params.append(ingredient_id)
        if open_only:
            sql += " AND po.status != 'cancelled' AND l.received_qty < l.ordered_qty"
        rows = self.db.query(sql + " ORDER BY po.expected_at, po.id, l.line_no", tuple(params))
        return [Purchase(**dict(r)) for r in rows]

    def get_purchase(self, purchase_id: str, line_no: int = 1) -> Purchase | None:
        row = self.db.one(PURCHASE_LINES + " AND po.id = ? AND l.line_no = ?", (purchase_id, line_no))
        return Purchase(**dict(row)) if row else None

    # ---- purchase orders ------------------------------------------------------
    def _purchase_order(self, row) -> PurchaseOrder:
        lines = self.db.query("SELECT * FROM purchase_order_lines WHERE po_id = ? ORDER BY line_no", (row["id"],))
        receipts = self.db.query("SELECT * FROM goods_receipts WHERE po_id = ? ORDER BY id", (row["id"],))
        return PurchaseOrder(**dict(row), lines=[PurchaseOrderLine(**dict(r)) for r in lines],
                             receipts=[GoodsReceipt(**dict(r)) for r in receipts])

    def get_purchase_order(self, po_id: str) -> PurchaseOrder | None:
        row = self.db.one("SELECT * FROM purchase_orders WHERE id = ?", (po_id,))
        return self._purchase_order(row) if row else None

    def list_purchase_orders(self, open_only: bool = False) -> list[PurchaseOrder]:
        sql = "SELECT * FROM purchase_orders"
        if open_only:
            sql += f" WHERE status IN ({', '.join('?' for _ in OPEN_PURCHASE_STATUSES)})"
        rows = self.db.query(sql + " ORDER BY expected_at, id", OPEN_PURCHASE_STATUSES if open_only else ())
        return [self._purchase_order(r) for r in rows]

    def next_purchase_order_id(self) -> str:
        """PO-502: one more than the highest numbered purchase order."""
        rows = self.db.query("SELECT id FROM purchase_orders WHERE id LIKE 'PO-%'")
        used = [int(r["id"][3:]) for r in rows if r["id"][3:].isdigit()]
        return f"PO-{max(used, default=0) + 1:03d}"

    def create_purchase_order(self, order: PurchaseOrder, now: datetime) -> PurchaseOrder:
        if not order.lines:
            raise BusinessDataError("A purchase order needs at least one line")
        stamp = now.isoformat()
        with self.db.transaction() as conn:
            if conn.execute("SELECT 1 FROM purchase_orders WHERE id = ?", (order.id,)).fetchone():
                raise BusinessDataError(f"Purchase order {order.id} already exists")
            conn.execute(
                "INSERT INTO purchase_orders (id, supplier_id, supplier_name, order_date, expected_at, status, terms, "
                "notes, source_action_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?)",
                (order.id, order.supplier_id, order.supplier_name, order.order_date.isoformat(),
                 order.expected_at.isoformat(), order.terms, order.notes, order.source_action_id, stamp, stamp))
            conn.executemany(
                "INSERT INTO purchase_order_lines (po_id, line_no, item_id, ordered_qty, received_qty, pack_size, "
                "price_per_pack) VALUES (?, ?, ?, ?, 0, ?, ?)",
                [(order.id, l.line_no, l.item_id, l.ordered_qty, l.pack_size,
                  None if l.price_per_pack is None else str(l.price_per_pack)) for l in order.lines])
        created = self.get_purchase_order(order.id)
        assert created is not None
        return created

    def set_purchase_expected(self, po_id: str, expected_at: datetime, now: datetime) -> None:
        """The supplier's new promised delivery time (e.g. the owner reports "kal 8:30 tak")."""
        cur = self.db.execute("UPDATE purchase_orders SET expected_at = ?, updated_at = ? WHERE id = ?",
                              (expected_at.isoformat(), now.isoformat(), po_id))
        if cur.rowcount == 0:
            raise BusinessDataError(f"Unknown purchase '{po_id}'")

    # ---- invoices ---------------------------------------------------------------
    def _invoice(self, row) -> Invoice:
        lines = self.db.query("SELECT * FROM invoice_lines WHERE invoice_id = ? ORDER BY line_no", (row["id"],))
        return Invoice(**dict(row), lines=[InvoiceLine(**dict(r)) for r in lines])

    def get_invoice(self, invoice_id: str) -> Invoice | None:
        row = self.db.one("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
        return self._invoice(row) if row else None

    def live_invoice_for_order(self, order_id: str) -> Invoice | None:
        row = self.db.one("SELECT * FROM invoices WHERE sales_order_id = ? AND status != 'void'", (order_id,))
        return self._invoice(row) if row else None

    def list_invoices(self) -> list[Invoice]:
        return [self._invoice(r) for r in self.db.query("SELECT * FROM invoices ORDER BY created_at, id")]

    def next_invoice_id(self) -> str:
        rows = self.db.query("SELECT id FROM invoices WHERE id LIKE 'INV-%'")
        used = [int(r["id"][4:]) for r in rows if r["id"][4:].isdigit()]
        return f"INV-{max(used, default=0) + 1:04d}"

    def create_invoice(self, invoice: Invoice, now: datetime) -> Invoice:
        with self.db.transaction() as conn:
            if conn.execute("SELECT 1 FROM invoices WHERE sales_order_id = ? AND status != 'void'",
                            (invoice.sales_order_id,)).fetchone():
                raise BusinessDataError(f"Order {invoice.sales_order_id} already has a live invoice")
            conn.execute(
                "INSERT INTO invoices (id, sales_order_id, customer_id, customer_name, invoice_date, status, subtotal, "
                "tax_note, source_action_id, created_at) VALUES (?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?)",
                (invoice.id, invoice.sales_order_id, invoice.customer_id, invoice.customer_name,
                 invoice.invoice_date.isoformat(), str(invoice.subtotal), invoice.tax_note, invoice.source_action_id,
                 now.isoformat()))
            conn.executemany(
                "INSERT INTO invoice_lines (invoice_id, line_no, product_id, description, quantity, unit_price, amount) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(invoice.id, l.line_no, l.product_id, l.description, l.quantity, str(l.unit_price), str(l.amount))
                 for l in invoice.lines])
        created = self.get_invoice(invoice.id)
        assert created is not None
        return created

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
        self, purchase_id: str, received_g: int, at: datetime, idempotency_key: str | None = None,
        line_no: int = 1,
    ) -> Purchase:
        """Record a verified delivery against one purchase-order line; it becomes stock immediately.

        The goods receipt, the line's received total, the order's status and the stock movement are
        written in one transaction. Replaying the same idempotency key changes nothing. A receipt can
        be partial but never more than what is still outstanding on the line.
        """
        with self.db.transaction() as conn:
            purchase = self.get_purchase(purchase_id, line_no)
            if purchase is None:
                raise BusinessDataError(f"Unknown purchase '{purchase_id}'")
            key = idempotency_key or f"receipt:{purchase_id}:{line_no}:{purchase.received_g + received_g}"
            if conn.execute("SELECT 1 FROM goods_receipts WHERE idempotency_key = ?", (key,)).fetchone():
                return purchase
            if purchase.status == "cancelled":
                raise BusinessDataError(f"{purchase_id} is cancelled")
            if received_g <= 0 or received_g > purchase.outstanding_g:
                raise BusinessDataError(
                    f"Receipt must be between 1 and {purchase.outstanding_g} for {purchase_id}"
                )
            conn.execute(
                "INSERT INTO goods_receipts (po_id, line_no, quantity, received_at, idempotency_key) VALUES (?, ?, ?, ?, ?)",
                (purchase_id, line_no, received_g, at.isoformat(), key))
            conn.execute(
                "UPDATE purchase_order_lines SET received_qty = received_qty + ? WHERE po_id = ? AND line_no = ?",
                (received_g, purchase_id, line_no))
            left = conn.execute(
                "SELECT SUM(ordered_qty - received_qty) AS left FROM purchase_order_lines WHERE po_id = ?",
                (purchase_id,)).fetchone()["left"]
            conn.execute("UPDATE purchase_orders SET status = ?, updated_at = ? WHERE id = ?",
                         ("received" if left == 0 else "partial", at.isoformat(), purchase_id))
            self._insert_movement(purchase.ingredient_id, received_g, "purchase_receipt", purchase_id, key, at)
        updated = self.get_purchase(purchase_id, line_no)
        assert updated is not None
        return updated

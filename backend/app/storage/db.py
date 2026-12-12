"""SQLite connection + schema.

In keyless mode SQLite is the business source of truth (seeded from CSV).
In every mode it also holds assistant state (movements, pending actions,
commitments, alerts, demo clock).
"""
from __future__ import annotations

import os
import sqlite3
import threading

SCHEMA_VERSION = "4"  # 2 = finale canonical model; 3 = sales orders + lines; 4 = purchase orders, receipts, invoices

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, unit TEXT NOT NULL,
    price TEXT,  -- Decimal rupees per unit; NULL = not configured
    active INTEGER NOT NULL DEFAULT 1
);
-- Every stock quantity is an integer in the item's base unit (g, ml or piece).
CREATE TABLE IF NOT EXISTS inventory_items (
    id TEXT PRIMARY KEY, name TEXT NOT NULL,
    dimension TEXT NOT NULL CHECK (dimension IN ('mass', 'volume', 'count')),
    base_unit TEXT NOT NULL CHECK (base_unit IN ('g', 'ml', 'piece')),
    on_hand INTEGER NOT NULL CHECK (on_hand >= 0),
    reorder_level INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
);
-- Quantity of an item per produced unit, as an exact Decimal string ("0.5" eggs). Missing row = UNKNOWN, never 0.
CREATE TABLE IF NOT EXISTS product_requirements (
    product_id TEXT NOT NULL REFERENCES products(id),
    ingredient_id TEXT NOT NULL REFERENCES inventory_items(id),
    qty_per_unit TEXT NOT NULL, recipe_version INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (product_id, ingredient_id)
);
-- Owner-approved packaging conversions ("tray" of eggs = 30 pieces). No row = ask, never guess.
CREATE TABLE IF NOT EXISTS item_packs (
    ingredient_id TEXT NOT NULL REFERENCES inventory_items(id), pack_name TEXT NOT NULL,
    pack_size INTEGER NOT NULL CHECK (pack_size > 0), PRIMARY KEY (ingredient_id, pack_name)
);
-- Names people use for canonical entities ("makhan" -> butter, "Lakshmi" -> lakshmi_dairy).
CREATE TABLE IF NOT EXISTS entity_aliases (
    entity_type TEXT NOT NULL, alias TEXT NOT NULL, entity_id TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'seed', approved_at TEXT,
    PRIMARY KEY (entity_type, alias)
);
CREATE TABLE IF NOT EXISTS customers (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, phone TEXT, preferred_contact TEXT, source TEXT NOT NULL DEFAULT 'seed'
);
CREATE TABLE IF NOT EXISTS suppliers (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, phone TEXT, default_terms TEXT
);
-- What a supplier sells: pack size in the item's base unit and price per pack (NULL = unknown).
CREATE TABLE IF NOT EXISTS supplier_items (
    supplier_id TEXT NOT NULL REFERENCES suppliers(id),
    ingredient_id TEXT NOT NULL REFERENCES inventory_items(id),
    pack_size INTEGER NOT NULL CHECK (pack_size > 0), price_per_pack TEXT,
    PRIMARY KEY (supplier_id, ingredient_id)
);
CREATE TABLE IF NOT EXISTS sales_orders (
    id TEXT PRIMARY KEY, customer_id TEXT REFERENCES customers(id), customer_name TEXT NOT NULL,
    order_date TEXT NOT NULL, fulfilment_date TEXT NOT NULL, fulfilment_time TEXT,
    channel TEXT NOT NULL,
    status TEXT NOT NULL,  -- confirmed | ready | fulfilled | cancelled
    notes TEXT, source_document_id TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS order_lines (
    order_id TEXT NOT NULL REFERENCES sales_orders(id), line_no INTEGER NOT NULL,
    product_id TEXT NOT NULL REFERENCES products(id), quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price TEXT,  -- price snapshot at order time; NULL = unknown
    PRIMARY KEY (order_id, line_no)
);
CREATE TABLE IF NOT EXISTS business_events (
    event_id TEXT PRIMARY KEY, type TEXT NOT NULL, occurred_at TEXT NOT NULL, payload TEXT NOT NULL
);
-- Purchasing: an order to a supplier, its lines, and each verified delivery against a line.
-- Ordered goods are never stock: only a goods receipt (with its inventory movement) adds stock.
CREATE TABLE IF NOT EXISTS purchase_orders (
    id TEXT PRIMARY KEY, supplier_id TEXT NOT NULL, supplier_name TEXT NOT NULL,
    order_date TEXT NOT NULL, expected_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'partial', 'received', 'cancelled')),
    terms TEXT, notes TEXT, source_action_id TEXT UNIQUE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS purchase_order_lines (
    po_id TEXT NOT NULL REFERENCES purchase_orders(id), line_no INTEGER NOT NULL,
    item_id TEXT NOT NULL REFERENCES inventory_items(id),
    ordered_qty INTEGER NOT NULL CHECK (ordered_qty > 0),  -- in the item's base unit
    received_qty INTEGER NOT NULL DEFAULT 0 CHECK (received_qty >= 0 AND received_qty <= ordered_qty),
    pack_size INTEGER, price_per_pack TEXT,  -- price snapshot; NULL = unknown
    PRIMARY KEY (po_id, line_no)
);
CREATE TABLE IF NOT EXISTS goods_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, po_id TEXT NOT NULL, line_no INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0), received_at TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    FOREIGN KEY (po_id, line_no) REFERENCES purchase_order_lines(po_id, line_no)
);
-- Customer invoices: drafts only (never issued, sent or taxed by guess). One live invoice per order.
CREATE TABLE IF NOT EXISTS invoices (
    id TEXT PRIMARY KEY, sales_order_id TEXT NOT NULL REFERENCES sales_orders(id),
    customer_id TEXT, customer_name TEXT NOT NULL, invoice_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'void')),
    subtotal TEXT NOT NULL, tax_note TEXT NOT NULL, source_action_id TEXT UNIQUE, created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_invoice_per_order ON invoices(sales_order_id) WHERE status != 'void';
CREATE TABLE IF NOT EXISTS invoice_lines (
    invoice_id TEXT NOT NULL REFERENCES invoices(id), line_no INTEGER NOT NULL,
    product_id TEXT NOT NULL, description TEXT NOT NULL, quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price TEXT NOT NULL, amount TEXT NOT NULL,
    PRIMARY KEY (invoice_id, line_no)
);
CREATE TABLE IF NOT EXISTS sales_history (
    date TEXT NOT NULL, product_id TEXT NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (quantity >= 0), source TEXT NOT NULL DEFAULT 'seed',
    PRIMARY KEY (date, product_id)
);
CREATE TABLE IF NOT EXISTS inventory_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ingredient_id TEXT NOT NULL REFERENCES inventory_items(id),
    delta INTEGER NOT NULL, reason TEXT NOT NULL, reference TEXT,
    created_at TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE,
    stock_after INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

-- Assistant state (SQLite in every mode) --------------------------------------
CREATE TABLE IF NOT EXISTS pending_actions (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, readback TEXT NOT NULL,
    status TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
    resolved_at TEXT, result TEXT, conversation_id TEXT
);
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY, started_at TEXT NOT NULL, last_activity_at TEXT NOT NULL,
    title TEXT, awaiting_json TEXT
);
CREATE TABLE IF NOT EXISTS commitments (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, purchase_id TEXT NOT NULL, supplier_name TEXT NOT NULL,
    ingredient_id TEXT NOT NULL, deadline TEXT NOT NULL, check_condition TEXT NOT NULL, note TEXT,
    status TEXT NOT NULL, created_at TEXT NOT NULL, resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, alert_key TEXT NOT NULL UNIQUE, commitment_id TEXT,
    severity TEXT NOT NULL, title TEXT NOT NULL, message TEXT NOT NULL, data TEXT NOT NULL,
    created_at TEXT NOT NULL, read_at TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, speaker TEXT NOT NULL,
    text TEXT NOT NULL, language TEXT, channel TEXT NOT NULL, created_at TEXT NOT NULL,
    source_refs TEXT NOT NULL DEFAULT '[]', evidence TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- Risk watch: the shortfall last alerted per (day, ingredient); alert again only when it is new or larger.
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE, filename TEXT NOT NULL, mime TEXT NOT NULL,
    path TEXT NOT NULL, status TEXT NOT NULL, provider TEXT, sample INTEGER NOT NULL DEFAULT 0,
    fallback_reason TEXT, job_id TEXT, raw TEXT, fields TEXT, error TEXT, order_id TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risk_watch (
    watch_key TEXT PRIMARY KEY, target_date TEXT NOT NULL, ingredient_id TEXT NOT NULL,
    short INTEGER NOT NULL, status TEXT NOT NULL, alert_id INTEGER, updated_at TEXT NOT NULL
);
"""

# Tables restored from CSV on reset (business data + their audit log).
BUSINESS_TABLES = (
    "business_events", "inventory_movements", "sales_history", "invoice_lines", "invoices", "goods_receipts",
    "purchase_order_lines", "purchase_orders", "order_lines", "sales_orders",
    "supplier_items", "suppliers", "customers",
    "entity_aliases", "item_packs", "product_requirements", "inventory_items", "products", "settings",
)
# Prototype (schema 1) tables, dropped when an old Docker volume is opened.
LEGACY_TABLES = ("recipes", "ingredients", "orders", "purchases")
# Assistant state cleared on demo reset (preferences survive).
ASSISTANT_TABLES = ("pending_actions", "alerts", "commitments", "messages", "conversations", "risk_watch", "documents")

# Columns added after the first release; existing Docker volumes are migrated in place.
MIGRATIONS = (("pending_actions", "conversation_id", "TEXT"), ("pending_actions", "turn_id", "TEXT"),
              ("messages", "evidence", "TEXT NOT NULL DEFAULT '[]'"))


class Database:
    """Thin thread-safe wrapper: one connection, one lock (single-instance demo app)."""

    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self._upgrade_schema()
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))

    def _upgrade_schema(self) -> None:
        """An older schema is rebuilt, not migrated: demo business data is reseeded from the CSV fixture.

        Conversations, messages and preferences are kept; business data and the assistant state that
        refers to it (pending actions, commitments, alerts) are dropped.
        """
        tables = {r["name"] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "meta" not in tables:
            return  # brand-new database
        row = self.conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if row and row["value"] == SCHEMA_VERSION:
            return
        self.conn.execute("PRAGMA foreign_keys = OFF")
        for table in (*BUSINESS_TABLES, *LEGACY_TABLES, "pending_actions", "commitments", "alerts"):
            self.conn.execute(f"DROP TABLE IF EXISTS {table}")
        self.conn.execute(
            "DELETE FROM meta WHERE key IN ('seeded', 'anchor_date', 'clock_offset_seconds', 'clock_sim_anchor')"
        )
        self.conn.execute("PRAGMA foreign_keys = ON")

    def _migrate(self) -> None:
        for table, column, sql_type in MIGRATIONS:
            columns = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")}
            if column not in columns:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute(sql, params).fetchone()

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self.lock:
            return self.conn.execute(sql, params)

    def transaction(self):
        return _Transaction(self)


class _Transaction:
    def __init__(self, db: Database):
        self.db = db

    def __enter__(self) -> sqlite3.Connection:
        self.db.lock.acquire()
        self.db.conn.execute("BEGIN IMMEDIATE")
        return self.db.conn

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.db.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.db.lock.release()

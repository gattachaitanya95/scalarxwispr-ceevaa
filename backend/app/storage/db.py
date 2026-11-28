"""SQLite connection + schema.

In keyless mode SQLite is the business source of truth (seeded from CSV).
In every mode it also holds assistant state (movements, pending actions,
commitments, alerts, demo clock).
"""
from __future__ import annotations

import os
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, unit TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS ingredients (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, stock_g INTEGER NOT NULL CHECK (stock_g >= 0),
    reorder_level_g INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recipes (
    product_id TEXT NOT NULL REFERENCES products(id),
    ingredient_id TEXT NOT NULL REFERENCES ingredients(id),
    grams_per_unit INTEGER NOT NULL CHECK (grams_per_unit > 0),
    PRIMARY KEY (product_id, ingredient_id)
);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, customer TEXT NOT NULL, product_id TEXT NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0), order_date TEXT NOT NULL,
    fulfilment_date TEXT NOT NULL, channel TEXT NOT NULL, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS purchases (
    id TEXT PRIMARY KEY, supplier_id TEXT NOT NULL, supplier_name TEXT NOT NULL,
    ingredient_id TEXT NOT NULL REFERENCES ingredients(id),
    ordered_g INTEGER NOT NULL CHECK (ordered_g > 0),
    received_g INTEGER NOT NULL DEFAULT 0 CHECK (received_g >= 0),
    expected_at TEXT NOT NULL, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sales_history (
    date TEXT NOT NULL, product_id TEXT NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL CHECK (quantity >= 0), PRIMARY KEY (date, product_id)
);
CREATE TABLE IF NOT EXISTS inventory_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ingredient_id TEXT NOT NULL REFERENCES ingredients(id),
    delta_g INTEGER NOT NULL, reason TEXT NOT NULL, reference TEXT,
    created_at TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE,
    stock_after_g INTEGER NOT NULL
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
    source_refs TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# Tables restored from CSV on reset (business data + their audit log).
BUSINESS_TABLES = ("inventory_movements", "sales_history", "purchases", "orders", "recipes", "ingredients", "products")
# Assistant state cleared on demo reset (preferences survive).
ASSISTANT_TABLES = ("pending_actions", "alerts", "commitments", "messages", "conversations")

# Columns added after the first release; existing Docker volumes are migrated in place.
MIGRATIONS = (("pending_actions", "conversation_id", "TEXT"),)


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
        self.conn.executescript(SCHEMA)
        self._migrate()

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

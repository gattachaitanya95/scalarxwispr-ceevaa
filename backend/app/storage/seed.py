"""Load the checked-in CSV snapshot (same logical tabs as the Google Sheet) into SQLite."""
from __future__ import annotations

import csv
from pathlib import Path

from .db import BUSINESS_TABLES, Database

SEED_DIR = Path(__file__).resolve().parents[2] / "seeds"

# CSV file -> (table, column casts). Order matters for foreign keys.
SEED_FILES: list[tuple[str, str, dict[str, type]]] = [
    ("products.csv", "products", {"active": int}),
    ("ingredients.csv", "ingredients", {"stock_g": int, "reorder_level_g": int}),
    ("recipes.csv", "recipes", {"grams_per_unit": int}),
    ("orders.csv", "orders", {"quantity": int}),
    ("purchases.csv", "purchases", {"ordered_g": int, "received_g": int}),
    ("sales_history.csv", "sales_history", {"quantity": int}),
]


def read_seed_rows(filename: str, casts: dict[str, type], seed_dir: Path = SEED_DIR) -> list[dict]:
    with open(seed_dir / filename, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        for column, cast in casts.items():
            row[column] = cast(row[column])
    return rows


def load_seed(db: Database, seed_dir: Path = SEED_DIR) -> None:
    """Replace all business data with the CSV snapshot (idempotent)."""
    with db.transaction() as conn:
        for table in BUSINESS_TABLES:
            conn.execute(f"DELETE FROM {table}")
        for filename, table, casts in SEED_FILES:
            rows = read_seed_rows(filename, casts, seed_dir)
            if not rows:
                continue
            columns = list(rows[0].keys())
            placeholders = ", ".join(f":{c}" for c in columns)
            conn.executemany(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})", rows
            )
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('seeded', '1')")


def ensure_seeded(db: Database, seed_dir: Path = SEED_DIR) -> bool:
    """Seed on first boot only. Returns True when seeding happened."""
    if db.one("SELECT value FROM meta WHERE key = 'seeded'"):
        return False
    load_seed(db, seed_dir)
    return True

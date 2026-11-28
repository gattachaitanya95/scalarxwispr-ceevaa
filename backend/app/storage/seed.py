"""Load the checked-in CSV snapshot (same logical tabs as the Google Sheet) into SQLite.

Dates in the CSVs are relative (days from today, days before tomorrow, time of day),
so the demo always runs on the real current date. They are made absolute at seeding time.
"""
from __future__ import annotations

import csv
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .db import BUSINESS_TABLES, Database
from .state import IST, real_now

SEED_DIR = Path(__file__).resolve().parents[2] / "seeds"
ANCHOR_KEY = "anchor_date"

# A pending delivery due today keeps its promised time unless the demo starts late;
# then it is due 2 hours from now, so the monitoring story still works.
LATE_START = time(16, 0)


def read_rows(filename: str, seed_dir: Path = SEED_DIR) -> list[dict]:
    with open(seed_dir / filename, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _at(day: date, hhmm: str) -> datetime:
    hour, minute = map(int, hhmm.split(":"))
    return datetime.combine(day, time(hour, minute), tzinfo=IST)


def _ceil_quarter(value: datetime) -> datetime:
    value = value.replace(second=0, microsecond=0)
    return value + timedelta(minutes=(15 - value.minute % 15) % 15)


def due_time_for(now: datetime, day: date, hhmm: str, pending: bool) -> datetime:
    """Promised delivery time, shifted to now+2h (rounded up to 15 min) for late same-day demos."""
    due = _at(day, hhmm)
    local_now = now.astimezone(IST)
    if pending and day == local_now.date() and local_now.time() >= LATE_START:
        late = _ceil_quarter(local_now + timedelta(hours=2))
        latest = _at(day, "23:45")
        due = max(due, min(late, latest))
    return due


def build_rows(now: datetime, seed_dir: Path = SEED_DIR) -> dict[str, list[dict]]:
    """Materialise every seed table for the given 'now' (IST)."""
    today = now.astimezone(IST).date()
    tomorrow = today + timedelta(days=1)
    tables: dict[str, list[dict]] = {}

    tables["products"] = [{**r, "active": int(r["active"])} for r in read_rows("products.csv", seed_dir)]
    tables["ingredients"] = [
        {"id": r["id"], "name": r["name"], "stock_g": int(r["stock_g"]),
         "reorder_level_g": int(r["reorder_level_g"]), "updated_at": _at(today, r["updated_time"]).isoformat()}
        for r in read_rows("ingredients.csv", seed_dir)
    ]
    tables["recipes"] = [{**r, "grams_per_unit": int(r["grams_per_unit"])} for r in read_rows("recipes.csv", seed_dir)]
    tables["orders"] = [
        {"id": r["id"], "customer": r["customer"], "product_id": r["product_id"], "quantity": int(r["quantity"]),
         "order_date": (today + timedelta(days=int(r["order_offset_days"]))).isoformat(),
         "fulfilment_date": (today + timedelta(days=int(r["fulfilment_offset_days"]))).isoformat(),
         "channel": r["channel"], "status": r["status"]}
        for r in read_rows("orders.csv", seed_dir)
    ]
    tables["purchases"] = [
        {"id": r["id"], "supplier_id": r["supplier_id"], "supplier_name": r["supplier_name"],
         "ingredient_id": r["ingredient_id"], "ordered_g": int(r["ordered_g"]), "received_g": int(r["received_g"]),
         "expected_at": due_time_for(now, today + timedelta(days=int(r["due_offset_days"])), r["due_time"],
                                     r["status"] in ("pending", "partial")).isoformat(),
         "status": r["status"]}
        for r in read_rows("purchases.csv", seed_dir)
    ]
    tables["sales_history"] = [
        {"date": (tomorrow - timedelta(days=int(r["days_before_tomorrow"]))).isoformat(),
         "product_id": r["product_id"], "quantity": int(r["quantity"])}
        for r in read_rows("sales_history.csv", seed_dir)
    ]
    return tables


def load_seed(db: Database, now: datetime | None = None, seed_dir: Path = SEED_DIR) -> None:
    """Replace all business data with the CSV snapshot anchored on `now` (idempotent)."""
    now = now or real_now()
    tables = build_rows(now, seed_dir)
    with db.transaction() as conn:
        for table in BUSINESS_TABLES:
            conn.execute(f"DELETE FROM {table}")
        for table in ("products", "ingredients", "recipes", "orders", "purchases", "sales_history"):
            rows = tables[table]
            columns = list(rows[0].keys())
            conn.executemany(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(':' + c for c in columns)})", rows
            )
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('seeded', '1')")
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (ANCHOR_KEY, now.astimezone(IST).date().isoformat()),
        )


def anchor_date(db: Database) -> date | None:
    row = db.one("SELECT value FROM meta WHERE key = ?", (ANCHOR_KEY,))
    return date.fromisoformat(row["value"]) if row else None


def ensure_seeded(db: Database, now_fn: Callable[[], datetime] = real_now) -> bool:
    """Seed on first boot only. Returns True when seeding happened."""
    if db.one("SELECT value FROM meta WHERE key = 'seeded'") and anchor_date(db):
        return False
    load_seed(db, now_fn())
    return True


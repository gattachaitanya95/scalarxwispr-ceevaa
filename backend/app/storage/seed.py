"""Load the checked-in CSV fixture (canonical business entities) into SQLite.

The fixture is dated: it describes Sweet Crumbs Bakery on its fixture day, Tuesday 8 December 2026
(`settings.csv: fixture_today`). With the simulated demo clock (the default) "today" IS that day, so
every date is stored exactly as written. In real-date mode every date shifts by the same number of
days so the fixture's Tuesday lands on the real today (weekday comparisons are then approximate).
"""
from __future__ import annotations

import csv
import os
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .db import BUSINESS_TABLES, Database
from .state import IST, real_now

SEEDS_ROOT = Path(__file__).resolve().parents[2] / "seeds"
# Which dataset a fresh database (first boot or Reset) gets: "bakery" (the full demo bakery, default) or "story"
# (the small finale-story fixture the tests pin). Set DEMO_DATASET to switch; it applies on the next reset.
DATASETS = ("bakery", "story")


def seed_dir() -> Path:
    name = (os.environ.get("DEMO_DATASET") or "bakery").strip().lower()
    if name not in DATASETS:
        raise ValueError(f"DEMO_DATASET must be one of {', '.join(DATASETS)}, not '{name}'")
    return SEEDS_ROOT / name


ANCHOR_KEY = "anchor_date"

# A pending delivery due today keeps its promised time unless the demo starts late;
# then it is due 2 hours from now, so the monitoring story still works (real-date mode only).
LATE_START = time(16, 0)

# Insert order respects foreign keys (parents first).
LOAD_ORDER = (
    "settings", "products", "inventory_items", "product_requirements", "item_packs", "entity_aliases",
    "customers", "suppliers", "supplier_items", "sales_orders", "order_lines", "purchase_orders",
    "purchase_order_lines", "goods_receipts", "invoices", "invoice_lines", "sales_history",
)
OPTIONAL = {"goods_receipts.csv", "invoices.csv", "invoice_lines.csv"}  # absent in the small story fixture


def read_rows(filename: str, folder: Path | None = None) -> list[dict]:
    path = (folder or seed_dir()) / filename
    if filename in OPTIONAL and not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def fixture_today(folder: Path | None = None) -> date:
    settings = {r["key"]: r["value"] for r in read_rows("settings.csv", folder)}
    return date.fromisoformat(settings["fixture_today"])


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


def _blank_to_none(value: str) -> str | None:
    return value.strip() or None


def build_rows(now: datetime, folder: Path | None = None) -> dict[str, list[dict]]:
    """Materialise every seed table for the given business 'now' (IST)."""
    src = folder or seed_dir()
    today = now.astimezone(IST).date()
    shift = today - fixture_today(src)

    def day(value: str) -> date:
        return date.fromisoformat(value) + shift

    t: dict[str, list[dict]] = {}
    t["settings"] = read_rows("settings.csv", src)
    t["products"] = [
        {"id": r["id"], "name": r["name"], "unit": r["unit"], "price": _blank_to_none(r["price"]),
         "active": int(r["active"])}
        for r in read_rows("products.csv", src)
    ]
    t["inventory_items"] = [
        {"id": r["id"], "name": r["name"], "dimension": r["dimension"], "base_unit": r["base_unit"],
         "on_hand": int(r["on_hand"]), "reorder_level": int(r["reorder_level"]),
         "updated_at": _at(today, r["updated_time"]).isoformat()}
        for r in read_rows("inventory_items.csv", src)
    ]
    t["product_requirements"] = read_rows("product_requirements.csv", src)
    t["item_packs"] = [{**r, "pack_size": int(r["pack_size"])} for r in read_rows("item_packs.csv", src)]
    t["entity_aliases"] = [{**r, "alias": r["alias"].lower()} for r in read_rows("entity_aliases.csv", src)]
    t["customers"] = [{k: _blank_to_none(v) if k != "id" else v for k, v in r.items()}
                      for r in read_rows("customers.csv", src)]
    t["suppliers"] = [{k: _blank_to_none(v) if k != "id" else v for k, v in r.items()}
                      for r in read_rows("suppliers.csv", src)]
    t["supplier_items"] = [
        {**r, "pack_size": int(r["pack_size"]), "price_per_pack": _blank_to_none(r["price_per_pack"])}
        for r in read_rows("supplier_items.csv", src)
    ]
    stamp = now.isoformat()
    t["sales_orders"] = [
        {**{k: _blank_to_none(v) for k, v in r.items()}, "order_date": day(r["order_date"]).isoformat(),
         "fulfilment_date": day(r["fulfilment_date"]).isoformat(), "created_at": stamp, "updated_at": stamp}
        for r in read_rows("sales_orders.csv", src)
    ]
    t["order_lines"] = [
        {**r, "line_no": int(r["line_no"]), "quantity": int(r["quantity"]), "unit_price": _blank_to_none(r["unit_price"])}
        for r in read_rows("order_lines.csv", src)
    ]
    t["purchase_orders"] = [
        {"id": r["id"], "supplier_id": r["supplier_id"], "supplier_name": r["supplier_name"],
         "order_date": day(r["order_date"]).isoformat(),
         "expected_at": due_time_for(now, day(r["expected_date"]), r["expected_time"],
                                     r["status"] in ("open", "partial")).isoformat(),
         "status": r["status"], "terms": _blank_to_none(r["terms"]), "notes": None, "source_action_id": None,
         "created_at": stamp, "updated_at": stamp}
        for r in read_rows("purchase_orders.csv", src)
    ]
    t["purchase_order_lines"] = [
        {"po_id": r["po_id"], "line_no": int(r["line_no"]), "item_id": r["item_id"],
         "ordered_qty": int(r["ordered_qty"]), "received_qty": int(r["received_qty"]),
         "pack_size": int(r["pack_size"]) if r["pack_size"] else None,
         "price_per_pack": _blank_to_none(r["price_per_pack"])}
        for r in read_rows("purchase_order_lines.csv", src)
    ]
    t["sales_history"] = [
        {"date": day(r["date"]).isoformat(), "product_id": r["product_id"], "quantity": int(r["quantity"])}
        for r in read_rows("sales_history.csv", src)
    ]
    t["goods_receipts"] = [
        {"po_id": r["po_id"], "line_no": int(r["line_no"]), "quantity": int(r["quantity"]),
         "received_at": _at(day(r["date"]), r["time"]).isoformat(), "idempotency_key": f"seed-{r['po_id']}-{i}"}
        for i, r in enumerate(read_rows("goods_receipts.csv", src))
    ]
    t["invoices"] = [
        {"id": r["id"], "sales_order_id": r["sales_order_id"], "customer_id": _blank_to_none(r["customer_id"]),
         "customer_name": r["customer_name"], "invoice_date": day(r["invoice_date"]).isoformat(), "status": r["status"],
         "subtotal": r["subtotal"], "tax_note": r["tax_note"], "source_action_id": None, "created_at": stamp}
        for r in read_rows("invoices.csv", src)
    ]
    t["invoice_lines"] = [{**r, "line_no": int(r["line_no"]), "quantity": int(r["quantity"])}
                          for r in read_rows("invoice_lines.csv", src)]
    return t


def load_seed(db: Database, now: datetime | None = None, folder: Path | None = None) -> None:
    """Replace all business data with the CSV fixture anchored on business `now` (idempotent)."""
    now = now or real_now()
    tables = build_rows(now, folder)
    with db.transaction() as conn:
        for table in BUSINESS_TABLES:
            conn.execute(f"DELETE FROM {table}")
        for table in LOAD_ORDER:
            rows = tables[table]
            if not rows:
                continue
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

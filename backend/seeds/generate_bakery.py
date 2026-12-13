"""Generate the full demo bakery (seeds/bakery/*.csv) for Sweet Crumbs Bakery, Hyderabad.

Deterministic (fixed random seed): running it again writes the same files. Run from backend/:

    python -m seeds.generate_bakery

Everything is fictional (names, customers, suppliers; phone numbers are left blank on purpose). The data is
internally consistent: daily sales history already includes that day's fulfilled orders (the engine's rule:
typical demand includes pre-orders), and stock levels are set from the engine's own calculation of today's
unmade orders plus tomorrow's demand, so the pressure points are real ones, not typed-in numbers.
"""
from __future__ import annotations

import csv
import math
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

OUT = Path(__file__).resolve().parent / "bakery"
TODAY = date(2026, 12, 8)  # Tuesday; the simulated demo clock starts here
TOMORROW = TODAY + timedelta(days=1)
HISTORY_DAYS = 84  # 12 weeks of daily sales
ORDER_WEEKS = 8  # past customer orders
R = random.Random(20261208)

# ---- Catalogue ---------------------------------------------------------------------------------------
# id, name, price (₹), base units sold on a Wednesday
PRODUCTS = [
    ("cupcake", "Vanilla Cupcake", 80, 90),
    ("choco_cupcake", "Chocolate Cupcake", 90, 36),
    ("cake_1kg", "Chocolate Cake (1 kg)", 900, 4),
    ("vanilla_cake", "Vanilla Sponge Cake (1 kg)", 750, 3),
    ("red_velvet", "Red Velvet Cake (1 kg)", 1100, 2),
    ("cookie", "Butter Cookie", 15, 60),
    ("choco_chip", "Choco Chip Cookie", 20, 45),
    ("osmania", "Osmania Biscuit Pack", 120, 24),
    ("brownie", "Walnut Brownie", 60, 30),
    ("croissant", "Butter Croissant", 70, 20),
    ("muffin", "Blueberry Muffin", 65, 18),
    ("banana_bread", "Banana Bread Loaf", 250, 6),
    ("bread", "White Bread Loaf", 45, 40),
    ("veg_puff", "Veg Puff", 30, 70),
]
PRICE = {p[0]: p[2] for p in PRODUCTS}
WEEKDAY = [0.9, 0.9, 1.0, 1.0, 1.15, 1.4, 1.3]  # Mon..Sun

# id, name, dimension, base unit
ITEMS = [
    ("butter", "Butter", "mass", "g"), ("flour", "Flour (Maida)", "mass", "g"), ("sugar", "Sugar", "mass", "g"),
    ("eggs", "Eggs", "count", "piece"), ("milk", "Milk", "volume", "ml"), ("chocolate", "Chocolate", "mass", "g"),
    ("cocoa", "Cocoa Powder", "mass", "g"), ("cream", "Fresh Cream", "volume", "ml"),
    ("cream_cheese", "Cream Cheese", "mass", "g"), ("vanilla", "Vanilla Essence", "volume", "ml"),
    ("yeast", "Dry Yeast", "mass", "g"), ("walnuts", "Walnuts", "mass", "g"),
    ("blueberries", "Blueberries (frozen)", "mass", "g"), ("bananas", "Bananas", "count", "piece"),
    ("veg_filling", "Veg Puff Filling", "mass", "g"), ("cake_box", "Cake Box", "count", "piece"),
    ("liners", "Cupcake Liners", "count", "piece"),
]

RECIPES = {
    "cupcake": {"butter": 20, "flour": 40, "sugar": 30, "eggs": 0.5, "milk": 25, "vanilla": 1, "liners": 1},
    "choco_cupcake": {"butter": 20, "flour": 35, "sugar": 30, "eggs": 0.5, "milk": 25, "cocoa": 8, "liners": 1},
    "cake_1kg": {"butter": 250, "flour": 300, "sugar": 250, "eggs": 4, "milk": 200, "chocolate": 200, "cake_box": 1},
    "vanilla_cake": {"butter": 200, "flour": 320, "sugar": 260, "eggs": 5, "milk": 220, "vanilla": 5, "cream": 150,
                     "cake_box": 1},
    "red_velvet": {"butter": 220, "flour": 300, "sugar": 280, "eggs": 4, "milk": 200, "cocoa": 20,
                   "cream_cheese": 250, "cake_box": 1},
    "cookie": {"butter": 8, "flour": 15, "sugar": 6},
    "choco_chip": {"butter": 9, "flour": 14, "sugar": 8, "chocolate": 6},
    "osmania": {"butter": 60, "flour": 120, "sugar": 40, "milk": 20},
    "brownie": {"butter": 25, "flour": 15, "sugar": 35, "eggs": 0.5, "chocolate": 30, "walnuts": 10},
    "croissant": {"butter": 30, "flour": 50, "sugar": 5, "milk": 20, "yeast": 2},
    "muffin": {"butter": 15, "flour": 45, "sugar": 25, "eggs": 0.5, "milk": 30, "blueberries": 20, "liners": 1},
    "banana_bread": {"butter": 80, "flour": 250, "sugar": 150, "eggs": 2, "bananas": 3},
    "bread": {"butter": 10, "flour": 300, "sugar": 10, "milk": 30, "yeast": 5},
    "veg_puff": {"butter": 15, "flour": 30, "veg_filling": 40},
}

# Stock = factor x (today's unmade orders + tomorrow's demand), from the engine. Calm start: nothing is short
# at 8 AM. Butter alone is set to the need plus a small margin, so the day's own events tip it: the scanned
# Sunrise note (100 more cupcakes for tomorrow) makes it short, Lakshmi Dairy's 1 kg covers that, and using
# 1.2 kg on top leaves a gap even with that delivery (the backup order).
STOCK_FACTOR = defaultdict(lambda: 2.2, {
    "eggs": 1.5, "flour": 1.6, "milk": 1.5, "sugar": 1.8, "cream_cheese": 1.6, "cake_box": 3.0, "liners": 2.0,
})
BUTTER_MARGIN = 300  # g above today's orders + a typical tomorrow
LAKSHMI_BUTTER = 1000  # g on PO-501, due 6 PM today

SUPPLIERS = [
    ("lakshmi_dairy", "Lakshmi Dairy", "Cash on delivery"),
    ("city_dairy", "City Dairy", "Cash on delivery"),
    ("annapurna_mills", "Annapurna Mills", "7 days credit"),
    ("sri_sai_poultry", "Sri Sai Poultry", "Cash on delivery"),
    ("deccan_bakers", "Deccan Bakers Supply", "15 days credit"),
    ("monda_fresh", "Monda Fresh Produce", "Cash on delivery"),
    ("pack_point", "Pack Point Packaging", "7 days credit"),
]
# supplier, item, pack size (base unit), price per pack (₹)
SUPPLIER_ITEMS = [
    ("lakshmi_dairy", "butter", 1000, 550), ("lakshmi_dairy", "milk", 1000, 62), ("lakshmi_dairy", "cream", 1000, 240),
    ("lakshmi_dairy", "cream_cheese", 1000, 950),
    ("city_dairy", "butter", 500, 250), ("city_dairy", "milk", 500, 32), ("city_dairy", "cream_cheese", 500, 500),
    ("annapurna_mills", "flour", 10000, 480), ("annapurna_mills", "sugar", 5000, 235),
    ("sri_sai_poultry", "eggs", 30, 210),
    ("deccan_bakers", "chocolate", 1000, 650), ("deccan_bakers", "cocoa", 500, 360), ("deccan_bakers", "vanilla", 500, 420),
    ("deccan_bakers", "yeast", 500, 180), ("deccan_bakers", "walnuts", 1000, 1250),
    ("deccan_bakers", "blueberries", 1000, 950),
    ("monda_fresh", "bananas", 12, 60), ("monda_fresh", "veg_filling", 5000, 450),
    ("pack_point", "cake_box", 50, 750), ("pack_point", "liners", 500, 220),
]
WEEKLY_SUPPLY = {  # supplier -> items it restocks every week
    "lakshmi_dairy": ["butter", "milk", "cream"], "annapurna_mills": ["flour", "sugar"], "sri_sai_poultry": ["eggs"],
    "deccan_bakers": ["chocolate", "cocoa", "walnuts", "blueberries", "yeast"], "monda_fresh": ["bananas", "veg_filling"],
}

# Kitchen pack names the owner uses ("ek tray ande"), owner-approved.
ITEM_PACKS = [("eggs", "tray", 30), ("butter", "block", 500), ("milk", "packet", 500), ("cream", "carton", 1000),
              ("flour", "bag", 10000), ("sugar", "bag", 5000), ("cake_box", "bundle", 50)]

ALIASES = [
    ("item", "makhan", "butter"), ("item", "makkhan", "butter"), ("item", "venna", "butter"),
    ("item", "vennai", "butter"), ("item", "maida", "flour"), ("item", "cheeni", "sugar"), ("item", "chini", "sugar"),
    ("item", "egg", "eggs"), ("item", "anda", "eggs"), ("item", "ande", "eggs"), ("item", "guddu", "eggs"),
    ("item", "muttai", "eggs"), ("item", "doodh", "milk"), ("item", "paalu", "milk"), ("item", "paal", "milk"),
    ("item", "malai", "cream"), ("item", "cream", "cream"), ("item", "cheese", "cream_cheese"),
    ("item", "akhrot", "walnuts"), ("item", "kela", "bananas"), ("item", "arati pandu", "bananas"),
    ("item", "khameer", "yeast"), ("item", "boxes", "cake_box"), ("item", "cake boxes", "cake_box"),
    ("item", "cocoa", "cocoa"),
    ("product", "vanilla cupcakes", "cupcake"), ("product", "chocolate cupcakes", "choco_cupcake"),
    ("product", "choco cupcakes", "choco_cupcake"), ("product", "chocolate cake", "cake_1kg"),
    ("product", "vanilla cake", "vanilla_cake"), ("product", "sponge cake", "vanilla_cake"),
    ("product", "red velvet", "red_velvet"), ("product", "butter cookies", "cookie"),
    ("product", "choco chip cookies", "choco_chip"), ("product", "chocolate chip cookies", "choco_chip"),
    ("product", "osmania", "osmania"), ("product", "osmania biscuits", "osmania"),
    ("product", "brownies", "brownie"), ("product", "croissants", "croissant"), ("product", "muffins", "muffin"),
    ("product", "banana bread", "banana_bread"), ("product", "bread", "bread"), ("product", "puffs", "veg_puff"),
    ("product", "veg puffs", "veg_puff"),
    ("supplier", "lakshmi", "lakshmi_dairy"), ("supplier", "city dairy", "city_dairy"),
    ("supplier", "annapurna", "annapurna_mills"), ("supplier", "sri sai", "sri_sai_poultry"),
    ("supplier", "deccan", "deccan_bakers"), ("supplier", "monda", "monda_fresh"), ("supplier", "pack point", "pack_point"),
]

# id, name, contact, kind (school/office/cafe/event/person) — all fictional
CUSTOMERS = [
    ("CUS-PRIYA", "Priya Reddy", "whatsapp", "person"), ("CUS-HITECH", "Hitech City Office", "phone", "office"),
    ("CUS-ANIL", "Anil Kumar", "walk_in", "person"), ("CUS-SNEHA", "Sneha's Birthday", "whatsapp", "event"),
    ("CUS-GREENVALLEY", "Green Valley School", "phone", "school"), ("CUS-RAHUL", "Rahul Verma", "phone", "person"),
    ("CUS-SUNRISE", "Sunrise School", "phone", "school"), ("CUS-LITTLESTARS", "Little Stars Play School", "phone", "school"),
    ("CUS-BLUEBELL", "Bluebell High School", "phone", "school"), ("CUS-NIMBUS", "Nimbus Tech Park Office", "phone", "office"),
    ("CUS-ORBIT", "Orbit Analytics Office", "whatsapp", "office"), ("CUS-BREW", "Brew & Bean Café", "whatsapp", "cafe"),
    ("CUS-KONDAPUR", "Kondapur Chai Corner", "phone", "cafe"), ("CUS-GREENLEAF", "Hotel Green Leaf", "phone", "cafe"),
    ("CUS-SHANTHI", "Shanthi Caterers", "phone", "event"), ("CUS-KALYAN", "Kalyan Function Hall", "phone", "event"),
    ("CUS-KIDS", "Kids' Corner Daycare", "whatsapp", "school"), ("CUS-MEERA", "Meera Iyer", "whatsapp", "person"),
    ("CUS-ARJUN", "Arjun Rao", "phone", "person"), ("CUS-FATIMA", "Fatima Begum", "whatsapp", "person"),
    ("CUS-KARTHIK", "Karthik Nair", "whatsapp", "person"), ("CUS-SAMEER", "Sameer Khan", "phone", "person"),
    ("CUS-DIVYA", "Divya Sharma", "whatsapp", "person"), ("CUS-RAVI", "Ravi Teja", "walk_in", "person"),
    ("CUS-AYESHA", "Ayesha Siddiqui", "whatsapp", "person"), ("CUS-VIKRAM", "Vikram Singh", "phone", "person"),
    ("CUS-NEHA", "Neha Gupta", "whatsapp", "person"), ("CUS-SRINIVAS", "Srinivas Rao", "walk_in", "person"),
    ("CUS-POOJA", "Pooja Menon", "whatsapp", "person"), ("CUS-IMRAN", "Imran Ali", "phone", "person"),
]
CUSTOMER = {c[0]: c for c in CUSTOMERS}
# What each kind of customer orders: (product, min qty, max qty)
BASKETS = {
    "school": [("cupcake", 30, 120), ("choco_cupcake", 30, 100), ("cookie", 50, 150), ("muffin", 30, 80)],
    "office": [("veg_puff", 30, 120), ("brownie", 20, 60), ("croissant", 15, 40), ("choco_chip", 30, 100),
               ("cupcake", 20, 50)],
    "cafe": [("croissant", 10, 30), ("muffin", 10, 30), ("banana_bread", 2, 6), ("brownie", 10, 30),
             ("bread", 10, 30), ("osmania", 5, 20)],
    "event": [("cake_1kg", 1, 3), ("vanilla_cake", 1, 3), ("red_velvet", 1, 2), ("cupcake", 24, 80),
              ("veg_puff", 50, 150)],
    "person": [("cake_1kg", 1, 1), ("vanilla_cake", 1, 1), ("red_velvet", 1, 1), ("cupcake", 6, 24),
               ("brownie", 6, 12), ("osmania", 1, 4), ("banana_bread", 1, 2)],
}
WEIGHT = {"school": 3, "office": 4, "cafe": 5, "event": 2, "person": 1}

# The orders the demo starts with (today and the next days); the story's own rows are kept.
FIXED_ORDERS = [
    # id, customer, order date, fulfilment date, time, status, lines. Kept to three open orders so the screen
    # and the business update stay readable; the scanned Sunrise note adds a fourth (tomorrow, 9 AM).
    ("SO-ORB-120", "CUS-ORBIT", TODAY - timedelta(1), TODAY, "16:00", "confirmed", [("veg_puff", 60)]),
    ("SO-MEE-120", "CUS-MEERA", TODAY - timedelta(2), TODAY, "19:00", "confirmed", [("red_velvet", 1), ("cupcake", 12)]),
    ("SO-GRE-120", "CUS-GREENVALLEY", TODAY - timedelta(1), TOMORROW, "11:00", "confirmed", [("cupcake", 12)]),
]


def write(name: str, header: list[str], rows: list) -> None:
    OUT.mkdir(exist_ok=True)
    with open(OUT / name, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def story_cupcake_history() -> dict[date, int]:
    """The original fixture's cupcake numbers (8 Wednesdays averaging 90, and the last 10 days), kept as-is."""
    path = Path(__file__).resolve().parent / "story" / "sales_history.csv"
    with open(path, newline="", encoding="utf-8") as fh:
        return {date.fromisoformat(r["date"]): int(r["quantity"]) for r in csv.DictReader(fh)
                if r["product_id"] == "cupcake"}


def past_orders() -> list[tuple]:
    """About 110 past orders over 8 weeks: repeat business customers, a few cancellations."""
    pool = [c for c in CUSTOMERS for _ in range(WEIGHT[c[3]])]
    counters: dict[str, int] = defaultdict(int)
    orders = []
    start = TODAY - timedelta(weeks=ORDER_WEEKS)
    for offset in range((TODAY - start).days):
        day = start + timedelta(days=offset)
        for _ in range(R.choice([1, 2, 2, 2, 3])):
            cid, name, contact, kind = R.choice(pool)
            basket = R.sample(BASKETS[kind], k=min(len(BASKETS[kind]), R.choice([1, 1, 2, 2, 3])))
            lines = [(p, R.randint(lo, hi)) for p, lo, hi in basket]
            prefix = "".join(ch for ch in name.split()[0] if ch.isalpha()).upper()[:3]
            counters[prefix] += 1
            status = "cancelled" if R.random() < 0.05 else "fulfilled"
            hour = R.choice(["08:30", "10:00", "11:00", "12:30", "16:00", "17:30", "19:00", ""])
            orders.append((f"SO-{prefix}-{100 + counters[prefix]:03d}", cid, day - timedelta(R.randint(1, 5)), day,
                           hour, status, lines))
    return orders


def main() -> None:
    orders = past_orders() + FIXED_ORDERS
    ordered_on: dict[tuple[date, str], int] = defaultdict(int)
    for _, _, _, day, _, status, lines in orders:
        if status != "cancelled" and day < TODAY:
            for p, q in lines:
                ordered_on[(day, p)] += q

    # Daily sales history = walk-in sales + that day's fulfilled orders (typical already includes orders).
    keep = story_cupcake_history()
    history = []
    for offset in range(HISTORY_DAYS, 0, -1):
        day = TODAY - timedelta(days=offset)
        for pid, _, _, base in PRODUCTS:
            if pid == "cupcake" and day in keep:
                qty = max(keep[day], ordered_on[(day, pid)])
            else:
                walk_in = base * WEEKDAY[day.weekday()] * R.uniform(0.85, 1.15)
                qty = ordered_on[(day, pid)] + max(0, round(walk_in * (0.55 if ordered_on[(day, pid)] else 1)))
            history.append((day.isoformat(), pid, qty))

    # Purchase orders: weekly restocks (received), Annapurna's PO-498, and the two open ones.
    pos, po_lines, receipts = [], [], []
    number = 440
    for week in range(ORDER_WEEKS, 0, -1):
        for supplier, items in WEEKLY_SUPPLY.items():
            ordered = TODAY - timedelta(weeks=week, days=R.randint(0, 2))
            due = ordered + timedelta(days=R.choice([1, 2]))
            if due >= TODAY - timedelta(days=1):
                continue
            number += 1
            name = next(s[1] for s in SUPPLIERS if s[0] == supplier)
            terms = next(s[2] for s in SUPPLIERS if s[0] == supplier)
            pos.append((f"PO-{number}", supplier, name, ordered.isoformat(), due.isoformat(), "10:00", "received", terms))
            for line, item in enumerate(items, start=1):
                offer = next(o for o in SUPPLIER_ITEMS if o[0] == supplier and o[1] == item)
                packs = R.randint(2, 6) if offer[2] < 5000 else R.randint(1, 3)
                po_lines.append((f"PO-{number}", line, item, packs * offer[2], packs * offer[2], offer[2], offer[3]))
                receipts.append((f"PO-{number}", line, packs * offer[2], due.isoformat(), "10:30"))
    pos.append(("PO-498", "annapurna_mills", "Annapurna Mills", "2026-12-01", "2026-12-04", "11:00", "received",
                "7 days credit"))
    po_lines.append(("PO-498", 1, "flour", 10000, 10000, 10000, 480))
    receipts.append(("PO-498", 1, 10000, "2026-12-04", "11:15"))

    # Stock from the engine: tomorrow's demand + today's unmade orders, scaled per item.
    need = engine_need(orders, history)
    lakshmi = LAKSHMI_BUTTER
    pos.append(("PO-501", "lakshmi_dairy", "Lakshmi Dairy", "2026-12-07", "2026-12-08", "18:00", "open",
                "Cash on delivery"))
    po_lines.append(("PO-501", 1, "butter", lakshmi, 0, 1000, 550))
    pos.append(("PO-502", "sri_sai_poultry", "Sri Sai Poultry", "2026-12-08", "2026-12-09", "07:00", "open",
                "Cash on delivery"))
    po_lines.append(("PO-502", 1, "eggs", 180, 0, 30, 210))

    inventory = []
    for iid, name, dim, unit in ITEMS:
        on_hand = (math.ceil((need["butter"] + BUTTER_MARGIN) / 50) * 50 if iid == "butter" else
                   max(0, math.floor(need.get(iid, 0) * STOCK_FACTOR[iid])) or {"g": 2000, "ml": 1000, "piece": 50}[unit])
        if unit in ("g", "ml") and on_hand >= 1000:
            on_hand = on_hand // 10 * 10
        reorder = max(1, round(need.get(iid, on_hand) * 0.5 / (10 if unit != "piece" else 1)) * (10 if unit != "piece" else 1))
        inventory.append((iid, name, dim, unit, on_hand, reorder, "07:30"))

    # Invoices: drafts for recent business orders, one voided and redrafted.
    invoices, inv_lines = [], []
    business = [o for o in orders if CUSTOMER[o[1]][3] in ("school", "office", "event", "cafe")
                and o[5] == "fulfilled" and TODAY - timedelta(days=21) <= o[3] < TODAY]
    for n, (oid, cid, _, day, _, _, lines) in enumerate(sorted(business, key=lambda o: o[3])[-14:], start=1):
        status = "void" if n == 3 else "draft"
        total = Decimal(0)
        for line_no, (p, q) in enumerate(lines, start=1):
            amount = Decimal(PRICE[p]) * q
            total += amount
            inv_lines.append((f"INV-{n:04d}", line_no, p, next(x[1] for x in PRODUCTS if x[0] == p), q,
                              str(PRICE[p]), str(amount)))
        invoices.append((f"INV-{n:04d}", oid, cid, CUSTOMER[cid][1], day.isoformat(), status, str(total), NO_TAX))

    write("settings.csv", ["key", "value"], [
        ("business_name", "Sweet Crumbs Bakery"), ("business_type", "bakery"), ("city", "Hyderabad"),
        ("timezone", "Asia/Kolkata"), ("currency", "INR"), ("tax_profile", "not_configured"),
        ("item_label", "ingredient"), ("requirement_label", "recipe"), ("fixture", "bakery-v1"),
        ("fixture_today", TODAY.isoformat())])
    write("products.csv", ["id", "name", "unit", "price", "active"], [(p, n, "piece", pr, 1) for p, n, pr, _ in PRODUCTS])
    write("inventory_items.csv", ["id", "name", "dimension", "base_unit", "on_hand", "reorder_level", "updated_time"],
          inventory)
    write("product_requirements.csv", ["product_id", "ingredient_id", "qty_per_unit"],
          [(p, i, q) for p, items in RECIPES.items() for i, q in items.items()])
    write("item_packs.csv", ["ingredient_id", "pack_name", "pack_size"], ITEM_PACKS)
    write("entity_aliases.csv", ["entity_type", "alias", "entity_id"], ALIASES)
    write("customers.csv", ["id", "name", "phone", "preferred_contact"], [(c, n, "", ch) for c, n, ch, _ in CUSTOMERS])
    write("suppliers.csv", ["id", "name", "phone", "default_terms"], [(s, n, "", t) for s, n, t in SUPPLIERS])
    write("supplier_items.csv", ["supplier_id", "ingredient_id", "pack_size", "price_per_pack"], SUPPLIER_ITEMS)
    orders.sort(key=lambda o: (o[3], o[4] or "", o[0]))
    write("sales_orders.csv", ["id", "customer_id", "customer_name", "order_date", "fulfilment_date",
                               "fulfilment_time", "channel", "status", "notes"],
          [(o[0], o[1], CUSTOMER[o[1]][1], o[2].isoformat(), o[3].isoformat(), o[4],
            CUSTOMER[o[1]][2], o[5], "") for o in orders])
    write("order_lines.csv", ["order_id", "line_no", "product_id", "quantity", "unit_price"],
          [(o[0], n, p, q, PRICE[p]) for o in orders for n, (p, q) in enumerate(o[6], start=1)])
    pos.sort(key=lambda p: p[0])
    write("purchase_orders.csv", ["id", "supplier_id", "supplier_name", "order_date", "expected_date", "expected_time",
                                  "status", "terms"], pos)
    write("purchase_order_lines.csv", ["po_id", "line_no", "item_id", "ordered_qty", "received_qty", "pack_size",
                                       "price_per_pack"], po_lines)
    write("goods_receipts.csv", ["po_id", "line_no", "quantity", "date", "time"], receipts)
    write("invoices.csv", ["id", "sales_order_id", "customer_id", "customer_name", "invoice_date", "status",
                           "subtotal", "tax_note"], invoices)
    write("invoice_lines.csv", ["invoice_id", "line_no", "product_id", "description", "quantity", "unit_price",
                                "amount"], inv_lines)
    write("sales_history.csv", ["date", "product_id", "quantity"], history)
    print(f"Wrote {OUT}: {len(PRODUCTS)} products, {len(ITEMS)} items, {len(CUSTOMERS)} customers, "
          f"{len(orders)} orders, {len(pos)} purchase orders, {len(invoices)} invoices, {len(history)} sales days.")


def engine_need(orders: list[tuple], history: list[tuple]) -> dict[str, int]:
    """Today's unmade orders + tomorrow's demand per item, worked out by the real engine on a scratch database
    holding this catalogue with unlimited stock."""
    import os
    import tempfile

    from app.storage.db import Database
    from app.storage.seed import load_seed, IST
    from app.business_data.local_sqlite import LocalSqliteRepository
    from app.domain.fulfilment import assess_fulfilment

    big = [(i, n, d, u, 0, 1, "07:30") for i, n, d, u in ITEMS]  # zero stock: every needed item reports its need
    tmp = Path(tempfile.mkdtemp())
    global OUT
    real_out, OUT = OUT, tmp
    try:
        write("settings.csv", ["key", "value"], [("fixture_today", TODAY.isoformat()), ("business_name", "x")])
        write("products.csv", ["id", "name", "unit", "price", "active"], [(p, n, "piece", pr, 1) for p, n, pr, _ in PRODUCTS])
        write("inventory_items.csv", ["id", "name", "dimension", "base_unit", "on_hand", "reorder_level",
                                      "updated_time"], big)
        write("product_requirements.csv", ["product_id", "ingredient_id", "qty_per_unit"],
              [(p, i, q) for p, items in RECIPES.items() for i, q in items.items()])
        for name, header in [("item_packs.csv", ["ingredient_id", "pack_name", "pack_size"]),
                             ("entity_aliases.csv", ["entity_type", "alias", "entity_id"]),
                             ("suppliers.csv", ["id", "name", "phone", "default_terms"]),
                             ("supplier_items.csv", ["supplier_id", "ingredient_id", "pack_size", "price_per_pack"]),
                             ("purchase_orders.csv", ["id", "supplier_id", "supplier_name", "order_date",
                                                      "expected_date", "expected_time", "status", "terms"]),
                             ("purchase_order_lines.csv", ["po_id", "line_no", "item_id", "ordered_qty", "received_qty",
                                                           "pack_size", "price_per_pack"])]:
            write(name, header, [])
        write("customers.csv", ["id", "name", "phone", "preferred_contact"], [(c, n, "", ch) for c, n, ch, _ in CUSTOMERS])
        write("sales_orders.csv", ["id", "customer_id", "customer_name", "order_date", "fulfilment_date",
                                   "fulfilment_time", "channel", "status", "notes"],
              [(o[0], o[1], CUSTOMER[o[1]][1], o[2].isoformat(), o[3].isoformat(), o[4], "phone", o[5], "")
               for o in orders])
        write("order_lines.csv", ["order_id", "line_no", "product_id", "quantity", "unit_price"],
              [(o[0], n, p, q, PRICE[p]) for o in orders for n, (p, q) in enumerate(o[6], start=1)])
        write("sales_history.csv", ["date", "product_id", "quantity"], history)
        db = Database(":memory:")
        load_seed(db, datetime(TODAY.year, TODAY.month, TODAY.day, 8, 0, tzinfo=IST), tmp)
        risk = assess_fulfilment(LocalSqliteRepository(db), TODAY, TOMORROW)
        return {s.ingredient_id: s.required for s in risk.shortfalls}
    finally:
        OUT = real_out
        os.environ.setdefault("DEMO_DATASET", "bakery")


from app.domain.invoicing import NO_TAX  # noqa: E402  (after the constants; the module is imported from backend/)

if __name__ == "__main__":
    main()

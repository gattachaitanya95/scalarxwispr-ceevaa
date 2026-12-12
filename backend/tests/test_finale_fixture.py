"""M1: finale fixture, units with dimensions, aliases, simulated clock, persistence and schema upgrade."""
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from app.agent.keyless import detect
from app.agent.tools import execute
from app.business_data.base import BusinessDataError, NeedsClarification
from app.deps import build_services
from app.domain.capacity import production_capacity
from app.domain.forecast import weekday_baseline
from app.domain.units import format_quantity, normalize_quantity
from app.storage.db import Database

from .conftest import IST, TODAY, WEDNESDAY

START = datetime(2026, 12, 8, 8, 0, tzinfo=IST)


# ---- T01 / T02: the canonical fixture ---------------------------------------------------
def test_t01_seed_inventory_with_units(repo):
    stock = {i.id: (i.on_hand, i.base_unit) for i in repo.list_ingredients()}
    assert stock == {
        "butter": (2400, "g"), "flour": (18000, "g"), "sugar": (12000, "g"),
        "eggs": (140, "piece"), "milk": (8000, "ml"), "chocolate": (3000, "g"),
    }
    assert [i.id for i in repo.list_ingredients()][0] == "butter"  # fixture order kept for the briefing


def test_t02_sales_history_is_one_dated_source(repo):
    sales = {r.date: r.quantity for r in repo.list_sales("cupcake", before=TODAY)}
    last_ten = [sales[TODAY - timedelta(days=d)] for d in range(10, 0, -1)]  # 28 Nov .. 7 Dec
    assert last_ten == [75, 82, 78, 80, 94, 83, 77, 85, 72, 74]
    assert sum(last_ten) / 10 == 80
    assert sales[date(2026, 12, 2)] == 94  # one record, shared by both series
    baseline = weekday_baseline(repo, "cupcake", WEDNESDAY)
    assert [r.quantity for r in sorted(baseline.samples, key=lambda r: r.date)] == [84, 88, 92, 95, 87, 89, 91, 94]
    assert baseline.mean_units == 90
    assert max(r.date for r in baseline.samples) == date(2026, 12, 2)


def test_today_and_tomorrow_orders(repo):
    today = repo.list_orders(fulfilment_date=TODAY)
    assert sorted(o.status for o in today) == ["fulfilled", "fulfilled", "ready"]
    assert sum(o.quantity for o in repo.list_orders(WEDNESDAY, "confirmed")) == 24
    assert repo.get_purchase("PO-501").expected_at == datetime(2026, 12, 8, 18, 0, tzinfo=IST)


def test_master_data(repo):
    assert repo.get_setting("tax_profile") == "not_configured"
    assert repo.get_product("cupcake").price == 80
    packs = {(s.supplier_id, s.pack_size, s.price_per_pack) for s in repo.list_supplier_items("butter")}
    assert packs == {("lakshmi_dairy", 1000, 550), ("city_dairy", 500, 250)}
    assert {s.id for s in repo.list_suppliers()} == {"lakshmi_dairy", "city_dairy", "annapurna_mills"}


# ---- capacity over every ingredient, exact Decimal recipes ------------------------------
def test_other_ingredients_never_accidentally_bind(repo):
    cap = production_capacity(repo, "cupcake")
    units = {c.ingredient_id: c.units for c in cap.ingredients}
    assert units == {"butter": 120, "flour": 450, "sugar": 400, "eggs": 280, "milk": 320}
    assert (cap.units, cap.binding_ingredient) == (120, "butter")


def test_half_an_egg_per_cupcake_is_exact(repo):
    repo.apply_movement("eggs", -1, "test", None, "egg-1", START)
    assert next(c for c in production_capacity(repo, "cupcake").ingredients if c.ingredient_id == "eggs").units == 278
    repo.apply_movement("eggs", -100, "test", None, "egg-2", START)  # 39 eggs left
    cap = production_capacity(repo, "cupcake")
    assert (cap.units, cap.binding_ingredient) == (78, "eggs")  # any ingredient can bind, not just butter


def test_chocolate_cake_capacity_checks_the_whole_recipe(repo):
    cap = production_capacity(repo, "cake_1kg")
    assert {c.ingredient_id: c.units for c in cap.ingredients}["chocolate"] == 15
    assert (cap.units, cap.binding_ingredient) == (9, "butter")  # 15 chocolate cakes need more butter


# ---- units -------------------------------------------------------------------------------
@pytest.mark.parametrize("item,quantity,unit,expected", [
    ("butter", 1.2, "kg", 1200), ("butter", 400, "g", 400), ("butter", 400, None, 400),
    ("milk", 2, "litre", 2000), ("milk", 500, "ml", 500), ("eggs", 100, "eggs", 100), ("eggs", 12, "pieces", 12),
])
def test_normalize_quantity(repo, item, quantity, unit, expected):
    assert normalize_quantity(repo, repo.get_ingredient(item), quantity, unit) == expected


@pytest.mark.parametrize("item,quantity,unit", [
    ("butter", 500, "ml"),   # volume for a mass item
    ("eggs", 1.2, "kg"),     # never a fabricated g-to-egg conversion
    ("eggs", 1.5, "eggs"),   # whole pieces only
    ("milk", 0, "ml"),
])
def test_dimension_errors(repo, item, quantity, unit):
    with pytest.raises(BusinessDataError):
        normalize_quantity(repo, repo.get_ingredient(item), quantity, unit)


def test_t22_unknown_tray_size_asks_instead_of_guessing(db, repo):
    eggs = repo.get_ingredient("eggs")
    with pytest.raises(NeedsClarification, match="How many pieces are in one tray"):
        normalize_quantity(repo, eggs, 3, "trays")
    db.execute("INSERT INTO item_packs (ingredient_id, pack_name, pack_size) VALUES ('eggs', 'tray', 30)")
    assert normalize_quantity(repo, eggs, 3, "trays") == 90


def test_format_quantity(repo):
    item = repo.get_ingredient
    assert format_quantity(item("butter"), 2400) == "2.4 kg"
    assert format_quantity(item("butter"), 280) == "280 g"
    assert format_quantity(item("milk"), 8000) == "8 litres"
    assert format_quantity(item("milk"), 1000) == "1 litre"
    assert format_quantity(item("milk"), 250) == "250 ml"
    assert format_quantity(item("eggs"), 140) == "140 eggs"
    assert format_quantity(item("eggs"), 1) == "1 egg"


# ---- tools and keyless with units ---------------------------------------------------------
def test_eggs_consumption_readback_in_pieces(svc):
    result = execute(svc, "propose_inventory_consumption", {"ingredient_id": "anda", "quantity": 100, "unit": "eggs"})
    assert result.ok, result.summary
    assert result.data["readback"].startswith("Record 100 eggs used")
    assert "from 140 eggs to 40 eggs" in result.data["readback"]
    assert svc.repo.get_ingredient("eggs").on_hand == 140  # nothing until confirmed


def test_tray_without_pack_size_is_a_clarification_not_a_write(svc):
    result = execute(svc, "propose_inventory_consumption", {"ingredient_id": "eggs", "quantity": 3, "unit": "trays"})
    assert not result.ok and result.error == "needs_clarification"
    assert result.summary.startswith("Ask the owner: How many pieces are in one tray")
    assert svc.actions.list_pending() == []


def test_aliases_resolve_to_canonical_items(svc):
    assert execute(svc, "get_inventory", {"item_id": "makhan"}).data["id"] == "butter"
    assert execute(svc, "get_inventory", {"item_id": "doodh"}).summary.startswith("Milk on hand: 8 litres")
    assert execute(svc, "calculate_production_capacity", {"product_id": "cupcakes"}).data["units"] == 120


@pytest.mark.parametrize("text,expected", [
    ("100 ande use hue", ("eggs", 100, "piece")),
    ("500 ml doodh use hua", ("milk", 500, "ml")),
    ("2 litre milk use hua", ("milk", 2, "l")),
    ("1.2 kg butter use hua bulk cake mein", ("butter", 1.2, "kg")),
])
def test_keyless_understands_units(text, expected):
    intent, args = detect(text)
    assert intent == "record_consumption"
    assert (args["ingredient_id"], args["quantity"], args["unit"]) == expected


# ---- simulated clock ------------------------------------------------------------------------
def test_simulated_clock_starts_at_tuesday_8_dec_and_ticks():
    real = {"now": datetime(2026, 12, 13, 15, 0, tzinfo=IST)}  # the finale day, a Sunday afternoon
    svc = build_services(":memory:", now_fn=lambda: real["now"], clock_start=START)
    assert svc.clock.now() == START and svc.clock.today() == TODAY
    assert svc.clock.label() == "Simulated · Tue 8 Dec 2026"
    real["now"] += timedelta(minutes=30)
    assert svc.clock.now() == START + timedelta(minutes=30)
    svc.clock.set(datetime(2026, 12, 8, 18, 10, tzinfo=IST))
    assert svc.clock.now().strftime("%H:%M") == "18:10"
    with pytest.raises(ValueError):
        svc.clock.set(START)
    svc.reset_demo()
    assert svc.clock.now() == START


def test_simulated_clock_never_resets_the_demo_by_itself():
    real = {"now": datetime(2026, 12, 13, 15, 0, tzinfo=IST)}
    svc = build_services(":memory:", now_fn=lambda: real["now"], clock_start=START)
    svc.repo.apply_movement("butter", -1200, "test", None, "k1", svc.clock.now())
    real["now"] += timedelta(days=1)  # a new real day
    assert svc.ensure_current_day() is False
    assert svc.repo.get_ingredient("butter").on_hand == 1200


# ---- persistence and schema upgrade -----------------------------------------------------------
def test_state_survives_restart(tmp_path):
    path = str(tmp_path / "ceevaa.db")
    real = lambda: datetime(2026, 12, 13, 15, 0, tzinfo=IST)  # noqa: E731
    first = build_services(path, now_fn=real, clock_start=START)
    first.repo.apply_movement("butter", -1200, "test", None, "k1", first.clock.now())
    first.db.conn.close()
    second = build_services(path, now_fn=real, clock_start=START)
    assert second.repo.get_ingredient("butter").on_hand == 1200
    assert len(second.repo.list_movements()) == 1
    assert second.clock.now() == START  # anchor persisted: the simulated day did not restart


def test_prototype_volume_is_rebuilt_with_the_finale_fixture(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE ingredients (id TEXT PRIMARY KEY, name TEXT, stock_g INTEGER, reorder_level_g INTEGER, updated_at TEXT);
        INSERT INTO ingredients VALUES ('eggs', 'Eggs', 9000, 2000, 'x');
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta VALUES ('seeded', '1'), ('anchor_date', '2026-12-01'), ('clock_offset_seconds', '3600');
        CREATE TABLE preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO preferences VALUES ('voice', 'on');
    """)
    old.commit()
    old.close()
    svc = build_services(path, now_fn=lambda: START, clock_start=START)
    tables = {r["name"] for r in svc.db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "ingredients" not in tables and "inventory_items" in tables
    assert svc.repo.get_ingredient("eggs").on_hand == 140  # never 9,000 g silently reinterpreted
    assert svc.clock.now() == START  # the old developer jump was cleared
    assert svc.db.one("SELECT value FROM preferences WHERE key = 'voice'")["value"] == "on"
    assert Database(path).one("SELECT value FROM meta WHERE key = 'schema_version'")["value"] == "3"

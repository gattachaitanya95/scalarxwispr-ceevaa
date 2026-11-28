"""Business-rule regression tests: every storyline number from the blueprint (section 4 and 10)."""
import pytest

from app.business_data.base import BusinessDataError
from app.domain.capacity import ingredient_requirements, production_capacity
from app.domain.forecast import weekday_baseline
from app.domain.impact import assess_inventory_impact
from app.domain.inventory import record_consumption
from app.storage.seed import load_seed

from .conftest import DEMO_NOW, NOW, TODAY, WEDNESDAY


def consume_bulk_cake_butter(repo, key="act-bulk-cake-1"):
    return record_consumption(repo, "butter", 1200, "bulk_cake_order", "voice", key, NOW)


def cupcake_impact(repo):
    assessment = assess_inventory_impact(repo, "butter", WEDNESDAY)
    return assessment, next(p for p in assessment.products if p.product_id == "cupcake")


# ---- seed + forecast ---------------------------------------------------------
def test_seed_matches_storyline(repo):
    assert repo.get_ingredient("butter").stock_g == 2400
    assert ingredient_requirements(repo, "cupcake", 1)["butter"] == 20
    po = repo.get_purchase("PO-501")
    assert (po.supplier_name, po.ordered_g, po.received_g, po.status) == ("Lakshmi Dairy", 1000, 0, "pending")
    assert len(repo.list_orders(fulfilment_date=TODAY, status="confirmed")) == 3


def test_wednesday_baseline_is_mean_of_last_eight_wednesdays(repo):
    baseline = weekday_baseline(repo, "cupcake", WEDNESDAY)
    assert baseline.weeks_found == 8
    assert sorted(r.quantity for r in baseline.samples) == sorted([84, 88, 92, 95, 87, 89, 91, 94])
    assert baseline.mean_units == 90
    # The 9th, older Wednesday (140) and non-Wednesday days are excluded.
    assert all(r.date.weekday() == 2 for r in baseline.samples)
    assert 140 not in [r.quantity for r in baseline.samples]


def test_butter_is_the_binding_ingredient(repo):
    cap = production_capacity(repo, "cupcake")
    assert cap.units == 120
    assert cap.binding_ingredient == "butter"


# ---- scene 1: no shortage at 2.4 kg ------------------------------------------
def test_initial_stock_is_not_flagged_as_shortage(repo):
    assessment, cupcake = cupcake_impact(repo)
    assert cupcake.capacity_now == 120
    assert cupcake.baseline_units == 90
    assert cupcake.gap_now == 0
    assert cupcake.status == "ok"
    assert not assessment.at_risk


# ---- scene 2: confirmed 1.2 kg consumption reveals risk ----------------------
def test_consumption_reveals_wednesday_risk(repo):
    result = consume_bulk_cake_butter(repo)
    assert result.applied and result.stock_before_g == 2400 and result.stock_after_g == 1200
    assessment, cupcake = cupcake_impact(repo)
    assert assessment.stock_g == 1200
    assert cupcake.capacity_now == 60
    assert cupcake.gap_now == 30
    assert cupcake.status == "baseline_at_risk"


def test_replaying_same_idempotency_key_does_not_deduct_twice(repo):
    consume_bulk_cake_butter(repo)
    replay = consume_bulk_cake_butter(repo)
    assert replay.applied is False
    assert replay.stock_after_g == 1200
    assert repo.get_ingredient("butter").stock_g == 1200
    assert len(repo.list_movements("butter")) == 1


def test_different_keys_are_separate_movements(repo):
    consume_bulk_cake_butter(repo, "a")
    consume_bulk_cake_butter(repo, "b")
    assert repo.get_ingredient("butter").stock_g == 0


# ---- scene 3: the 24 booked are not added on top of 90 ----------------------
def test_booked_units_are_not_double_counted(repo):
    consume_bulk_cake_butter(repo)
    _, cupcake = cupcake_impact(repo)
    assert cupcake.booked_units == 24
    assert cupcake.booked_covered is True
    assert cupcake.gap_now == 30  # 90 - 60, NOT (90 + 24) - 60


# ---- pending / received purchases --------------------------------------------
def test_pending_purchase_does_not_count_as_stock(repo):
    consume_bulk_cake_butter(repo)
    assessment, cupcake = cupcake_impact(repo)
    assert assessment.pending_g == 1000
    assert repo.get_ingredient("butter").stock_g == 1200
    assert cupcake.capacity_now == 60
    assert cupcake.capacity_if_pending_arrives == 110
    assert cupcake.gap_if_pending_arrives == 0


def test_full_receipt_raises_capacity_to_110(repo):
    consume_bulk_cake_butter(repo)
    repo.record_receipt("PO-501", 1000, NOW)
    assessment, cupcake = cupcake_impact(repo)
    assert repo.get_purchase("PO-501").status == "received"
    assert assessment.pending_g == 0
    assert cupcake.capacity_now == 110
    assert cupcake.gap_now == 0


def test_partial_receipt_400g(repo):
    consume_bulk_cake_butter(repo)
    repo.record_receipt("PO-501", 400, NOW)
    assessment, cupcake = cupcake_impact(repo)
    assert repo.get_purchase("PO-501").status == "partial"
    assert cupcake.capacity_now == 80
    assert cupcake.gap_now == 10
    assert assessment.pending_g == 600
    assert cupcake.capacity_if_pending_arrives == 110


def test_receipt_cannot_exceed_outstanding(repo):
    with pytest.raises(BusinessDataError):
        repo.record_receipt("PO-501", 1001, NOW)


# ---- validation ----------------------------------------------------------------
@pytest.mark.parametrize("grams", [0, -5, 1_000_000])
def test_invalid_consumption_amounts_rejected(repo, grams):
    with pytest.raises(BusinessDataError):
        record_consumption(repo, "butter", grams, "x", None, f"k{grams}", NOW)
    assert repo.get_ingredient("butter").stock_g == 2400


def test_cannot_consume_more_than_stock(repo):
    with pytest.raises(BusinessDataError):
        record_consumption(repo, "butter", 2401, "x", None, "too-much", NOW)
    assert repo.get_ingredient("butter").stock_g == 2400
    assert repo.list_movements() == []


def test_unknown_ingredient_rejected(repo):
    with pytest.raises(BusinessDataError):
        record_consumption(repo, "ghee", 10, "x", None, "ghee-1", NOW)


# ---- reset ------------------------------------------------------------------------
def test_reset_restores_seed_state(db, repo):
    consume_bulk_cake_butter(repo)
    repo.record_receipt("PO-501", 400, NOW)
    load_seed(db, DEMO_NOW)
    assert repo.get_ingredient("butter").stock_g == 2400
    assert repo.get_purchase("PO-501").received_g == 0
    assert repo.list_movements() == []
    _, cupcake = cupcake_impact(repo)
    assert cupcake.capacity_now == 120

"""The demo runs on the real current date: relative seed data, late-start delivery rule, new-day reset."""
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app.deps import build_services
from app.domain.impact import assess_inventory_impact
from app.main import app
from app.storage.seed import due_time_for

from .conftest import IST


def services_at(now: datetime):
    return build_services(":memory:", now_fn=lambda: now)


def test_seed_anchors_on_any_date_and_keeps_the_story():
    friday = datetime(2027, 3, 12, 9, 30, tzinfo=IST)  # a Friday -> tomorrow is Saturday
    svc = services_at(friday)
    tomorrow = date(2027, 3, 13)
    assert svc.clock.today() == friday.date()
    assert len(svc.repo.list_orders(friday.date(), "confirmed")) == 3
    assert sum(o.quantity for o in svc.repo.list_orders(tomorrow, "confirmed")) == 24
    cupcake = next(p for p in assess_inventory_impact(svc.repo, "butter", tomorrow).products if p.product_id == "cupcake")
    assert cupcake.baseline.weekday == "Saturday"
    assert (cupcake.capacity_now, cupcake.baseline_units, cupcake.gap_now) == (120, 90, 0)
    assert svc.repo.get_purchase("PO-501").expected_at == datetime(2027, 3, 12, 18, 0, tzinfo=IST)


def test_late_start_moves_todays_delivery_two_hours_out():
    today = date(2027, 3, 12)
    assert due_time_for(datetime(2027, 3, 12, 15, 59, tzinfo=IST), today, "18:00", True).hour == 18
    late = due_time_for(datetime(2027, 3, 12, 17, 7, tzinfo=IST), today, "18:00", True)
    assert late == datetime(2027, 3, 12, 19, 15, tzinfo=IST)  # 17:07 + 2h = 19:07 -> rounded up to 19:15
    assert due_time_for(datetime(2027, 3, 12, 23, 0, tzinfo=IST), today, "18:00", True).strftime("%H:%M") == "23:45"
    # received purchases and other days keep their recorded time
    assert due_time_for(datetime(2027, 3, 12, 20, 0, tzinfo=IST), today, "18:00", False).hour == 18
    assert due_time_for(datetime(2027, 3, 12, 20, 0, tzinfo=IST), today - timedelta(days=4), "11:00", True).hour == 11


def test_clock_follows_real_time_plus_offset_and_never_goes_back():
    current = {"now": datetime(2027, 3, 12, 9, 0, tzinfo=IST)}
    svc = build_services(":memory:", now_fn=lambda: current["now"])
    svc.clock.advance(60)
    current["now"] += timedelta(minutes=5)  # real time keeps ticking after a jump
    assert svc.clock.now() == datetime(2027, 3, 12, 10, 5, tzinfo=IST)
    try:
        svc.clock.set(datetime(2027, 3, 12, 9, 0, tzinfo=IST))
        raise AssertionError("clock moved backwards")
    except ValueError:
        pass


def test_new_real_day_resets_the_demo():
    current = {"now": datetime(2027, 3, 12, 9, 0, tzinfo=IST)}
    svc = build_services(":memory:", now_fn=lambda: current["now"])
    svc.repo.apply_movement("butter", -1200, "test", None, "k1", current["now"])
    assert not svc.ensure_current_day()
    current["now"] = datetime(2027, 3, 13, 8, 0, tzinfo=IST)
    assert svc.ensure_current_day()
    assert svc.repo.get_ingredient("butter").stock_g == 2400
    assert len(svc.repo.list_orders(date(2027, 3, 13), "confirmed")) == 3


def test_jump_past_deadline_endpoint(svc):
    with TestClient(app) as client:
        client.post("/api/chat", json={"intent": "track_supplier"})  # no deadline: PO's promised time
        moved = client.post("/api/demo/clock", json={"past_deadline": True}).json()
        assert moved["now"].startswith("2026-12-01T18:10")
        assert len(moved["check"]["alerts"]) == 1

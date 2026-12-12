"""M4b: questions outside the story are answered from data, with sources; what we don't hold is said plainly."""
from app.agent.tools import execute


def test_all_stock_lists_every_item_and_expected_deliveries(svc):
    r = execute(svc, "get_all_stock", {})
    assert r.ok and r.summary.startswith("On hand now: ")
    assert "Butter 2.4 kg (plus 1 kg expected)" in r.summary
    assert "inventory_items:*" in r.source_refs


def test_sales_summary_has_takings_and_admits_no_till_today(svc):
    r = execute(svc, "get_sales_summary", {"days": 7})
    assert r.ok and "cupcakes on 7 days at ₹80 each, ₹" in r.summary and "I don't have today's takings" in r.summary


def test_customers_ranked_by_value_and_unknown_customer(svc):
    r = execute(svc, "get_customer_summary", {})
    assert r.ok and r.summary.startswith("Customers by order value: ")
    missing = execute(svc, "get_customer_summary", {"customer": "Taj Hotel"})
    assert missing.ok and missing.summary.startswith("I don't have that data")


def test_supplier_summary_lists_packs_prices_and_open_orders(svc):
    r = execute(svc, "get_supplier_summary", {})
    assert r.ok and "Lakshmi Dairy sells" in r.summary and "PO-501 due 6:00 PM today" in r.summary
    assert execute(svc, "get_supplier_summary", {"supplier": "Amul"}).summary.startswith("I don't have that data")


def test_business_update_is_orders_only_until_something_is_short(svc):
    from app.voice.prompt import build_system_prompt

    seed = execute(svc, "get_business_briefing", {})
    assert "One thing" not in seed.summary and "SESSION OPENER" not in build_system_prompt(svc)
    p = execute(svc, "propose_sales_order", {"customer": "Sunrise School", "product_id": "cupcake", "quantity": 100,
                                            "fulfilment_date": "tomorrow", "fulfilment_time": "10:00"})
    execute(svc, "confirm_pending_action", {"pending_action_id": p.data["pending_action_id"]})
    update = execute(svc, "get_business_briefing", {}).summary
    assert update.count("One thing:") == 1
    assert "One thing: for tomorrow's orders, butter (80 g short). Offer the details" in update
    assert "One thing: for tomorrow's orders, butter (80 g short)." in build_system_prompt(svc)


def test_engine_states_totals_and_unit_prices_so_the_model_never_adds_up(svc):
    p = execute(svc, "propose_sales_order", {"customer": "Sunrise School", "product_id": "cupcake", "quantity": 100,
                                            "fulfilment_date": "tomorrow"})
    execute(svc, "confirm_pending_action", {"pending_action_id": p.data["pending_action_id"]})
    orders = execute(svc, "get_sales_orders", {"fulfilment_date": "tomorrow"}).summary
    assert orders.endswith("Totals: tomorrow: 3 active orders, 124 cupcakes in total.")
    cancel = execute(svc, "propose_order_cancellation", {"order_id": "SO-SUN-001"})
    execute(svc, "confirm_pending_action", {"pending_action_id": cancel.data["pending_action_id"]})
    after = execute(svc, "get_sales_orders", {"fulfilment_date": "tomorrow"}).summary
    assert "(cancelled)" in after and after.endswith("Totals: tomorrow: 2 active orders, 24 cupcakes in total.")
    assert "at ₹80 each" in execute(svc, "get_sales_summary", {"days": 7}).summary

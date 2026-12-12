"""Tool registry: validation, propose -> confirm protocol, idempotency."""
from app.agent.tools import REGISTRY, declarations, execute


def propose_butter(svc, quantity=1.2, unit="kg"):
    result = execute(svc, "propose_inventory_consumption",
                     {"ingredient_id": "butter", "quantity": quantity, "unit": unit, "reason": "bulk cake order"})
    assert result.ok, result.summary
    return result


def butter(svc):
    return svc.repo.get_ingredient("butter").on_hand


def test_all_blueprint_tools_registered():
    expected = {
        "get_business_briefing", "get_inventory", "get_recipe_requirements", "get_historical_sales",
        "calculate_production_capacity", "get_pending_purchases", "assess_inventory_impact",
        "propose_inventory_consumption", "confirm_pending_action", "create_monitoring_commitment",
        "check_due_commitments",
    }
    assert expected <= set(REGISTRY)
    for decl in declarations():
        assert decl["parameters"]["type"] == "object"


def test_briefing_scene_one(svc):
    result = execute(svc, "get_business_briefing", {})
    assert result.ok
    s = result.summary
    assert "3 orders today: 2 completed and 1 ready for collection" in s
    assert "40 cookies for Anil Kumar (ready for collection)" in s
    assert "24 cupcakes are booked" in s
    # Owner's rule: customer orders only; stock, risk and deliveries come up after reported usage.
    for word in ("On hand", "flour", "140 eggs", "Lakshmi", "shortage", "butter"):
        assert word not in s, word
    assert result.data["risks"] == []


def test_propose_does_not_change_stock(svc):
    result = propose_butter(svc)
    assert (result.data["amount"], result.data["base_unit"]) == (1200, "g")
    assert "1.2 kg" in result.data["readback"]
    assert butter(svc) == 2400


def test_confirm_commits_once_and_reassesses(svc):
    action_id = propose_butter(svc).data["pending_action_id"]
    first = execute(svc, "confirm_pending_action", {"pending_action_id": action_id})
    assert first.ok
    assert butter(svc) == 1200
    cupcake = next(p for p in first.data["impact"]["products"] if p["product_id"] == "cupcake")
    assert (cupcake["capacity_now"], cupcake["gap_now"], cupcake["capacity_if_pending_arrives"]) == (60, 30, 110)
    assert "a typical Wednesday sells 90 and only 60 can be made (30 short of that)" in first.summary

    again = execute(svc, "confirm_pending_action", {"pending_action_id": action_id})
    assert again.ok and again.data["already_committed"] is True
    assert butter(svc) == 1200
    assert len(svc.repo.list_movements("butter")) == 1


def test_unknown_action_id_changes_nothing(svc):
    result = execute(svc, "confirm_pending_action", {"pending_action_id": "ACT-doesnotexist"})
    assert not result.ok
    assert butter(svc) == 2400


def test_cancelled_action_cannot_be_confirmed(svc):
    action_id = propose_butter(svc).data["pending_action_id"]
    assert execute(svc, "cancel_pending_action", {"pending_action_id": action_id}).data["cancelled"]
    assert not execute(svc, "confirm_pending_action", {"pending_action_id": action_id}).ok
    assert butter(svc) == 2400


def test_expired_action_cannot_be_confirmed(svc, wall):
    action_id = propose_butter(svc).data["pending_action_id"]
    wall.tick(minutes=6)
    result = execute(svc, "confirm_pending_action", {"pending_action_id": action_id})
    assert not result.ok and "expired" in result.summary
    assert butter(svc) == 2400


def test_new_proposal_supersedes_old_one(svc):
    old = propose_butter(svc, 100, "g").data["pending_action_id"]
    new = propose_butter(svc, 200, "g").data["pending_action_id"]
    assert not execute(svc, "confirm_pending_action", {"pending_action_id": old}).ok
    assert execute(svc, "confirm_pending_action", {"pending_action_id": new}).ok
    assert butter(svc) == 2200


def test_invalid_arguments_rejected(svc):
    assert not execute(svc, "propose_inventory_consumption", {"ingredient_id": "butter", "quantity": -1}).ok
    assert not execute(svc, "propose_inventory_consumption",
                       {"ingredient_id": "butter", "quantity": 1, "unit": "litre"}).ok
    assert not execute(svc, "propose_inventory_consumption", {"ingredient_id": "ghee", "quantity": 1}).ok
    assert not execute(svc, "propose_inventory_consumption",
                       {"ingredient_id": "butter", "quantity": 3, "unit": "kg"}).ok  # more than stock
    assert not execute(svc, "no_such_tool", {}).ok
    assert butter(svc) == 2400


def test_receipt_flow_raises_capacity(svc):
    execute(svc, "confirm_pending_action", {"pending_action_id": propose_butter(svc).data["pending_action_id"]})
    proposal = execute(svc, "propose_purchase_receipt", {"purchase_id": "PO-501", "quantity": 400, "unit": "g"})
    assert proposal.ok and butter(svc) == 1200
    done = execute(svc, "confirm_pending_action", {"pending_action_id": proposal.data["pending_action_id"]})
    assert done.ok and butter(svc) == 1600
    cupcake = next(p for p in done.data["impact"]["products"] if p["product_id"] == "cupcake")
    assert (cupcake["capacity_now"], cupcake["gap_now"]) == (80, 10)
    # retry is a no-op
    execute(svc, "confirm_pending_action", {"pending_action_id": proposal.data["pending_action_id"]})
    assert butter(svc) == 1600 and svc.repo.get_purchase("PO-501").received_g == 400


def test_read_tools(svc):
    assert "120 vanilla" not in execute(svc, "calculate_production_capacity", {"product_id": "cupcake"}).summary
    assert execute(svc, "calculate_production_capacity", {"product_id": "cupcake"}).data["units"] == 120
    assert execute(svc, "get_historical_sales", {"product_id": "cupcake", "weekday": "Wednesday"}).data["mean_units"] == 90
    assert execute(svc, "get_recipe_requirements", {"product_id": "cupcake", "units": 90}).data["requirements"]["butter"] == 1800
    assert execute(svc, "get_pending_purchases", {"ingredient_id": "butter"}).data["purchases"][0]["id"] == "PO-501"
    assert execute(svc, "get_inventory", {"item_id": "BUTTER"}).data["on_hand"] == 2400


def test_usage_reason_comes_from_owner_words():
    from app.agent.keyless import detect
    assert detect("Cake order complete kiya, 200 g butter use hua")[1]["reason"] == "cake order"
    assert detect("1.2 kg butter use hua bulk cake mein")[1]["reason"] == "bulk cake order"
    assert detect("300 g butter cupcakes ke liye")[1]["reason"] == "cupcake batch"
    assert detect("500 g butter use hua")[1]["reason"] == "production"


def test_pending_line_when_delivery_cannot_save_bookings(svc):
    """Delivery too small even for the bookings: say so and ask for more stock (no false comfort)."""
    from app.agent.hinglish import pending_line
    p = {"product_id": "cupcake", "binding_ingredient": "butter", "capacity_now": 5,
         "capacity_if_pending_arrives": 15, "booked_covered": False, "booked_covered_if_pending_arrives": False,
         "gap_if_pending_arrives": 75}
    line = pending_line(svc.repo, p, 200, "Lakshmi Dairy")
    assert "booked orders poore nahi honge" in line and "extra butter ka intezaam" in line


def test_briefing_is_orders_plus_one_offer_sentence_when_stock_is_at_risk(svc):
    used = execute(svc, "propose_inventory_consumption", {"ingredient_id": "eggs", "quantity": 110, "unit": "eggs"})
    done = execute(svc, "confirm_pending_action", {"pending_action_id": used.data["pending_action_id"]})
    assert "60" in done.summary  # the risk is flagged when usage is reported: 30 eggs make 60 cupcakes
    s = execute(svc, "get_business_briefing", {}).summary
    assert s.endswith("One thing: for tomorrow's orders, eggs (15 eggs short). Offer the details; do not give them "
                      "unless asked.")
    assert "Below reorder" not in s and "Risk" not in s and "60" not in s


def _use(svc, item, quantity, unit):
    proposed = execute(svc, "propose_inventory_consumption", {"ingredient_id": item, "quantity": quantity, "unit": unit})
    return execute(svc, "confirm_pending_action", {"pending_action_id": proposed.data["pending_action_id"]}).summary


def test_usage_names_the_expected_delivery(svc):
    s = _use(svc, "butter", 1.2, "kg")
    assert s.startswith("DONE: Recorded 1.2 kg of butter used. Stock is now 1.2 kg. SAY FIRST: Tomorrow: all 24 "
                        "booked cupcakes can be made, but a typical Wednesday sells 90 and only 60 can be made "
                        "(30 short of that). If Lakshmi Dairy's 1 kg butter (due 6:00 PM today) arrives, that is "
                        "covered too. Short now: butter 600 g. NEXT STEP: The expected deliveries cover it. Offer "
                        "to watch Lakshmi Dairy's 1 kg butter (due 6:00 PM today)")
    assert "Short for tomorrow's demand: butter (600 g short: needs 1.8 kg, has 1.2 kg). Every other ingredient is enough." in s
    assert "If Lakshmi Dairy's 1 kg butter delivery due 6:00 PM today (not yet received) arrives, butter is covered." in s
    assert "With the expected deliveries in, you can make 110 cupcakes." in s


def test_only_ingredients_short_of_demand_are_flagged(svc):
    """Owner's rule: check every ingredient against booked + typical demand; flag only real shortfalls.
    1.2 kg butter, then 90 eggs: 50 eggs cover the 45 needed for 90 cupcakes, so only butter is flagged."""
    _use(svc, "butter", 1.2, "kg")
    s = _use(svc, "eggs", 90, "eggs")
    assert "Stock is now 50 eggs" in s
    assert "Short for tomorrow's demand: butter (600 g short" in s
    assert "eggs (" not in s and "reorder" not in s
    assert "With the expected deliveries in, you can make 100 cupcakes." in s  # eggs then limit at 100


def test_an_ingredient_short_with_no_delivery_says_so(svc):
    _use(svc, "eggs", 100, "eggs")  # 40 eggs: 90 cupcakes need 45
    s = _use(svc, "milk", 6, "litre")  # 2 litres: 90 cupcakes need 2.25 litres
    assert "eggs (5 eggs short: needs 45 eggs, has 40 eggs)" in s
    assert "milk (250 ml short: needs 2.25 litres, has 2 litres)" in s
    assert "No eggs delivery is expected." in s and "No milk delivery is expected." in s
    assert "butter" not in s


def test_no_shortfall_says_every_ingredient_is_enough(svc):
    s = _use(svc, "sugar", 2, "kg")
    assert "Every ingredient covers the demand for tomorrow." in s


def _order_today(svc, quantity, status="confirmed"):
    from .conftest import add_order
    add_order(svc, quantity, svc.clock.today(), status)


def test_todays_unmade_orders_count_before_tomorrow(svc):
    _order_today(svc, 50)  # 50 cupcakes still to make today: 1 kg butter
    s = _use(svc, "butter", 1.2, "kg")  # 1.2 kg left: today 1 kg + tomorrow 1.8 kg = 2.8 kg
    assert "not enough for today's orders" not in s  # today's orders alone are covered
    assert "only 10 of the 24 booked cupcakes can be made" in s  # 200 g left for tomorrow after today's 1 kg
    assert ("Short for today's orders and tomorrow's demand: butter (1.6 kg short: needs 2.8 kg, "
            "1 kg of it for today's orders, has 1.2 kg)") in s
    assert "butter is still 600 g short" in s  # Lakshmi's 1 kg is not enough for both days


def test_shortfall_for_todays_orders_is_urgent(svc):
    _order_today(svc, 50)
    s = _use(svc, "butter", 2.2, "kg")  # 200 g left, today's 50 cupcakes need 1 kg
    assert s.startswith("DONE: Recorded 2.2 kg of butter used. Stock is now 200 g. "
                        "SAY FIRST: Today's orders still to be made are short: butter 800 g. "
                        "Tomorrow: only 0 of the 24 booked cupcakes can be made now (24 short).")
    assert "NEXT STEP: Still short even with the expected deliveries: butter 1.6 kg" in s


def test_ready_orders_today_need_no_ingredients(svc):
    _order_today(svc, 50, status="ready")  # already made
    s = _use(svc, "butter", 1.2, "kg")
    assert "Short for tomorrow's demand: butter (600 g short: needs 1.8 kg, has 1.2 kg)" in s


def test_confirmation_summary_is_facts_not_an_english_question(svc):
    """Live voice field bug: Gemini read the English "Record 1.5 kg of butter used...?" out verbatim."""
    s = execute(svc, "propose_inventory_consumption", {"ingredient_id": "butter", "quantity": 1.5, "unit": "kg",
                                                       "reason": "order"}).summary
    assert s.startswith("Proposed, NOT recorded yet. In the owner's language")
    assert "Used: 1.5 kg. Reason: order. Stock would go from 2.4 kg to 900 g." in s
    assert "?" not in s

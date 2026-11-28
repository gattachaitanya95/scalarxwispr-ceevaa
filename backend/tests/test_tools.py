"""Tool registry: validation, propose -> confirm protocol, idempotency."""
from app.agent.tools import REGISTRY, declarations, execute


def propose_butter(svc, quantity=1.2, unit="kg"):
    result = execute(svc, "propose_inventory_consumption",
                     {"ingredient_id": "butter", "quantity": quantity, "unit": unit, "reason": "bulk cake order"})
    assert result.ok, result.summary
    return result


def butter(svc):
    return svc.repo.get_ingredient("butter").stock_g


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
    assert "3 confirmed orders today" in s
    assert "24 cupcakes are booked" in s
    assert "Butter stock is 2.4 kg" in s
    assert "Lakshmi Dairy" in s and "not yet received" in s
    assert "No ingredient shortages" in s
    assert result.data["risks"] == []


def test_propose_does_not_change_stock(svc):
    result = propose_butter(svc)
    assert result.data["grams"] == 1200
    assert "1.2 kg" in result.data["readback"]
    assert butter(svc) == 2400


def test_confirm_commits_once_and_reassesses(svc):
    action_id = propose_butter(svc).data["pending_action_id"]
    first = execute(svc, "confirm_pending_action", {"pending_action_id": action_id})
    assert first.ok
    assert butter(svc) == 1200
    cupcake = next(p for p in first.data["impact"]["products"] if p["product_id"] == "cupcake")
    assert (cupcake["capacity_now"], cupcake["gap_now"], cupcake["capacity_if_pending_arrives"]) == (60, 30, 110)
    assert "30 cupcakes short" in first.summary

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
    assert execute(svc, "get_recipe_requirements", {"product_id": "cupcake", "units": 90}).data["grams"]["butter"] == 1800
    assert execute(svc, "get_pending_purchases", {"ingredient_id": "butter"}).data["purchases"][0]["id"] == "PO-501"
    assert execute(svc, "get_inventory", {"item_id": "BUTTER"}).data["stock_g"] == 2400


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

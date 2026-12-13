"""M2: sales orders + lines, order service via confirmations, business events, fulfilment risk and what-ifs."""
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.agent.speech import leftover_roman
from app.agent.tools import execute
from app.business_data.models import OrderLine, PurchaseOrder, PurchaseOrderLine, SalesOrder
from app.domain.fulfilment import Hypothetical, assess_fulfilment
from app.main import app

from .conftest import TODAY, WEDNESDAY, add_order


def run(svc, name, **args):
    result = execute(svc, name, args)
    assert result.ok, result.summary
    return result


def confirm(svc, proposal):
    return run(svc, "confirm_pending_action", pending_action_id=proposal.data["pending_action_id"])


def add_sunrise(svc, quantity=100):
    proposal = run(svc, "propose_sales_order", customer="Sunrise School", product_id="cupcakes", quantity=quantity,
                   fulfilment_date="tomorrow", fulfilment_time="10:00")
    return proposal, confirm(svc, proposal)


def use(svc, item, quantity, unit):
    return confirm(svc, run(svc, "propose_inventory_consumption", ingredient_id=item, quantity=quantity, unit=unit))


def cupcakes(svc, what_if=None):
    risk = assess_fulfilment(svc.repo, TODAY, WEDNESDAY, what_if)
    return next(p for p in risk.products if p.product_id == "cupcake"), risk


def events(svc, kind=None):
    rows = svc.db.query("SELECT type FROM business_events ORDER BY occurred_at")
    return [r["type"] for r in rows if kind is None or r["type"] == kind]


# ---- T03 / T04: the Sunrise order through the order service -------------------------------------
def test_t03_order_exists_only_after_confirmation_and_exactly_once(svc):
    proposal = run(svc, "propose_sales_order", customer="Sunrise School", product_id="cupcakes", quantity=100,
                   fulfilment_date="tomorrow", fulfilment_time="10:00")
    assert proposal.summary.startswith("Proposed, NOT recorded yet")
    assert "Sunrise School (new customer)" in proposal.summary
    assert svc.repo.get_sales_order("SO-SUN-001") is None
    first = confirm(svc, proposal)
    again = confirm(svc, proposal)  # transport retry
    assert again.data["already_committed"]
    order = svc.repo.get_sales_order("SO-SUN-001")
    assert (order.customer_name, order.fulfilment_time, order.status) == ("Sunrise School", "10:00", "confirmed")
    assert order.lines == [OrderLine(line_no=1, product_id="cupcake", quantity=100, unit_price=Decimal(80))]
    assert sum(o.quantity for o in svc.repo.list_orders(WEDNESDAY, "confirmed")) == 124
    assert len(svc.repo.list_sales_orders(customer_id=order.customer_id)) == 1
    assert svc.repo.find_customer("sunrise school").id == order.customer_id
    assert events(svc) == ["order.created"]
    assert first.source_refs == ["sales_orders:SO-SUN-001"]


def test_t04_initial_impact_is_120_with_a_gap_of_4(svc):
    _, confirmed = add_sunrise(svc)
    p, _ = cupcakes(svc)
    assert (p.booked, p.typical, p.demand, p.capacity_now, p.gap_now) == (124, 90, 124, 120, 4)
    assert not p.booked_covered
    assert "124 confirmed, typical Wednesday sales 90 (already include pre-orders), so demand is 124" in confirmed.summary
    assert "You can make 120 now (the limit is butter): URGENT, 4 of the confirmed cupcakes cannot be made." in confirmed.summary


# ---- T05 / T06 / T07: consumption, retry, contingency -------------------------------------------
def test_t05_t06_t07_consumption_retry_and_contingent_delivery(svc):
    add_sunrise(svc)
    proposal = run(svc, "propose_inventory_consumption", ingredient_id="butter", quantity=1.2, unit="kg")
    confirm(svc, proposal)
    confirm(svc, proposal)  # T06: retry applies nothing
    assert svc.repo.get_ingredient("butter").on_hand == 1200
    assert len(svc.repo.list_movements()) == 1
    assert events(svc, "inventory.consumed") == ["inventory.consumed"]
    p, _ = cupcakes(svc)
    assert (p.capacity_now, p.gap_now) == (60, 64)  # T05
    assert (p.capacity_if_arrives, p.gap_if_arrives) == (110, 14)  # T07
    assert svc.repo.get_ingredient("butter").on_hand == 1200  # no physical stock increase
    summary = run(svc, "assess_fulfilment_risk").summary
    assert "You can make 60 now" in summary
    assert "If Lakshmi Dairy's 1 kg butter delivery due 6:00 PM today (not yet received) arrives, butter is still" in summary


# ---- T14 / T25: what-ifs change nothing -----------------------------------------------------------
def _snapshot(svc):
    return (svc.db.query("SELECT * FROM sales_orders"), svc.db.query("SELECT * FROM order_lines"),
            svc.db.query("SELECT id, on_hand FROM inventory_items"), svc.db.query("SELECT * FROM inventory_movements"),
            svc.db.query("SELECT * FROM business_events"), svc.actions.list_pending())


def test_t14_school_at_150_instead_of_100_is_a_labelled_scenario(svc):
    add_sunrise(svc)
    before = _snapshot(svc)
    result = run(svc, "assess_fulfilment_risk", what_if_order_id="SO-SUN-001", what_if_order_quantity=150)
    assert result.data["hypothetical"] == "SO-SUN-001 at 150 instead of 100"
    assert result.summary.startswith("SAY FIRST: WHAT-IF ONLY (SO-SUN-001 at 150 instead of 100); nothing was "
                                     "recorded or changed. Tomorrow: only 120 of the 174 booked cupcakes in this "
                                     "scenario can be made now (54 short).")
    assert "NEXT STEP: Nothing: this was only a scenario" in result.summary
    product = next(p for p in result.data["products"] if p["product_id"] == "cupcake")
    assert (product["booked"], product["demand"], product["capacity_now"]) == (174, 174, 120)
    assert _snapshot(svc) == before


def test_t25_hypothetical_100_eggs_used_writes_nothing(svc):
    add_sunrise(svc)
    before = _snapshot(svc)
    result = run(svc, "assess_fulfilment_risk", what_if_ingredient_id="anda", what_if_used_quantity=100,
                 what_if_unit="eggs")
    assert result.data["hypothetical"] == "100 eggs used"
    product = next(p for p in result.data["products"] if p["product_id"] == "cupcake")
    assert (product["capacity_now"], product["gap_now"], product["binding_ingredient"]) == (80, 44, "eggs")
    assert _snapshot(svc) == before
    assert svc.repo.get_ingredient("eggs").on_hand == 140


# ---- T18: a different ingredient binds; butter deliveries do not clear the risk ---------------------
def test_t18_eggs_bind_and_butter_receipts_do_not_clear_the_risk(svc):
    add_sunrise(svc)
    use(svc, "eggs", 100, "eggs")
    p, risk = cupcakes(svc)
    assert svc.repo.get_ingredient("eggs").on_hand == 40
    assert (p.capacity_now, p.gap_now, p.binding_ingredient) == (80, 44, "eggs")
    svc.repo.create_purchase_order(PurchaseOrder(
        id="PO-502", supplier_id="city_dairy", supplier_name="City Dairy", order_date=TODAY,
        expected_at=svc.clock.now(), status="open",
        lines=[PurchaseOrderLine(line_no=1, item_id="butter", ordered_qty=500, pack_size=500)]), svc.clock.now())
    for po in ("PO-501", "PO-502"):
        confirm(svc, run(svc, "propose_purchase_receipt", purchase_id=po))
    p, risk = cupcakes(svc)
    assert svc.repo.get_ingredient("butter").on_hand == 3900
    assert (p.capacity_now, p.gap_now, p.binding_ingredient) == (80, 44, "eggs")
    assert [s.ingredient_id for s in risk.shortfalls] == ["eggs"]


# ---- T20 / T21: shared ingredients, missing recipes -------------------------------------------------
def test_t20_two_products_never_claim_the_same_butter(svc):
    add_sunrise(svc)
    add_order(svc, 200, WEDNESDAY, product_id="cookie", customer="Office party", order_id="SO-OFF-001")
    _, risk = cupcakes(svc)
    butter = next(s for s in risk.shortfalls if s.ingredient_id == "butter")
    assert butter.required == 124 * 20 + 200 * 8  # 4,080 g for both products together
    assert butter.short == butter.required - 2400
    caps = {p.product_id: p.capacity_now for p in risk.products}
    # Orders are made in the order they are due (the cookie order has no time, so it is last): the booked
    # cupcakes get the butter first. The old rule set each product's whole demand aside for the other and left
    # 1.6 kg idle (40 cupcakes, 0 cookies).
    assert caps == {"cupcake": 120, "cookie": 0}
    assert caps["cupcake"] * 20 + caps["cookie"] * 8 <= 2400  # no double claim


def test_t21_product_without_a_recipe_gets_a_qualified_answer(svc):
    svc.db.execute("INSERT INTO products (id, name, unit, price, active) VALUES ('brownie', 'Brownie', 'piece', '60', 1)")
    add_order(svc, 30, WEDNESDAY, product_id="brownie", customer="Cafe", order_id="SO-CAF-001")
    result = run(svc, "assess_fulfilment_risk")
    assert result.data["needs_config"] == ["brownie"]
    assert "No recipe is set up for brownie, so its ingredient needs are unknown" in result.summary
    assert "cupcakes: 24 confirmed" in result.summary  # the rest is still checked


# ---- T24: cancellation removes demand, never reverses consumption -----------------------------------
def test_t24_cancel_removes_demand_but_not_past_consumption(svc):
    add_sunrise(svc)
    use(svc, "butter", 1.2, "kg")
    proposal = run(svc, "propose_order_cancellation", order_id="so-sun-001")
    assert svc.repo.get_sales_order("SO-SUN-001").status == "confirmed"  # not until confirmed
    done = confirm(svc, proposal)
    assert svc.repo.get_sales_order("SO-SUN-001").status == "cancelled"
    assert "stock already used stays used" in done.summary
    assert svc.repo.get_ingredient("butter").on_hand == 1200
    p, _ = cupcakes(svc)
    assert (p.booked, p.demand) == (24, 90)
    assert events(svc) == ["order.created", "inventory.consumed", "order.cancelled"]
    with pytest.raises(AssertionError):  # cancelled orders are closed
        run(svc, "propose_order_cancellation", order_id="SO-SUN-001")


def test_order_update_changes_quantity_after_confirmation(svc):
    add_sunrise(svc)
    proposal = run(svc, "propose_order_update", order_id="SO-SUN-001", quantity=80)
    assert "Change: quantity 100 to 80" in proposal.summary
    assert sum(o.quantity for o in svc.repo.list_orders(WEDNESDAY, "confirmed")) == 124
    confirm(svc, proposal)
    assert sum(o.quantity for o in svc.repo.list_orders(WEDNESDAY, "confirmed")) == 104
    assert events(svc)[-1] == "order.updated"


@pytest.mark.parametrize("args,message", [
    ({"order_id": "SO-ANI-001"}, "is ready; only confirmed orders"),  # already made
    ({"order_id": "SO-NOPE-001"}, "Unknown order"),
])
def test_closed_or_unknown_orders_cannot_be_cancelled(svc, args, message):
    result = execute(svc, "propose_order_cancellation", args)
    assert not result.ok and message in result.summary


def test_order_validation(svc):
    past = execute(svc, "propose_sales_order", {"customer": "X", "product_id": "cupcake", "quantity": 5,
                                                "fulfilment_date": (TODAY - timedelta(days=1)).isoformat()})
    assert not past.ok and "in the past" in past.summary
    unknown = execute(svc, "propose_sales_order", {"customer": "X", "product_id": "pizza", "quantity": 5,
                                                   "fulfilment_date": "tomorrow"})
    assert not unknown.ok and "Unknown product" in unknown.summary


def test_repeat_order_is_flagged_and_numbered(svc):
    add_sunrise(svc)
    again = run(svc, "propose_sales_order", customer="sunrise school", product_id="cupcake", quantity=100,
                fulfilment_date="tomorrow")
    assert "WARNING: SO-SUN-001 already has the same order" in again.summary
    confirm(svc, again)
    assert svc.repo.get_sales_order("SO-SUN-002") is not None


def test_124_plus_90_never_appears(svc):
    texts = [add_sunrise(svc)[1].summary, run(svc, "assess_fulfilment_risk").summary,
             run(svc, "get_business_briefing").summary,
             run(svc, "assess_inventory_impact", ingredient_id="butter").summary]
    for text in texts:
        assert "214" not in text, text


def test_recent_trend_and_orders_list(svc):
    trend = run(svc, "get_recent_sales_trend", product_id="cupcake")
    assert trend.data["mean"] == 80 and len(trend.data["days"]) == 10
    add_sunrise(svc)
    listed = run(svc, "get_sales_orders", fulfilment_date="tomorrow")
    assert [o["id"] for o in listed.data["orders"]] == ["SO-SNE-001", "SO-SUN-001", "SO-GRE-001"]  # due time, then id


# ---- no-key mode, API and events --------------------------------------------------------------------
@pytest.fixture
def client(svc):
    with TestClient(app) as c:
        yield c


def chat(client, **body):
    if getattr(client, "conversation_id", None):
        body.setdefault("conversation_id", client.conversation_id)
    r = client.post("/api/chat", json=body)
    assert r.status_code == 200, r.text
    client.conversation_id = r.json()["conversation_id"]
    return r.json()


def test_no_key_order_story_and_what_if(client, svc):
    readback = chat(client, intent="create_order", args={"customer": "Sunrise School", "product_id": "cupcake",
                                                         "quantity": 100, "fulfilment_time": "10:00"})["reply"]
    assert readback.startswith("Sunrise School (naya customer) ka 100 cupcakes ka order kal 10:00 baje ke liye add kar doon?")
    done = chat(client, message="haan")["reply"]
    assert done.startswith("Ho gaya, Sunrise School ka 100 cupcakes ka order add kiya (SO-SUN-001), kal ke liye.")
    assert "Kal 124 cupcakes confirmed hain, normal Wednesday ko 90 bikte hain (pre-orders shamil), toh demand 124 hai." in done
    assert "zaroori, 4 confirmed cupcakes nahi ban paayenge" in done
    scenario = chat(client, message="Agar school 150 cupcakes order kare toh?")
    assert scenario["intent"] == "what_if"
    assert scenario["reply"].startswith("Sirf andaaza hai, kuch record nahi kiya.")
    assert "Kal abhi 124 cupcakes confirmed hain; is andaaze mein kul 174 ho jayenge" in scenario["reply"]
    assert "toh demand 174 hogi" in scenario["reply"]
    assert svc.repo.get_sales_order("SO-SUN-001").lines[0].quantity == 100
    for reply in (readback, done, scenario["reply"]):
        # Customer names are data (later read from scanned notes); a Hindi voice reads them as written.
        assert [w for w in leftover_roman(reply) if w not in ("Sunrise", "School")] == [], reply


def test_api_order_flow_publishes_the_event_after_commit(client, svc):
    proposed = client.post("/api/orders", json={"customer": "Sunrise School", "product_id": "cupcake", "quantity": 100})
    assert proposed.status_code == 200
    assert svc.db.one("SELECT COUNT(*) AS n FROM business_events")["n"] == 0
    action = proposed.json()["data"]["pending_action_id"]
    assert client.post(f"/api/actions/{action}/confirm").status_code == 200
    stored = json.loads(svc.db.one("SELECT payload FROM business_events")["payload"])
    assert (stored["type"], stored["order_ids"], stored["dates"]) == ("order.created", ["SO-SUN-001"], ["2026-12-09"])
    assert svc.outbox.drain() == []  # already pushed to browsers by the API
    listed = client.get("/api/orders", params={"fulfilment_date": "tomorrow"}).json()
    assert "SO-SUN-001" in listed["summary"]
    what_if = client.get("/api/insights/fulfilment", params={"what_if_order_id": "SO-SUN-001",
                                                             "what_if_order_quantity": 150}).json()
    assert what_if["data"]["hypothetical"] and svc.repo.get_sales_order("SO-SUN-001").lines[0].quantity == 100


def test_old_orders_volume_is_rebuilt(tmp_path):
    import sqlite3

    from app.deps import build_services

    from .conftest import DEMO_NOW
    path = str(tmp_path / "v2.db")
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta VALUES ('schema_version', '2'), ('seeded', '1');
        CREATE TABLE orders (id TEXT PRIMARY KEY, customer TEXT);
        INSERT INTO orders VALUES ('ORD-1', 'Old');
    """)
    old.commit()
    old.close()
    svc = build_services(path, now_fn=lambda: DEMO_NOW, clock_start=DEMO_NOW)
    tables = {r["name"] for r in svc.db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "orders" not in tables and {"sales_orders", "order_lines", "business_events"} <= tables
    assert len(svc.repo.list_orders(WEDNESDAY, "confirmed")) == 2


def test_hypothetical_model_is_in_memory_only(svc):
    what_if = Hypothetical(label="test", stock_delta={"butter": -2400})
    p, _ = cupcakes(svc, what_if)
    assert p.capacity_now == 0 and svc.repo.get_ingredient("butter").on_hand == 2400
    assert SalesOrder  # imported model used by the order service


def test_no_key_update_and_cancel_replies(client, svc):
    chat(client, intent="create_order", args={"customer": "Sunrise School", "product_id": "cupcake", "quantity": 100})
    chat(client, message="haan")
    replies = [chat(client, intent="update_order", args={"order_id": "SO-SUN-001", "quantity": 80})["reply"]]
    assert replies[0].startswith("SO-SUN-001 (Sunrise School) mein quantity 100 se 80 kar doon?")
    replies.append(chat(client, message="haan")["reply"])
    assert replies[1].startswith("Ho gaya, SO-SUN-001 ab 80 cupcakes ka hai, kal ke liye.")
    replies.append(chat(client, intent="cancel_order", args={"order_id": "SO-SUN-001"})["reply"])
    assert "Jo stock use ho chuka hai woh wapas nahi aayega" in replies[2]
    replies.append(chat(client, message="haan")["reply"])
    assert replies[3].startswith("Ho gaya, SO-SUN-001 cancel kar diya.")
    replies.append(chat(client, intent="fulfilment_check")["reply"])
    assert "Kal 24 cupcakes confirmed hain" in replies[4] and "sab cover" in replies[4]
    for reply in replies:
        assert [w for w in leftover_roman(reply) if w not in ("Sunrise", "School")] == [], reply


def test_what_if_new_order_keeps_real_and_scenario_figures_apart(svc):
    """Live voice field bug: '274 confirmed' in a what-if was read as already booked, then 150 added again (424)."""
    add_sunrise(svc)
    result = run(svc, "assess_fulfilment_risk", what_if_product_id="cupcake", what_if_extra_quantity=150)
    s = result.summary
    assert "124 confirmed now (real). In this scenario 274 would be booked in total" in s
    assert "scenario demand is 274" in s
    assert "274 confirmed" not in s and "424" not in s
    assert "URGENT, 154 of the scenario's booked cupcakes cannot be made" in s
    product = next(p for p in result.data["products"] if p["product_id"] == "cupcake")
    assert (product["booked_actual"], product["booked"], product["demand"]) == (124, 274, 274)


def test_what_if_all_of_an_ingredient_is_used(svc):
    """'What if all the eggs are used?': no amount needed, nothing changes."""
    from app.agent.tools import execute

    before = svc.repo.get_ingredient("eggs").on_hand
    result = execute(svc, "assess_fulfilment_risk", {"what_if_ingredient_id": "eggs", "what_if_use_all": True})
    assert result.ok, result.summary
    assert result.summary.startswith(f"SAY FIRST: WHAT-IF ONLY ({before} eggs used)")
    assert "only 0 of the 24 booked cupcakes" in result.summary
    assert svc.repo.get_ingredient("eggs").on_hand == before

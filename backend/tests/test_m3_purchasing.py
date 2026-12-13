"""M3: purchase orders (pack rounding, never stock), goods receipts (partial, never over), invoice drafts."""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.agent.tools import execute
from app.domain.fulfilment import assess_fulfilment
from app.main import app

from .conftest import TODAY, WEDNESDAY


def run(svc, name, **args):
    result = execute(svc, name, args)
    assert result.ok, result.summary
    return result


def confirm(svc, proposal):
    return run(svc, "confirm_pending_action", pending_action_id=proposal.data["pending_action_id"])


def count(svc, table):
    return svc.db.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]


def butter(svc):
    return svc.repo.get_ingredient("butter").on_hand


def cupcakes(svc):
    risk = assess_fulfilment(svc.repo, TODAY, WEDNESDAY)
    return next(p for p in risk.products if p.product_id == "cupcake")


@pytest.fixture
def story(svc):
    """Scenes 2-4: the Sunrise order is confirmed and 1.2 kg butter has been used."""
    confirm(svc, run(svc, "propose_sales_order", customer="Sunrise School", product_id="cupcake", quantity=100,
                     fulfilment_date="tomorrow", fulfilment_time="10:00"))
    confirm(svc, run(svc, "propose_inventory_consumption", ingredient_id="butter", quantity=1.2, unit="kg"))
    return svc


def backup(svc):
    return confirm(svc, run(svc, "propose_purchase_order", ingredient_id="butter"))


# ---- T08: residual 280 g -> one 500 g pack; ordering never adds stock -----------------------------
def test_t08_backup_is_the_residual_in_whole_packs_and_adds_no_stock(story):
    svc = story
    proposal = run(svc, "propose_purchase_order", ingredient_id="butter")
    plan = proposal.data["plan"]
    assert (plan["required"], plan["on_hand"], plan["outstanding"], plan["residual"]) == (2480, 1200, 1000, 280)
    assert (proposal.data["supplier_name"], proposal.data["quantity"], proposal.data["total"]) == ("City Dairy", 500, "250")
    s = proposal.summary
    assert "Short even if that arrives: 280 g" in s and "1 pack of 500 g = 500 g (220 g spare)" in s
    assert "Price: ₹250. Terms: Cash on delivery" in s and "Other option: Lakshmi Dairy 1 kg for ₹550" in s
    assert "Ceevaa did not contact the supplier" in s
    assert count(svc, "purchase_orders") == 2  # nothing until confirmed
    done = confirm(svc, proposal)
    confirm(svc, proposal)  # retry
    assert count(svc, "purchase_orders") == 3
    po = svc.repo.get_purchase_order("PO-502")
    assert (po.supplier_name, po.status, po.lines[0].ordered_qty, po.total) == ("City Dairy", "open", 500, Decimal(250))
    assert butter(svc) == 1200 and len(svc.repo.list_movements("butter")) == 1  # only the 1.2 kg use
    assert "It is not stock until received" in done.summary
    assert "If Lakshmi Dairy's 1 kg butter delivery due 6:00 PM today (not yet received) and City Dairy's 500 g " \
           "butter delivery due 7:00 AM tomorrow (not yet received) arrive, butter is covered" in done.summary
    assert cupcakes(svc).capacity_if_arrives == 135
    types = [r["type"] for r in svc.db.query("SELECT type FROM business_events ORDER BY occurred_at")]
    assert types.count("purchase.ordered") == 1


def test_no_order_when_nothing_is_short(svc):
    result = execute(svc, "propose_purchase_order", {"ingredient_id": "butter"})
    assert not result.ok and "Nothing needs ordering" in result.summary


def test_owner_amount_and_supplier_are_rounded_to_packs(svc):
    city = run(svc, "propose_purchase_order", ingredient_id="butter", quantity=700, unit="g")
    assert (city.data["quantity"], city.data["packs"], city.data["total"]) == (1000, 2, "500")
    assert "Amount the owner asked for: 700 g" in city.summary and "(₹250 per pack)" in city.summary
    lakshmi = run(svc, "propose_purchase_order", ingredient_id="makhan", quantity=0.3, unit="kg", supplier="Lakshmi")
    assert (lakshmi.data["supplier_name"], lakshmi.data["quantity"], lakshmi.data["total"]) == ("Lakshmi Dairy", 1000, "550")


def test_unknown_price_is_said_not_guessed(svc):
    result = run(svc, "propose_purchase_order", ingredient_id="flour", quantity=5, unit="kg")
    assert result.data["total"] is None
    assert "Price: price unknown (no price set up for this supplier)" in result.summary


# ---- T09: invoice draft -------------------------------------------------------------------------
def test_t09_invoice_draft_is_8000_linked_once_and_never_issued(story):
    svc = story
    proposal = run(svc, "propose_invoice_draft", customer="sunrise school")
    assert "Lines: 100 cupcakes × ₹80 = ₹8,000. Subtotal: ₹8,000. Tax not configured" in proposal.summary
    assert count(svc, "invoices") == 0
    confirm(svc, proposal)
    confirm(svc, proposal)
    again = run(svc, "propose_invoice_draft", order_id="so-sun-001")
    assert "already has draft invoice INV-0001" in again.summary and "pending_action_id" not in again.data
    assert count(svc, "invoices") == 1
    invoice = svc.repo.get_invoice("INV-0001")
    assert (invoice.sales_order_id, invoice.customer_name, invoice.status, invoice.subtotal) == \
           ("SO-SUN-001", "Sunrise School", "draft", Decimal(8000))
    assert "no GST added" in invoice.tax_note
    assert butter(svc) == 1200  # an invoice changes no stock


def test_invoice_rules(svc):
    unknown = execute(svc, "propose_invoice_draft", {"customer": "Nobody"})
    assert not unknown.ok and "No customer called" in unknown.summary
    confirm(svc, run(svc, "propose_order_cancellation", order_id="SO-SNE-001"))
    cancelled = execute(svc, "propose_invoice_draft", {"order_id": "SO-SNE-001"})
    assert not cancelled.ok and "only a live order can be invoiced" in cancelled.summary
    svc.db.execute("UPDATE order_lines SET unit_price = NULL WHERE order_id = 'SO-GRE-001'")
    no_price = execute(svc, "propose_invoice_draft", {"order_id": "SO-GRE-001"})
    assert not no_price.ok and "has no price" in no_price.summary


def test_invoice_asks_which_order_when_a_customer_has_several(svc):
    for quantity in (10, 20):
        confirm(svc, run(svc, "propose_sales_order", customer="Sunrise School", product_id="cupcake",
                         quantity=quantity, fulfilment_date="tomorrow"))
    result = execute(svc, "propose_invoice_draft", {"customer": "Sunrise School"})
    assert not result.ok and "has 2 orders: SO-SUN-001" in result.summary and "Which one?" in result.summary


# ---- T11 / T12 / T13: receipts ----------------------------------------------------------------------
def receive(svc, po, quantity=None, unit=None):
    args = {"purchase_id": po} | ({"quantity": quantity, "unit": unit} if quantity else {})
    return confirm(svc, run(svc, "propose_purchase_receipt", **args))


def test_t11_t12_both_receipts_clear_the_risk(story):
    svc = story
    backup(svc)
    first = receive(svc, "PO-501")
    p = cupcakes(svc)
    assert (butter(svc), p.capacity_now, p.gap_now) == (2200, 110, 14)  # T11
    assert "SAY FIRST: Tomorrow: only 110 of the 124 booked cupcakes can be made now (14 short). If City Dairy's " \
           "500 g butter (due 7:00 AM tomorrow) arrives, all 124 can be made." in first.summary
    second = receive(svc, "PO-502")
    p = cupcakes(svc)
    assert (butter(svc), p.capacity_now, p.gap_now) == (2700, 135, 0)  # T12: 11 spare
    assert p.capacity_now - p.demand == 11
    assert "SAY FIRST: Tomorrow: all 124 booked cupcakes and the typical Wednesday demand of 90 can be made " \
           "(up to 135)." in second.summary and "NEXT STEP" not in second.summary
    assert [po.status for po in svc.repo.list_purchase_orders()] == ["received", "received", "received"]
    assert count(svc, "goods_receipts") == 2


def test_t13_partial_receipt_leaves_the_rest_outstanding(story):
    svc = story
    proposal = run(svc, "propose_purchase_receipt", purchase_id="PO-501", quantity=400, unit="g")
    confirm(svc, proposal)
    confirm(svc, proposal)  # retry: one receipt, one movement
    p = cupcakes(svc)
    assert (butter(svc), p.capacity_now, p.gap_now) == (1600, 80, 44)
    po = svc.repo.get_purchase("PO-501")
    assert (po.status, po.outstanding_g) == ("partial", 600)
    assert svc.repo.get_purchase_order("PO-501").status == "partial"
    assert count(svc, "goods_receipts") == 1 and len(svc.repo.list_movements("butter")) == 2
    over = execute(svc, "propose_purchase_receipt", {"purchase_id": "PO-501", "quantity": 700, "unit": "g"})
    assert not over.ok and "Only 600 g is outstanding on PO-501" in over.summary
    with pytest.raises(Exception, match="between 1 and 600"):
        svc.repo.record_receipt("PO-501", 601, svc.clock.now(), idempotency_key="direct")
    receive(svc, "PO-501")  # the rest
    assert svc.repo.get_purchase_order("PO-501").status == "received"
    assert butter(svc) == 2200


def test_closed_purchase_cannot_be_received_again(svc):
    received = execute(svc, "propose_purchase_receipt", {"purchase_id": "PO-498"})
    assert not received.ok and "already fully received" in received.summary


# ---- REST ---------------------------------------------------------------------------------------------
@pytest.fixture
def client(svc):
    with TestClient(app) as c:
        yield c


def confirm_http(client, response):
    assert response.status_code == 200, response.text
    action = response.json()["data"]["pending_action_id"]
    done = client.post(f"/api/actions/{action}/confirm")
    assert done.status_code == 200, done.text
    return done.json()


def test_rest_purchase_and_invoice_flow(client, story):
    confirm_http(client, client.post("/api/purchase-orders", json={"ingredient_id": "butter"}))
    listed = client.get("/api/purchase-orders", params={"open_only": True}).json()
    assert [(po["id"], po["total"]) for po in listed] == [("PO-501", "550"), ("PO-502", "250")]
    confirm_http(client, client.post("/api/purchase-orders/PO-502/receipts", json={"quantity": 500, "unit": "g"}))
    assert client.get("/api/purchase-orders/po-502").json()["status"] == "received"
    confirm_http(client, client.post("/api/invoices/drafts", json={"order_id": "SO-SUN-001"}))
    pdf = client.get("/api/invoices/INV-0001/pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    assert client.get("/api/invoices/INV-0009/pdf").status_code == 404
    state = client.get("/api/demo/state").json()
    assert [i["id"] for i in state["invoices"]] == ["INV-0001"]
    assert {p["id"]: p["status"] for p in state["purchases"]}["PO-502"] == "received"


def test_v3_volume_is_rebuilt(tmp_path):
    import sqlite3

    from app.deps import build_services

    from .conftest import DEMO_NOW
    path = str(tmp_path / "v3.db")
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta VALUES ('schema_version', '3'), ('seeded', '1');
        CREATE TABLE purchases (id TEXT PRIMARY KEY, supplier_id TEXT);
        INSERT INTO purchases VALUES ('PO-501', 'lakshmi_dairy');
    """)
    old.commit()
    old.close()
    svc = build_services(path, now_fn=lambda: DEMO_NOW, clock_start=DEMO_NOW)
    tables = {r["name"] for r in svc.db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "purchases" not in tables
    assert {"purchase_orders", "purchase_order_lines", "goods_receipts", "invoices", "invoice_lines"} <= tables
    assert svc.repo.get_purchase("PO-501").outstanding_g == 1000


# ---- reframed scene 5: recommend -> owner contacts the supplier -> record the promise ------------------
def test_recommendation_drafts_a_message_and_records_nothing(story, client):
    svc = story
    result = run(svc, "recommend_purchase", ingredient_id="butter")
    assert result.summary.startswith("Recommendation only; nothing is recorded and Ceevaa does not contact suppliers")
    assert "Short even if that arrives: 280 g" in result.summary and "City Dairy" in result.summary
    draft = result.data["supplier_message"]
    assert draft["text"] == ("Namaste City Dairy, Sweet Crumbs Bakery se. 500 g butter (1 pack) kal subah 7 baje "
                             "tak bhej dijiye. Dhanyavaad.")
    assert draft["whatsapp_url"].startswith("https://wa.me/?text=Namaste%20City%20Dairy")  # no phone guessed
    assert count(svc, "purchase_orders") == 2 and svc.actions.list_pending() == []
    assert client.get("/api/demo/state").json()["supplier_draft"]["supplier_name"] == "City Dairy"
    via_api = client.post("/api/purchase-orders/recommendation", json={"ingredient_id": "butter", "quantity": 1,
                                                                       "unit": "kg"})
    assert via_api.status_code == 200 and via_api.json()["data"]["supplier_message"]["text"].startswith(
        "Namaste City Dairy, Sweet Crumbs Bakery se. 1 kg butter (2 packs)")


def test_recording_uses_the_promised_time_watches_it_and_clears_the_draft(story):
    svc = story
    run(svc, "recommend_purchase", ingredient_id="butter")
    proposal = run(svc, "propose_purchase_order", ingredient_id="butter", supplier="City Dairy",
                   expected_date="tomorrow", expected_time="08:30")
    assert "Delivery: 8:30 AM tomorrow (as the supplier promised)" in proposal.summary
    assert "Ceevaa did not contact the supplier" in proposal.summary
    done = confirm(svc, proposal)
    assert done.summary.startswith("DONE: Recorded City Dairy's order as PO-502: 500 g butter, ₹250, due 8:30 AM tomorrow")
    assert "Ceevaa will alert you if it is not received by 8:30 AM tomorrow" in done.summary
    watches = [c for c in svc.commitments.list() if c.purchase_id == "PO-502"]
    assert len(watches) == 1 and watches[0].deadline.hour == 8
    assert svc.supplier_draft is None


def test_unpromised_time_is_labelled(story):
    proposal = run(story, "propose_purchase_order", ingredient_id="butter")
    assert "Delivery: 7:00 AM tomorrow (needed before baking; the supplier has not promised a time)" in proposal.summary
    assert "propose again with it" in proposal.summary


# ---- several changes in one owner sentence ------------------------------------------------------------
def test_proposals_from_one_turn_stay_open_together(svc):
    """Voice field bug: '1.2 kg butter and 30 eggs used' - the eggs proposal cancelled the butter one."""
    from app.storage.actions import current_turn

    token = current_turn.set("turn-1")
    try:
        butter_p = run(svc, "propose_inventory_consumption", ingredient_id="butter", quantity=1.2, unit="kg")
        eggs_p = run(svc, "propose_inventory_consumption", ingredient_id="eggs", quantity=30, unit="eggs")
    finally:
        current_turn.reset(token)
    assert len(svc.actions.list_pending()) == 2
    confirm(svc, butter_p)
    confirm(svc, eggs_p)
    assert (butter(svc), svc.repo.get_ingredient("eggs").on_hand) == (1200, 110)

    token = current_turn.set("turn-2")  # a later sentence supersedes what is still open from earlier ones
    try:
        old = run(svc, "propose_inventory_consumption", ingredient_id="flour", quantity=1, unit="kg")
    finally:
        current_turn.reset(token)
    token = current_turn.set("turn-3")
    try:
        run(svc, "propose_inventory_consumption", ingredient_id="sugar", quantity=1, unit="kg")
    finally:
        current_turn.reset(token)
    stale = execute(svc, "confirm_pending_action", {"pending_action_id": old.data["pending_action_id"]})
    assert not stale.ok and "Not recorded: that proposal was cancelled or replaced by a newer proposal" in stale.summary


# ---- voice field bugs (12 Dec): "1 pack", and "City Dairy bola 8:30 tak, track karo" -------------------
def test_one_pack_means_the_suppliers_pack(story):
    city = run(story, "propose_purchase_order", ingredient_id="butter", supplier="City Dairy", quantity=1, unit="pack")
    assert (city.data["quantity"], city.data["packs"], city.data["total"]) == (500, 1, "250")
    lakshmi = run(story, "recommend_purchase", ingredient_id="butter", supplier="Lakshmi Dairy", quantity=2, unit="packs")
    assert lakshmi.data["plan"]["chosen"]["quantity"] == 2000
    which = execute(story, "propose_purchase_order", {"ingredient_id": "butter", "quantity": 1, "unit": "pack"})
    assert not which.ok and "Which supplier's pack?" in which.summary


def test_a_promised_time_moves_the_watch_and_the_order(story):
    svc = story
    confirm(svc, run(svc, "propose_purchase_order", ingredient_id="butter", supplier="City Dairy"))
    watch = next(c for c in svc.commitments.list("active") if c.purchase_id == "PO-502")
    assert (watch.deadline.day, watch.deadline.hour) == (9, 7)  # default: 7 AM tomorrow
    moved = run(svc, "create_monitoring_commitment", purchase_id="PO-502", deadline="08:30", supplier_promised=True)
    assert "Moved the watch on PO-502 to 8:30 AM tomorrow (was 7:00 AM tomorrow)" in moved.summary
    assert "City Dairy's promised delivery is now 8:30 AM tomorrow" in moved.summary
    watches = [c for c in svc.commitments.list("active") if c.purchase_id == "PO-502"]
    assert len(watches) == 1 and (watches[0].deadline.day, watches[0].deadline.hour, watches[0].deadline.minute) == (9, 8, 30)
    assert svc.repo.get_purchase("PO-502").expected_at.hour == 8


def test_24_hour_times_are_taken_as_written(svc):
    from app.monitoring.checks import resolve_deadline
    po, now = svc.repo.get_purchase("PO-501"), svc.clock.now()
    assert resolve_deadline("07:00", po, now).hour == 7 and resolve_deadline("7:30", po, now).hour == 7
    assert resolve_deadline("6", po, now).hour == 18  # a bare "six" in a shop is still evening


# ---- Seen live: after the deadline, "nothing needs ordering" because the late delivery still counted --------
def test_a_late_unreceived_delivery_is_not_counted_as_cover_for_a_backup(story):
    svc = story
    svc.clock.advance(610)  # 18:10, Lakshmi Dairy's 1 kg (due 18:00) not received
    result = run(svc, "recommend_purchase", ingredient_id="butter")
    plan = result.data["plan"]
    assert (plan["outstanding"], plan["overdue"], plan["residual"]) == (0, 1000, 1280)
    assert plan["chosen"]["quantity"] == 1500 and plan["overdue_ids"] == ["PO-501"]
    assert "Not counted: Lakshmi Dairy's 1 kg butter delivery due 6:00 PM today" in result.summary
    risk = run(svc, "assess_fulfilment_risk").summary
    assert "is past its due time and not received" in risk and "call recommend_purchase for butter" in risk


def test_before_the_deadline_the_backup_still_counts_the_expected_delivery(story):
    plan = run(story, "recommend_purchase", ingredient_id="butter").data["plan"]
    assert (plan["outstanding"], plan["overdue"], plan["residual"]) == (1000, 0, 280)

"""The full demo bakery (seeds/bakery) loads and gives sensible answers at scale. The exact numbers are checked
on the small story fixture; here: structure, consistency and no "0 of everything" when one shared item is short."""
import os
from datetime import datetime, timedelta, timezone

import pytest

from app.agent.tools import execute
from app.deps import build_services
from app.domain.fulfilment import assess_fulfilment
from app.storage.seed import SEEDS_ROOT

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def bakery():
    os.environ["DEMO_DATASET"] = "bakery"
    try:
        yield build_services(":memory:", now_fn=lambda: datetime(2026, 12, 8, 8, 0, tzinfo=IST))
    finally:
        os.environ["DEMO_DATASET"] = "story"


def test_every_dataset_table_is_filled(bakery):
    counts = {t: bakery.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"] for t in (
        "products", "inventory_items", "product_requirements", "customers", "suppliers", "supplier_items",
        "sales_orders", "order_lines", "purchase_orders", "goods_receipts", "invoices", "sales_history", "item_packs")}
    assert counts["products"] >= 12 and counts["customers"] >= 25 and counts["sales_orders"] >= 100
    assert counts["invoices"] >= 10 and counts["sales_history"] >= 1000 and min(counts.values()) > 0


def _yes(svc, name, **args):
    proposal = execute(svc, name, args)
    assert proposal.ok, proposal.summary
    return execute(svc, "confirm_pending_action", {"pending_action_id": proposal.data["pending_action_id"]})


def test_calm_start_then_the_days_own_events_create_the_risk(bakery):
    from app.api.demo import outlook

    brief = execute(bakery, "get_business_briefing", {"date": "today"}).summary
    assert brief.startswith("You have 3 orders today: 3 confirmed.") and "One thing" not in brief  # calm start
    assert "Tomorrow, 12 vanilla cupcakes are booked." in brief
    assert outlook(bakery)[1]["level"] == "ok"

    # The scanned Sunrise note: butter tips short; Lakshmi Dairy's 1 kg (6 PM) covers it.
    after_scan = _yes(bakery, "propose_sales_order", customer="Sunrise School", product_id="cupcake", quantity=100,
                      fulfilment_date="tomorrow", fulfilment_time="09:00").summary
    assert "butter runs short across" in after_scan and "all of that is covered" in after_scan
    risk = outlook(bakery)[1]
    assert any("covers it" in f for f in risk["fixes"]) and not any(f.startswith("Backup") for f in risk["fixes"])

    # 1.2 kg used: short even with Lakshmi's delivery -> one City Dairy pack, never "0 of everything".
    _yes(bakery, "propose_inventory_consumption", ingredient_id="butter", quantity=1.2, unit="kg")
    plan = execute(bakery, "recommend_purchase", {"ingredient_id": "butter"}).data["plan"]
    assert (plan["outstanding"], plan["chosen"]["supplier_id"], plan["chosen"]["packs"]) == (1000, "city_dairy", 1)
    r = assess_fulfilment(bakery.repo, bakery.clock.today(), bakery.clock.today() + timedelta(days=1))
    assert all(p.capacity_now > 0 for p in r.products if p.demand) and all(p.capacity_now >= p.booked for p in r.products)
    risk = outlook(bakery)[1]
    assert any("leaves" in f for f in risk["fixes"]) and any(f.startswith("Backup butter: City Dairy, 1 × 500 g") for f in risk["fixes"])


def test_spoken_summaries_stay_short(bakery):
    _yes(bakery, "propose_sales_order", customer="Sunrise School", product_id="cupcake", quantity=100,
         fulfilment_date="tomorrow")
    risk = execute(bakery, "assess_fulfilment_risk", {}).summary
    say_first = risk.split("NEXT STEP")[0]
    assert say_first.count("Tomorrow") <= 4 and "all 0 booked" not in risk and "(1 kg)" not in risk
    assert "more customers" in execute(bakery, "get_customer_summary", {}).summary


def test_generator_output_is_checked_in():
    assert (SEEDS_ROOT / "bakery" / "sales_orders.csv").exists() and (SEEDS_ROOT / "story" / "sales_orders.csv").exists()


def test_a_note_saying_just_cupcakes_asks_which_one_when_there_are_two(bakery):
    from app.documents.extract import Field
    from app.documents.service import to_order

    fields = {"customer_name": Field(value="Sunrise School", confidence=0.99),
              "product_description": Field(value="cupcakes", confidence=0.99),
              "quantity": Field(value=100, confidence=0.99), "fulfilment_day": Field(value="Wednesday", confidence=0.99),
              "fulfilment_time": Field(value="9 AM", confidence=0.99), "unit_price": Field(value=80, confidence=0.99)}
    order, issues = to_order(bakery, fields)
    assert order["product_id"] is None
    reason = next(i["reason"] for i in issues if i["field"] == "product_description")
    assert reason.startswith("which one: ") and "vanilla cupcake (₹80)" in reason and "chocolate cupcake (₹90)" in reason
    fields["product_description"] = Field(value="chocolate cupcakes", confidence=0.99, reviewed=True)
    assert to_order(bakery, fields)[0]["product_id"] == "choco_cupcake"


def test_owner_picks_the_cupcake_by_voice_and_the_note_imports(bakery, tmp_path, monkeypatch):
    # Seen live: after "which one?" -> "chocolate", the model passed product_id=choco_cupcake and the matcher
    # read it as the bare word "choco", answering "which one?" forever.
    from app.documents import service as documents

    monkeypatch.setattr(documents, "upload_dir", lambda: tmp_path)
    doc, _ = documents.create(bakery, b"\xff\xd8note", "sunrise.jpg", "image/jpeg")
    doc = documents.process(bakery, doc.id, primary=False)  # the labelled sample: "cupcakes"
    assert any(i["reason"].startswith("which one:") for i in doc.issues)
    proposal = execute(bakery, "propose_order_from_note", {"document_id": doc.id, "product_id": "choco_cupcake"})
    assert proposal.ok, proposal.summary
    done = execute(bakery, "confirm_pending_action", {"pending_action_id": proposal.data["pending_action_id"]})
    assert done.ok and "100 chocolate cupcakes for Sunrise School" in done.summary


def test_a_pick_outside_the_notes_options_is_asked_about_not_recorded(bakery, tmp_path, monkeypatch):
    # Seen live: "which one: chocolate or vanilla cupcake?" -> "vanilla" -> the model passed vanilla_cake
    # (1 kg sponge cake) and 100 of them were recorded.
    from app.documents import service as documents

    monkeypatch.setattr(documents, "upload_dir", lambda: tmp_path)
    doc, _ = documents.create(bakery, b"\xff\xd8note2", "sunrise.jpg", "image/jpeg")
    doc = documents.process(bakery, doc.id, primary=False)
    wrong = execute(bakery, "propose_order_from_note", {"document_id": doc.id, "product_id": "vanilla_cake"})
    assert not wrong.ok and "is not one of them" in wrong.summary and "vanilla cupcake" in wrong.summary
    assert "pending_action_id" not in wrong.data
    # The owner really means the sponge cake: allowed after an explicit confirmation.
    meant = execute(bakery, "propose_order_from_note", {"document_id": doc.id, "product_id": "vanilla_cake",
                                                        "product_confirmed": True})
    assert meant.ok and "100 vanilla sponge cakes" in meant.summary


def test_wrong_product_is_corrected_in_one_update_keeping_the_order_and_its_note(bakery, tmp_path, monkeypatch):
    # Seen live: the fix took cancel + re-add (two results read out together, contradicting each other) and
    # the new order lost its link to the scanned note.
    from app.documents import service as documents

    monkeypatch.setattr(documents, "upload_dir", lambda: tmp_path)
    doc, _ = documents.create(bakery, b"\xff\xd8note3", "sunrise.jpg", "image/jpeg")
    doc = documents.process(bakery, doc.id, primary=False)
    done = _yes(bakery, "propose_order_from_note", document_id=doc.id, product_id="vanilla_cake", product_confirmed=True)
    order_id = done.summary.split("Added order ")[1].split(":")[0]
    proposal = execute(bakery, "propose_order_update", {"order_id": order_id, "product_id": "cupcake"})
    assert proposal.ok and "100 vanilla sponge cakes to 100 vanilla cupcakes" in proposal.summary
    assert bakery.repo.get_sales_order(order_id).lines[0].product_id == "vanilla_cake"  # nothing before the yes
    after = execute(bakery, "confirm_pending_action", {"pending_action_id": proposal.data["pending_action_id"]})
    assert after.ok and f"Updated order {order_id}: now 100 vanilla cupcakes" in after.summary
    order = bakery.repo.get_sales_order(order_id)
    assert order.lines[0].product_id == "cupcake" and order.lines[0].unit_price == 80
    assert order.source_document_id == doc.id and order.status == "confirmed"


def test_the_calculation_explains_how_many_can_be_made_first(bakery):
    # Seen live: "how was 68 worked out?" was answered with the walnut shortage, because the engine never
    # stated the division that gives 68.
    bakery.db.execute("UPDATE inventory_items SET on_hand = 682 WHERE id = 'walnuts'")
    s = execute(bakery, "assess_fulfilment_risk", {"what_if_product_id": "brownie", "what_if_extra_quantity": 200}).summary
    how = s[s.index("HOW"):s.index("DETAILS")]
    assert "Walnut brownies: only 68 of 200 can be made. Each one needs" in how
    assert "The limit is walnuts: 682 g on hand ÷ 10 g each = 68." in how
    assert how.index("only 68 of 200") < how.index("Walnuts is short 1.318 kg. Needed 2 kg:")


def test_explain_calculation_gives_the_working_for_the_same_what_if(bakery):
    bakery.db.execute("UPDATE inventory_items SET on_hand = 682 WHERE id = 'walnuts'")
    r = execute(bakery, "explain_calculation", {"what_if_product_id": "brownie", "what_if_extra_quantity": 200})
    assert r.ok and r.summary.startswith("WHAT-IF ONLY (a new order of 200 walnut brownies); nothing was recorded.")
    assert "HOW (only when asked to explain a number" in r.summary  # the Why? panel lays this out
    assert "The limit is walnuts: 682 g on hand ÷ 10 g each = 68." in r.summary
    calm = execute(bakery, "explain_calculation", {}).summary
    assert "Nothing is short for tomorrow" in calm


def test_numbers_in_the_working_get_english_word_guidance(bakery):
    from app.agent.time_words import number_guide
    bakery.db.execute("UPDATE inventory_items SET on_hand = 682 WHERE id = 'walnuts'")
    r = execute(bakery, "explain_calculation", {"what_if_product_id": "brownie", "what_if_extra_quantity": 200})
    guide = number_guide(r.summary, "hi")  # what the live relay appends for a Hindi-speaking owner
    assert '682 = "six hundred eighty two"' in guide and '68 = "sixty eight"' in guide


def test_explain_with_no_what_if_right_after_a_what_if_explains_that_scenario(bakery):
    # Seen live: "yah calculation samjhao" after a 300-cupcake what-if was explained as the real day
    # ("nothing is short"), contradicting what Ceevaa had just said.
    execute(bakery, "assess_fulfilment_risk", {"what_if_product_id": "cupcake", "what_if_extra_quantity": 300})
    r = execute(bakery, "explain_calculation", {})
    assert r.summary.startswith("WHAT-IF ONLY (a new order of 300 vanilla cupcakes)")
    execute(bakery, "assess_fulfilment_risk", {})  # a plain check: "explain" now means the real day
    assert "WHAT-IF" not in execute(bakery, "explain_calculation", {}).summary


def test_when_a_backup_is_offered_its_whatsapp_draft_is_really_on_screen(bakery):
    # Seen live: "Maine WhatsApp message draft kar diya" with no draft made, then "screen par hai" again.
    done = _yes(bakery, "propose_sales_order", customer="Sunrise School", product_id="choco_cupcake", quantity=100,
                fulfilment_date="tomorrow", fulfilment_time="09:00").summary
    assert "A WhatsApp message to Deccan Bakers Supply for cocoa powder is already on the owner's screen" in done
    assert bakery.supplier_draft and bakery.supplier_draft["item_id"] == "cocoa"
    what_if = execute(bakery, "assess_fulfilment_risk", {"what_if_product_id": "brownie", "what_if_extra_quantity": 200})
    assert "WhatsApp" not in what_if.summary and bakery.supplier_draft["item_id"] == "cocoa"  # what-ifs draft nothing

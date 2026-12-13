"""M6: the judge prompts have engine facts behind them, and a dropped voice session leaves nothing confirmable."""
from app.agent.tools import execute
from app.storage.actions import current_conversation
from app.voice.prompt import build_system_prompt


def _yes(svc, proposal):
    return execute(svc, "confirm_pending_action", {"pending_action_id": proposal.data["pending_action_id"]})


def test_dropped_session_expires_its_open_proposal_and_data_stays_intact(svc):
    conv, _ = svc.resolve_conversation(None)
    token = current_conversation.set(conv.id)
    try:
        proposal = execute(svc, "propose_inventory_consumption", {"ingredient_id": "butter", "quantity": 1, "unit": "kg"})
    finally:
        current_conversation.reset(token)
    assert svc.actions.expire_conversation("CNV-another") == 0  # another conversation's drop touches nothing
    assert svc.actions.expire_conversation(conv.id) == 1
    late = _yes(svc, proposal)
    assert not late.ok  # a "haan" after the drop never commits it
    assert next(i for i in svc.repo.list_ingredients() if i.id == "butter").on_hand == 2400  # data intact


def test_why_500_not_280_comes_from_the_pack_size(svc):
    for args in ({"customer": "Sunrise School", "product_id": "cupcake", "quantity": 100, "fulfilment_date": "tomorrow"},):
        _yes(svc, execute(svc, "propose_sales_order", args))
    _yes(svc, execute(svc, "propose_inventory_consumption", {"ingredient_id": "butter", "quantity": 1.2, "unit": "kg"}))
    facts = execute(svc, "recommend_purchase", {"ingredient_id": "butter"}).summary
    assert "Short even if that arrives: 280 g" in facts
    assert "sells butter in 500 g packs, so the order is 1 pack of 500 g = 500 g (220 g spare)" in facts


def test_prompt_answers_the_judge_prompts(svc):
    prompt = build_system_prompt(svc)
    assert "the typical figure already includes orders; demand is the larger of the two" in prompt
    assert "suppliers sell whole packs" in prompt
    assert "say Ceevaa cannot send invoices" in prompt


def test_overview_numbers_are_the_engines_even_when_products_share_butter(svc):
    from fastapi.testclient import TestClient
    from app.main import app

    _yes(svc, execute(svc, "propose_sales_order", {"customer": "Sunrise School", "product_id": "cupcake",
                                                   "quantity": 100, "fulfilment_date": "tomorrow"}))
    _yes(svc, execute(svc, "propose_sales_order", {"customer": "Priya", "product_id": "cake_1kg", "quantity": 4,
                                                   "fulfilment_date": "tomorrow"}))
    risk = execute(svc, "assess_fulfilment_risk", {}).summary
    with TestClient(app) as client:
        state = client.get("/api/demo/state").json()
    cupcake = next(o for o in state["outlook"] if o["product_id"] == "cupcake")
    assert f"only {cupcake['capacity_now']} of the 124 booked cupcakes" in risk  # same number on screen and in voice
    assert cupcake["status"] == "bookings_at_risk" and state["risk"]["text"].startswith("Tomorrow:")


def test_records_lists_every_order_customer_invoice_po_and_item(svc):
    from fastapi.testclient import TestClient
    from app.main import app

    _yes(svc, execute(svc, "propose_sales_order", {"customer": "Sunrise School", "product_id": "cupcake",
                                                   "quantity": 100, "fulfilment_date": "tomorrow"}))
    with TestClient(app) as client:
        r = client.get("/api/records").json()
    assert any(o["customer"] == "Sunrise School" and o["items"][0]["quantity"] == 100 for o in r["orders"])
    assert r["orders"] == sorted(r["orders"], key=lambda o: (o["date"], o["time"] or ""), reverse=True)
    assert {c["name"] for c in r["customers"]} >= {"Sunrise School"} and r["stock"][0]["on_hand"]
    po = next(p for p in r["purchase_orders"] if p["id"] == "PO-501")
    assert po["lines"][0]["outstanding"] == "1 kg"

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

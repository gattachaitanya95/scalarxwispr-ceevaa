"""Live voice relay, tested with a scripted fake Gemini session (no network, no key)."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from app.agent.tools import execute
from app.voice.gemini_live import LiveRelay
from app.voice.schema import function_declarations, to_gemini_schema
from app.voice.tokens import TokenError, VoiceTokens


# ---- tokens -----------------------------------------------------------------------------------
def test_token_roundtrip_single_use_and_expiry():
    now = {"t": 1000.0}
    tokens = VoiceTokens("secret", ttl=60, clock=lambda: now["t"])
    token = tokens.issue("CNV-1", resume=True)
    claims = tokens.redeem(token)
    assert claims["conversation_id"] == "CNV-1" and claims["resume"] is True
    with pytest.raises(TokenError, match="already used"):
        tokens.redeem(token)
    late = tokens.issue()
    now["t"] += 61
    with pytest.raises(TokenError, match="expired"):
        tokens.redeem(late)


def test_tampered_token_rejected():
    tokens = VoiceTokens("secret")
    body, sig = tokens.issue().split(".")
    with pytest.raises(TokenError):
        tokens.redeem(body + "." + sig[:-2] + "xx")
    with pytest.raises(TokenError):
        VoiceTokens("other-secret").redeem(tokens.issue())


# ---- tool schema --------------------------------------------------------------------------------
def test_schema_conversion_is_gemini_friendly():
    schema = {"type": "object", "title": "X", "properties": {
        "date": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None, "title": "Date", "description": "d"},
        "unit": {"enum": ["g", "kg"], "default": "g", "title": "Unit"},
        "quantity": {"type": "number", "exclusiveMinimum": 0},
    }, "required": ["quantity"]}
    out = to_gemini_schema(schema)
    assert "title" not in out and "default" not in out["properties"]["unit"]
    assert out["properties"]["date"] == {"type": "string", "description": "d", "nullable": True}
    assert out["properties"]["unit"]["type"] == "string"
    assert out["properties"]["quantity"]["minimum"] == 0


def test_every_business_tool_is_declared():
    decls = {d["name"]: d for d in function_declarations()}
    assert {"get_business_briefing", "propose_inventory_consumption", "confirm_pending_action",
            "create_monitoring_commitment", "assess_inventory_impact"} <= set(decls)
    text = str(decls)
    assert "anyOf" not in text and "'title'" not in text and "$defs" not in text


# ---- relay --------------------------------------------------------------------------------------
class FakeSession:
    def __init__(self):
        self.tool_responses = []
        self.client_content = []
        self.realtime = []

    async def send_tool_response(self, function_responses):
        self.tool_responses.extend(function_responses)

    async def send_client_content(self, turns, turn_complete):
        self.client_content.append((turns.parts[0].text, turn_complete))

    async def send_realtime_input(self, **kwargs):
        self.realtime.append(kwargs)


def tool_msg(name, args, call_id="c1"):
    return NS(tool_call=NS(function_calls=[NS(id=call_id, name=name, args=args)]), server_content=None)


def content(**kw):
    defaults = dict(interrupted=False, input_transcription=None, output_transcription=None,
                    model_turn=None, turn_complete=False)
    return NS(tool_call=None, server_content=NS(**{**defaults, **kw}))


@pytest.fixture
def relay(svc):
    events, audio, changes = [], [], []

    async def send_json(e):
        events.append(e)

    async def send_bytes(b):
        audio.append(b)

    async def on_change(why):
        changes.append(why)

    conv = svc.conversations.create(svc.clock.now_fn())
    r = LiveRelay(svc, FakeSession(), conv, send_json, send_bytes, on_change=on_change)
    r.events, r.audio, r.changes = events, audio, changes
    return r


def run(coro):
    return asyncio.run(coro)


def test_tool_call_executes_server_side_and_answers_model(relay):
    run(relay.handle(tool_msg("get_inventory", {"item_id": "butter"})))
    resp = relay.session.tool_responses[0]
    assert resp.id == "c1" and resp.name == "get_inventory"
    assert resp.response["result"]["ok"] is True and "2 kilo 400 grams" in resp.response["result"]["summary"]  # said as a shop says it
    statuses = [(e["name"], e["status"]) for e in relay.events if e["type"] == "tool"]
    assert statuses == [("get_inventory", "started"), ("get_inventory", "completed")]
    assert relay.changes == []  # read-only tool: no state refresh


def owner_answers(relay):
    """Ceevaa reads the change back and the turn ends; the owner's yes comes in the next turn."""
    run(relay.handle(content(output_transcription=NS(text="Confirm karein?"))))
    run(relay.handle(content(turn_complete=True)))


def test_voice_stock_change_needs_confirmation_and_applies_once(relay, svc):
    run(relay.handle(tool_msg("propose_inventory_consumption", {"ingredient_id": "butter", "quantity": 1.2, "unit": "kg"})))
    result = relay.session.tool_responses[-1].response["result"]
    action_id = result["pending_action_id"]
    assert svc.repo.get_ingredient("butter").on_hand == 2400  # nothing changes before the yes
    pending = svc.actions.get(action_id)
    assert pending.conversation_id == relay.conversation.id  # scoped to this voice conversation
    owner_answers(relay)
    run(relay.handle(tool_msg("confirm_pending_action", {"pending_action_id": action_id}, "c2")))
    run(relay.handle(tool_msg("confirm_pending_action", {"pending_action_id": action_id}, "c3")))
    assert svc.repo.get_ingredient("butter").on_hand == 1200
    assert "(30 short of that)" in relay.session.tool_responses[1].response["result"]["summary"]
    assert relay.changes  # UI told to refresh after the write


def test_invalid_tool_args_are_reported_not_raised(relay):
    run(relay.handle(tool_msg("propose_inventory_consumption", {"ingredient_id": "ghee", "quantity": 1})))
    assert relay.session.tool_responses[0].response["result"]["ok"] is False


def test_audio_transcripts_and_turn_logging(relay, svc):
    run(relay.handle(content(input_transcription=NS(text="Butter ka stock "))))
    run(relay.handle(content(input_transcription=NS(text="kitna hai?"))))
    run(relay.handle(content(model_turn=NS(parts=[NS(inline_data=NS(data=b"\x01\x02"))]),
                             output_transcription=NS(text="Abhi 2.4 kg hai."))))
    run(relay.handle(content(turn_complete=True)))
    assert relay.audio == [b"\x01\x02"]
    finals = [e for e in relay.events if e["type"] == "transcript" and e["final"]]
    assert [(e["role"], e["text"]) for e in finals] == [("owner", "Butter ka stock kitna hai?"),
                                                         ("assistant", "Abhi 2.4 kg hai.")]
    logged = svc.conversations.messages(relay.conversation.id)
    assert [(m["speaker"], m["channel"]) for m in logged] == [("owner", "voice"), ("assistant", "voice")]
    assert svc.conversations.get(relay.conversation.id).title == "Butter ka stock kitna hai?"


def test_interruption_is_forwarded(relay):
    run(relay.handle(content(interrupted=True)))
    assert relay.events[-1]["type"] == "interrupted"


def test_alert_is_injected_as_system_turn_and_not_logged_as_owner(relay, svc):
    alert = {"message": "hinglish", "data": {"message_en": "The 1 kg butter delivery is still unconfirmed."}}
    run(relay.inject_alert(alert))
    text, complete = relay.session.client_content[0]
    assert text.startswith("[SYSTEM ALERT] The 1 kg butter delivery is still unconfirmed.") and complete
    run(relay.handle(content(output_transcription=NS(text="Lakshmi Dairy ki delivery abhi confirm nahi hui."))))
    run(relay.handle(content(turn_complete=True)))
    speakers = [m["speaker"] for m in svc.conversations.messages(relay.conversation.id)]
    assert speakers == ["assistant"]


def test_typed_text_goes_to_model_and_is_logged(relay, svc):
    run(relay.send_text("Haan"))
    assert relay.session.client_content == [("Haan", True)]
    run(relay.handle(content(output_transcription=NS(text="Ho gaya."))))
    run(relay.handle(content(turn_complete=True)))
    assert [m["text"] for m in svc.conversations.messages(relay.conversation.id)] == ["Haan", "Ho gaya."]


def test_tool_turn_and_spoken_reply_stay_one_caption_turn(relay, svc):
    """Gemini sends turn_complete right after a tool call, then speaks in the next turn."""
    run(relay.handle(content(input_transcription=NS(text="Aaj ka update batao"))))
    run(relay.handle(tool_msg("get_business_briefing", {})))
    run(relay.handle(content(turn_complete=True)))  # tool turn ends, nothing said yet
    run(relay.handle(content(output_transcription=NS(text="Aaj three orders hain."))))
    run(relay.handle(content(turn_complete=True)))
    turns = {e["turn"] for e in relay.events if e["type"] in ("transcript", "tool")}
    assert turns == {0}  # owner words, tool events and the reply share one turn
    assert [e["type"] for e in relay.events].count("turn.complete") == 1
    logged = svc.conversations.messages(relay.conversation.id)
    assert [(m["speaker"], m["text"]) for m in logged] == [("owner", "Aaj ka update batao"),
                                                          ("assistant", "Aaj 3 orders hain.")]  # saved with digits


def test_tomorrow_briefing_names_customers_and_totals(svc):
    from app.agent.tools import execute
    summary = execute(svc, "get_business_briefing", {"date": "tomorrow"}).summary
    assert "12 cupcakes for Sneha's Birthday and 12 cupcakes for Green Valley School" in summary
    assert "In total: 24 cupcakes." in summary


def test_owner_devanagari_caption_is_romanized_off_the_voice_path(svc):
    events = []

    async def send_json(e):
        events.append(e)

    async def send_bytes(b):
        pass

    async def fake_romanize(text, any_script=False, context=None):
        return {"आज का अपडेट बताओ।": "Aaj ka update batao."}.get(text, text)

    async def scenario():
        conv = svc.conversations.create(svc.clock.now_fn())
        relay = LiveRelay(svc, FakeSession(), conv, send_json, send_bytes, romanize=fake_romanize)
        await relay.handle(content(input_transcription=NS(text="आज का अपडेट बताओ।")))
        await relay.handle(content(output_transcription=NS(text="Aaj three orders hain.")))
        await relay.handle(content(turn_complete=True))
        await asyncio.gather(*relay.background)
        return conv

    conv = run(scenario())
    owner_finals = [e["text"] for e in events if e["type"] == "transcript" and e["role"] == "owner" and e["final"]]
    assert owner_finals == ["आज का अपडेट बताओ।", "Aaj ka update batao."]  # caption replaced a moment later
    assert [m["text"] for m in svc.conversations.messages(conv.id)] == ["Aaj ka update batao.", "Aaj 3 orders hain."]
    assert svc.conversations.get(conv.id).title == "Aaj ka update batao."


def test_romanizer_covers_every_indian_script_and_skips_the_rest():
    from app.voice.romanize import needs_romanizing
    assert needs_romanizing("आज का अपडेट")          # Hindi
    assert needs_romanizing("బటర్ ఎంత ఉంది?")         # Telugu
    assert needs_romanizing("வெண்ணெய் எவ்வளவு?")      # Tamil
    assert needs_romanizing("ಬೆಣ್ಣೆ ಎಷ್ಟಿದೆ?")          # Kannada
    assert needs_romanizing("মাখন কত?")               # Bengali
    assert not needs_romanizing("Aaj ka update batao 1.2 kg")
    assert not needs_romanizing("¿Qué te ha dicho?")  # left as is (not an Indian script)
    # Ceevaa's own captions: any non-Latin script is a transcription glitch (field bug: "twentyショート")
    assert needs_romanizing("toh twentyショート avvachu", any_script=True)
    assert not needs_romanizing("toh twentyショート avvachu")  # without any_script, only Indian scripts count
    assert not needs_romanizing("Twenty short, café ok", any_script=True)  # accented Latin is fine


def test_ceevaa_telugu_reply_caption_is_romanized_too(svc):
    events = []

    async def send_json(e):
        events.append(e)

    async def send_bytes(b):
        pass

    table = {"బటర్ ఎంత ఉంది?": "Butter entha undi?", "రెండు పాయింట్ నాలుగు కిలో ఉంది.": "Two point four kilo undi."}

    async def fake_romanize(text, any_script=False, context=None):
        return table.get(text, text)

    async def scenario():
        conv = svc.conversations.create(svc.clock.now_fn())
        relay = LiveRelay(svc, FakeSession(), conv, send_json, send_bytes, romanize=fake_romanize)
        await relay.handle(content(input_transcription=NS(text="బటర్ ఎంత ఉంది?")))
        await relay.handle(content(output_transcription=NS(text="రెండు పాయింట్ నాలుగు కిలో ఉంది.")))
        await relay.handle(content(turn_complete=True))
        await asyncio.gather(*relay.background)
        return conv

    conv = run(scenario())
    finals = {(e["role"], e["text"]) for e in events if e["type"] == "transcript" and e["final"]}
    assert ("assistant", "2.4 kilo undi.") in finals
    messages = svc.conversations.messages(conv.id)
    assert [m["text"] for m in messages] == ["Butter entha undi?", "2.4 kilo undi."]  # digits on screen
    assert svc.conversations.get(conv.id).title == "Butter entha undi?"


def test_prompt_mirrors_any_language_but_still_guards_against_echo(svc):
    from app.voice.prompt import build_system_prompt
    prompt = build_system_prompt(svc)
    assert "ONLY Hindi" not in prompt
    assert "any language" in prompt and "language the owner last spoke" in prompt
    assert "either in English words or in\n  the owner's language" in prompt and "Never mix the two inside one number" in prompt
    assert "say NOTHING, call no tools" in prompt and "Never repeat your\n  own last question unprompted" in prompt  # echo / noise guard is kept
    assert '"confirm karein?". Do NOT' not in prompt  # field bug: Hindi confirm in a Telugu reply
    assert "cheyyagalam" in prompt and "owner's language" in prompt  # one word table, not Hinglish examples
    assert "Never say \"consume\"" in prompt


def test_confirm_resolves_the_proposal_instead_of_creating_a_new_one(relay, svc):
    """Field bug: after 'Ha, confirm' the UI showed fresh Haan/Nahi chips and 'Not recorded'."""
    run(relay.handle(tool_msg("propose_inventory_consumption", {"ingredient_id": "butter", "quantity": 1, "unit": "kg"})))
    action_id = relay.session.tool_responses[-1].response["result"]["pending_action_id"]
    owner_answers(relay)
    run(relay.handle(tool_msg("confirm_pending_action", {"pending_action_id": action_id}, "c2")))
    completed = [e for e in relay.events if e["type"] == "tool" and e["status"] == "completed"]
    assert completed[0]["pending_action_id"] == action_id and completed[0]["resolved"] is None
    assert completed[1]["pending_action_id"] is None
    assert completed[1]["resolved"] == {"id": action_id, "status": "confirmed"}
    assert "pending_action_id" not in relay.session.tool_responses[-1].response["result"]


def test_cancel_resolves_as_cancelled(relay):
    run(relay.handle(tool_msg("propose_inventory_consumption", {"ingredient_id": "butter", "quantity": 1, "unit": "kg"})))
    action_id = relay.session.tool_responses[-1].response["result"]["pending_action_id"]
    run(relay.handle(tool_msg("cancel_pending_action", {"pending_action_id": action_id}, "c2")))
    last = [e for e in relay.events if e["type"] == "tool" and e["status"] == "completed"][-1]
    assert last["resolved"] == {"id": action_id, "status": "cancelled"}


def test_prompt_rules_for_risk_numbers_and_english_numbers(svc):
    from app.voice.prompt import build_system_prompt
    prompt = build_system_prompt(svc)
    assert "Never mix the two inside one number" in prompt and "keep every digit of a decimal" in prompt
    assert "Clock times: say the WHOLE time in the reply's language" in prompt and "padi gantalaki" in prompt  # named as forbidden
    assert "SAY FIRST: always say all of it" in prompt and "NEXT STEP" in prompt
    assert "Every number you say comes from a tool result" in prompt
    assert "EARLIER IN THIS CONVERSATION" not in prompt  # a fresh session has no history


def test_session_opened_mid_conversation_knows_history_and_open_proposal(svc):
    """A chip ('Yes, confirm') that opens a new live session must still confirm the right proposal."""
    from app.storage.actions import current_conversation
    from app.voice.prompt import build_system_prompt
    conv = svc.conversations.create(svc.clock.now_fn())
    svc.messages.add(conv.id, "owner", "1.3 kilo butter use kiya", "voice", svc.clock.now())
    svc.messages.add(conv.id, "assistant", "One point three kilo butter, confirm karein?", "voice", svc.clock.now())
    token = current_conversation.set(conv.id)
    try:
        proposal = execute(svc, "propose_inventory_consumption", {"ingredient_id": "butter", "quantity": 1.3, "unit": "kg"})
    finally:
        current_conversation.reset(token)
    prompt = build_system_prompt(svc, conv.id)
    assert "- owner: 1.3 kilo butter use kiya" in prompt
    assert "- assistant: One point three kilo butter, confirm karein?" in prompt
    assert f"pending_action_id {proposal.data['pending_action_id']}" in prompt
    other = svc.conversations.create(svc.clock.now_fn())
    assert "OPEN PROPOSAL" not in build_system_prompt(svc, other.id)  # scoped to its conversation


def test_a_proposal_cannot_be_confirmed_in_the_same_reply(relay, svc):
    """Field bug (real API): Gemini called propose and confirm in one reply, before the owner said yes."""
    before = svc.repo.get_ingredient("butter").on_hand
    run(relay.handle(tool_msg("propose_inventory_consumption", {"ingredient_id": "butter", "quantity": 100, "unit": "g"})))
    action_id = relay.session.tool_responses[-1].response["result"]["pending_action_id"]
    run(relay.handle(tool_msg("confirm_pending_action", {"pending_action_id": action_id}, "c2")))
    refused = relay.session.tool_responses[-1].response["result"]
    assert refused["ok"] is False and "has not answered" in refused["summary"]
    assert svc.repo.get_ingredient("butter").on_hand == before  # nothing changed
    assert svc.actions.get(action_id).status == "pending"  # still waiting for the owner

    # Ceevaa asks, the turn ends, the owner says yes in the next turn: now it is confirmed.
    run(relay.handle(content(output_transcription=NS(text="One hundred gram, confirm karein?"))))
    run(relay.handle(content(turn_complete=True)))
    run(relay.handle(tool_msg("confirm_pending_action", {"pending_action_id": action_id}, "c3")))
    assert relay.session.tool_responses[-1].response["result"]["ok"] is True
    assert svc.repo.get_ingredient("butter").on_hand == before - 100


def test_browser_can_ask_for_an_alert_that_fired_before_the_session(relay, svc):
    """Key mode, no session open when the deadline passed: the browser opens one and asks Gemini to speak it."""
    import json as _json
    from app.monitoring.checks import check_due_commitments
    execute(svc, "create_monitoring_commitment", {"purchase_id": "PO-501", "deadline": "18:00"})
    svc.clock.set(svc.clock.now().replace(hour=18, minute=10))
    alert = check_due_commitments(svc).alerts[0]

    from app.voice.gemini_live import pump_browser
    inbox = [{"text": _json.dumps({"type": "alert", "alert_id": alert.id})},
             {"text": _json.dumps({"type": "alert", "alert_id": 99999})},  # unknown id: ignored
             {"text": _json.dumps({"type": "end"})}]

    async def receive():
        return inbox.pop(0)

    assert run(pump_browser(relay, receive)) == "owner_ended"
    run(relay.inject_alert(alert.model_dump(mode="json")))  # the event hub delivers it too: spoken once
    alerts = [t for t, _ in relay.session.client_content if t.startswith("[SYSTEM ALERT]")]
    assert len(alerts) == 1 and "unconfirmed" in alerts[0]


def test_owner_caption_in_a_foreign_script_is_reread_with_context(svc):
    """Owner field bug: "haan" after "Confirm karein?" was captioned as Chinese "好"."""
    events, calls = [], []

    async def send_json(e):
        events.append(e)

    async def send_bytes(b):
        pass

    async def fake_romanize(text, any_script=False, context=None):
        calls.append((text, any_script, context))
        return "Haan." if text == "好。" else text

    async def scenario():
        conv = svc.conversations.create(svc.clock.now_fn())
        relay = LiveRelay(svc, FakeSession(), conv, send_json, send_bytes, romanize=fake_romanize)
        await relay.handle(content(input_transcription=NS(text="90 eggs use hue")))
        await relay.handle(content(output_transcription=NS(text="Ninety eggs used hua hai. Confirm karein?")))
        await relay.handle(content(turn_complete=True))
        await relay.handle(content(input_transcription=NS(text="好。")))
        await relay.handle(content(output_transcription=NS(text="Record ho gaya hai.")))
        await relay.handle(content(turn_complete=True))
        await asyncio.gather(*relay.background)
        return conv

    conv = run(scenario())
    assert ("好。", True, "Ninety eggs used hua hai. Confirm karein?") in calls  # the question, not the answer
    assert [m["text"] for m in svc.conversations.messages(conv.id)][2] == "Haan."


def test_scanned_note_and_alert_announcements_carry_the_owners_language_and_clock_words(relay):
    # Seen live: the note announcement had no guides, so a Telugu owner heard Hindi words and a guessed "nine".
    relay.owner_lang = "te"
    run(relay.inject_document("DOC-1", "Scanned note DOC-1, customer Sunrise School, order 100 cupcakes, due 9:00 AM tomorrow."))
    text = relay.session.client_content[-1][0]
    assert text.startswith("[SCANNED NOTE] [Reply language: Telugu.")
    # Written in place, not as a note at the end: the native time and the amount in English words.
    assert "due repu udayam tommidi gantalaki" in text and "order one hundred cupcakes" in text and "9:00 AM" not in text
    run(relay.inject_alert({"id": 7, "data": {"message_en": "The 1 kg butter delivery (due 6:00 PM today) is still unconfirmed."}}))
    assert relay.session.client_content[-1][0].startswith("[SYSTEM ALERT] [Reply language: Telugu.")


def test_announcements_name_no_language_when_none_was_detected(relay):
    relay.owner_lang = None  # English, or a language without a script we recognise: the prompt's own rule decides
    run(relay.inject_document("DOC-2", "Scanned note DOC-2, due 9:00 AM tomorrow."))
    text = relay.session.client_content[-1][0]
    assert "Reply language" not in text and text.startswith("[SCANNED NOTE] Scanned note DOC-2")


def test_two_changes_confirmed_in_one_turn_mark_the_last_result_as_the_final_state(relay):
    # Seen live: cancel + add confirmed together; the model said "all fine" from the first result, then
    # "watch Lakshmi" from the second, which contradicted it.
    run(relay.handle(tool_msg("propose_order_cancellation", {"order_id": "SO-GRE-001"}, "p1")))
    run(relay.handle(tool_msg("propose_sales_order", {"customer": "Sunrise School", "product_id": "cupcake",
                                                      "quantity": 100, "fulfilment_date": "tomorrow"}, "p2")))
    a, b = (r.response["result"]["pending_action_id"] for r in relay.session.tool_responses[-2:])
    owner_answers(relay)  # the read-back ends the turn; "haan" comes next
    run(relay.handle(tool_msg("confirm_pending_action", {"pending_action_id": a}, "c1")))
    run(relay.handle(tool_msg("confirm_pending_action", {"pending_action_id": b}, "c2")))
    first, second = (r.response["result"]["summary"] for r in relay.session.tool_responses[-2:])
    assert not first.startswith("FINAL STATE") and second.startswith("FINAL STATE after every change confirmed this turn")


def test_an_indian_language_owner_gets_amounts_written_as_english_words_but_why_keeps_digits(relay):
    # Seen live: with digits plus a note asking for English words, a Hindi voice still said "chhah sau bayasi".
    relay.owner_lang = "hi"
    run(relay.handle(tool_msg("get_inventory", {"item_id": "butter"})))
    said = relay.session.tool_responses[-1].response["result"]["summary"]
    assert "two kilo four hundred grams" in said and "2.4 kg" not in said  # how a shop says 2.4 kg
    assert relay.evidence[-1]["facts"].count("2.4 kg") >= 1  # the Why? panel shows the engine's own digits


def test_tool_calls_arriving_together_are_answered_once(relay):
    # Seen live: two watch calls answered one by one; Gemini confirmed after each.
    relay.tool_batch_seconds = 0.05

    async def two_calls():
        await relay.handle(tool_msg("get_inventory", {"item_id": "butter"}, "a"))
        await relay.handle(tool_msg("get_inventory", {"item_id": "eggs"}, "b"))
        assert relay.session.tool_responses == []  # held for the window
        await asyncio.sleep(0.1)

    run(two_calls())
    assert [r.id for r in relay.session.tool_responses] == ["a", "b"]


def test_an_identical_repeat_with_nothing_new_is_dropped_but_a_real_answer_is_kept(relay, svc):
    said = "Maine Lakshmi Dairy ke Butter aur Deccan Bakers Supply ke Cocoa Powder dono orders track kar liye hain."
    run(relay.handle(content(output_transcription=NS(text=said))))
    run(relay.handle(content(turn_complete=True)))
    relay.audio.clear()
    # The same words again, unprompted: no audio forwarded, nothing saved, the browser told to drop its queue.
    run(relay.handle(content(output_transcription=NS(text=said[:60]),
                             model_turn=NS(parts=[NS(inline_data=NS(data=b"pcm"))]))))
    run(relay.handle(content(output_transcription=NS(text=said[60:]))))
    run(relay.handle(content(turn_complete=True)))
    assert relay.audio == [] and any(e["type"] == "interrupted" for e in relay.events)
    assert [m["text"] for m in svc.conversations.messages(relay.conversation.id)].count(said) == 1
    # After the owner speaks, the same sentence is a real answer ("say that again?").
    run(relay.handle(content(input_transcription=NS(text="Phir se bolo?"))))
    run(relay.handle(content(output_transcription=NS(text=said))))
    run(relay.handle(content(turn_complete=True)))
    assert [m["text"] for m in svc.conversations.messages(relay.conversation.id)].count(said) == 2


def test_no_unprompted_re_ask_while_waiting_for_the_owners_answer(relay, svc):
    # Seen live: after "Chocolate ya Vanilla?", room noise started a phantom turn and Ceevaa said "Aap tak meri
    # awaz nahi pahunchi shayad..." and asked again.
    question = "Kya aapko Chocolate Cupcake chahiye ya Vanilla Cupcake?"
    run(relay.handle(content(output_transcription=NS(text=question))))
    run(relay.handle(content(turn_complete=True)))
    relay.audio.clear()
    run(relay.handle(content(output_transcription=NS(text="Aap tak meri awaz nahi pahunchi shayad."),
                             model_turn=NS(parts=[NS(inline_data=NS(data=b"pcm"))]))))
    run(relay.handle(content(turn_complete=True)))
    assert relay.audio == []
    assert [m["text"] for m in svc.conversations.messages(relay.conversation.id)] == [question]
    # The owner answers: Ceevaa's reply goes through, even if her first words arrive before his transcript.
    run(relay.handle(content(output_transcription=NS(text="Theek hai, chocolate cupcakes."))))
    run(relay.handle(content(input_transcription=NS(text="Chocolate."))))
    run(relay.handle(content(model_turn=NS(parts=[NS(inline_data=NS(data=b"pcm2"))]))))
    run(relay.handle(content(turn_complete=True)))
    assert relay.audio == [b"pcm2"]
    assert "Theek hai, chocolate cupcakes." in [m["text"] for m in svc.conversations.messages(relay.conversation.id)]


def test_a_tool_call_ceevaa_makes_on_her_own_does_not_license_repeating_her_question(relay, svc):
    # Seen live: "Chocolate ya vanilla?" -> Gemini called propose_order_from_note by itself (no owner answer)
    # -> said the same question again, word for word.
    question = "Par ye clear nahi hai ki aapko chocolate cupcakes chahiye ya vanilla cupcakes. Aap bataiye main kaunsa add karun?"
    run(relay.handle(content(output_transcription=NS(text=question))))
    run(relay.handle(content(turn_complete=True)))
    run(relay.handle(tool_msg("get_inventory", {"item_id": "butter"})))  # her own call, no owner words
    relay.audio.clear()
    run(relay.handle(content(output_transcription=NS(text=question),
                             model_turn=NS(parts=[NS(inline_data=NS(data=b"pcm"))]))))
    run(relay.handle(content(turn_complete=True)))
    assert relay.audio == []
    assert [m["text"] for m in svc.conversations.messages(relay.conversation.id)].count(question) == 1

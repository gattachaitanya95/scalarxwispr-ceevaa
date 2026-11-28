"""Hindi speech text: every keyless reply converts fully to Devanagari; Hindi-script input is understood."""
import pytest

from app.agent import hinglish
from app.agent.keyless import detect, handle
from app.agent.speech import leftover_roman, to_speech


def story_texts(svc, quantity):
    texts = []
    steps = [("briefing", {}, None), ("record_consumption", {"quantity": quantity, "unit": "kg"}, None),
             (None, {}, "haan"), ("explain_risk", {}, None), ("briefing", {}, None),
             ("track_supplier", {}, None), ("run_check", {}, None)]
    for intent, args, text in steps:
        texts.append(handle(svc, intent, args, text))
    svc.clock.advance(610)
    texts += [handle(svc, "run_check", {}), handle(svc, "run_check", {}),
              handle(svc, "record_receipt", {"quantity": 400}), handle(svc, None, {}, "haan"),
              handle(svc, None, {}, "nahi")]
    return texts


@pytest.mark.parametrize("quantity", [0.2, 1.2, 2.0, 2.4])
def test_every_story_reply_converts_to_devanagari(svc, quantity):
    for reply in story_texts(svc, quantity):
        assert reply.speech == to_speech(reply.reply)
        assert leftover_roman(reply.reply) == [], reply.reply


def test_fixed_messages_convert():
    for text in (hinglish.UNSUPPORTED, hinglish.NOTHING_PENDING, hinglish.NO_OPEN_PURCHASE,
                 hinglish.cancelled(True), hinglish.cancelled(False)):
        assert leftover_roman(text) == [], text


def test_units_times_and_ids():
    assert to_speech("1.2 kg aur 400 g") == "1.2 किलो और 400 ग्राम"
    assert "शाम 6 बजे" in to_speech("6:00 PM tak")
    assert "शाम 6 बजकर 10 मिनट" in to_speech("6:10 PM")
    assert "सुबह 8 बजे" in to_speech("8:00 AM")
    assert "पी ओ 501" in to_speech("PO-501")
    assert to_speech("Kya delivery aa gayi?") == "क्या डिलीवरी आ गई?"


def test_alert_carries_speech(svc):
    handle(svc, "track_supplier", {})
    svc.clock.advance(610)
    alert = handle(svc, "run_check", {}).tool_calls[0]
    stored = svc.alerts.list()[0]
    assert stored.data["speech"].startswith("लक्ष्मी डेयरी से 1 किलो बटर की डिलीवरी")
    assert leftover_roman(stored.message) == []
    assert alert.ok


@pytest.mark.parametrize("heard, intent", [
    ("हाँ", "confirm"),
    ("नहीं", "cancel"),
    ("1.2 किलो बटर यूज़ हुआ बल्क केक में", "record_consumption"),
    ("१.२ kg butter use hua", "record_consumption"),
    ("लक्ष्मी डेयरी मॉनिटर करो", "track_supplier"),
    ("कल के लिए worry क्यों", "explain_risk"),
])
def test_hindi_script_input_is_understood(heard, intent):
    assert detect(heard)[0] == intent


def test_hindi_quantity_parsed():
    _, args = detect("1.2 किलो बटर यूज़ हुआ बल्क केक में")
    assert (args["ingredient_id"], args["quantity"], args["unit"], args["reason"]) == ("butter", 1.2, "kg", "bulk cake order")

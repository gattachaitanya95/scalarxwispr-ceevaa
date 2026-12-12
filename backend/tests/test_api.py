"""HTTP API: the full keyless storyline through the endpoints the UI will use."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(svc):
    with TestClient(app) as c:
        yield c


def chat(client, new=False, **body):
    """One conversation per test unless new=True (mirrors the browser keeping conversation_id)."""
    if not new and getattr(client, "conversation_id", None):
        body.setdefault("conversation_id", client.conversation_id)
    r = client.post("/api/chat", json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    client.conversation_id = data["conversation_id"]
    return data


def butter(client):
    inv = client.get("/api/demo/state").json()["inventory"]
    return next(i for i in inv if i["id"] == "butter")["on_hand"]


def test_keyless_capabilities_and_voice_endpoints(client, monkeypatch):
    """With no key, live voice is reported off and its endpoints refuse cleanly; everything else works."""
    import dataclasses

    from app.api import common, voice
    keyless = dataclasses.replace(common.settings, gemini_api_key="")
    monkeypatch.setattr(common, "settings", keyless)
    monkeypatch.setattr(voice, "settings", keyless)
    assert client.get("/api/demo/state").json()["capabilities"]["voice"]["configured"] is False
    assert client.post("/api/voice/session", json={}).status_code == 503
    with client.websocket_connect("/api/voice/ws?token=x") as ws:
        assert ws.receive_json()["type"] == "error"


def test_state_shape(client):
    state = client.get("/api/demo/state").json()
    assert state["clock"]["now"].startswith("2026-12-08T08:00")
    assert len(state["orders_today"]) == 3
    assert sum(o["quantity"] for o in state["orders_tomorrow"]) == 24


def test_full_guided_story(client):
    # Scene 1
    brief = chat(client, intent="briefing")
    assert brief["language"] == "hi-en"
    assert "Aaj 3 orders hain: 2 complete aur 1 pickup ke liye ready" in brief["reply"]
    assert "Stock:" not in brief["reply"] and "flour" not in brief["reply"]  # orders only, stock when at risk
    assert "Kal ke liye 24 cupcakes booked hain" in brief["reply"]
    assert "shortage" not in brief["reply"] and "Lakshmi" not in brief["reply"]  # customer orders only
    assert brief["source_refs"]

    # Scene 2: propose, nothing changes, confirm
    proposal = chat(client, intent="record_consumption")
    assert proposal["pending_action"] and butter(client) == 2400
    assert "record kar doon?" in proposal["reply"] and "2.4 kg se 1.2 kg" in proposal["reply"]
    done = chat(client, intent="confirm", args={"pending_action_id": proposal["pending_action"]["id"]})
    assert "ab butter stock 1.2 kg hai" in done["reply"] and butter(client) == 1200
    # booked / typical / can make now, in one sentence
    assert "Kal ke 24 booked cupcakes ho jayenge, par normal Wednesday ko 90 bikte hain aur abhi 60 hi ban sakte hain" in done["reply"]
    assert "lagbhag 30 cupcakes kam pad sakte hain" in done["reply"]
    assert len(done["reply"]) < 320, done["reply"]  # concise, even with the shortfall line
    assert "capacity 110 ho jayegi" in done["reply"]

    # Scene 3
    explain = chat(client, intent="explain_risk")
    assert "kal ke 24 booked cupcakes ban jayenge" in explain["reply"]
    assert "Normal Wednesday ko 90 bikte hain" in explain["reply"]
    assert "booked orders isi mein shamil hain, extra nahi" in explain["reply"]
    assert "capacity 110 ho jayegi" in explain["reply"]

    # Scene 4
    watch = chat(client, intent="track_supplier", args={"deadline": "18:00"})
    assert "monitor ho rahi hai" in watch["reply"] and "6:00 PM" in watch["reply"]
    moved = client.post("/api/demo/clock", json={"advance_minutes": 610}).json()
    assert moved["now"].startswith("2026-12-08T18:10")
    assert len(moved["check"]["alerts"]) == 1
    state = client.get("/api/demo/state").json()
    assert state["unread_alerts"] == 1
    assert "confirm nahi hui" in state["alerts"][0]["message"]
    assert client.post("/api/demo/checks", json={}).json()["alerts"] == []

    # Reset restores everything
    client.post("/api/demo/reset")
    state = client.get("/api/demo/state").json()
    assert butter(client) == 2400 and state["alerts"] == [] and state["commitments"] == []
    assert state["clock"]["now"].startswith("2026-12-08T08:00")


def test_free_text_hinglish(client):
    proposal = chat(client, message="1.2 kg butter use hua bulk cake mein")
    assert proposal["intent"] == "record_consumption" and proposal["pending_action"]
    done = chat(client, message="haan")
    assert done["intent"] == "confirm" and butter(client) == 1200
    again = chat(client, message="haan")
    assert butter(client) == 1200 and "koi change confirm hone ke liye pending nahi" in again["reply"]


def test_unknown_free_text_is_honest(client):
    reply = chat(client, message="what's the weather like?")
    assert reply["intent"] is None and "Gemini key chahiye" in reply["reply"]


def test_saying_no_cancels_without_change(client):
    chat(client, intent="record_consumption")
    reply = chat(client, message="nahi")
    assert reply["intent"] == "cancel" and "Kuch nahi badla" in reply["reply"]
    assert butter(client) == 2400


def test_rest_propose_confirm_endpoints(client):
    proposal = client.post("/api/inventory/consume", json={"ingredient_id": "butter", "quantity": 1200}).json()
    action_id = proposal["data"]["pending_action_id"]
    assert butter(client) == 2400
    assert client.post(f"/api/actions/{action_id}/confirm").status_code == 200
    assert client.post(f"/api/actions/{action_id}/confirm").json()["data"]["already_committed"]
    assert butter(client) == 1200
    bad = client.post("/api/inventory/consume", json={"ingredient_id": "butter", "quantity": 99999})
    assert bad.status_code == 422


def test_clock_cannot_go_backwards(client):
    assert client.post("/api/demo/clock", json={"set_to": "2026-12-08T07:00:00+05:30"}).status_code == 422


def test_events_socket_receives_alert(client):
    chat(client, intent="track_supplier", args={"deadline": "18:00"})
    with client.websocket_connect("/api/events") as ws:
        assert ws.receive_json()["type"] == "hello"
        client.post("/api/demo/clock", json={"advance_minutes": 610})
        event = ws.receive_json()
        assert event["type"] == "alert.created"
        assert "confirm nahi hui" in event["alert"]["message"]


def test_small_cake_usage_gives_no_wednesday_shortage(client):
    """200 g for a cake leaves 2.2 kg -> 110 cupcakes >= typical 90: no risk, and the wording says so."""
    proposal = chat(client, message="Cake order complete kiya, 200 g butter use hua")
    assert "200 g butter cake order ke liye use hua" in proposal["reply"]
    assert "2.4 kg se 2.2 kg" in proposal["reply"]

    done = chat(client, message="haan")
    assert butter(client) == 2200
    assert "Abhi 110 ban sakte hain" in done["reply"]
    assert "booked orders aur normal demand dono cover" in done["reply"]
    assert "gap khatam" not in done["reply"]  # there is no gap to close
    assert "pending" not in done["reply"]

    explain = chat(client, intent="explain_risk")
    assert explain["reply"].startswith("Kal butter ka koi risk nahi")
    assert "Sahi baat hai" not in explain["reply"]
    impact = next(c for c in explain["tool_calls"] if c["name"] == "assess_inventory_impact")
    assert "Every ingredient covers the demand for tomorrow." in impact["summary"]  # English fact text for the AI model


def test_bookings_at_risk_2kg(client):
    """2.0 kg used -> 400 g left: 20 cupcakes, only 20 of 24 booked (4 short), 70 short of typical 90.
    +1 kg pending -> 70: covers all bookings, still 20 short of typical demand."""
    chat(client, intent="record_consumption", args={"quantity": 2.0, "unit": "kg"})
    done = chat(client, message="haan")["reply"]
    assert "kal ke 24 booked cupcakes mein se abhi sirf 20 ban paayenge (4 kam)" in done
    assert "lagbhag 70 cupcakes kam pad sakte hain" in done
    assert "capacity 70 ho jayegi: saare booked orders ho jayenge" in done
    assert "phir bhi 20 cupcakes kam padenge" in done

    explain = chat(client, intent="explain_risk")["reply"]
    assert explain.startswith("Zaroori: kal ke 24 booked cupcakes mein se abhi sirf 20 ban paayenge (4 kam)")
    assert "saare booked orders ho jayenge" in explain
    assert "zaroorat na pade" not in explain

    brief = chat(client, intent="briefing")["reply"]
    assert brief.startswith("Aaj 3 orders hain") and "Zaroori" not in brief  # risk was flagged at usage, not here

    chat(client, intent="track_supplier", args={"deadline": "18:00"})
    alert = client.post("/api/demo/clock", json={"advance_minutes": 610}).json()["check"]["alerts"][0]
    assert alert["severity"] == "critical"
    assert "abhi sirf 20 ban paayenge (4 kam)" in alert["message"]
    assert "Delivery aa gayi toh saare booked orders ho jayenge." in alert["message"]
    assert "URGENT" in alert["data"]["message_en"] and "all bookings are covered" in alert["data"]["message_en"]


def test_alert_severity_levels(client):
    """30-short demo story stays a warning; unmet bookings are critical."""
    chat(client, intent="record_consumption")
    chat(client, message="haan")
    chat(client, intent="track_supplier", args={"deadline": "18:00"})
    alert = client.post("/api/demo/clock", json={"advance_minutes": 610}).json()["check"]["alerts"][0]
    assert alert["severity"] == "warning"


def test_state_includes_tomorrow_outlook(client):
    outlook = client.get("/api/demo/state").json()["outlook"]
    cupcake = next(o for o in outlook if o["product_id"] == "cupcake")
    assert (cupcake["capacity_now"], cupcake["baseline_units"], cupcake["booked_units"], cupcake["status"]) == (120, 90, 24, "ok")
    chat(client, intent="record_consumption")
    chat(client, message="haan")
    cupcake = next(o for o in client.get("/api/demo/state").json()["outlook"] if o["product_id"] == "cupcake")
    assert (cupcake["capacity_now"], cupcake["gap_now"], cupcake["capacity_if_pending_arrives"]) == (60, 30, 110)



def test_yes_it_arrived_records_the_delivery_not_a_bare_yes(client):
    """Field bug: after the alert, 'Han AA Gaya.' got 'Abhi koi change confirm hone ke liye pending nahi hai.'"""
    chat(client, intent="track_supplier", args={"deadline": "18:00"})
    alert = client.post("/api/demo/clock", json={"advance_minutes": 610}).json()["check"]["alerts"][0]
    assert alert
    first = chat(client, message="Han AA Gaya.")
    assert first["intent"] == "record_receipt" and first["pending_action"], first["reply"]
    assert "receive hua" in first["reply"]
    again = chat(client, message="Haan aa gayi")  # repeating it confirms the waiting receipt, not a 2nd proposal
    assert again["intent"] == "confirm" and "receive record kiya" in again["reply"]
    assert butter(client) == 3400


def test_bare_haan_to_the_alert_question_means_it_arrived(client):
    chat(client, message="Lakshmi Dairy monitor karo")
    client.post("/api/demo/clock", json={"past_deadline": True})
    # The alert opens/joins the conversation; a bare "haan" answers its "Kya delivery aa gayi?"
    reply = chat(client, message="Haan")
    assert reply["intent"] == "record_receipt" and reply["pending_action"], reply["reply"]


def test_not_arrived_is_never_recorded(client):
    from app.agent.keyless import detect
    for text in ("Nahi, abhi nahi aayi", "Abhi tak nahi aayi", "Delivery not arrived yet"):
        assert detect(text)[0] != "record_receipt", text
    for text in ("Han AA Gaya.", "Yes, the delivery arrived", "Delivery aa gayi", "Haan, maal pahunch gaya"):
        assert detect(text)[0] == "record_receipt", text


def test_only_short_ingredients_are_flagged_in_the_no_key_reply(client):
    chat(client, intent="record_consumption", args={"quantity": 1.2, "unit": "kg"})
    chat(client, message="haan")
    chat(client, message="90 ande use hue")
    reply = chat(client, message="haan")["reply"]
    assert "ab eggs stock 50 eggs hai" in reply
    assert "Kami: butter 600 g, baaki sab kaafi." in reply
    assert "reorder" not in reply
    assert "Lakshmi Dairy ka 1 kg butter (aaj 6:00 PM tak) aa gaya toh capacity 100 ho jayegi, gap khatam." in reply


def test_todays_shortfall_is_urgent_in_the_no_key_reply(client, svc):
    from app.agent.speech import to_speech  # noqa: F401  (speech coverage checked below)
    from .test_speech import leftover_roman
    today = svc.clock.today().isoformat()
    svc.db.execute("INSERT INTO orders (id, customer, product_id, quantity, order_date, fulfilment_date, channel, status) "
                   "VALUES ('ORD-T1', 'Walk-in party', 'cupcake', 50, ?, ?, 'phone', 'confirmed')", (today, today))
    chat(client, intent="record_consumption", args={"quantity": 2.2, "unit": "kg"})
    reply = chat(client, message="haan")["reply"]
    assert reply.startswith("Ho gaya, ab butter stock 200 g hai. Zaroori: aaj ke orders ke liye butter 800 g kam hai.")
    assert leftover_roman(reply) == [], reply

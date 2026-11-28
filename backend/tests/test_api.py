"""HTTP API: the full keyless storyline through the endpoints the UI will use."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(svc):
    with TestClient(app) as c:
        yield c


def chat(client, **body):
    r = client.post("/api/chat", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def butter(client):
    inv = client.get("/api/demo/state").json()["inventory"]
    return next(i for i in inv if i["id"] == "butter")["stock_g"]


def test_state_is_keyless(client):
    state = client.get("/api/demo/state").json()
    assert state["capabilities"]["voice"]["configured"] is False
    assert state["clock"]["now"].startswith("2026-12-01T08:00")
    assert len(state["orders_today"]) == 3
    assert sum(o["quantity"] for o in state["orders_tomorrow"]) == 24


def test_full_guided_story(client):
    # Scene 1
    brief = chat(client, intent="briefing")
    assert "No ingredient shortages" in brief["reply"]
    assert brief["source_refs"]

    # Scene 2: propose, nothing changes, confirm
    proposal = chat(client, intent="record_consumption")
    assert proposal["pending_action"] and butter(client) == 2400
    done = chat(client, intent="confirm", args={"pending_action_id": proposal["pending_action"]["id"]})
    assert "30 cupcakes short" in done["reply"] and butter(client) == 1200

    # Scene 3
    explain = chat(client, intent="explain_risk")
    assert "24 booked cupcakes are confirmed" in explain["reply"]
    assert "not 90 additional orders".lower() in explain["reply"].lower()
    assert "110" in explain["reply"]

    # Scene 4
    watch = chat(client, intent="track_supplier", args={"deadline": "18:00"})
    assert "6:00 PM" in watch["reply"]
    moved = client.post("/api/demo/clock", json={"advance_minutes": 610}).json()
    assert moved["now"].startswith("2026-12-01T18:10")
    assert len(moved["check"]["alerts"]) == 1
    state = client.get("/api/demo/state").json()
    assert state["unread_alerts"] == 1
    assert "unconfirmed" in state["alerts"][0]["message"]
    assert client.post("/api/demo/checks", json={}).json()["alerts"] == []

    # Reset restores everything
    client.post("/api/demo/reset")
    state = client.get("/api/demo/state").json()
    assert butter(client) == 2400 and state["alerts"] == [] and state["commitments"] == []
    assert state["clock"]["now"].startswith("2026-12-01T08:00")


def test_free_text_hinglish(client):
    proposal = chat(client, message="1.2 kg butter use hua bulk cake mein")
    assert proposal["intent"] == "record_consumption" and proposal["pending_action"]
    done = chat(client, message="haan")
    assert done["intent"] == "confirm" and butter(client) == 1200
    again = chat(client, message="haan")
    assert butter(client) == 1200 and "nothing waiting" in again["reply"]


def test_unknown_free_text_is_honest(client):
    reply = chat(client, message="what's the weather like?")
    assert reply["intent"] is None and "Gemini API key" in reply["reply"]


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
    assert client.post("/api/demo/clock", json={"set_to": "2026-12-01T07:00:00+05:30"}).status_code == 422


def test_events_socket_receives_alert(client):
    chat(client, intent="track_supplier", args={"deadline": "18:00"})
    with client.websocket_connect("/api/events") as ws:
        assert ws.receive_json()["type"] == "hello"
        client.post("/api/demo/clock", json={"advance_minutes": 610})
        event = ws.receive_json()
        assert event["type"] == "alert.created"
        assert "unconfirmed" in event["alert"]["message"]

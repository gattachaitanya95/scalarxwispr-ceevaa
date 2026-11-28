"""Separate conversations: lazy creation, scoped confirmations, resume, titles, alert placement,
spoken quantities and the clarifying question."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.agent.quantities import parse_quantity
from app.main import app


@pytest.fixture
def client(svc):
    with TestClient(app) as c:
        yield c


def post(client, conversation_id=None, **body):
    if conversation_id:
        body["conversation_id"] = conversation_id
    r = client.post("/api/chat", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def butter(client):
    return next(i for i in client.get("/api/demo/state").json()["inventory"] if i["id"] == "butter")["stock_g"]


def test_conversation_created_on_first_message_with_title(client):
    assert client.get("/api/conversations").json() == []  # page load creates nothing
    first = post(client, message="Good morning, aaj ka business update")
    assert first["conversation_created"] is True
    second = post(client, first["conversation_id"], message="Kal ke liye worry kyun?")
    assert second["conversation_created"] is False
    assert second["conversation_id"] == first["conversation_id"]
    listed = client.get("/api/conversations").json()
    assert len(listed) == 1
    assert listed[0]["title"] == "Good morning, aaj ka business update"
    assert listed[0]["message_count"] == 4
    messages = client.get(f"/api/conversations/{first['conversation_id']}/messages").json()
    assert [m["speaker"] for m in messages] == ["owner", "assistant", "owner", "assistant"]


def test_new_conversation_expires_pending_and_haan_cannot_cross(client):
    a = post(client, message="1.2 kg butter use hua bulk cake mein")
    assert a["pending_action"]
    b = post(client, message="haan")  # no conversation_id -> new conversation
    assert b["conversation_created"] is True
    assert "pending nahi" in b["reply"]
    assert butter(client) == 2400


def test_resume_old_conversation_but_its_proposal_has_expired(client):
    a = post(client, message="1.2 kg butter use hua bulk cake mein")
    post(client, message="Aaj ka business update")  # a newer conversation expires A's proposal
    resumed = post(client, a["conversation_id"], intent="confirm",
                   args={"pending_action_id": a["pending_action"]["id"]})
    assert resumed["conversation_created"] is False
    assert "expire ho chuka hai" in resumed["reply"]
    assert butter(client) == 2400
    again = post(client, a["conversation_id"], message="1.2 kg butter use hua bulk cake mein")
    done = post(client, a["conversation_id"], message="haan")
    assert again["pending_action"] and butter(client) == 1200 and "Ho gaya" in done["reply"]


def test_long_titles_are_trimmed(client):
    post(client, message="Good morning Ceevaa, " + "aaj ka poora business update detail mein batao " * 2)
    title = client.get("/api/conversations").json()[0]["title"]
    assert len(title) <= 48 and title.endswith("…")


def test_unknown_conversation_messages_404(client):
    assert client.get("/api/conversations/CNV-missing/messages").status_code == 404


def test_alert_waits_when_nobody_is_talking_then_opens_next_conversation(svc, client):
    first = post(client, message="Lakshmi Dairy monitor karo")
    # Idle for over 30 minutes (real time), then the delivery deadline passes.
    svc.db.execute("UPDATE conversations SET last_activity_at = ?",
                   ((svc.clock.now_fn() - timedelta(minutes=45)).isoformat(),))
    moved = client.post("/api/demo/clock", json={"past_deadline": True}).json()
    assert len(moved["check"]["alerts"]) == 1
    old = svc.conversations.messages(first["conversation_id"])
    assert not [m for m in old if m["speaker"] == "alert"]
    nxt = post(client, message="Aaj ka business update")
    assert nxt["conversation_created"] and len(nxt["waiting_alerts"]) == 1
    speakers = [m["speaker"] for m in svc.conversations.messages(nxt["conversation_id"])]
    assert speakers[:2] == ["alert", "owner"]


@pytest.mark.parametrize("text, expected", [
    ("1.2 kg", (1.2, "kg")), ("1.2 kilo", (1.2, "kg")), ("1 point 2 kg", (1.2, "kg")),
    ("one point two kilo", (1.2, "kg")), ("dedh kilo", (1.5, "kg")), ("dhai kilo", (2.5, "kg")),
    ("sawa do kilo", (2.25, "kg")), ("paune do kg", (1.75, "kg")), ("do sau gram", (200, "g")),
    ("aadha kilo", (0.5, "kg")), ("half kg", (0.5, "kg")), ("200 grams", (200, "g")),
    ("ek cake mein", None), ("The butter use Hua Ek cake Mein", None),
])
def test_spoken_quantities(text, expected):
    assert parse_quantity(text) == expected


def test_missing_quantity_is_asked_then_completed(client):
    asked = post(client, message="The butter use Hua Ek cake Mein")  # what the browser actually heard
    assert asked["intent"] == "ask_quantity"
    assert asked["reply"].startswith("Kitna butter use hua?")
    assert asked["awaiting"]["ingredient_id"] == "butter"
    answer = post(client, asked["conversation_id"], message="ek point do kilo")
    assert answer["intent"] == "record_consumption" and answer["pending_action"]
    assert "1.2 kg butter cake order ke liye use hua" in answer["reply"]
    assert butter(client) == 2400
    post(client, asked["conversation_id"], message="haan")
    assert butter(client) == 1200


def test_question_is_forgotten_after_another_topic(client):
    asked = post(client, message="butter use hua")
    post(client, asked["conversation_id"], message="Aaj ka business update")
    later = post(client, asked["conversation_id"], message="1.2 kilo")
    assert later["intent"] is None  # no stale question to answer any more


def test_resuming_from_history_expires_its_open_proposal(client):
    a = post(client, message="1.2 kg butter use hua bulk cake mein")
    resumed = post(client, a["conversation_id"], message="haan", resume=True)
    assert "pending nahi" in resumed["reply"]
    assert butter(client) == 2400

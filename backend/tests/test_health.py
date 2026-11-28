from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_is_keyless():
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["business_data_provider"] == "local"


def test_events_socket_says_hello():
    with client.websocket_connect("/api/events") as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_text("ping")
        assert ws.receive_json()["type"] == "pong"

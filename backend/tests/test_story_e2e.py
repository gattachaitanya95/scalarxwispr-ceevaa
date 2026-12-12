"""The finale story end to end through the REST API (scene 2, the scanned note, goes through the same
order service the document importer will use). Every number is the blueprint's."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(svc):
    with TestClient(app) as c:
        yield c


def confirmed(client, response):
    assert response.status_code == 200, response.text
    action = response.json()["data"]["pending_action_id"]
    done = client.post(f"/api/actions/{action}/confirm")
    assert done.status_code == 200, done.text
    assert client.post(f"/api/actions/{action}/confirm").json()["data"]["already_committed"]  # retry is harmless
    return done.json()


def cupcakes(client):
    risk = client.get("/api/insights/fulfilment").json()["data"]
    return next(p for p in risk["products"] if p["product_id"] == "cupcake")


def butter(client):
    return next(i for i in client.get("/api/demo/state").json()["inventory"] if i["id"] == "butter")["on_hand"]


def test_finale_story(client, svc):
    # Scene 1: morning briefing - three orders today, 24 booked tomorrow, nothing at risk.
    brief = client.post("/api/chat", json={"intent": "briefing"}).json()["reply"]
    assert brief.startswith("Aaj 3 orders hain")
    assert (cupcakes(client)["booked"], cupcakes(client)["capacity_now"]) == (24, 120)

    # Scene 2: Sunrise School's note becomes an order (same service as the importer).
    confirmed(client, client.post("/api/orders", json={"customer": "Sunrise School", "product_id": "cupcake",
                                                       "quantity": 100, "fulfilment_time": "10:00"}))

    # Scene 3: 124 confirmed, 90 typical (never 214), 120 can be made -> 4 short.
    p = cupcakes(client)
    assert (p["booked"], p["typical"], p["demand"], p["capacity_now"], p["gap_now"]) == (124, 90, 124, 120, 4)

    # Scene 4: 1.2 kg butter used -> 60 now, 64 short; Lakshmi's 1 kg would give 110 (14 short), not stock.
    confirmed(client, client.post("/api/inventory/consume", json={"ingredient_id": "butter", "quantity": 1.2,
                                                                  "unit": "kg"}))
    p = cupcakes(client)
    assert (butter(client), p["capacity_now"], p["gap_now"], p["capacity_if_arrives"], p["gap_if_arrives"]) == \
           (1200, 60, 64, 110, 14)

    # Scene 5: backup PO for the 280 g residual = one 500 g City Dairy pack (₹250); invoice draft ₹8,000.
    po = confirmed(client, client.post("/api/purchase-orders", json={"ingredient_id": "butter"}))
    assert po["data"]["change"]["purchase_order"]["id"] == "PO-502"
    assert butter(client) == 1200
    invoice = confirmed(client, client.post("/api/invoices/drafts", json={"customer": "Sunrise School"}))
    assert invoice["data"]["change"]["invoice"]["subtotal"] == "8000"
    assert client.get("/api/invoices/INV-0001/pdf").content.startswith(b"%PDF")

    # Scene 6: watch Lakshmi; at 18:10 with no receipt, exactly one factual alert about the 124 booked.
    assert client.post("/api/monitoring/create", json={"purchase_id": "PO-501", "deadline": "18:00"}).status_code == 200
    moved = client.post("/api/demo/clock", json={"advance_minutes": 610}).json()
    alerts = moved["check"]["alerts"]
    assert len(alerts) == 1 and "124" in alerts[0]["data"]["message_en"]
    assert client.post("/api/demo/checks").json()["alerts"] == []  # no duplicate

    # Scene 7: both deliveries verified -> 2.2 kg / 110 / 14, then 2.7 kg / 135, risk cleared.
    confirmed(client, client.post("/api/purchase-orders/PO-501/receipts", json={}))
    p = cupcakes(client)
    assert (butter(client), p["capacity_now"], p["gap_now"]) == (2200, 110, 14)
    confirmed(client, client.post("/api/purchase-orders/PO-502/receipts", json={}))
    p = cupcakes(client)
    assert (butter(client), p["capacity_now"], p["gap_now"]) == (2700, 135, 0)
    assert client.get("/api/insights/fulfilment").json()["data"]["shortfalls"] == []

    # Every write happened once.
    counts = {t: svc.db.one(f"SELECT COUNT(*) AS n FROM {t}")["n"]
              for t in ("sales_orders", "purchase_orders", "goods_receipts", "invoices", "inventory_movements")}
    assert counts == {"sales_orders": 7, "purchase_orders": 3, "goods_receipts": 2, "invoices": 1,
                      "inventory_movements": 3}

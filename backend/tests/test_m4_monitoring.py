"""M4 gate: delivery watches on the new model, and the risk watch after every change (decision 14)."""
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
    return done.json()


def sunrise(client):
    return confirmed(client, client.post("/api/orders", json={"customer": "Sunrise School", "product_id": "cupcake",
                                                              "quantity": 100, "fulfilment_time": "10:00"}))


def use(client, item, quantity, unit):
    return confirmed(client, client.post("/api/inventory/consume", json={"ingredient_id": item, "quantity": quantity,
                                                                         "unit": unit}))


def alerts(client, kind=None):
    found = client.get("/api/demo/state").json()["alerts"]
    if kind == "risk":
        return [a for a in found if a["data"].get("kind") == "risk"]
    if kind == "delivery":
        return [a for a in found if a["commitment_id"]]
    return found


def open_risks(svc):
    from app.monitoring.risk_watch import risk_status
    return {r["ingredient_id"]: r["short"] for r in risk_status(svc)}


def test_t10_missed_delivery_alerts_once_with_the_engine_numbers(client):
    sunrise(client)
    client.post("/api/monitoring/create", json={"purchase_id": "PO-501", "deadline": "18:00"})
    moved = client.post("/api/demo/clock", json={"advance_minutes": 610}).json()
    assert moved["now"].startswith("2026-12-08T18:10")
    delivery = [a for a in moved["check"]["alerts"] if a["commitment_id"]]
    assert len(delivery) == 1 and len(moved["check"]["alerts"]) == 1  # the risk was already known: no repeat
    en = delivery[0]["data"]["message_en"]
    assert "still unconfirmed" in en and "failed" not in en and "late" not in en
    assert "only 120 of the 124 booked cupcakes can be made now (4 short)" in en
    assert client.post("/api/demo/checks", json={}).json()["alerts"] == []
    assert len(alerts(client, "delivery")) == 1


def test_a_backup_order_is_part_of_the_missed_delivery_alert(client):
    sunrise(client)
    use(client, "butter", 1.2, "kg")
    confirmed(client, client.post("/api/purchase-orders", json={"ingredient_id": "butter"}))  # PO-502, City Dairy
    client.post("/api/monitoring/create", json={"purchase_id": "PO-501", "deadline": "18:00"})
    client.post("/api/demo/clock", json={"advance_minutes": 610})
    en = alerts(client, "delivery")[0]["data"]["message_en"]
    assert "City Dairy's 500 g butter" in en and "all 124 can be made" in en


def test_receipt_before_the_deadline_means_no_alert(client):
    client.post("/api/monitoring/create", json={"purchase_id": "PO-501", "deadline": "18:00"})
    confirmed(client, client.post("/api/purchase-orders/PO-501/receipts", json={}))
    client.post("/api/demo/clock", json={"advance_minutes": 610})
    assert alerts(client) == []
    assert client.get("/api/demo/state").json()["commitments"][0]["status"] == "satisfied"


def test_lakshmi_alone_resolves_the_watch_but_the_shortage_stays_reported(client, svc):
    sunrise(client)
    use(client, "butter", 1.2, "kg")
    client.post("/api/monitoring/create", json={"purchase_id": "PO-501", "deadline": "18:00"})
    done = confirmed(client, client.post("/api/purchase-orders/PO-501/receipts", json={}))
    assert client.get("/api/demo/state").json()["commitments"][0]["status"] == "satisfied"
    assert "only 110 of the 124 booked cupcakes can be made now (14 short)" in done["summary"]
    assert open_risks(svc)["butter"] == 280  # still short after Lakshmi: reported, not cleared
    client.post("/api/demo/clock", json={"advance_minutes": 610})
    assert alerts(client, "delivery") == []


def test_risk_watch_alerts_once_per_new_or_larger_shortfall_and_resolves(client, svc):
    sunrise(client)
    risk = alerts(client, "risk")
    assert len(risk) == 1 and risk[0]["data"]["shortfalls"] == {"butter": 80}
    assert risk[0]["data"]["told_in_reply"] and risk[0]["read_at"]  # said in the reply: filed as handled
    client.post("/api/demo/checks", json={})
    client.post("/api/demo/clock", json={"advance_minutes": 5})
    assert len(alerts(client, "risk")) == 1  # re-running checks adds none

    use(client, "eggs", 100, "eggs")  # a new shortfall: eggs
    risk = alerts(client, "risk")
    assert len(risk) == 2 and risk[0]["data"]["shortfalls"] == {"eggs": 22}
    assert open_risks(svc) == {"butter": 80, "eggs": 22}

    confirmed(client, client.post("/api/orders/SO-SUN-001/cancel"))  # back to 24 booked
    assert open_risks(svc) == {"eggs": 5}  # butter resolved; eggs still short of a typical Wednesday, but smaller
    assert len(alerts(client, "risk")) == 2  # neither change alerts


def test_a_change_with_no_shortfall_raises_nothing(client, svc):
    use(client, "butter", 0.1, "kg")
    assert alerts(client) == [] and open_risks(svc) == {}


def test_a_larger_shortfall_alerts_again_a_smaller_one_does_not(client, svc):
    sunrise(client)  # butter 80 g short
    use(client, "butter", 0.5, "kg")  # 580 g short: larger
    risk = alerts(client, "risk")
    assert len(risk) == 2 and risk[0]["data"]["shortfalls"] == {"butter": 580}
    confirmed(client, client.post("/api/orders/SO-SUN-001/update", json={"quantity": 90}))  # smaller: quiet
    assert len(alerts(client, "risk")) == 2


def test_a_shortfall_from_the_clock_is_spoken_not_filed_as_told(client, svc):
    """A change nobody announced (here: stock used outside a conversation, found at the next clock move)."""
    from app.agent.tools import execute

    proposal = execute(svc, "propose_inventory_consumption", {"ingredient_id": "butter", "quantity": 1.2, "unit": "kg"})
    execute(svc, "confirm_pending_action", {"pending_action_id": proposal.data["pending_action_id"]})
    moved = client.post("/api/demo/clock", json={"advance_minutes": 5}).json()
    risk = [a for a in moved["check"]["alerts"] if a["data"].get("kind") == "risk"]
    assert len(risk) == 1 and not risk[0]["data"]["told_in_reply"] and risk[0]["read_at"] is None

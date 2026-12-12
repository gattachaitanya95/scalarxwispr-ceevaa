"""Supplier monitoring: one alert, 'unconfirmed' wording, no alert when delivered in time."""
from datetime import datetime

import pytest

from app.agent.tools import execute
from app.business_data.base import BusinessDataError
from app.monitoring.checks import check_due_commitments, create_purchase_watch, resolve_deadline, run_monitoring

from .conftest import IST


def consume_and_watch(svc, deadline="18:00"):
    proposal = execute(svc, "propose_inventory_consumption",
                       {"ingredient_id": "butter", "quantity": 1.2, "unit": "kg"})
    execute(svc, "confirm_pending_action", {"pending_action_id": proposal.data["pending_action_id"]})
    result = execute(svc, "create_monitoring_commitment", {"purchase_id": "PO-501", "deadline": deadline})
    assert result.ok, result.summary
    return result.data["id"]


def test_deadline_parsing(svc):
    po = svc.repo.get_purchase("PO-501")
    now = datetime(2026, 12, 8, 9, 0, tzinfo=IST)
    assert resolve_deadline("18:00", po, now).hour == 18
    assert resolve_deadline("6", po, now).hour == 18  # "six ki" means evening
    assert resolve_deadline("6 pm", po, now).hour == 18
    assert resolve_deadline("10:30 am", po, now).hour == 10
    assert resolve_deadline(None, po, now) == po.expected_at
    with pytest.raises(BusinessDataError):
        resolve_deadline("sometime", po, now)


def test_no_alert_before_deadline(svc):
    consume_and_watch(svc)
    report = check_due_commitments(svc, datetime(2026, 12, 8, 17, 59, tzinfo=IST))
    assert report.alerts == [] and len(report.waiting) == 1


def test_missed_deadline_alerts_exactly_once_as_unconfirmed(svc):
    cid = consume_and_watch(svc)
    svc.clock.set(datetime(2026, 12, 8, 18, 10, tzinfo=IST))
    report = check_due_commitments(svc)
    assert len(report.alerts) == 1
    alert = report.alerts[0]
    message = alert.message
    # Hindi-English owner text: "confirm nahi hui" = unconfirmed, never "failed"
    assert "abhi tak confirm nahi hui" in message
    assert "fail" not in message.lower()
    assert "kal ke 24 booked cupcakes" in message
    assert "lagbhag 30 cupcakes kam pad sakte hain" in message
    assert message.endswith("Kya delivery aa gayi?")
    # English fact sentence is kept for the AI model
    assert "unconfirmed" in alert.data["message_en"] and alert.data["language"] == "hi-en"
    assert svc.commitments.get(cid).status == "alerted"
    # Running again (scheduler tick, manual check) never duplicates.
    assert check_due_commitments(svc).alerts == []
    assert len(svc.alerts.list()) == 1


def test_full_receipt_before_deadline_means_no_alert(svc):
    cid = consume_and_watch(svc)
    svc.repo.record_receipt("PO-501", 1000, datetime(2026, 12, 8, 16, 0, tzinfo=IST))
    report = check_due_commitments(svc, datetime(2026, 12, 8, 18, 10, tzinfo=IST))
    assert report.alerts == []
    assert report.satisfied == [cid]
    assert svc.alerts.list() == []


def test_partial_receipt_still_alerts_with_details(svc):
    consume_and_watch(svc)
    svc.repo.record_receipt("PO-501", 400, datetime(2026, 12, 8, 16, 0, tzinfo=IST))
    report = check_due_commitments(svc, datetime(2026, 12, 8, 18, 10, tzinfo=IST))
    assert len(report.alerts) == 1
    message = report.alerts[0].message
    assert "600 g" in message and "1 kg mein se sirf 400 g record hua" in message
    assert "lagbhag 10 cupcakes kam" in message


def test_watch_is_idempotent_per_purchase(svc):
    first, created = create_purchase_watch(svc, "PO-501", "18:00", None)
    second, created_again = create_purchase_watch(svc, "PO-501", "18:00", None)
    assert created and not created_again and first.id == second.id


def test_cannot_watch_received_purchase(svc):
    assert not execute(svc, "create_monitoring_commitment", {"purchase_id": "PO-498"}).ok


def test_alert_is_logged_in_conversation_history(svc):
    conv = svc.conversations.create(svc.clock.now_fn())  # someone is talking right now
    consume_and_watch(svc)
    svc.clock.set(datetime(2026, 12, 8, 18, 10, tzinfo=IST))
    alerts = run_monitoring(svc).alerts
    delivery = next(a for a in alerts if a.commitment_id)
    logged = [m["source_refs"] for m in svc.conversations.messages(conv.id) if m["speaker"] == "alert"]
    assert [f"alert:{delivery.id}"] in logged and len(logged) == len(alerts)


def test_a_deadline_already_passed_is_refused_not_alerted_at_once(svc):
    """At 10 PM, 'remind me if not by six' must make Ceevaa ask again, not fire an alert immediately."""
    svc.clock.set(datetime(2026, 12, 8, 18, 30, tzinfo=IST))
    result = execute(svc, "create_monitoring_commitment", {"purchase_id": "PO-501", "deadline": "6"})
    assert not result.ok
    assert "already passed" in result.summary and "later time" in result.summary
    assert svc.commitments.list(status="active") == []
    assert check_due_commitments(svc).alerts == []
    # Without a time the supplier's promise is used (as long as it is still ahead).
    po = svc.repo.get_purchase("PO-501")
    if po.expected_at > svc.clock.now():
        assert execute(svc, "create_monitoring_commitment", {"purchase_id": "PO-501"}).ok

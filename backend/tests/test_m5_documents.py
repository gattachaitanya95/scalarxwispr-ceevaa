"""M5 gate: scanned notes -> review -> the same propose/confirm path as a spoken order. Sarvam is mocked."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.tools import execute
from app.documents import service as documents
from app.documents.extract import ExtractionError, SarvamExtractor, parse_sarvam
from app.main import app

NOTE = b"\xff\xd8\xff\xe0 fake jpeg of the Sunrise note"


def sarvam_body(**overrides):
    result = {"customer_name": "Sunrise School", "phone": None, "product_description": "cupcakes", "quantity": 100,
              "fulfilment_day": "Wednesday", "fulfilment_time": "9 AM", "unit_price": 80, "notes": None}
    conf = {k: (0 if v is None else 0.99) for k, v in result.items()}
    for key, (value, c) in overrides.items():
        result[key], conf[key] = value, c
    return {"job_id": "job-1", "status": "completed", "result": result,
            "annotations": {k: {"confidence": c, "sources": [{"region_norm": [0.3, 0.4, 0.7, 0.6]}] if c else []}
                            for k, c in conf.items()}}


def fake_sarvam(body=None, fail_with: int | None = None, calls=None):
    calls = calls if calls is not None else []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if fail_with:
            return httpx.Response(fail_with)
        if request.url.path.endswith("/job/extract"):
            return httpx.Response(200, json={"job_id": "job-1", "status": "pending"})
        if request.url.path.endswith("/status"):
            first = calls.count(request.url.path) == 1
            return httpx.Response(429 if first else 200, headers={"Retry-After": "0"},
                                  json={"status": "completed"})
        return httpx.Response(200, json=body or sarvam_body())
    return SarvamExtractor("test-key", transport=httpx.MockTransport(handler), sleep=lambda s: None)


@pytest.fixture
def client(svc, tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "upload_dir", lambda: tmp_path)
    with TestClient(app) as c:
        yield c


def scan(svc, tmp_path, monkeypatch, data=NOTE, extractor=None):
    monkeypatch.setattr(documents, "upload_dir", lambda: tmp_path)
    doc, reused = documents.create(svc, data, "sunrise.jpg", "image/jpeg")
    if not reused:
        doc = documents.process(svc, doc.id, primary=fake_sarvam() if extractor is None else extractor)
    return doc


def yes(svc, proposal):
    assert proposal.ok, proposal.summary
    return execute(svc, "confirm_pending_action", {"pending_action_id": proposal.data["pending_action_id"]})


def cupcakes_booked_tomorrow(svc):
    from datetime import timedelta
    tomorrow = svc.clock.today() + timedelta(days=1)
    return sum(o.quantity for o in svc.repo.list_orders(fulfilment_date=tomorrow, status="confirmed")
               if o.product_id == "cupcake")


def test_note_is_read_back_and_becomes_the_order_only_after_yes(svc, tmp_path, monkeypatch):
    calls = []
    doc = scan(svc, tmp_path, monkeypatch, extractor=fake_sarvam(calls=calls))
    assert doc.status == "needs_review" and not doc.sample and doc.issues == []
    assert doc.order == {"customer": "Sunrise School", "product_id": "cupcake", "quantity": 100,
                         "fulfilment_date": "2026-12-09", "fulfilment_time": "09:00", "unit_price": 80, "notes": None}
    assert "status" in calls[1] and calls.count(calls[1]) == 2  # a 429 on status is retried
    facts = execute(svc, "get_scanned_note", {}).summary
    assert facts.startswith(f"Scanned note {doc.id}, customer Sunrise School, order 100 cupcakes, due tomorrow at 09:00.")
    proposal = execute(svc, "propose_order_from_note", {})
    assert cupcakes_booked_tomorrow(svc) == 24  # nothing recorded before the yes
    done = yes(svc, proposal)
    assert done.ok and "Added order SO-SUN-001" in done.summary
    assert cupcakes_booked_tomorrow(svc) == 124
    assert documents.get(svc, doc.id).status == "imported" and documents.get(svc, doc.id).order_id == "SO-SUN-001"
    order = svc.repo.get_sales_order("SO-SUN-001")
    assert order.source_document_id == doc.id and order.channel == "document"


def test_t15_low_confidence_blocks_import_until_corrected_by_voice(svc, tmp_path, monkeypatch):
    doc = scan(svc, tmp_path, monkeypatch,
               extractor=fake_sarvam(sarvam_body(quantity=(10, 0.41), fulfilment_day=("Wed", 0.5))))
    assert {i["field"] for i in doc.issues} == {"quantity", "fulfilment_day"}
    assert "CHECK with the owner: quantity (low confidence (41%), read as 10)" in execute(svc, "get_scanned_note", {}).summary
    blocked = execute(svc, "propose_order_from_note", {})
    assert not blocked.ok and "quantity: low confidence" in blocked.summary
    fixed = execute(svc, "propose_order_from_note", {"quantity": 100, "fulfilment_date": "tomorrow"})
    yes(svc, fixed)
    assert cupcakes_booked_tomorrow(svc) == 124


def test_rejected_or_unreadable_documents_never_import(svc, tmp_path, monkeypatch):
    doc = scan(svc, tmp_path, monkeypatch)
    documents.reject(svc, doc.id)
    assert not execute(svc, "propose_order_from_note", {"document_id": doc.id}).ok
    other, _ = documents.create(svc, b"\x89PNG other", "x.png", "image/png")
    (tmp_path / f"{other.id}.png").unlink()
    assert documents.process(svc, other.id, primary=fake_sarvam()).status == "failed"
    assert not execute(svc, "propose_order_from_note", {"document_id": other.id}).ok
    assert cupcakes_booked_tomorrow(svc) == 24


def test_same_file_twice_reuses_the_record(svc, tmp_path, monkeypatch):
    first = scan(svc, tmp_path, monkeypatch)
    yes(svc, execute(svc, "propose_order_from_note", {}))
    again, reused = documents.create(svc, NOTE, "sunrise.jpg", "image/jpeg")
    assert reused and again.id == first.id and again.status == "imported"
    assert execute(svc, "propose_order_from_note", {"document_id": again.id}).summary.startswith("Nothing to add")
    assert cupcakes_booked_tomorrow(svc) == 124


def test_rephotographed_note_is_flagged_as_a_duplicate(svc, tmp_path, monkeypatch):
    scan(svc, tmp_path, monkeypatch)
    yes(svc, execute(svc, "propose_order_from_note", {}))
    second = scan(svc, tmp_path, monkeypatch, data=NOTE + b" second photo")
    assert second.duplicate_of == "SO-SUN-001"
    assert "looks like a duplicate of order SO-SUN-001" in documents.facts(svc, second)
    assert "duplicate of SO-SUN-001" in execute(svc, "propose_order_from_note", {"document_id": second.id}).summary


def test_t23_changing_the_product_after_import_never_makes_a_second_order(svc, tmp_path, monkeypatch):
    doc = scan(svc, tmp_path, monkeypatch)
    yes(svc, execute(svc, "propose_order_from_note", {}))
    with pytest.raises(Exception, match="already imported as order SO-SUN-001"):
        documents.review(svc, doc.id, {"product": "cookies"})
    again = execute(svc, "propose_order_from_note", {"document_id": doc.id, "product_id": "cookie"})
    assert again.ok and again.summary.startswith("Nothing to add")
    assert len([o for o in svc.repo.list_sales_orders() if o.source_document_id == doc.id]) == 1


def test_sarvam_failing_gives_a_labelled_sample_and_never_claims_ocr(svc, tmp_path, monkeypatch):
    doc = scan(svc, tmp_path, monkeypatch, extractor=fake_sarvam(fail_with=500))
    assert doc.sample and doc.provider == "sample" and doc.fallback_reason.startswith("Sarvam failed")
    assert all(f.confidence is None for f in doc.fields.values())
    assert "(SAMPLE extraction: Sarvam unavailable; say so)" in documents.facts(svc, doc)
    assert "(sample extraction, not OCR)" in execute(svc, "propose_order_from_note", {}).summary
    no_key = scan(svc, tmp_path, monkeypatch, data=NOTE + b"2", extractor=False)
    assert no_key.sample


def test_upload_api_and_honest_health(client):
    bad = client.post("/api/documents", content=b"hello", headers={"Content-Type": "text/plain"})
    assert bad.status_code == 422
    up = client.post("/api/documents", content=NOTE, headers={"Content-Type": "image/jpeg", "X-Filename": "n.jpg"})
    assert up.status_code == 200 and not up.json()["reused"]
    doc_id = up.json()["document"]["id"]
    assert client.post("/api/documents", content=NOTE, headers={"Content-Type": "image/jpeg"}).json()["reused"]
    health = client.get("/api/health").json()["documents"]
    assert health["provider"] in ("sarvam_document_ai", "sample_extraction")
    assert client.get(f"/api/documents/{doc_id}").status_code == 200


def test_parse_sarvam_reads_confidence_and_regions():
    ext = parse_sarvam(sarvam_body(phone=(None, 0)))
    assert ext.fields["quantity"].value == 100 and ext.fields["quantity"].confidence == 0.99
    assert ext.fields["quantity"].region == [0.3, 0.4, 0.7, 0.6] and ext.fields["phone"].region is None


def test_time_parsing():
    assert [documents.parse_time(v) for v in ("9 AM", "9:30 pm", "17:00", "12 am", "shaam 6", "soon")] == \
           ["09:00", "21:30", "17:00", "00:00", "18:00", None]


def test_sarvam_http_error_is_an_extraction_error():
    with pytest.raises(ExtractionError):
        fake_sarvam(fail_with=401).extract(NOTE, "n.jpg", "image/jpeg")

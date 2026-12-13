"""Scanned order notes: upload -> processing -> needs_review -> approved -> imported | rejected.

Import goes through the same order service and pending-action confirmation as a spoken order, so a note
becomes an order only after the owner's yes. Document contents (image, fields) are never logged.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from ..business_data.base import BusinessDataError
from ..config import settings
from .extract import Extraction, ExtractionError, Field, SampleExtractor, SarvamExtractor

if TYPE_CHECKING:
    from ..deps import Services

log = logging.getLogger("ceevaa.documents")

LOW_CONFIDENCE = 0.85
REQUIRED = ("customer_name", "product_description", "quantity", "fulfilment_day")
MIMES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "application/pdf": ".pdf"}
MAX_BYTES = 10 * 1024 * 1024
LABELS = {"customer_name": "customer", "product_description": "product", "quantity": "quantity",
          "fulfilment_day": "day", "fulfilment_time": "time", "unit_price": "price", "phone": "phone",
          "notes": "notes"}


class Document(BaseModel):
    id: str
    filename: str
    mime: str
    status: str
    provider: str | None = None
    sample: bool = False
    fallback_reason: str | None = None
    fields: dict[str, Field] = {}
    error: str | None = None
    order_id: str | None = None
    created_at: datetime
    updated_at: datetime
    # Derived for the screen and the voice: the order this note would create and what still needs a check.
    order: dict[str, Any] = {}
    issues: list[dict[str, str]] = []
    duplicate_of: str | None = None


def upload_dir() -> Path:
    base = Path(settings.database_path).parent if settings.database_path != ":memory:" else Path("./data")
    path = base / "uploads"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _row(svc: "Services", doc_id: str):
    return svc.db.one("SELECT * FROM documents WHERE id = ?", (doc_id,))


def get(svc: "Services", doc_id: str) -> Document:
    row = _row(svc, doc_id.strip().upper())
    if row is None:
        raise BusinessDataError(f"No document {doc_id}")
    return _document(svc, row)


def latest(svc: "Services", statuses: tuple[str, ...] = ("needs_review", "approved")) -> Document | None:
    marks = ",".join("?" * len(statuses))
    row = svc.db.one(f"SELECT * FROM documents WHERE status IN ({marks}) ORDER BY created_at DESC, id DESC LIMIT 1",
                     statuses)
    return _document(svc, row) if row else None


def list_documents(svc: "Services") -> list[Document]:
    return [_document(svc, r) for r in svc.db.query("SELECT * FROM documents ORDER BY created_at DESC, id DESC")]


def _document(svc: "Services", row) -> Document:
    fields = {k: Field(**v) for k, v in json.loads(row["fields"] or "{}").items()}
    doc = Document(id=row["id"], filename=row["filename"], mime=row["mime"], status=row["status"],
                   provider=row["provider"], sample=bool(row["sample"]), fallback_reason=row["fallback_reason"],
                   fields=fields, error=row["error"], order_id=row["order_id"],
                   created_at=datetime.fromisoformat(row["created_at"]),
                   updated_at=datetime.fromisoformat(row["updated_at"]))
    if fields:
        doc.order, doc.issues = to_order(svc, fields)
        doc.duplicate_of = _duplicate(svc, doc)
    return doc


# ---- upload and extraction -------------------------------------------------------------------

def create(svc: "Services", data: bytes, filename: str, mime: str) -> tuple[Document, bool]:
    """Store an upload. The same file again reuses its record (returns reused=True), so it never imports twice."""
    mime = mime.split(";")[0].strip().lower()
    if mime not in MIMES:
        raise BusinessDataError("Upload a photo (JPEG, PNG, WebP) or a PDF of the order note")
    if not data:
        raise BusinessDataError("The file is empty")
    if len(data) > MAX_BYTES:
        raise BusinessDataError("The file is larger than 10 MB")
    digest = hashlib.sha256(data).hexdigest()
    existing = svc.db.one("SELECT id FROM documents WHERE sha256 = ?", (digest,))
    if existing:
        return get(svc, existing["id"]), True
    now = svc.clock.now()
    purge_old(svc, now)
    doc_id = f"DOC-{uuid.uuid4().hex[:8].upper()}"
    path = upload_dir() / f"{doc_id}{MIMES[mime]}"
    path.write_bytes(data)
    name = re.sub(r"[^\w.\- ]+", "", filename or "note")[:80] or "note"
    svc.db.execute(
        "INSERT INTO documents (id, sha256, filename, mime, path, status, created_at, updated_at) "
        "VALUES (?,?,?,?,?,'uploaded',?,?)", (doc_id, digest, name, mime, str(path), now.isoformat(), now.isoformat()))
    return get(svc, doc_id), False


def extractor():
    return SarvamExtractor(settings.sarvam_api_key, settings.sarvam_base_url) if settings.sarvam_configured else None


def process(svc: "Services", doc_id: str, primary=None) -> Document:
    """Run the extraction (blocking; the API runs it in a worker thread). Sarvam first; if it is not configured
    or fails, the labelled sample. A file we cannot read at all ends as `failed` and never imports."""
    row = _row(svc, doc_id)
    if row is None or row["status"] not in ("uploaded", "processing"):
        return get(svc, doc_id)
    _set(svc, doc_id, status="processing")
    primary = extractor() if primary is None else (primary or None)  # False: explicitly no OCR provider
    fallback_reason = None
    result: Extraction | None = None
    try:
        data = Path(row["path"]).read_bytes()
    except OSError:
        _set(svc, doc_id, status="failed", error="The uploaded file could not be read")
        return get(svc, doc_id)
    if primary is None:
        fallback_reason = "Sarvam is not configured (no SARVAM_API_KEY)"
    else:
        try:
            result = primary.extract(data, row["filename"], row["mime"])
        except ExtractionError as exc:
            fallback_reason = f"Sarvam failed: {exc}"
            log.warning("document %s: %s", doc_id, fallback_reason)  # the reason only, never the contents
    if result is None:
        result = SampleExtractor().extract(data, row["filename"], row["mime"])
    _set(svc, doc_id, status="needs_review", provider=result.provider, sample=int(result.sample),
         fallback_reason=fallback_reason, job_id=result.job_id, raw=json.dumps(result.raw),
         fields=json.dumps({k: v.model_dump() for k, v in result.fields.items()}))
    return get(svc, doc_id)


def _set(svc: "Services", doc_id: str, **values: Any) -> None:
    values["updated_at"] = svc.clock.now().isoformat()
    cols = ", ".join(f"{k} = ?" for k in values)
    svc.db.execute(f"UPDATE documents SET {cols} WHERE id = ?", (*values.values(), doc_id))


def purge_old(svc: "Services", now: datetime) -> None:
    """Delete stored files older than DOCUMENT_RETENTION_DAYS (the record and its fields stay)."""
    cutoff = (now - timedelta(days=settings.document_retention_days)).isoformat()
    for row in svc.db.query("SELECT id, path FROM documents WHERE created_at < ? AND path != ''", (cutoff,)):
        Path(row["path"]).unlink(missing_ok=True)
        svc.db.execute("UPDATE documents SET path = '' WHERE id = ?", (row["id"],))


# ---- what the note says, as an order -------------------------------------------------------

def parse_time(value: Any) -> str | None:
    """'9 AM' / '9:30 pm' / '17:00' / 'subah 9' -> 'HH:MM'; None if unreadable."""
    if value in (None, ""):
        return None
    text = str(value).strip().lower().replace(".", "")
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text)
    if not m:
        return None
    hour, minute, half = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if half == "pm" and hour < 12 or re.search(r"shaam|evening|raat|night", text) and hour < 12:
        hour += 12
    if half == "am" and hour == 12:
        hour = 0
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else None


def _candidates(svc: "Services", value: Any) -> list[Any]:
    """Products a note's wording can mean. An exact id, alias or full name is one product; a bare word
    ("cupcakes") is every product whose name has it, so two kinds of cupcake are never guessed between."""
    if not value:
        return []
    text = str(value).strip().lower()
    plain = lambda name: re.sub(r"\s*\(.*?\)", "", name).strip().lower()  # noqa: E731
    products = svc.repo.list_products()
    exact = svc.repo.get_product(text)  # an id, as the voice model passes after the owner picked one
    if exact:
        return [exact]
    for key in (text, text.rstrip("s"), re.sub(r"[^a-z ]", "", text).strip()):
        alias = svc.repo.resolve_alias("product", key)
        named = [p for p in products if plain(p.name) in (key, key.rstrip("s")) or p.id == alias]
        if named:
            return named[:1]
    word = re.sub(r"[^a-z ]", "", text).strip().rstrip("s")
    found = [p for p in products if word and (word in plain(p.name) or p.id.split("_")[0] == word)]
    if not found:  # "vanilla cupcakes" -> a product whose id or name appears in the text
        found = [p for p in products if p.id.split("_")[0] in text or plain(p.name) in text]
    return found


def offered_products(svc: "Services", doc: Any) -> list[Any]:
    """The products the note's own wording can mean, while that field is still unreviewed ("cupcakes" ->
    chocolate or vanilla cupcake). Empty once the owner has settled it, or when the wording names none."""
    field = doc.fields.get("product_description")
    if field is None or field.reviewed or not field.value:
        return []
    return _candidates(svc, field.value)


def _product_id(svc: "Services", value: Any) -> str | None:
    found = _candidates(svc, value)
    return found[0].id if len(found) == 1 else None


def _day(svc: "Services", value: Any) -> date | None:
    from ..agent.tools import parse_day  # agent.tools imports this module's callers lazily too

    if not value:
        return None
    try:
        return parse_day(svc, str(value))
    except BusinessDataError:
        return None


def to_order(svc: "Services", fields: dict[str, Field]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    value = {k: f.value for k, f in fields.items()}
    product_id = _product_id(svc, value.get("product_description"))
    day = _day(svc, value.get("fulfilment_day"))
    quantity = value.get("quantity")
    try:
        quantity = int(quantity) if quantity not in (None, "") else None
    except (TypeError, ValueError):
        quantity = None
    order = {"customer": value.get("customer_name"), "product_id": product_id, "quantity": quantity,
             "fulfilment_date": day.isoformat() if day else None,
             "fulfilment_time": parse_time(value.get("fulfilment_time")),
             "unit_price": value.get("unit_price"), "notes": value.get("notes")}
    issues = []
    for name in REQUIRED:
        if value.get(name) in (None, ""):
            issues.append({"field": name, "reason": "missing"})
    for name, f in fields.items():
        if f.value not in (None, "") and not f.reviewed and f.confidence is not None and f.confidence < LOW_CONFIDENCE:
            issues.append({"field": name, "reason": f"low confidence ({f.confidence:.0%})"})
    if value.get("product_description") and product_id is None:
        options = _candidates(svc, value.get("product_description"))
        reason = ("which one: " + " or ".join(
            f"{re.sub(r'\s*\(.*?\)', '', o.name).lower()}" + (f" (₹{o.price:g})" if o.price is not None else "")
            for o in options) + "?") if len(options) > 1 else "not a product we make"
        issues.append({"field": "product_description", "reason": reason})
    if value.get("quantity") not in (None, "") and (quantity is None or quantity <= 0):
        issues.append({"field": "quantity", "reason": "not a number"})
    if value.get("fulfilment_day") and day is None:
        issues.append({"field": "fulfilment_day", "reason": "date not readable"})
    elif day is not None and day < svc.clock.today():
        issues.append({"field": "fulfilment_day", "reason": "date is in the past"})
    if value.get("fulfilment_time") and order["fulfilment_time"] is None:
        issues.append({"field": "fulfilment_time", "reason": "time not readable"})
    return order, issues


def _duplicate(svc: "Services", doc: Document) -> str | None:
    """An existing confirmed order with the same customer, product, quantity and day (a re-photographed note)."""
    o = doc.order
    if doc.order_id or not (o.get("customer") and o.get("product_id") and o.get("quantity") and o.get("fulfilment_date")):
        return None
    known = svc.repo.find_customer(str(o["customer"]))
    for line in svc.repo.list_orders(fulfilment_date=date.fromisoformat(o["fulfilment_date"]), status="confirmed"):
        if line.product_id == o["product_id"] and line.quantity == o["quantity"] and (
                (known and line.customer_id == known.id) or line.customer.lower() == str(o["customer"]).lower()):
            return line.id
    return None


# ---- the owner's review and the import ------------------------------------------------------

FIELD_ALIASES = {"customer": "customer_name", "product": "product_description", "product_id": "product_description",
                 "day": "fulfilment_day", "date": "fulfilment_day", "fulfilment_date": "fulfilment_day",
                 "time": "fulfilment_time", "price": "unit_price"}


def review(svc: "Services", doc_id: str, changes: dict[str, Any]) -> Document:
    """The owner corrects or confirms fields (screen or voice). A field set here is marked reviewed."""
    doc = get(svc, doc_id)
    if doc.status == "imported":
        raise BusinessDataError(f"{doc.id} is already imported as order {doc.order_id}; change that order instead")
    if doc.status in ("rejected", "failed", "uploaded", "processing"):
        raise BusinessDataError(f"{doc.id} is {doc.status}; it cannot be reviewed")
    fields = dict(doc.fields)
    for key, value in changes.items():
        name = FIELD_ALIASES.get(key, key)
        if name not in LABELS:
            raise BusinessDataError(f"Unknown field '{key}'")
        old = fields.get(name) or Field()
        fields[name] = Field(value=value, confidence=1.0, region=old.region, reviewed=True)
    _set(svc, doc.id, fields=json.dumps({k: v.model_dump() for k, v in fields.items()}))
    return get(svc, doc.id)


def reject(svc: "Services", doc_id: str) -> Document:
    doc = get(svc, doc_id)
    if doc.status == "imported":
        raise BusinessDataError(f"{doc.id} is already imported as order {doc.order_id}")
    _set(svc, doc.id, status="rejected")
    return get(svc, doc.id)


def propose_import(svc: "Services", doc_id: str) -> tuple[Document, dict[str, Any] | None]:
    """Returns (document, order payload to propose) — or (document, None) when it was already imported, so a
    second import never creates a second order. Raises while any field still needs the owner's check."""
    from ..domain import orders as orders_service

    doc = get(svc, doc_id)
    if doc.status == "imported":
        return doc, None
    if doc.status not in ("needs_review", "approved"):
        raise BusinessDataError(f"{doc.id} is {doc.status}; it cannot be imported")
    if doc.issues:
        raise BusinessDataError("Check these first: " + "; ".join(
            f"{LABELS.get(i['field'], i['field'])}: {i['reason']}" for i in doc.issues))
    o = doc.order
    payload = orders_service.propose_create(
        svc.repo, svc.clock.today(), str(o["customer"]), o["product_id"], int(o["quantity"]),
        date.fromisoformat(o["fulfilment_date"]), o["fulfilment_time"], channel="document", notes=o.get("notes"),
        source_document_id=doc.id)
    _set(svc, doc.id, status="approved")
    return get(svc, doc.id), payload


def mark_imported(svc: "Services", doc_id: str, order_id: str) -> None:
    if _row(svc, doc_id):
        _set(svc, doc_id, status="imported", order_id=order_id)


def facts(svc: "Services", doc: Document) -> str:
    """What the voice reads back: the note as an order, and anything the owner must check. English facts."""
    from ..agent.format import counted, day_name, due_phrase

    o = doc.order
    parts = [f"Scanned note {doc.id}" + (" (SAMPLE extraction: Sarvam unavailable; say so)" if doc.sample else "")]
    if o.get("customer"):
        parts.append(f"customer {o['customer']}")
    if o.get("product_id") and o.get("quantity"):
        parts.append(f"order {counted(svc.repo, o['product_id'], int(o['quantity']))}")
    if o.get("fulfilment_date"):
        parts.append(f"due {due_phrase(date.fromisoformat(o['fulfilment_date']), o.get('fulfilment_time'), svc.clock.today())}")
    text = ", ".join(parts) + "."
    if doc.issues:
        text += " CHECK with the owner: " + "; ".join(
            f"{LABELS.get(i['field'], i['field'])} ({i['reason']}, read as {doc.fields.get(i['field'], Field()).value!r})"
            for i in doc.issues) + "."
    if doc.duplicate_of:
        text += f" This looks like a duplicate of order {doc.duplicate_of}: ask if it is a repeat."
    if doc.status == "imported":
        text += f" Already imported as order {doc.order_id}."
    return text

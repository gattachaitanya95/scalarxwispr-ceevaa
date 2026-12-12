"""Extractors: Sarvam Document AI (real OCR), or a labelled sample when Sarvam is unavailable.

The sample is never presented as OCR: every result carries `provider` and `sample`, and the UI and voice say
"sample extraction" whenever `sample` is true.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable

import httpx
from pydantic import BaseModel

ORDER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "customer_name": {"type": "string", "description": "Name of the customer or organisation placing the order"},
        "phone": {"type": "string", "description": "Customer phone number, if written"},
        "product_description": {"type": "string", "description": "The product ordered as written, e.g. 'cupcakes'"},
        "quantity": {"type": "integer", "description": "Number of units ordered"},
        "fulfilment_day": {"type": "string",
                           "description": "Requested delivery or pickup day or date as written, e.g. 'Wednesday'"},
        "fulfilment_time": {"type": "string", "description": "Requested delivery or pickup time as written, e.g. '9 AM'"},
        "unit_price": {"type": "number", "description": "Price per unit in rupees, without the currency symbol"},
        "notes": {"type": "string", "description": "Any other instructions written on the note"},
    },
}
FIELDS = tuple(ORDER_SCHEMA["properties"])
TERMINAL = {"completed", "partially_completed", "failed", "rejected"}


class Field(BaseModel):
    value: Any = None
    confidence: float | None = None  # None: not measured (sample) ; 1.0 after the owner sets it
    region: list[float] | None = None  # normalised [x0, y0, x1, y1] on the page, for highlighting
    reviewed: bool = False


class Extraction(BaseModel):
    provider: str  # sarvam_document_ai | sample
    sample: bool
    job_id: str | None = None
    fields: dict[str, Field]
    raw: dict[str, Any] = {}


class ExtractionError(RuntimeError):
    pass


class SarvamExtractor:
    """Raw HTTP against Sarvam Document AI (M0 spike): submit, poll status (429 Retry-After, 409 retry), results."""

    name = "sarvam_document_ai"

    def __init__(self, api_key: str, base_url: str = "https://api.sarvam.ai",
                 transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep,
                 timeout_s: float = 90):
        self.api_key, self.base_url, self.transport, self.sleep, self.timeout_s = (
            api_key, base_url, transport, sleep, timeout_s)

    def extract(self, data: bytes, filename: str, mime: str) -> Extraction:
        headers = {"api-subscription-key": self.api_key}
        start = time.monotonic()
        try:
            timeout = httpx.Timeout(60, write=180)  # a large photo is slow to upload; status calls stay quick
            with httpx.Client(base_url=self.base_url, headers=headers, timeout=timeout, transport=self.transport) as client:
                submit = self._with_retry(lambda: client.post(
                    "/doc-ai/v1/job/extract", headers={"Idempotency-Key": str(uuid.uuid4())},
                    files={"file": (filename, data, mime)},
                    data={"schema": json.dumps(ORDER_SCHEMA), "language": "en-IN", "output_format": "json",
                          "mode": "basic"}))
                job_id = submit.json()["job_id"]
                while True:
                    status = self._with_retry(lambda: client.get(f"/doc-ai/v1/job/{job_id}/status")).json()
                    if status.get("status") in TERMINAL:
                        break
                    if time.monotonic() - start > self.timeout_s:
                        raise ExtractionError("Sarvam took too long")
                    self.sleep(2)
                if status.get("status") not in ("completed", "partially_completed"):
                    raise ExtractionError(f"Sarvam job {status.get('status')}")
                body = self._with_retry(lambda: client.get(f"/doc-ai/v1/job/{job_id}/results")).json()
        except ExtractionError:
            raise
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ExtractionError(f"Sarvam unavailable ({type(exc).__name__})") from exc
        return parse_sarvam(body, job_id)

    def _with_retry(self, call: Callable[[], httpx.Response]) -> httpx.Response:
        for attempt in range(5):
            response = call()
            if response.status_code in (409, 429, 503) and attempt < 4:
                self.sleep(float(response.headers.get("Retry-After", 2 * (attempt + 1))))
                continue
            if response.status_code >= 300:
                raise ExtractionError(f"Sarvam HTTP {response.status_code}")
            return response
        raise ExtractionError("Sarvam kept refusing")


def parse_sarvam(body: dict[str, Any], job_id: str | None = None) -> Extraction:
    result, notes = body.get("result") or {}, body.get("annotations") or {}
    fields = {}
    for name in FIELDS:
        ann = notes.get(name) if isinstance(notes.get(name), dict) else {}
        sources = ann.get("sources") or []
        fields[name] = Field(value=result.get(name), confidence=ann.get("confidence"),
                             region=(sources[0].get("region_norm") if sources else None))
    return Extraction(provider=SarvamExtractor.name, sample=False, job_id=job_id or body.get("job_id"), fields=fields,
                      raw=body)


class SampleExtractor:
    """What the real Sunrise School note contains (M0 spike result), returned only when Sarvam is unavailable.
    Confidence is not measured, so nothing here claims OCR ran."""

    name = "sample"
    VALUES = {"customer_name": "Sunrise School", "phone": None, "product_description": "cupcakes", "quantity": 100,
              "fulfilment_day": "Wednesday", "fulfilment_time": "9 AM", "unit_price": 80, "notes": None}

    def extract(self, data: bytes, filename: str, mime: str) -> Extraction:
        return Extraction(provider=self.name, sample=True, fields={k: Field(value=v) for k, v in self.VALUES.items()})

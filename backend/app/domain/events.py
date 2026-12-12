"""Typed business events, recorded and queued only after the change they describe has committed."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from ..business_data.base import BusinessRepository

EventType = Literal[
    "order.created", "order.updated", "order.cancelled", "inventory.consumed", "purchase.ordered",
    "purchase.received", "invoice.drafted",
]


class BusinessEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: f"EVT-{uuid.uuid4().hex[:12]}")
    type: EventType
    occurred_at: datetime
    cause: str  # what produced it, e.g. the pending action id
    order_ids: list[str] = Field(default_factory=list)
    product_ids: list[str] = Field(default_factory=list)
    ingredient_ids: list[str] = Field(default_factory=list)
    purchase_ids: list[str] = Field(default_factory=list)
    invoice_ids: list[str] = Field(default_factory=list)
    dates: list[date] = Field(default_factory=list)  # fulfilment dates whose demand changed


class Outbox:
    """Events waiting to be pushed to browsers and voice sessions (drained by the API after a write)."""

    def __init__(self) -> None:
        self._events: list[BusinessEvent] = []

    def add(self, event: BusinessEvent) -> None:
        self._events.append(event)

    def drain(self) -> list[BusinessEvent]:
        events, self._events = self._events, []
        return events


def record(repo: "BusinessRepository", outbox: Outbox, event: BusinessEvent) -> BusinessEvent:
    """Call AFTER the change committed. Stored once per event id, then queued for publishing."""
    if repo.record_event(event.event_id, event.type, event.occurred_at, json.dumps(event.model_dump(mode="json"))):
        outbox.add(event)
    return event

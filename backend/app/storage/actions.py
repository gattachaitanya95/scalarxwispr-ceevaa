"""Pending actions: every state-changing request is proposed, read back, then confirmed.

The pending action ID doubles as the idempotency key of the resulting write, so a
repeated confirmation, a transport retry or a reconnect can never apply it twice.
Expiry uses real wall-clock time (it is a conversational window, not business time).
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel

from .db import Database

DEFAULT_TTL = timedelta(minutes=5)

# The conversation the current request belongs to (set by the chat endpoint for the turn).
current_conversation: ContextVar[str | None] = ContextVar("current_conversation", default=None)
# The owner turn a proposal answers. Proposals from the same turn ("1.2 kg butter and 30 eggs used") stay
# open together; a proposal from a later turn supersedes them. Unset (direct API calls) = supersede all.
current_turn: ContextVar[str | None] = ContextVar("current_turn", default=None)


def wall_now() -> datetime:
    return datetime.now(timezone.utc)


class PendingAction(BaseModel):
    id: str
    kind: str  # consume_inventory | record_receipt
    payload: dict
    readback: str
    status: str  # pending | committed | cancelled | expired
    created_at: datetime
    expires_at: datetime
    resolved_at: datetime | None = None
    result: dict | None = None
    conversation_id: str | None = None


def _row(row) -> PendingAction:
    values = dict(row)
    values["payload"] = json.loads(values["payload"])
    values["result"] = json.loads(values["result"]) if values["result"] else None
    return PendingAction(**values)


class PendingActions:
    def __init__(self, db: Database, clock: Callable[[], datetime] = wall_now, ttl: timedelta = DEFAULT_TTL):
        self.db = db
        self.clock = clock
        self.ttl = ttl

    def propose(self, kind: str, payload: dict, readback: str) -> PendingAction:
        now = self.clock()
        action_id = f"ACT-{uuid.uuid4().hex[:10]}"
        turn = current_turn.get()
        # A new proposal supersedes unconfirmed ones from EARLIER turns, so a stray "yes" can't confirm stale
        # actions; proposals made for the same owner sentence stay open together.
        self.db.execute(
            "UPDATE pending_actions SET status = 'cancelled', resolved_at = ? "
            "WHERE status = 'pending' AND (? IS NULL OR turn_id IS NULL OR turn_id != ?)",
            (now.isoformat(), turn, turn),
        )
        self.db.execute(
            "INSERT INTO pending_actions (id, kind, payload, readback, status, created_at, expires_at, conversation_id, "
            "turn_id) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?)",
            (action_id, kind, json.dumps(payload), readback, now.isoformat(), (now + self.ttl).isoformat(),
             current_conversation.get(), turn),
        )
        return self.get(action_id)  # type: ignore[return-value]

    def get(self, action_id: str) -> PendingAction | None:
        row = self.db.one("SELECT * FROM pending_actions WHERE id = ?", (action_id,))
        if row is None:
            return None
        action = _row(row)
        if action.status == "pending" and self.clock() > action.expires_at:
            self._resolve(action.id, "expired")
            action.status = "expired"
        return action

    def latest_pending(self, conversation_id: str | None = None) -> PendingAction | None:
        """Most recent open proposal; scoped to a conversation when one is given."""
        if conversation_id:
            row = self.db.one(
                "SELECT id FROM pending_actions WHERE status = 'pending' AND conversation_id = ? "
                "ORDER BY created_at DESC LIMIT 1",
                (conversation_id,),
            )
        else:
            row = self.db.one(
                "SELECT id FROM pending_actions WHERE status = 'pending' ORDER BY created_at DESC LIMIT 1"
            )
        if row is None:
            return None
        action = self.get(row["id"])
        return action if action and action.status == "pending" else None

    def list_pending(self) -> list[PendingAction]:
        rows = self.db.query("SELECT id FROM pending_actions WHERE status = 'pending' ORDER BY created_at")
        actions = [self.get(r["id"]) for r in rows]
        return [a for a in actions if a and a.status == "pending"]

    def mark_committed(self, action_id: str, result: dict) -> None:
        self._resolve(action_id, "committed", result)

    def expire_all(self) -> int:
        """Called when a new conversation starts: no earlier proposal can be confirmed from it."""
        cur = self.db.execute(
            "UPDATE pending_actions SET status = 'expired', resolved_at = ? WHERE status = 'pending'",
            (self.clock().isoformat(),),
        )
        return cur.rowcount

    def expire_conversation(self, conversation_id: str) -> int:
        """A voice session dropped (network, closed tab): its open proposals can no longer be confirmed, so a
        later "haan" in a new session never commits something the owner did not hear read back."""
        cur = self.db.execute(
            "UPDATE pending_actions SET status = 'expired', resolved_at = ? WHERE status = 'pending' "
            "AND conversation_id = ?", (self.clock().isoformat(), conversation_id))
        return cur.rowcount

    def cancel(self, action_id: str) -> bool:
        cur = self.db.execute(
            "UPDATE pending_actions SET status = 'cancelled', resolved_at = ? WHERE id = ? AND status = 'pending'",
            (self.clock().isoformat(), action_id),
        )
        return cur.rowcount > 0

    def _resolve(self, action_id: str, status: str, result: dict | None = None) -> None:
        self.db.execute(
            "UPDATE pending_actions SET status = ?, resolved_at = ?, result = ? WHERE id = ?",
            (status, self.clock().isoformat(), json.dumps(result) if result is not None else None, action_id),
        )

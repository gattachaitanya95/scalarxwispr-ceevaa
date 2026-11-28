"""Assistant state stores: demo clock, monitoring commitments, alerts, conversation log."""
from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel

from .db import Database

IST = timezone(timedelta(hours=5, minutes=30))


def real_now() -> datetime:
    """Current wall-clock time in India (the demo business's time zone)."""
    return datetime.now(IST)


class DemoClock:
    """Business time = real IST time + a developer offset.

    The demo runs on today's real date; the offset only exists so a presenter can
    jump ahead (e.g. past a supplier deadline) without waiting. It never goes backwards.
    `now_fn` is injectable so tests can pin "today".
    """

    KEY = "clock_offset_seconds"

    def __init__(self, db: Database, now_fn: Callable[[], datetime] = real_now):
        self.db = db
        self.now_fn = now_fn

    def offset(self) -> timedelta:
        row = self.db.one("SELECT value FROM meta WHERE key = ?", (self.KEY,))
        return timedelta(seconds=float(row["value"])) if row else timedelta(0)

    def now(self) -> datetime:
        return (self.now_fn() + self.offset()).astimezone(IST).replace(microsecond=0)

    def today(self):
        return self.now().date()

    def real_today(self):
        return self.now_fn().astimezone(IST).date()

    def set(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            value = value.replace(tzinfo=IST)
        current = self.now()
        if value < current:
            raise ValueError("The demo clock can only move forward")
        offset = self.offset() + (value - current)
        self.db.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (self.KEY, str(offset.total_seconds()))
        )
        return self.now()

    def advance(self, minutes: int) -> datetime:
        if minutes <= 0:
            raise ValueError("The demo clock can only move forward")
        return self.set(self.now() + timedelta(minutes=minutes))

    def reset(self) -> None:
        self.db.execute("DELETE FROM meta WHERE key = ?", (self.KEY,))


# ---- commitments ------------------------------------------------------------------
class Commitment(BaseModel):
    id: str
    kind: str
    purchase_id: str
    supplier_name: str
    ingredient_id: str
    deadline: datetime
    check_condition: str
    note: str | None
    status: str  # active | satisfied | alerted | cancelled
    created_at: datetime
    resolved_at: datetime | None


class Commitments:
    def __init__(self, db: Database):
        self.db = db

    def create_purchase_watch(
        self, purchase_id: str, supplier_name: str, ingredient_id: str,
        deadline: datetime, note: str | None, now: datetime,
    ) -> tuple[Commitment, bool]:
        """One active watch per purchase. Returns (commitment, created)."""
        existing = self.db.one(
            "SELECT * FROM commitments WHERE purchase_id = ? AND status = 'active'", (purchase_id,)
        )
        if existing:
            return Commitment(**dict(existing)), False
        cid = f"CMT-{uuid.uuid4().hex[:8]}"
        self.db.execute(
            "INSERT INTO commitments (id, kind, purchase_id, supplier_name, ingredient_id, deadline, "
            "check_condition, note, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)",
            (cid, "purchase_receipt", purchase_id, supplier_name, ingredient_id, deadline.isoformat(),
             "full receipt recorded before deadline", note, now.isoformat()),
        )
        return self.get(cid), True  # type: ignore[return-value]

    def get(self, cid: str) -> Commitment | None:
        row = self.db.one("SELECT * FROM commitments WHERE id = ?", (cid,))
        return Commitment(**dict(row)) if row else None

    def list(self, status: str | None = None) -> list[Commitment]:
        if status:
            rows = self.db.query("SELECT * FROM commitments WHERE status = ? ORDER BY deadline", (status,))
        else:
            rows = self.db.query("SELECT * FROM commitments ORDER BY deadline")
        return [Commitment(**dict(r)) for r in rows]

    def resolve(self, cid: str, status: str, at: datetime) -> None:
        self.db.execute(
            "UPDATE commitments SET status = ?, resolved_at = ? WHERE id = ?", (status, at.isoformat(), cid)
        )


# ---- alerts ---------------------------------------------------------------------------
class Alert(BaseModel):
    id: int
    alert_key: str
    commitment_id: str | None
    severity: str
    title: str
    message: str
    data: dict
    created_at: datetime
    read_at: datetime | None


def _alert(row) -> Alert:
    values = dict(row)
    values["data"] = json.loads(values["data"])
    return Alert(**values)


class Alerts:
    def __init__(self, db: Database):
        self.db = db

    def create_once(
        self, alert_key: str, commitment_id: str | None, severity: str,
        title: str, message: str, data: dict, at: datetime,
    ) -> Alert | None:
        """Insert an alert unless one with the same key exists. Returns the new alert or None."""
        cur = self.db.execute(
            "INSERT OR IGNORE INTO alerts (alert_key, commitment_id, severity, title, message, data, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (alert_key, commitment_id, severity, title, message, json.dumps(data), at.isoformat()),
        )
        if cur.rowcount == 0:
            return None
        return _alert(self.db.one("SELECT * FROM alerts WHERE id = ?", (cur.lastrowid,)))

    def list(self, unread_only: bool = False) -> list[Alert]:
        sql = "SELECT * FROM alerts" + (" WHERE read_at IS NULL" if unread_only else "") + " ORDER BY id DESC"
        return [_alert(r) for r in self.db.query(sql)]

    def mark_read(self, alert_id: int, at: datetime) -> bool:
        cur = self.db.execute(
            "UPDATE alerts SET read_at = ? WHERE id = ? AND read_at IS NULL", (at.isoformat(), alert_id)
        )
        return cur.rowcount > 0


# ---- conversation log -------------------------------------------------------------------
class Messages:
    def __init__(self, db: Database):
        self.db = db

    def add(
        self, session_id: str, speaker: str, text: str, channel: str, at: datetime,
        language: str | None = None, source_refs: list[str] | None = None,
    ) -> None:
        self.db.execute(
            "INSERT INTO messages (session_id, speaker, text, language, channel, created_at, source_refs) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (session_id, speaker, text, language, channel, at.isoformat(), json.dumps(source_refs or [])),
        )

    def recent(self, limit: int = 50) -> list[dict]:
        rows = self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in reversed(rows):
            item = dict(r)
            item["source_refs"] = json.loads(item["source_refs"])
            out.append(item)
        return out

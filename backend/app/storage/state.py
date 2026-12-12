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
    """Business time, which every business rule uses. Never goes backwards (except on reset).

    Simulated mode (`start_at` given, the default in the app): business time starts at `start_at`
    (Tue 8 Dec 2026 08:00 IST) when the demo is reset and ticks with real time from there.
    Real mode (`start_at` None): business time is real IST time.
    In both modes a developer offset lets a presenter jump ahead (e.g. past a supplier deadline).
    `now_fn` is real wall-clock time and is injectable so tests can pin it; conversation timestamps
    use it directly, so a time jump never splits a conversation.
    """

    KEY = "clock_offset_seconds"
    ANCHOR_KEY = "clock_sim_anchor"  # real time at which simulated time equalled start_at

    def __init__(self, db: Database, now_fn: Callable[[], datetime] = real_now, start_at: datetime | None = None):
        self.db = db
        self.now_fn = now_fn
        self.start_at = start_at.astimezone(IST) if start_at else None

    @property
    def simulated(self) -> bool:
        return self.start_at is not None

    def offset(self) -> timedelta:
        row = self.db.one("SELECT value FROM meta WHERE key = ?", (self.KEY,))
        return timedelta(seconds=float(row["value"])) if row else timedelta(0)

    def _anchor(self) -> datetime:
        row = self.db.one("SELECT value FROM meta WHERE key = ?", (self.ANCHOR_KEY,))
        if row:
            return datetime.fromisoformat(row["value"])
        anchor = self.now_fn()
        self.db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (self.ANCHOR_KEY, anchor.isoformat()))
        return anchor

    def base_now(self) -> datetime:
        """Business time before any developer jump."""
        if self.start_at is None:
            return self.now_fn()
        return self.start_at + (self.now_fn() - self._anchor())

    def now(self) -> datetime:
        return (self.base_now() + self.offset()).astimezone(IST).replace(microsecond=0)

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
        """Back to the start: no jump, and simulated time restarts at `start_at`."""
        self.db.execute("DELETE FROM meta WHERE key IN (?, ?)", (self.KEY, self.ANCHOR_KEY))

    def label(self) -> str:
        now = self.now()
        prefix = "Simulated" if self.simulated else ("Jumped ahead" if self.offset().total_seconds() > 0 else "Today")
        return f"{prefix} · {now.strftime('%a')} {now.day} {now.strftime('%b %Y')}"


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
        deadline: datetime, note: str | None, now: datetime, move: bool = False,
    ) -> tuple[Commitment, bool]:
        """One active watch per purchase. Returns (commitment, created). move=True gives an existing watch
        the new deadline (the owner named a time) instead of keeping the old one."""
        existing = self.db.one(
            "SELECT * FROM commitments WHERE purchase_id = ? AND status = 'active'", (purchase_id,)
        )
        if existing:
            if move and existing["deadline"] != deadline.isoformat():
                self.db.execute("UPDATE commitments SET deadline = ?, note = COALESCE(?, note) WHERE id = ?",
                                (deadline.isoformat(), note, existing["id"]))
                return self.get(existing["id"]), False  # type: ignore[return-value]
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

    def get(self, alert_id: int) -> Alert | None:
        row = self.db.one("SELECT * FROM alerts WHERE id = ?", (alert_id,))
        return _alert(row) if row else None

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
        language: str | None = None, source_refs: list[str] | None = None, evidence: list[dict] | None = None,
    ) -> int:
        """evidence: the tool calls behind an assistant reply (tool, args, the engine's facts, sources)."""
        cur = self.db.execute(
            "INSERT INTO messages (session_id, speaker, text, language, channel, created_at, source_refs, evidence) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, speaker, text, language, channel, at.isoformat(), json.dumps(source_refs or []),
             json.dumps(evidence or [])),
        )
        return cur.lastrowid

    def update_text(self, message_id: int, text: str) -> None:
        self.db.execute("UPDATE messages SET text = ? WHERE id = ?", (text, message_id))

    def recent(self, limit: int = 50) -> list[dict]:
        rows = self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,))
        out = []
        for r in reversed(rows):
            item = dict(r)
            item["source_refs"] = json.loads(item["source_refs"])
            out.append(item)
        return out


# ---- conversations -------------------------------------------------------------------------
IDLE_LIMIT = timedelta(minutes=30)
TITLE_MAX = 48


class Conversation(BaseModel):
    id: str
    started_at: datetime
    last_activity_at: datetime
    title: str | None
    awaiting: dict | None = None
    message_count: int = 0


def _conversation(row) -> Conversation:
    values = dict(row)
    awaiting = values.pop("awaiting_json", None)
    values["awaiting"] = json.loads(awaiting) if awaiting else None
    return Conversation(**values)


def make_title(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= TITLE_MAX else text[: TITLE_MAX - 1].rstrip() + "…"


class Conversations:
    """Separate transcripts; business data stays shared. Timestamps are real wall-clock time
    (a developer time jump must not split a conversation)."""

    def __init__(self, db: Database):
        self.db = db

    def create(self, now: datetime) -> Conversation:
        cid = f"CNV-{uuid.uuid4().hex[:10]}"
        self.db.execute(
            "INSERT INTO conversations (id, started_at, last_activity_at) VALUES (?, ?, ?)",
            (cid, now.isoformat(), now.isoformat()),
        )
        return self.get(cid)  # type: ignore[return-value]

    def get(self, cid: str) -> Conversation | None:
        row = self.db.one(
            "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id = c.id) AS message_count "
            "FROM conversations c WHERE c.id = ?",
            (cid,),
        )
        return _conversation(row) if row else None

    def list(self, limit: int = 50) -> list[Conversation]:
        rows = self.db.query(
            "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id = c.id) AS message_count "
            "FROM conversations c ORDER BY c.last_activity_at DESC LIMIT ?",
            (limit,),
        )
        return [_conversation(r) for r in rows]

    def touch(self, cid: str, now: datetime, first_text: str | None = None) -> None:
        self.db.execute("UPDATE conversations SET last_activity_at = ? WHERE id = ?", (now.isoformat(), cid))
        if first_text:
            self.db.execute(
                "UPDATE conversations SET title = ? WHERE id = ? AND title IS NULL", (make_title(first_text), cid)
            )

    def retitle(self, cid: str, old_text: str, new_text: str) -> None:
        """Replace an auto-title made from `old_text` (e.g. a Devanagari caption later romanized)."""
        self.db.execute(
            "UPDATE conversations SET title = ? WHERE id = ? AND title = ?",
            (make_title(new_text), cid, make_title(old_text)),
        )

    def set_awaiting(self, cid: str, awaiting: dict | None) -> None:
        self.db.execute(
            "UPDATE conversations SET awaiting_json = ? WHERE id = ?",
            (json.dumps(awaiting) if awaiting else None, cid),
        )

    def latest_active(self, now: datetime, within: timedelta = IDLE_LIMIT) -> Conversation | None:
        row = self.db.one("SELECT id FROM conversations ORDER BY last_activity_at DESC LIMIT 1")
        if row is None:
            return None
        conv = self.get(row["id"])
        if conv and now - conv.last_activity_at <= within and conv.last_activity_at.date() == now.date():
            return conv
        return None

    def messages(self, cid: str) -> list[dict]:
        rows = self.db.query("SELECT * FROM messages WHERE session_id = ? ORDER BY id", (cid,))
        out = []
        for r in rows:
            item = dict(r)
            item["source_refs"] = json.loads(item["source_refs"])
            item["evidence"] = json.loads(item.get("evidence") or "[]")
            out.append(item)
        return out

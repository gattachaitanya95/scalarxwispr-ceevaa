"""Process-wide services container.

Created lazily on first use (never at import time) so the app starts without
credentials and tests can install their own in-memory instance.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from .domain.events import Outbox
from .business_data.base import BusinessRepository
from .business_data.local_sqlite import LocalSqliteRepository
from .config import settings
from .monitoring.publisher import EventHub
from .storage.actions import PendingActions
from .storage.db import ASSISTANT_TABLES, Database
from .storage.seed import anchor_date, ensure_seeded, load_seed
from .storage.state import Alerts, Commitments, Conversation, Conversations, DemoClock, Messages, real_now


@dataclass
class Services:
    db: Database
    repo: BusinessRepository
    clock: DemoClock
    actions: PendingActions
    commitments: Commitments
    alerts: Alerts
    messages: Messages
    conversations: Conversations
    hub: EventHub = field(default_factory=EventHub)
    outbox: Outbox = field(default_factory=Outbox)  # business events committed but not yet pushed
    # The latest supplier message Ceevaa drafted for the owner to send themselves (shown on screen).
    supplier_draft: dict | None = None

    def resolve_conversation(self, requested_id: str | None) -> tuple[Conversation, bool]:
        """Continue the requested conversation (even an old one: that's resume) or start a new one.

        Starting a new conversation expires every open proposal, so a "haan" here can never
        confirm a change that was proposed in a different conversation.
        """
        if requested_id:
            existing = self.conversations.get(requested_id)
            if existing:
                return existing, False
        self.actions.expire_all()
        return self.conversations.create(self.clock.now_fn()), True

    def reset_demo(self) -> None:
        """Restore the seed fixture at the clock's start and clear assistant state (sandbox reset)."""
        self.clock.reset()
        self.supplier_draft = None
        load_seed(self.db, self.clock.now())
        with self.db.transaction() as conn:
            for table in ASSISTANT_TABLES:
                conn.execute(f"DELETE FROM {table}")

    def ensure_current_day(self) -> bool:
        """Real-date mode only: a new real day means a fresh demo. Returns True if it reset.

        The simulated clock keeps its own day, so a demo never resets by itself."""
        if self.clock.simulated or anchor_date(self.db) == self.clock.real_today():
            return False
        self.reset_demo()
        return True


def make_repo(db: Database, provider: str) -> BusinessRepository:
    if provider == "local":
        return LocalSqliteRepository(db)
    if provider == "google_sheets":
        # Stretch goal S1. Fail loudly rather than silently falling back to the local copy.
        raise NotImplementedError("Google Sheets repository is not available in this build")
    raise ValueError(f"Unknown BUSINESS_DATA_PROVIDER '{provider}'")


def build_services(
    database_path: str,
    provider: str = "local",
    now_fn: Callable[[], datetime] = real_now,
    clock_start: datetime | None = None,
    **action_kwargs,
) -> Services:
    """`clock_start` set = simulated business clock starting there; None = real date."""
    db = Database(database_path)
    clock = DemoClock(db, now_fn, clock_start)
    ensure_seeded(db, clock.now)
    return Services(
        db=db,
        repo=make_repo(db, provider),
        clock=clock,
        actions=PendingActions(db, **action_kwargs),
        commitments=Commitments(db),
        alerts=Alerts(db),
        messages=Messages(db),
        conversations=Conversations(db),
    )


_services: Services | None = None


def get_services() -> Services:
    global _services
    if _services is None:
        start = datetime.fromisoformat(settings.demo_start_at) if settings.simulated_clock else None
        _services = build_services(settings.database_path, settings.business_data_provider, clock_start=start)
    _services.ensure_current_day()
    return _services


def override_services(services: Services | None) -> None:
    """Test hook."""
    global _services
    _services = services


def get_repo() -> BusinessRepository:
    return get_services().repo

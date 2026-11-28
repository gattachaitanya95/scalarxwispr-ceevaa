"""Process-wide services container.

Created lazily on first use (never at import time) so the app starts without
credentials and tests can install their own in-memory instance.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .business_data.base import BusinessRepository
from .business_data.local_sqlite import LocalSqliteRepository
from .config import settings
from .monitoring.publisher import EventHub
from .storage.actions import PendingActions
from .storage.db import ASSISTANT_TABLES, Database
from .storage.seed import ensure_seeded, load_seed
from .storage.state import Alerts, Commitments, DemoClock, Messages


@dataclass
class Services:
    db: Database
    repo: BusinessRepository
    clock: DemoClock
    actions: PendingActions
    commitments: Commitments
    alerts: Alerts
    messages: Messages
    hub: EventHub = field(default_factory=EventHub)

    def reset_demo(self) -> None:
        """Restore canonical seed data and clear assistant state (sandbox reset)."""
        load_seed(self.db)
        with self.db.transaction() as conn:
            for table in ASSISTANT_TABLES:
                conn.execute(f"DELETE FROM {table}")
        self.clock.reset()


def make_repo(db: Database, provider: str) -> BusinessRepository:
    if provider == "local":
        return LocalSqliteRepository(db)
    if provider == "google_sheets":
        # Stretch goal S1. Fail loudly rather than silently falling back to the local copy.
        raise NotImplementedError("Google Sheets repository is not available in this build")
    raise ValueError(f"Unknown BUSINESS_DATA_PROVIDER '{provider}'")


def build_services(database_path: str, provider: str = "local", **action_kwargs) -> Services:
    db = Database(database_path)
    ensure_seeded(db)
    return Services(
        db=db,
        repo=make_repo(db, provider),
        clock=DemoClock(db),
        actions=PendingActions(db, **action_kwargs),
        commitments=Commitments(db),
        alerts=Alerts(db),
        messages=Messages(db),
    )


_services: Services | None = None


def get_services() -> Services:
    global _services
    if _services is None:
        _services = build_services(settings.database_path, settings.business_data_provider)
    return _services


def override_services(services: Services | None) -> None:
    """Test hook."""
    global _services
    _services = services


def get_repo() -> BusinessRepository:
    return get_services().repo

"""Process-wide singletons: database and the selected business repository.

Created lazily on first use (never at import time) so tests can swap them.
"""
from __future__ import annotations

from functools import lru_cache

from .business_data.base import BusinessRepository
from .business_data.local_sqlite import LocalSqliteRepository
from .config import settings
from .storage.db import Database
from .storage.seed import ensure_seeded


@lru_cache(maxsize=1)
def get_db() -> Database:
    db = Database(settings.database_path)
    ensure_seeded(db)
    return db


@lru_cache(maxsize=1)
def get_repo() -> BusinessRepository:
    provider = settings.business_data_provider
    if provider == "local":
        return LocalSqliteRepository(get_db())
    if provider == "google_sheets":
        # Stretch goal S1. Fail loudly rather than silently falling back to the local copy.
        raise NotImplementedError("Google Sheets repository is not available in this build")
    raise ValueError(f"Unknown BUSINESS_DATA_PROVIDER '{provider}'")

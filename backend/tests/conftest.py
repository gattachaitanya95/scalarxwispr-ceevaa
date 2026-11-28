from datetime import date, datetime, timedelta, timezone

import pytest

from app.business_data.local_sqlite import LocalSqliteRepository
from app.storage.db import Database
from app.storage.seed import load_seed

IST = timezone(timedelta(hours=5, minutes=30))
TODAY = date(2026, 12, 1)  # Tuesday: demo clock start
WEDNESDAY = date(2026, 12, 2)
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=IST)


@pytest.fixture
def db():
    database = Database(":memory:")
    load_seed(database)
    return database


@pytest.fixture
def repo(db):
    return LocalSqliteRepository(db)

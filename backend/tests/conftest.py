import os

os.environ["DEMO_DATASET"] = "story"  # the tests check exact numbers on the small finale-story fixture

from datetime import date, datetime, timedelta, timezone

import pytest

from app.business_data.local_sqlite import LocalSqliteRepository
from app.deps import build_services, override_services
from app.storage.db import Database
from app.storage.seed import load_seed

IST = timezone(timedelta(hours=5, minutes=30))
TODAY = date(2026, 12, 8)  # Tuesday: demo clock start
WEDNESDAY = date(2026, 12, 9)
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=IST)


DEMO_NOW = datetime(2026, 12, 8, 8, 0, tzinfo=IST)  # pinned "today" so tests are deterministic


@pytest.fixture
def db():
    database = Database(":memory:")
    load_seed(database, DEMO_NOW)
    return database


@pytest.fixture
def repo(db):
    return LocalSqliteRepository(db)


class FakeWallClock:
    """Controls pending-action expiry in tests."""

    def __init__(self):
        self.value = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.value

    def tick(self, **kwargs) -> None:
        self.value += timedelta(**kwargs)


@pytest.fixture
def wall():
    return FakeWallClock()


@pytest.fixture
def svc(wall):
    services = build_services(":memory:", now_fn=lambda: DEMO_NOW, clock=wall)
    override_services(services)
    yield services
    override_services(None)


def add_order(svc, quantity, fulfilment_date, status="confirmed", product_id="cupcake",
              customer="Walk-in party", order_id="SO-WAL-001"):
    """Insert a confirmed (or other status) order directly, bypassing the confirmation flow."""
    from decimal import Decimal

    from app.business_data.models import OrderLine, SalesOrder
    return svc.repo.create_sales_order(SalesOrder(
        id=order_id, customer_id=None, customer_name=customer, order_date=svc.clock.today(),
        fulfilment_date=fulfilment_date, channel="phone", status=status,
        lines=[OrderLine(line_no=1, product_id=product_id, quantity=quantity, unit_price=Decimal(80))],
    ), svc.clock.now())

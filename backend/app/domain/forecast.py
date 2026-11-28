"""Explainable demand baseline: mean of completed totals on the same weekday.

This is a heuristic, not a prediction. The historical totals already include
pre-orders and walk-ins, so booked orders must NOT be added on top.
"""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel

from ..business_data.base import BusinessRepository
from ..business_data.models import SalesRecord

DEFAULT_WEEKS = 8


class WeekdayBaseline(BaseModel):
    product_id: str
    target_date: date
    weekday: str
    weeks_requested: int
    samples: list[SalesRecord]
    mean_units: float

    @property
    def weeks_found(self) -> int:
        return len(self.samples)


def weekday_baseline(
    repo: BusinessRepository,
    product_id: str,
    target_date: date,
    weeks: int = DEFAULT_WEEKS,
) -> WeekdayBaseline:
    """Mean of the `weeks` most recent same-weekday totals strictly before `target_date`."""
    same_weekday = [
        record
        for record in repo.list_sales(product_id, before=target_date)
        if record.date.weekday() == target_date.weekday()
    ]
    samples = sorted(same_weekday, key=lambda r: r.date, reverse=True)[:weeks]
    mean = sum(r.quantity for r in samples) / len(samples) if samples else 0.0
    return WeekdayBaseline(
        product_id=product_id,
        target_date=target_date,
        weekday=target_date.strftime("%A"),
        weeks_requested=weeks,
        samples=samples,
        mean_units=round(mean, 1),
    )

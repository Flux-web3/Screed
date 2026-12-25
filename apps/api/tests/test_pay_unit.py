"""Pay whose period cannot be right is not shown as if it were."""

from __future__ import annotations

from typing import Any

import pytest

from screed_api.ingestion.contracts import JobCandidate, WorkMode
from screed_api.ingestion.pay import plausible_pay


def job(low: Any, high: Any, period: str | None = "year", currency: str = "USD") -> JobCandidate:
    return JobCandidate(
        external_id="1", title="Clerk", company_name="Example", original_url="https://example.com/1",
        work_mode=WorkMode.REMOTE, salary_min=low, salary_max=high, salary_currency=currency,
        salary_period=period,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("low", "high", "period"), [(40, 55, "year"), (55, None, "yearly"), (None, 13, "month")]
)
def test_an_hourly_rate_called_yearly_loses_only_its_period(
    low: Any, high: Any, period: str
) -> None:
    pay = plausible_pay(job(low, high, period))
    assert (pay.salary_min, pay.salary_max, pay.salary_period) == (low, high, None)


def test_the_impossible_end_of_a_range_is_dropped() -> None:
    pay = plausible_pay(job(180, 225_000))
    assert (pay.salary_min, pay.salary_max, pay.salary_period) == (None, 225_000, "year")


@pytest.mark.parametrize(
    "real",
    [
        job(30_000, 45_000), job(100, 200, "month"), job(15, 20, "hour"), job(40, 55, None),
        job(500, 900, "year", "KWD"), job(None, None), job(0, 0),
    ],
)  # fmt: skip
def test_other_pay_stays_as_published(real: JobCandidate) -> None:
    assert plausible_pay(real) == real

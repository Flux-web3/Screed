"""Pay whose period cannot be right.

Some adverts say "per year" next to an hourly rate (USD 40 to 55), or give a range
like 180 to 225000. SCREED does not guess what was meant. It drops the part that
cannot be true and keeps the rest as the publisher wrote it, so that such a job is
not ranked, filtered or shown as if it paid 55 a year.
"""

from __future__ import annotations

from decimal import Decimal

from screed_api.ingestion.contracts import JobCandidate
from screed_api.intelligence import taxonomy

#: Only currencies in which these limits are far below any real pay.
_CURRENCIES = {"USD", "EUR", "GBP", "CHF", "CAD", "AUD", "SGD"}
_LOWEST = {"year": Decimal(1000), "month": Decimal(50)}


def plausible_pay(candidate: JobCandidate) -> JobCandidate:
    period = taxonomy.normalize_alias(candidate.salary_period, taxonomy.SALARY_PERIOD_ALIASES)
    lowest = _LOWEST.get(period or "")
    low, high = candidate.salary_min, candidate.salary_max
    if lowest is None or candidate.salary_currency not in _CURRENCIES:
        return candidate
    top = high if high is not None else low
    if not top:
        return candidate
    if top < lowest:
        return candidate.model_copy(update={"salary_period": None})
    if low is not None and high is not None and low < lowest:
        return candidate.model_copy(update={"salary_min": None})
    return candidate

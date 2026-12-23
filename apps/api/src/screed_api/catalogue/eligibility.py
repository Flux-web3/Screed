"""SQL side of remote eligibility (``screed_api.geo``)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import TEXT, and_, cast, or_
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from screed_api import geo
from screed_api.models import Job


def open_to(countries: Sequence[str]) -> Any:
    """Remote jobs whose source says candidates in any of ``countries`` may apply."""

    def overlaps(column: Any, values: Sequence[str]) -> Any:
        return cast(column, JSONB).op("?|")(cast(list(values), ARRAY(TEXT)))

    return and_(
        Job.work_mode == "remote",
        or_(
            Job.remote_scope == geo.WORLDWIDE,
            overlaps(Job.eligible_countries, countries),
            overlaps(Job.eligible_regions, geo.regions_containing(countries)),
        ),
    )

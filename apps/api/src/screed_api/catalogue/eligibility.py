"""SQL side of remote eligibility (``screed_api.geo``)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import TEXT, and_, cast, false, or_
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from screed_api import geo
from screed_api.models import Job

#: A remote job that does not say where its candidates may be.
UNSTATED = "unstated"


def _overlaps(column: Any, values: Sequence[str]) -> Any:
    if not values:
        return false()
    return cast(column, JSONB).op("?|")(cast(list(values), ARRAY(TEXT)))


def open_to(countries: Sequence[str], areas: Sequence[str] = ()) -> Any:
    """Remote jobs whose source says candidates in any of ``countries``, or in all of
    one of ``areas``, may apply."""
    regions = sorted({*geo.regions_containing(countries), *geo.regions_covering(areas)})

    return and_(
        Job.work_mode == "remote",
        or_(
            Job.remote_scope == geo.WORLDWIDE,
            _overlaps(Job.eligible_countries, countries),
            _overlaps(Job.eligible_regions, regions),
        ),
    )


def is_place(value: str) -> bool:
    return value in geo.AREAS or value == UNSTATED or value in geo.country_names()


def in_places(places: Sequence[str]) -> Any:
    """Jobs in at least one of the chosen places:

    * an area: remote, and open to all of it ("worldwide" is only what says so);
    * a country: located there, or remote and naming it;
    * ``unstated``: remote, without a word on where.
    """
    names = geo.country_names()
    countries = [place for place in places if place in names]
    remote = [_overlaps(Job.eligible_regions, geo.regions_covering(places))]
    if geo.WORLDWIDE in places:
        remote.append(Job.remote_scope == geo.WORLDWIDE)
    if UNSTATED in places:
        remote.append(
            and_(
                or_(Job.remote_scope.is_(None), Job.remote_scope == geo.UNSPECIFIED),
                Job.country_code.is_(None),
            )
        )
    remote.append(_overlaps(Job.eligible_countries, countries))
    return or_(
        and_(Job.work_mode == "remote", or_(*remote)),
        Job.country_code.in_(countries) if countries else false(),
    )


def places_of(
    work_mode: str | None,
    scope: str | None,
    country: str | None,
    countries: Sequence[str] | None,
    regions: Sequence[str] | None,
) -> set[str]:
    """Every choice that finds a job with these facts, by the rules of :func:`in_places`."""
    found = {country} if country else set()
    if work_mode != "remote":
        return found
    found.update(countries or ())
    found.update(
        area for area in geo.AREAS if set(geo.regions_covering([area])) & set(regions or ())
    )
    if scope == geo.WORLDWIDE:
        found.add(geo.WORLDWIDE)
    if scope in (None, geo.UNSPECIFIED) and not country:
        found.add(UNSTATED)
    return found

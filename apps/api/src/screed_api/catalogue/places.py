"""The jobs of a place as people type it: a country, a region, a town, or other words.

A country finds the jobs in it and the remote ones stated to be open there, like the
country filter. A region finds the jobs in its countries and the remote ones open to all or
part of it. A town with its country finds the town's jobs in that country. Any other text is
looked for in the location as it is written.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import and_, func, or_

from screed_api import geo
from screed_api.catalogue.eligibility import open_to, overlaps
from screed_api.models import Job


def _like_pattern(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def written(text: str) -> Any:
    """The location contains this text, or the town is exactly it."""
    return or_(
        Job.location_text.ilike(_like_pattern(text), escape="\\"),
        func.lower(Job.city) == text.lower(),
    )


def _says(names: Iterable[str]) -> Any:
    """No single country is known for the job ("Lagos, Nigeria; Accra, Ghana"), and its
    location has one of these names as whole words: "Niger" is not in "Nigeria"."""
    words = "|".join(re.escape(name) for name in names)
    return and_(Job.country_code.is_(None), Job.location_text.op("~*")(rf"\m({words})\M"))


def _located(countries: Sequence[str], names: Sequence[str]) -> Any:
    found = [Job.country_code.in_(countries)] if countries else []
    if names:
        found.append(_says(names))
    return or_(*found)


def _area(area: str) -> tuple[list[str], list[str]]:
    """The countries of an area and every name that means a place in it."""
    if area == geo.WORLDWIDE:
        return [], geo.area_spellings(area)
    countries = sorted(geo.REGION_COUNTRIES[area][1])
    names = [n for region in geo.regions_within(area) for n in geo.area_spellings(region)]
    return countries, names + geo.spellings(countries)


def in_place(text: str) -> Any:
    if area := geo.area_code(text):
        countries, names = _area(area)
        remote = [Job.remote_scope == geo.WORLDWIDE]
        if countries:
            regions = {*geo.regions_covering([area]), *geo.regions_within(area)}
            remote.append(overlaps(Job.eligible_countries, countries))
            remote.append(overlaps(Job.eligible_regions, sorted(regions)))
        return or_(_located(countries, names), and_(Job.work_mode == "remote", or_(*remote)))
    if country := geo.country_code(text):
        # "Georgia" may mean the state: then the words count too, and nothing is guessed.
        names = [text] if geo.is_ambiguous(text) else geo.spellings([country])
        return or_(_located([country], names), open_to([country]))
    if "," in text:
        town, _, rest = text.partition(",")
        area = geo.area_code(rest.rpartition(",")[2])
        country = geo.country_of_place(text)
        if area or country:
            countries, names = _area(area) if area else ([country], geo.spellings([country]))
            return or_(written(text), and_(written(town.strip()), _located(countries, names)))
    return written(text)

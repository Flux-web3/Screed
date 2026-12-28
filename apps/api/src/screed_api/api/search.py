"""Job search query construction (PostgreSQL full-text search + indexed filters).

All filtering, ranking and pagination run in PostgreSQL; nothing loads the
catalogue into memory. Pagination is opaque-cursor based:

* ``recent`` (default without ``q``): by date posted, then the jobs whose advert states
  no date (D-174). Keyset on ``(listed_at, id)`` within each of the two groups, which
  ``search_rows`` reads one after the other: stable and index-backed
  (``ix_jobs_status_listed_at``) at any depth;
* ``relevance`` and ``salary``: bounded offset (``MAX_OFFSET``), because rank
  and nullable salary ordering are not keyset-friendly.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import (
    Select,
    and_,
    any_,
    case,
    cast,
    false,
    func,
    literal,
    not_,
    or_,
    select,
    tuple_,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REGCONFIG, TEXT
from sqlalchemy.orm import Session

from screed_api.catalogue.eligibility import open_to
from screed_api.catalogue.freshness import is_dated, is_fresh, posted_within
from screed_api.catalogue.hidden import not_hidden
from screed_api.db.search import JOBS_SEARCH_VECTOR, SEARCH_CONFIG
from screed_api.models import Company, Job

MAX_OFFSET = 1000
SortName = Literal["relevance", "recent", "salary"]


class InvalidCursor(ValueError):
    pass


@dataclass(frozen=True)
class SearchParams:
    q: str | None = None
    countries: tuple[str, ...] = ()
    location: str | None = None
    work_modes: tuple[str, ...] = ()
    seniorities: tuple[str, ...] = ()
    employment_types: tuple[str, ...] = ()
    job_functions: tuple[str, ...] = ()
    company_id: UUID | None = None
    skills: tuple[str, ...] = ()
    skills_match: Literal["any", "all"] = "any"
    salary_min: Decimal | None = None
    currency: str | None = None
    posted_within_days: int | None = None
    include_stale: bool = False
    include_synthetic: bool = False
    #: Leaves out the jobs this user hid.
    viewer_id: UUID | None = None
    sort: SortName | None = None
    limit: int = 20
    cursor: str | None = None

    @property
    def effective_sort(self) -> SortName:
        if self.sort is not None:
            return self.sort
        return "relevance" if self.q else "recent"


@dataclass
class Page:
    rows: list[Any]
    next_cursor: str | None
    sort: SortName
    extra: dict[str, Any] = field(default_factory=dict)


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str, sort: SortName) -> dict[str, Any]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise InvalidCursor("malformed cursor") from None
    if not isinstance(payload, dict) or payload.get("s") != sort:
        raise InvalidCursor("cursor does not match this sort order")
    return payload


def _like_pattern(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


LIST_COLUMNS = (
    Job.id,
    Job.title,
    Job.company_id,
    Company.name.label("company_name"),
    Job.location_text,
    Job.country_code,
    Job.city,
    Job.work_mode,
    Job.remote_scope,
    Job.eligible_countries,
    Job.eligible_regions,
    Job.employment_type,
    Job.seniority,
    Job.job_function,
    Job.skills,
    Job.salary_min,
    Job.salary_max,
    Job.salary_currency,
    Job.salary_period,
    Job.salary_annual_min,
    Job.salary_annual_max,
    Job.published_at,
    Job.original_published_at,
    Job.recruited_at,
    Job.open_confirmed_at,
    Job.listed_at,
    Job.closes_at,
    Job.status,
    Job.is_synthetic,
    Job.quality_score,
)


#: A dash between spaces ("Developer - Python") is punctuation in job titles, but
#: PostgreSQL would read it as "without the next word". "-python" still excludes.
_SPACED_DASH = re.compile(r"(?<!\S)-+(?!\S)")
_EXCLUSION = re.compile(r"(?<!\S)-\S")


def build_search(
    params: SearchParams, now: datetime, *, dated: bool | None = None
) -> tuple[Select[Any], SortName, int]:
    """Return (statement fetching limit+1 rows, sort, offset). ``dated`` keeps, by date
    posted, to one of the two groups, which the index can serve."""
    sort = params.effective_sort
    statuses = ("open", "possibly_stale") if params.include_stale else ("open",)
    conditions: list[Any] = [Job.status.in_(statuses), is_fresh(now)]
    if not params.include_synthetic:
        conditions.append(Job.is_synthetic.is_(False))
    if params.viewer_id is not None:
        conditions.append(not_hidden(params.viewer_id))
    if params.countries:
        # In the country, or remote and stated to be open to candidates there.
        conditions.append(or_(Job.country_code.in_(params.countries), open_to(params.countries)))
    if params.location:
        pattern = _like_pattern(params.location)
        conditions.append(
            or_(
                Job.location_text.ilike(pattern, escape="\\"),
                func.lower(Job.city) == params.location.lower(),
            )
        )
    if params.work_modes:
        conditions.append(Job.work_mode.in_(params.work_modes))
    if params.seniorities:
        conditions.append(Job.seniority.in_(params.seniorities))
    if params.employment_types:
        conditions.append(Job.employment_type.in_(params.employment_types))
    if params.job_functions:
        conditions.append(Job.job_function.in_(params.job_functions))
    if params.company_id is not None:
        conditions.append(Job.company_id == params.company_id)
    if params.skills:
        skills_json = cast(Job.skills, JSONB)
        operator = "?|" if params.skills_match == "any" else "?&"
        conditions.append(skills_json.op(operator)(cast(list(params.skills), ARRAY(TEXT))))
    if params.salary_min is not None:
        # Only jobs with an explicitly published salary in the requested currency
        # can satisfy a salary filter; unknown salaries are never assumed to match.
        conditions.append(Job.salary_currency == params.currency)
        conditions.append(
            func.coalesce(Job.salary_annual_max, Job.salary_annual_min) >= params.salary_min
        )
    elif params.currency:
        conditions.append(Job.salary_currency == params.currency)
    if params.posted_within_days is not None:
        conditions.append(posted_within(now, params.posted_within_days))

    rank = None
    if params.q:
        words = _SPACED_DASH.sub(" ", params.q)
        query = func.websearch_to_tsquery(cast(literal(SEARCH_CONFIG), REGCONFIG), words)
        in_text = JOBS_SEARCH_VECTOR.op("@@")(query)
        rank = func.ts_rank_cd(JOBS_SEARCH_VECTOR, query)
        if _EXCLUSION.search(words):
            # An employer's name cannot show that the job text lacks the excluded word.
            conditions.append(in_text)
        else:
            name = func.to_tsvector(cast(literal(SEARCH_CONFIG), REGCONFIG), Company.name)
            employers = select(Company.id).where(name.op("@@")(query)).scalar_subquery()
            # An array, not IN: PostgreSQL can then combine both indexes.
            by_employer = Job.company_id == any_(func.array(employers))
            conditions.append(or_(in_text, by_employer))
            # An employer's own jobs come before jobs that only mention it.
            rank = rank + case((by_employer, 1.0), else_=0.0)
    elif sort == "relevance":
        sort = "recent"  # relevance without a query is meaningless

    statement = select(*LIST_COLUMNS).outerjoin(Company, Company.id == Job.company_id)
    offset = 0
    payload = decode_cursor(params.cursor, sort) if params.cursor else None

    if sort == "recent":
        if payload is not None:
            try:
                after = (datetime.fromisoformat(payload["t"]), UUID(payload["i"]))
            except (KeyError, TypeError, ValueError):
                raise InvalidCursor("malformed cursor") from None
            past_dated = payload.get("d") is False
            place = tuple_(Job.listed_at, Job.id) < after
            if dated is None:
                conditions.append(
                    and_(not_(is_dated()), place) if past_dated else or_(not_(is_dated()), place)
                )
            elif dated:
                conditions.append(false() if past_dated else place)
            elif past_dated:
                conditions.append(place)
        if dated is None:
            order = (is_dated().desc(), Job.listed_at.desc(), Job.id.desc())
        else:
            conditions.append(is_dated() if dated else not_(is_dated()))
            order = (Job.listed_at.desc(), Job.id.desc())
    else:
        if payload is not None:
            offset = payload.get("o")
            if not isinstance(offset, int) or not 0 <= offset <= MAX_OFFSET:
                raise InvalidCursor("cursor offset out of range")
        if sort == "relevance":
            statement = statement.add_columns(rank.label("rank"))
            order = (rank.desc(), is_dated().desc(), Job.listed_at.desc(), Job.id.desc())
        else:
            # Salary ordering is per currency (the API requires one) and only
            # over jobs that publish a salary; unknown salaries are excluded,
            # never ranked as if they were zero or infinite.
            salary = func.coalesce(Job.salary_annual_max, Job.salary_annual_min)
            conditions.append(salary.is_not(None))
            order = (salary.desc(), is_dated().desc(), Job.listed_at.desc(), Job.id.desc())

    statement = (
        statement.where(and_(*conditions)).order_by(*order).offset(offset).limit(params.limit + 1)
    )
    return statement, sort, offset


def search_rows(
    session: Session, params: SearchParams, now: datetime
) -> tuple[list[Any], SortName, int]:
    """Up to limit+1 rows in the order asked for, with the sort and the offset."""
    statement, sort, offset = build_search(params, now)
    if sort != "recent":
        return list(session.execute(statement)), sort, offset
    rows: list[Any] = []
    # A filter by date posted finds no undated job.
    for dated in (True,) if params.posted_within_days is not None else (True, False):
        if missing := params.limit + 1 - len(rows):
            statement, _, _ = build_search(params, now, dated=dated)
            rows += session.execute(statement.limit(missing))
    return rows, sort, offset


def next_cursor(rows: list[Any], params: SearchParams, sort: SortName, offset: int) -> str | None:
    if len(rows) <= params.limit:
        return None
    if sort == "recent":
        last = rows[params.limit - 1]
        return encode_cursor(
            {
                "s": "recent",
                "d": last.published_at is not None,
                "t": last.listed_at.isoformat(),
                "i": str(last.id),
            }
        )
    new_offset = offset + params.limit
    if new_offset > MAX_OFFSET:
        return None
    return encode_cursor({"s": sort, "o": new_offset})

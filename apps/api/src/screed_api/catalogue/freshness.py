"""Which adverts are recent enough to be offered: the 30-day rule (D-165).

A job is part of active discovery (search, matches, counts, recommendations, alerts) for
``MAX_AGE`` after its **original publication date**, whatever its source says about it
since. After that it leaves by itself, because every discovery query carries ``is_fresh``:
nothing has to run, no status changes and nothing is deleted, so saved jobs, applications
and the job's own page keep working. ``availability`` tells them what to say.

The original publication date is ``published_at``, the earliest date a source stated for the
listing (never when it was imported, refreshed or last seen), or ``original_published_at``
when an earlier advert with the same employer, title, place and text was found
(``inherit_original_dates``): posting the same advert again does not make it new.

Only evidence that an operator checked (``catalogue.evidence``) extends it:

* ``recruited_at``: the employer started a new recruitment round. The job stays for
  ``MAX_AGE`` from its start.
* ``open_confirmed_at``: the employer confirmed that applications are still open. The job
  stays for ``MAX_AGE`` from that confirmation.

Neither makes the advert newly published (D-174). "Date posted", sorting, the freshness of
a match and what search engines read go by the original date alone. A round is stated as
such, "Recruiting again since", and is a reason of its own for an alert (``worth_an_alert``).
An undated job that evidence keeps is found too, but after every dated one by date posted,
and without points for freshness.

A job without a publication date and without evidence is not offered: its age is unknown.
A source that gives only a day is read as the start of that day, so it never stays longer.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, false, func, null, text
from sqlalchemy.orm import Session

from screed_api.catalogue.marks import title_key_sql
from screed_api.models import Job

#: Exactly this old is still offered; a moment older is not.
MAX_AGE = timedelta(days=30)
#: What "posted within" can be asked for, besides everything that is offered.
POSTED_WITHIN_DAYS = (1, 3, 7, 14, 30)

#: An extract or a line of text says too little to tell that an advert is unchanged.
SAME_TEXT_FROM = 200

#: Sources whose date is not a publication date. Himalayas documents its date as the time
#: of the last update. Their connectors set ``published_at_unverified``.
UNVERIFIED_DATE_SOURCES = ("himalayas",)

Availability = Literal["active", "closed", "aged_out", "undated"]


def oldest(now: datetime) -> datetime:
    return now - MAX_AGE


def original_date(job: Any = Job) -> ColumnElement[Any]:
    """SQL: when the vacancy was first published, or NULL. ``least`` ignores a NULL."""
    return case(
        (job.published_at.is_not(None), func.least(job.published_at, job.original_published_at)),
        else_=null(),
    )


def is_dated(job: Any = Job) -> ColumnElement[bool]:
    """SQL: some source stated when the job was published. By date posted, these come first."""
    return job.published_at.is_not(None)


def is_fresh(now: datetime, job: Any = Job) -> ColumnElement[bool]:
    """SQL condition on ``job``: young enough, or kept by evidence, to be offered."""
    return func.greatest(original_date(job), job.recruited_at, job.open_confirmed_at) >= oldest(now)


def is_offered(now: datetime, job: Any = Job) -> ColumnElement[bool]:
    """SQL: ``availability`` says "active". Never NULL, so it can be negated."""
    return and_(job.status != "closed", func.coalesce(is_fresh(now, job), false()))


def is_fresh_sql(alias: str) -> str:
    """The same condition for statements written in SQL, with ``:oldest_offered``."""
    return (
        f"greatest(CASE WHEN {alias}.published_at IS NOT NULL"
        f" THEN least({alias}.published_at, {alias}.original_published_at) END,"
        f" {alias}.recruited_at, {alias}.open_confirmed_at) >= :oldest_offered"
    )


def posted_within(now: datetime, days: int, job: Any = Job) -> ColumnElement[bool]:
    """Published within so many days. Never true for a job without a date."""
    return original_date(job) >= now - timedelta(days=days)


def listed_at(job: Any = Job) -> ColumnElement[Any]:
    """What ``jobs.listed_at`` holds: the date lists are ordered by. Without a publication
    date it is the time of discovery, which orders undated jobs among themselves, after all
    dated ones (``is_dated``), and is never shown as a date."""
    return func.coalesce(original_date(job), job.first_seen_at)


def worth_an_alert(since: datetime, job: Any = Job) -> ColumnElement[bool]:
    """SQL: first published after ``since``, or in a recruitment round that started after
    it. Never a job without a publication date: an alert states it."""
    return and_(
        original_date(job).is_not(None),
        func.greatest(original_date(job), job.recruited_at) >= since,
    )


def worth_an_alert_sql(alias: str) -> str:
    """The same condition for statements written in SQL, with ``:oldest_listing``."""
    return (
        f"{alias}.published_at IS NOT NULL AND"
        f" greatest(least({alias}.published_at, {alias}.original_published_at),"
        f" {alias}.recruited_at) >= :oldest_listing"
    )


def original_date_of(job: Any) -> datetime | None:
    if job.published_at is None:
        return None
    return min(job.published_at, job.original_published_at or job.published_at)


def availability(job: Any, now: datetime) -> Availability:
    """What a page about this job says. Takes a job or a row with its columns."""
    if job.status == "closed":
        return "closed"
    original = original_date_of(job)
    dates = (original, job.recruited_at, job.open_confirmed_at)
    if any(date is not None and date >= oldest(now) for date in dates):
        return "active"
    # Evidence that ended says nothing about when the advert was published.
    return "undated" if original is None else "aged_out"


def _same(name: str) -> str:
    return f"lower(coalesce(o.{name}, '')) = lower(coalesce(j.{name}, ''))"


def _words(alias: str) -> str:
    return rf"md5(btrim(regexp_replace(lower({alias}.description), '\s+', ' ', 'g')))"


# ``OFFSET 0``: see ``marks``. The date and place are compared before any text is read.
_INHERIT = f"""
    WITH reposts AS (
        SELECT j.id, min(least(o.published_at, o.original_published_at)) AS first_date
        FROM jobs j
        CROSS JOIN LATERAL (
            SELECT * FROM jobs
            WHERE jobs.company_id = j.company_id
              AND {title_key_sql("jobs.title")} = {title_key_sql("j.title")}
            OFFSET 0
        ) o
        WHERE j.status <> 'closed'
          AND j.published_at >= :oldest_offered
          AND (j.original_published_at IS NULL OR j.original_published_at >= :oldest_offered)
          AND (NOT :only_some OR j.id = ANY(:job_ids))
          AND o.id <> j.id
          AND least(o.published_at, o.original_published_at)
              < least(j.published_at, j.original_published_at)
          AND o.published_at IS NOT NULL
          AND {_same("country_code")}
          AND {_same("city")}
          AND (coalesce(j.city, '') <> '' OR {_same("location_text")})
          AND length(j.description) >= {SAME_TEXT_FROM}
          AND {_words("o")} = {_words("j")}
        GROUP BY j.id
    )
    UPDATE jobs SET
        original_published_at = reposts.first_date,
        listed_at = reposts.first_date,
        updated_at = :now
    FROM reposts WHERE jobs.id = reposts.id
"""


_DISCARD_UNVERIFIED = """
    WITH dated AS (
        SELECT j.id, CASE WHEN verified.first_date IS NOT NULL
                          THEN least(j.published_at, verified.first_date) END AS first_date
        FROM jobs j
        CROSS JOIN LATERAL (
            SELECT min(least(l.source_published_at, :now)) AS first_date
            FROM job_sources l JOIN sources s ON s.id = l.source_id
            WHERE l.job_id = j.id AND s.source_key <> ALL(:source_keys)
              AND l.source_published_at IS NOT NULL
        ) verified
        WHERE j.id IN (
                SELECT l.job_id FROM job_sources l JOIN sources s ON s.id = l.source_id
                WHERE s.source_key = ANY(:source_keys)
            )
          AND CASE WHEN :only_some THEN j.id = ANY(:job_ids) ELSE j.status <> 'closed' END
    )
    UPDATE jobs SET
        published_at = dated.first_date,
        listed_at = coalesce(
            least(dated.first_date, CASE WHEN dated.first_date IS NOT NULL
                                         THEN jobs.original_published_at END),
            jobs.first_seen_at
        ),
        updated_at = :now
    FROM dated
    WHERE jobs.id = dated.id AND jobs.published_at IS DISTINCT FROM dated.first_date
"""


def discard_unverified_dates(
    session: Session, now: datetime, job_ids: Collection[UUID] | None = None
) -> int:
    """Take away publication dates that only a source of ``UNVERIFIED_DATE_SOURCES`` gave.

    A job another board also lists keeps a date: the earliest known, so it never gets
    younger. What each source stated stays in ``job_sources.source_published_at``.

    Runs for what an import just read, and regularly for every job that is not closed:
    jobs stored before the rule still have such a date, and a board without dates can take
    a job over. Returns how many jobs changed."""
    if job_ids is not None and not job_ids:
        return 0
    return (
        session.execute(
            text(_DISCARD_UNVERIFIED),
            {
                "now": now,
                "source_keys": list(UNVERIFIED_DATE_SOURCES),
                "only_some": job_ids is not None,
                "job_ids": list(job_ids or ()),
            },
        ).rowcount
        or 0
    )


def inherit_original_dates(
    session: Session, now: datetime, job_ids: Collection[UUID] | None = None
) -> int:
    """Give adverts that were posted again unchanged the date of the first one.

    Runs for what an import just added, and regularly for everything (a text can change
    to that of an earlier advert). Returns how many jobs got an earlier date."""
    if job_ids is not None and not job_ids:
        return 0
    return (
        session.execute(
            text(_INHERIT),
            {
                "now": now,
                "oldest_offered": oldest(now),
                "only_some": job_ids is not None,
                "job_ids": list(job_ids or ()),
            },
        ).rowcount
        or 0
    )

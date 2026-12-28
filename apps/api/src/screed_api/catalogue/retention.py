"""Retention of jobs, by the day they were first published (D-142).

A job is past retention when more than ``JOB_RETENTION_DAYS`` have gone by since its
original publication date (``catalogue.freshness``), whatever its source says about it
since. By then it is out of the search, the matches and the alerts anyway (D-165); this
module frees the space. Dates are handled as follows:

* **dated**: counted from the original publication date;
* **an impossible date** (``date_kind``): counted from the day SCREED first saw the job;
* **no date**: also counted from that day, but only ``JOB_RETENTION_UNDATED_DAYS``. Such a
  job is never offered, so nobody misses it.

A job past retention is **kept as it is**, with its text, when

* any user record refers to it: saved (even if later unsaved), applied, hidden, viewed,
  marked not interested, reported, notified, or prepared or written documents for it. A
  column named ``job_id`` in a table added later protects the job too, foreign key or not;
* an operator recorded evidence, decided a duplicate review about it or took it down;
* another job that stays was merged into it.

Every other one is **removed** with its listings, matches and undecided duplicate
suggestions, which are all derived. For each listing a small row stays in
``removed_listings``. Imports consult it, so a job does not come back as a new one because
its source still lists it, dates it anew or posts it again under another number.

Off by default (``JOB_RETENTION_ENABLED``): the daily prune task then only counts. Rows are
locked first and the conditions are checked again in the DELETE itself, so a user saving a
job at that moment always wins.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, delete, exists, func, or_, select, text
from sqlalchemy.orm import Session, aliased

from screed_api.catalogue import freshness, takedown
from screed_api.catalogue.marks import title_key_sql
from screed_api.models import Job, Source
from screed_api.models.job import JobDuplicateCandidate, JobSource, RemovedListing
from screed_api.models.owner import ApplyClick
from screed_api.models.personal import JobMatch

#: A date further back than this, seen from the day SCREED found the job, is not believed.
OLDEST_BELIEVABLE = timedelta(days=3 * 365)
#: No source can publish a job after it was seen; a day allows for time zones.
FUTURE_TOLERANCE = timedelta(days=1)
#: How long a removed listing is remembered after its source last returned it.
REMEMBERED_FOR = timedelta(days=180)
#: Noting that a removed listing is still there is written at most this often.
SIGHTING_INTERVAL = timedelta(days=7)

#: Tables whose rows are derived from the job and go with it.
DERIVED_TABLES = frozenset(
    {JobSource.__tablename__, JobMatch.__tablename__, JobDuplicateCandidate.__tablename__}
)
#: Counts presses without naming anyone and carries the job's names itself.
ANONYMOUS_TABLES = frozenset({ApplyClick.__tablename__})


@dataclass(frozen=True)
class Periods:
    """How long jobs are kept: with a publication date (or an impossible one), and without."""

    dated: timedelta
    undated: timedelta


# --- age -----------------------------------------------------------------------------------------


def believable(published_at: datetime, first_seen_at: datetime) -> bool:
    return first_seen_at - OLDEST_BELIEVABLE <= published_at <= first_seen_at + FUTURE_TOLERANCE


def date_kind() -> ColumnElement[str]:
    """``dated``, ``undated``, ``too_old`` or ``in_future``: what the stored date is worth."""
    date = freshness.original_date()
    return case(
        (date.is_(None), "undated"),
        (date < Job.first_seen_at - OLDEST_BELIEVABLE, "too_old"),
        (date > Job.first_seen_at + FUTURE_TOLERANCE, "in_future"),
        else_="dated",
    )


def age_from() -> ColumnElement[Any]:
    """SQL: the day a job's age is counted from."""
    return case((date_kind() == "dated", freshness.original_date()), else_=Job.first_seen_at)


# --- what may go ---------------------------------------------------------------------------------


def protecting_columns() -> list[Any]:
    """Columns that refer to a job on behalf of a user, an operator or another job.

    Hidden and viewed jobs carry no foreign key (``models.personal._JobMark``), so columns
    are also recognised by their name."""
    jobs = Job.__table__
    columns = []
    for table in Job.metadata.sorted_tables:
        if table is jobs or table.name in DERIVED_TABLES | ANONYMOUS_TABLES:
            continue
        columns += [
            column
            for column in table.columns
            if column.name == "job_id" or any(fk.column is jobs.c.id for fk in column.foreign_keys)
        ]
    return columns


def past_retention(now: datetime, keep: Periods) -> ColumnElement[bool]:
    return case(
        (freshness.original_date().is_(None), Job.first_seen_at < now - keep.undated),
        else_=age_from() < now - keep.dated,
    )


def removable(now: datetime, keep: Periods) -> ColumnElement[bool]:
    other = aliased(Job)
    review = JobDuplicateCandidate
    return and_(
        past_retention(now, keep),
        *[~exists().where(column == Job.id) for column in protecting_columns()],
        ~exists().where(other.duplicate_of_job_id == Job.id),
        # The mark must stay for good: the publisher objected.
        ~exists().where(
            JobSource.job_id == Job.id, JobSource.source_fingerprint == takedown.TAKEN_DOWN
        ),
        # What the detector merged by itself is derived; what a person decided is not.
        ~exists().where(
            or_(review.job_a_id == Job.id, review.job_b_id == Job.id),
            review.decided_at.is_not(None),
            or_(review.decided_by.is_(None), review.decided_by.not_like("system:%")),
        ),
    )


# --- removed listings ----------------------------------------------------------------------------


def _key(value: str) -> UUID:
    return UUID(hashlib.md5(value.encode(), usedforsecurity=False).hexdigest())


def listing_key(source_id: UUID, external_id: str | None, url: str) -> UUID:
    """What identifies a listing within its source: its number there, else its address."""
    return _key(f"{source_id}:id:{external_id}" if external_id else f"{source_id}:url:{url}")


def url_key(url: str) -> UUID:
    """The same advert at any source whose addresses stand for one job each."""
    return _key(f"url:{url}")


def _content_key(job: str) -> str:
    """SQL: employer, title, place and text, as ``freshness`` compares a repost.
    NULL where the text says too little to compare."""
    return rf"""
        CASE WHEN {job}.company_id IS NOT NULL
              AND length({job}.description) >= {freshness.SAME_TEXT_FROM}
        THEN CAST(md5(concat_ws('|', {job}.company_id, {title_key_sql(f"{job}.title")},
            lower(coalesce({job}.country_code, '')), lower(coalesce({job}.city, '')),
            CASE WHEN coalesce({job}.city, '') = ''
                 THEN lower(coalesce({job}.location_text, '')) ELSE '' END,
            btrim(regexp_replace(lower({job}.description), '\s+', ' ', 'g')))) AS uuid)
        END"""


_REMEMBER = text(
    f"""
    INSERT INTO removed_listings
        (listing_key, url_key, content_key, published_at, last_seen_at, removed_at)
    SELECT CAST(md5(CAST(l.source_id AS text) || CASE
                   WHEN coalesce(l.external_job_id, '') <> '' THEN ':id:' || l.external_job_id
                   ELSE ':url:' || l.canonical_url END) AS uuid),
           CASE WHEN l.url_is_job_specific
                THEN CAST(md5('url:' || l.canonical_url) AS uuid) END,
           {_content_key("j")},
           -- Without a date to rely on: the job existed when it was first seen.
           CASE WHEN j.published_at IS NOT NULL
                 AND least(j.published_at, j.original_published_at)
                     BETWEEN j.first_seen_at - CAST(:oldest AS interval)
                         AND j.first_seen_at + CAST(:future AS interval)
                THEN least(j.published_at, j.original_published_at)
                ELSE j.first_seen_at END,
           l.last_seen_at, :now
    FROM job_sources l JOIN jobs j ON j.id = l.job_id
    WHERE j.id = ANY(:job_ids)
    ON CONFLICT (listing_key) DO UPDATE SET
        url_key = excluded.url_key,
        content_key = excluded.content_key,
        published_at = least(removed_listings.published_at, excluded.published_at),
        last_seen_at = greatest(removed_listings.last_seen_at, excluded.last_seen_at),
        removed_at = excluded.removed_at
    """  # noqa: S608 - constants only
)


def seen_again(
    session: Session, now: datetime, keys: Iterable[UUID], url_keys: Iterable[UUID]
) -> tuple[set[UUID], set[UUID]]:
    """Which of these listing and address keys belong to removed jobs.

    A listing that is still returned stays remembered: its last sighting moves on."""
    gone = RemovedListing
    rows = session.execute(
        select(gone.listing_key, gone.url_key, gone.last_seen_at).where(
            or_(gone.listing_key.in_(list(keys)), gone.url_key.in_(list(url_keys)))
        )
    ).all()
    outdated = sorted(row.listing_key for row in rows if row.last_seen_at < now - SIGHTING_INTERVAL)
    if outdated:
        session.execute(
            gone.__table__.update().where(gone.listing_key.in_(outdated)).values(last_seen_at=now)
        )
    return {row.listing_key for row in rows}, {row.url_key for row in rows if row.url_key}


_INHERIT = text(
    f"""
    WITH added AS MATERIALIZED (
        SELECT j.id, {_content_key("j")} AS content_key FROM jobs j WHERE j.id = ANY(:job_ids)
    ), reposts AS (
        SELECT added.id, min(gone.published_at) AS first_date
        FROM added JOIN removed_listings gone ON gone.content_key = added.content_key
        GROUP BY added.id
    )
    UPDATE jobs SET
        original_published_at = least(jobs.original_published_at, reposts.first_date),
        listed_at = coalesce(
            greatest(least(jobs.published_at, jobs.original_published_at, reposts.first_date),
                     jobs.recruited_at),
            jobs.first_seen_at
        ),
        updated_at = :now
    FROM reposts
    WHERE jobs.id = reposts.id
      AND jobs.published_at IS NOT NULL
      AND reposts.first_date < least(jobs.published_at, jobs.original_published_at)
    """  # noqa: S608 - constants only
)


def inherit_removed_dates(session: Session, now: datetime, job_ids: Collection[UUID]) -> int:
    """``freshness.inherit_original_dates`` for adverts whose first posting was removed."""
    if not job_ids or not session.scalar(
        select(exists().where(RemovedListing.content_key.is_not(None)))
    ):
        return 0
    return session.execute(_INHERIT, {"job_ids": list(job_ids), "now": now}).rowcount or 0


def forget(session: Session, *, now: datetime) -> int:
    """Drop what no source has returned for ``REMEMBERED_FOR``."""
    return (
        session.execute(
            delete(RemovedListing).where(RemovedListing.last_seen_at < now - REMEMBERED_FOR)
        ).rowcount
        or 0
    )


# --- the run -------------------------------------------------------------------------------------


@dataclass
class RetentionResult:
    enabled: bool
    eligible: int = 0
    removed: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def count_removable(session: Session, *, now: datetime, keep: Periods) -> int:
    return session.scalar(select(func.count()).select_from(Job).where(removable(now, keep))) or 0


def remove_batch(session: Session, *, now: datetime, keep: Periods, limit: int = 500) -> int:
    """Remove up to ``limit`` jobs in the caller's transaction."""
    condition = removable(now, keep)
    ids = list(
        session.scalars(
            select(Job.id)
            .where(condition)
            .order_by(Job.first_seen_at, Job.id)
            .limit(limit)
            .with_for_update(of=Job, skip_locked=True)
        )
    )
    if not ids:
        return 0
    # The lock blocks new references; this second look sees any that were committed while
    # the first one was choosing rows.
    ids = list(session.scalars(select(Job.id).where(Job.id.in_(ids), condition)))
    session.execute(
        _REMEMBER,
        {"job_ids": ids, "now": now, "oldest": OLDEST_BELIEVABLE, "future": FUTURE_TOLERANCE},
    )
    return (
        session.execute(
            delete(Job).where(Job.id.in_(ids)).execution_options(synchronize_session=False)
        ).rowcount
        or 0
    )


# --- dry run -------------------------------------------------------------------------------------


def report(session: Session, *, now: datetime, keep: Periods) -> dict[str, Any]:
    """What retention would do now, by the same conditions as the real run. Changes nothing."""
    kind = date_kind()
    age = func.extract("epoch", now - age_from()) / 86400.0
    old, gone = past_retention(now, keep), removable(now, keep)

    def count(*conditions: Any) -> Any:
        return func.count().filter(*conditions)

    rows = session.execute(
        select(
            Source.source_key,
            func.count().label("jobs"),
            count(kind == "undated").label("undated"),
            count(kind.in_(("too_old", "in_future"))).label("invalid_date"),
            count(age <= 7).label("up_to_7_days"),
            count(age > 7, age <= 14).label("8_to_14_days"),
            count(age > 14, age <= 30).label("15_to_30_days"),
            count(age > 30, age <= 60).label("31_to_60_days"),
            count(age > 60).label("over_60_days"),
            count(old).label("past_retention"),
            count(gone).label("to_remove"),
            count(gone, kind == "undated").label("undated_to_remove"),
            count(old, ~gone).label("past_retention_but_kept"),
        )
        .select_from(Job)
        .outerjoin(Source, Source.id == Job.primary_source_id)
        .group_by(Source.source_key)
        .order_by(func.count().desc(), Source.source_key)
    ).all()
    sources = [dict(row._mapping) for row in rows]
    totals = {
        name: sum(source[name] for source in sources)
        for name in (sources[0] if sources else {})
        if name != "source_key"
    }
    return {
        "retention_days": keep.dated.days,
        "undated_retention_days": keep.undated.days,
        "totals": totals,
        "sources": sources,
        # Jobs in the catalogue that records refer to. One job can be in several.
        "referred_to_by": {
            column.table.name: {
                "jobs": jobs,
                "past_retention": past,
            }
            for column in protecting_columns()
            for jobs, past in session.execute(
                select(func.count(), count(old)).where(exists().where(column == Job.id))
            )
        },
        "removed_listings_remembered": session.scalar(
            select(func.count()).select_from(RemovedListing)
        ),
    }

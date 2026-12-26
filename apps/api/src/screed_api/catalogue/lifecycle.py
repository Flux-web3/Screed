"""Job lifecycle and freshness.

States: ``open`` → ``possibly_stale`` → ``closed`` (and back to ``open`` when a
source lists the job again — ingestion does that directly). This module
never deletes jobs; see ``catalogue.retention``.

* **expired** — the source-stated ``closes_at`` has passed → ``closed``.
* **possibly_stale** — no listing is active (every listing has been missing
  from its full-snapshot source), or the job has not been verified by any
  source for ``stale_after``.
* **delisted** — every listing has been missing for at least ``close_after``
  → ``closed``.
* **unverified** — not verified by any source for ``close_after`` → ``closed``,
  unless it is listed by a source that only ever returns part of its jobs
  (``SourcePolicy.close_when_unseen=False``): absence proves nothing there, so
  the job stays ``possibly_stale``, out of the search, until its closing date.

**Windowed feeds.** Some sources only return recently published listings
(``SourcePolicy.feed_window_days``) and state when each listing ends. Not being
seen again then means nothing, so while the stated closing date is ahead such a
job stays ``open`` instead of ageing into ``possibly_stale``/``unverified``, for
at most ``STATED_VALIDITY_LIMIT`` after the source last returned it.

One source dropping a listing never closes a job that another source still
lists. Each rule is one set-based UPDATE that touches only rows whose status
actually changes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from sqlalchemy import and_, exists, func, not_, or_, select, update
from sqlalchemy.orm import Session

from screed_api.catalogue.freshness import is_fresh
from screed_api.models import Job, JobSource, Source

#: How long a windowed source's own closing date is relied on without seeing the
#: listing again (Jobicy listings run 30-31 days from publication).
STATED_VALIDITY_LIMIT = timedelta(days=35)


@dataclass
class LifecycleResult:
    expired: int = 0
    stale: int = 0
    delisted: int = 0
    unverified: int = 0
    reopened: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def _execute(session: Session, statement) -> int:  # noqa: ANN001
    return session.execute(statement.execution_options(synchronize_session=False)).rowcount or 0


def refresh_lifecycle(
    session: Session, *, now: datetime, stale_after: timedelta, close_after: timedelta
) -> LifecycleResult:
    if close_after < stale_after:
        raise ValueError("close_after must be at least stale_after")
    result = LifecycleResult()
    not_closed = Job.status != "closed"
    active_listing = exists().where(JobSource.job_id == Job.id, JobSource.missing_since.is_(None))
    recently_missing = exists().where(
        JobSource.job_id == Job.id,
        or_(JobSource.missing_since.is_(None), JobSource.missing_since > now - close_after),
    )
    verified_since = func.coalesce(Job.last_verified_at, Job.last_seen_at)
    partial_source = exists().where(
        JobSource.job_id == Job.id,
        JobSource.missing_since.is_(None),
        Source.id == JobSource.source_id,
        Source.policy["close_when_unseen"].as_boolean().is_(False),
    )
    # The source itself says the listing still runs, and leaving its feed is normal.
    still_valid = and_(
        Job.closes_at.is_not(None),
        Job.closes_at >= now,
        verified_since >= now - max(STATED_VALIDITY_LIMIT, stale_after),
        exists().where(
            JobSource.job_id == Job.id,
            JobSource.missing_since.is_(None),
            Source.id == JobSource.source_id,
            Source.policy["feed_window_days"].as_integer().is_not(None),
        ),
    )

    result.expired = _execute(
        session,
        update(Job)
        .where(not_closed, Job.closes_at.is_not(None), Job.closes_at < now)
        .values(
            status="closed",
            closed_reason="expired",
            closed_at=now,
            status_changed_at=now,
            content_changed_at=now,
            updated_at=now,
        ),
    )
    result.delisted = _execute(
        session,
        update(Job)
        .where(not_closed, exists().where(JobSource.job_id == Job.id), not_(recently_missing))
        .values(
            status="closed",
            closed_reason="delisted",
            closed_at=now,
            status_changed_at=now,
            content_changed_at=now,
            updated_at=now,
        ),
    )
    result.unverified = _execute(
        session,
        update(Job)
        .where(
            not_closed,
            verified_since < now - close_after,
            not_(still_valid),
            not_(partial_source),
        )
        .values(
            status="closed",
            closed_reason="unverified",
            closed_at=now,
            status_changed_at=now,
            content_changed_at=now,
            updated_at=now,
        ),
    )
    result.stale = _execute(
        session,
        update(Job)
        .where(
            # "unverified" is the Build 1 column default for rows not created by
            # the ingestion pipeline; it ages exactly like "open".
            Job.status.in_(("open", "unverified")),
            or_(
                not_(active_listing),
                and_(verified_since < now - stale_after, not_(still_valid)),
            ),
        )
        .values(
            status="possibly_stale", status_changed_at=now, content_changed_at=now, updated_at=now
        ),
    )
    result.reopened = _execute(
        session,
        update(Job)
        .where(
            Job.status == "possibly_stale",
            active_listing,
            or_(verified_since >= now - stale_after, still_valid),
            or_(Job.closes_at.is_(None), Job.closes_at >= now),
        )
        .values(status="open", status_changed_at=now, content_changed_at=now, updated_at=now),
    )
    return result


def freshness_snapshot(session: Session, now: datetime) -> dict[str, object]:
    """Counts by status plus data-age indicators, for admin observability."""
    by_status = dict(session.execute(select(Job.status, func.count()).group_by(Job.status)).all())
    oldest_verified, newest_seen = session.execute(
        select(func.min(Job.last_verified_at), func.max(Job.last_seen_at)).where(
            Job.status == "open"
        )
    ).one()
    not_offered = session.scalar(
        select(func.count()).where(
            Job.status.in_(("open", "possibly_stale")), is_fresh(now).is_not(True)
        )
    )
    missing_listings = session.scalar(
        select(func.count()).select_from(JobSource).where(JobSource.missing_since.is_not(None))
    )
    return {
        "jobs_by_status": by_status,
        #: Open at the source, but past the 30-day limit or without a publication date.
        "open_but_not_offered": not_offered,
        "synthetic_jobs": session.scalar(select(func.count()).where(Job.is_synthetic.is_(True))),
        "missing_listings": missing_listings,
        "oldest_open_verified_at": oldest_verified,
        "newest_seen_at": newest_seen,
        "oldest_open_verified_age_hours": (
            round((now - oldest_verified).total_seconds() / 3600, 1) if oldest_verified else None
        ),
    }

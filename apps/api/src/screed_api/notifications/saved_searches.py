"""Saved-search alerts: new jobs matching a user's saved search.

Called from ``generation.generate_batch`` for the same eligible users (active,
alerts on and not paused, an active Telegram channel), in the same transaction.
For each saved search with alerts enabled, the catalogue query of
``GET /v1/jobs`` runs with the stored filters, restricted to genuine, open jobs
with an apply link that SCREED found after the search's ``checked_through``
watermark and since the user's ``new_since`` (no backlog, see ``generation``).
Boards publish a job hours before an import finds it, so the publication date
cannot be compared with the watermark. It decides whether the job is recent
enough (``freshness.worth_an_alert``): one published more than
``notify_max_job_age_days`` ago is never alerted, however late it was found,
unless a verified recruitment round started since. The message states the
original date and, separately, the round. An undated job is never alerted.
Rows use the same episode key as an alert through a preference profile, so a
job that both (or two saved searches) find in one run is alerted once:
``uq_notifications_user_job_episode`` makes the second insert a no-op.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select, update
from sqlalchemy.orm import Session, aliased

from screed_api.api.saved_searches import to_params
from screed_api.api.search import build_search
from screed_api.catalogue.freshness import worth_an_alert
from screed_api.catalogue.not_interested import wants_alerts
from screed_api.config import Settings
from screed_api.models import Job, JobSource, Notification, SavedSearch

PER_SEARCH_LIMIT = 20
IMPORT_OVERLAP = timedelta(hours=1)

#: An alert that was cancelled unsent because its round was withdrawn told nobody anything.
#: After an attempt to send it, it can have arrived.
NEVER_TOLD = "round_withdrawn"


def told_sql(alias: str) -> str:
    return (
        f"NOT ({alias}.status = 'cancelled' AND {alias}.status_reason = '{NEVER_TOLD}'"
        f" AND {alias}.attempt_count = 0)"
    )


def _told() -> ColumnElement[bool]:
    return not_(
        and_(
            Notification.status == "cancelled",
            Notification.status_reason == NEVER_TOLD,
            Notification.attempt_count == 0,
        )
    )


def saved_search_values(
    session: Session,
    settings: Settings,
    new_since: dict[UUID, datetime],
    now: datetime,
    limit: int,
    build_row: Callable[..., dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[UUID], bool]:
    """Return (notification rows, searches fully checked, truncated)."""
    searches = list(
        session.scalars(
            select(SavedSearch)
            .where(SavedSearch.user_id.in_(list(new_since)), SavedSearch.alerts_enabled.is_(True))
            .order_by(SavedSearch.user_id, SavedSearch.created_at)
        )
    )
    values: list[dict[str, Any]] = []
    checked: list[UUID] = []
    seen: set[tuple[UUID, UUID]] = set()
    for search in searches:
        remaining = limit - len(values)
        if remaining <= 0:
            return values, checked, True
        try:
            params = to_params(
                search.query, limit=min(PER_SEARCH_LIMIT, remaining), include_synthetic=False
            )
        except ValidationError:
            checked.append(search.id)  # an invalid stored query alerts on nothing
            continue
        statement, _, _ = build_search(params, now)
        duplicate = aliased(Job)
        statement = statement.add_columns(Job.reopened_at).where(
            # A new recruitment round is recorded some time after it started.
            or_(
                Job.first_seen_at > search.checked_through,
                and_(Job.recruited_at.is_not(None), Job.reopened_at > search.checked_through),
            ),
            worth_an_alert(now - timedelta(days=settings.notify_max_job_age_days)),
            func.greatest(Job.first_seen_at, Job.reopened_at) >= new_since[search.user_id],
            or_(Job.closes_at.is_(None), Job.closes_at > now),
            exists().where(JobSource.job_id == Job.id, JobSource.missing_since.is_(None)),
            wants_alerts(search.user_id),
            ~exists().where(
                Notification.user_id == search.user_id, Notification.job_id == Job.id, _told()
            ),
            # Nor about a vacancy the user was alerted to under a merged duplicate.
            ~exists().where(
                Notification.user_id == search.user_id,
                Notification.job_id == duplicate.id,
                duplicate.duplicate_of_job_id == Job.id,
                _told(),
            ),
        )
        rows = session.execute(statement).all()
        if len(rows) > params.limit:
            # More new jobs than one batch: alert on these, re-check later.
            rows = rows[: params.limit]
        else:
            checked.append(search.id)
        for row in rows:
            key = (search.user_id, row.id)
            if key in seen:
                continue
            seen.add(key)
            values.append(build_row(search, row))
    return values, checked, False


def advance(session: Session, search_ids: list[UUID], now: datetime) -> None:
    """Jobs carry the time their import started and appear when it is saved, so the next
    check looks back ``IMPORT_OVERLAP``. Never to before the search was saved or changed."""
    if search_ids:
        session.execute(
            update(SavedSearch)
            .where(SavedSearch.id.in_(search_ids))
            .values(
                checked_through=func.greatest(SavedSearch.checked_through, now - IMPORT_OVERLAP)
            )
            .execution_options(synchronize_session=False)
        )

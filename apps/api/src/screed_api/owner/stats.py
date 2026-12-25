"""The numbers on the owner's dashboard. Counts only: no query here returns a person."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import distinct, func, select, text
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session

from screed_api.models import ApplyClick, User

#: The longest period that can be asked for, in days.
MOST_DAYS = 366
TOP_JOBS = 20


@dataclass(frozen=True)
class Period:
    first_day: date
    last_day: date
    start: datetime
    #: Exclusive, and never later than now.
    end: datetime
    #: As long before ``start`` as this period has lasted, to compare like with like.
    previous_start: datetime
    previous_end: datetime


def period(first: date, last: date, zone: ZoneInfo, now: datetime) -> Period:
    """Whole days in ``zone``; the current day counts up to now."""

    def midnight(day: date) -> datetime:
        return datetime.combine(day, time.min, zone)

    days = (last - first).days + 1
    end = min(midnight(last + timedelta(days=1)), now)
    # A day that is not over is compared with the same part of the earlier day.
    unfinished = midnight(last + timedelta(days=1)) - end
    return Period(
        first,
        last,
        midnight(first),
        end,
        midnight(first - timedelta(days=days)),
        midnight(first) - unfinished,
    )


def _count(session: Session, column: Any, at: Any, start: datetime, end: datetime) -> int:
    return session.scalar(select(func.count(column)).where(at >= start, at < end)) or 0


def users(session: Session, p: Period) -> dict[str, Any]:
    return {
        "total": session.scalar(select(func.count(User.id)).where(User.created_at < p.end)) or 0,
        "total_before": session.scalar(select(func.count(User.id)).where(User.created_at < p.start))
        or 0,
        "registered": _count(session, User.id, User.created_at, p.start, p.end),
        "registered_previous": _count(
            session, User.id, User.created_at, p.previous_start, p.previous_end
        ),
    }


def clicks(session: Session, p: Period) -> dict[str, Any]:
    # A visitor's key changes every day, so this adds up the visitors of each day.
    visitors = distinct(ApplyClick.visitor_day_key)
    at = ApplyClick.clicked_at
    first = session.scalar(select(func.min(at)))
    here = (at >= p.start, at < p.end)
    n, unique = func.count(ApplyClick.id).label("clicks"), func.count(visitors).label("visitors")
    by_source = session.execute(
        select(ApplyClick.source_key, func.max(ApplyClick.source_name).label("name"), n, unique)
        .where(*here)
        .group_by(ApplyClick.source_key)
        .order_by(n.desc(), ApplyClick.source_key)
    ).all()
    latest = func.array_agg(aggregate_order_by(ApplyClick.job_title, at.desc()))
    company = func.array_agg(aggregate_order_by(ApplyClick.company_name, at.desc()))
    by_job = session.execute(
        select(ApplyClick.job_id, latest.label("titles"), company.label("companies"), n, unique)
        .where(*here)
        .group_by(ApplyClick.job_id)
        .order_by(n.desc(), ApplyClick.job_id)
        .limit(TOP_JOBS)
    ).all()
    return {
        "counted_since": first,
        "total": _count(session, ApplyClick.id, at, p.start, p.end),
        "total_previous": _count(session, ApplyClick.id, at, p.previous_start, p.previous_end)
        if first is not None and first <= p.previous_start
        else None,
        "visitors": _count(session, visitors, at, p.start, p.end),
        "jobs": _count(session, distinct(ApplyClick.job_id), at, p.start, p.end),
        "by_source": [
            {"source_key": r.source_key, "name": r.name, "clicks": r.clicks, "visitors": r.visitors}
            for r in by_source
        ],
        "by_job": [
            {
                "job_id": r.job_id,
                "title": r.titles[0],
                "company": r.companies[0],
                "clicks": r.clicks,
                "visitors": r.visitors,
            }
            for r in by_job
        ],
    }


_BY_DAY = """
SELECT ({column} AT TIME ZONE :zone)::date AS day, count(*) AS n, count(DISTINCT {unique}) AS u
FROM {table} WHERE {column} >= :start AND {column} < :end GROUP BY 1
"""


def by_day(session: Session, p: Period, zone: ZoneInfo) -> list[dict[str, Any]]:
    """Every day of the period, days without anything included."""
    bind = {"zone": zone.key, "start": p.start, "end": p.end}
    registered = {
        r.day: r.n
        for r in session.execute(
            text(_BY_DAY.format(table="users", column="created_at", unique="id")), bind
        )
    }
    clicked = {
        r.day: (r.n, r.u)
        for r in session.execute(
            text(
                _BY_DAY.format(table="apply_clicks", column="clicked_at", unique="visitor_day_key")
            ),
            bind,
        )
    }
    days = (p.first_day + timedelta(days=i) for i in range((p.last_day - p.first_day).days + 1))
    return [
        {
            "day": day,
            "registered": registered.get(day, 0),
            "clicks": clicked.get(day, (0, 0))[0],
            "visitors": clicked.get(day, (0, 0))[1],
        }
        for day in days
    ]

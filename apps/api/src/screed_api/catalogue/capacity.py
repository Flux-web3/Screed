"""Storage forecast for a size-limited database (Neon Free: 1 GB per project).

Measured, not assumed: bytes per job come from the real table and index sizes,
arrivals from the last seven days of publication dates, and the time a job stays
open from the sources' own closing dates.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from screed_api.catalogue.retention import REMEMBERED_FOR

MIB = 1024 * 1024
#: Every database, because the limit covers them all, and any login role can store
#: large objects in ``postgres`` too.
TOTAL_BYTES = """(SELECT sum(pg_database_size(oid))::bigint FROM pg_database
    WHERE has_database_privilege(oid, 'CONNECT'))"""
#: Fewer jobs than this give no usable bytes-per-job figure (empty indexes and
#: page overhead dominate).
MIN_JOBS = 200
#: Assumed when no source states closing dates: the lifecycle's own limit.
FALLBACK_OPEN_DAYS = 21.0
#: A row of ``removed_listings`` with its indexes, rounded up.
REMEMBERED_BYTES = 300

_MEASURE = text(
    f"""
    SELECT {TOTAL_BYTES} AS database_bytes,
           pg_total_relation_size('jobs') + pg_total_relation_size('job_sources')
             + pg_total_relation_size('job_matches') AS catalogue_bytes,
           count(*) AS jobs,
           count(*) FILTER (WHERE listed_at >= :since AND listed_at <= :now) AS recent,
           count(*) FILTER (WHERE published_at IS NULL AND listed_at >= :since
                            AND listed_at <= :now) AS recent_undated,
           avg(extract(epoch FROM closes_at - listed_at)) FILTER
             (WHERE closes_at > listed_at) / 86400.0 AS open_days
    FROM jobs
    """  # noqa: S608 - a constant
)


def database_bytes(session: Session) -> int:
    """What counts against the plan's storage limit now."""
    return int(session.scalar(text(f"SELECT {TOTAL_BYTES}")) or 0)  # noqa: S608 - a constant


def project(
    *,
    database_bytes: int,
    catalogue_bytes: int,
    jobs: int,
    jobs_per_day: float,
    open_days: float | None,
    retention_enabled: bool,
    retention_days: int,
    limit_bytes: int,
    undated_per_day: float = 0,
    undated_days: int = 7,
) -> dict[str, Any]:
    """Pure projection from measured figures."""
    result: dict[str, Any] = {
        "limit_bytes": limit_bytes,
        "jobs": jobs,
        "jobs_per_day": round(jobs_per_day, 1),
        "retention_enabled": retention_enabled,
        "retention_days": retention_days,
        "undated_retention_days": undated_days,
        "available": jobs >= MIN_JOBS and jobs_per_day > 0,
    }
    if not result["available"]:
        return result
    per_job = catalogue_bytes / jobs
    # Retention counts from publication, so the days a job is open are part of it. The few
    # jobs that user records keep longer are not forecast.
    dated_per_day = jobs_per_day - undated_per_day
    steady_jobs = max(dated_per_day * retention_days + undated_per_day * undated_days, 1)
    remembered = jobs_per_day * REMEMBERED_FOR.days * REMEMBERED_BYTES
    # Never report less than what is already stored: deleted space is reused,
    # not returned.
    steady_bytes = max(
        int(database_bytes - catalogue_bytes + steady_jobs * per_job + remembered), database_bytes
    )
    days = max(limit_bytes - database_bytes, 0) / (jobs_per_day * per_job)
    result |= {
        "bytes_per_job": round(per_job),
        "average_open_days": round(open_days or FALLBACK_OPEN_DAYS, 1),
        "days_until_limit_without_retention": int(days),
        "steady_state_jobs_with_retention": round(steady_jobs),
        "steady_state_bytes_with_retention": steady_bytes,
        "fits_with_retention": steady_bytes < limit_bytes,
    }
    return result


def forecast(
    session: Session,
    *,
    now: datetime,
    retention_enabled: bool,
    retention_days: int,
    undated_days: int,
    limit_mb: int,
) -> dict[str, Any]:
    row = session.execute(_MEASURE, {"since": now - timedelta(days=7), "now": now}).one()
    return project(
        database_bytes=row.database_bytes,
        catalogue_bytes=row.catalogue_bytes,
        jobs=row.jobs,
        jobs_per_day=row.recent / 7,
        undated_per_day=row.recent_undated / 7,
        open_days=float(row.open_days) if row.open_days is not None else None,
        retention_enabled=retention_enabled,
        retention_days=retention_days,
        undated_days=undated_days,
        limit_bytes=limit_mb * MIB,
    )


def is_low(result: dict[str, Any], *, warn_days: int = 21) -> bool:
    """Whether the operator must act: storage will run out."""
    if not result["available"]:
        return False
    if result["retention_enabled"]:
        return not result["fits_with_retention"]
    return result["days_until_limit_without_retention"] < warn_days

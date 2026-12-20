"""Source coverage and data-quality analytics over persisted ingestion data (Batch 9).

Read-only. Every figure is an aggregate computed in PostgreSQL; no table is
loaded into memory. Counting rules (docs/SOURCE_COVERAGE.md):

* **Eligible listing**: a ``job_sources`` row whose source is ``live`` and
  whose job is not ``is_synthetic``. Fixture sources and synthetic jobs are
  excluded twice over, and their counts are reported separately so it is clear
  what was left out.
* **Listing-level** counts count eligible listings. **Job-level** counts count
  distinct jobs with at least one eligible listing. A job listed by two sources
  is one job and two listings.
* **Active** (the default scope): the listing is not marked missing and the job
  is not closed. ``include_closed`` widens the scope to every eligible listing.
* **Country**: only ``jobs.country_code`` values of two upper-case letters,
  which the ingestion contract validated as ISO 3166-1 alpha-2 and which come
  from the source (never from company names or free-text locations). Anything
  else is *unknown*, never a country.
* **Not measurable**: with no eligible listings, coverage is reported as not
  measurable and the metrics are ``null``, not zero.
* No composite quality score: only the underlying counts.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

#: Shared scope. ``:source_key`` NULL means every live source.
_ELIGIBLE = """
    eligible AS (
        SELECT l.id AS listing_id, l.job_id, l.source_id, l.last_seen_at, l.missing_since
        FROM job_sources l
        JOIN sources s ON s.id = l.source_id
        JOIN jobs j ON j.id = l.job_id
        WHERE s.source_kind = 'live'
          AND NOT j.is_synthetic
          AND (CAST(:source_key AS text) IS NULL OR s.source_key = :source_key)
          AND (:include_closed OR (l.missing_since IS NULL AND j.status <> 'closed'))
    ),
    eligible_jobs AS (SELECT DISTINCT job_id FROM eligible)
"""

_KNOWN_COUNTRY = "j.country_code ~ '^[A-Z]{2}$'"

#: ISO 3166-1 alpha-2 codes of African countries and territories (UN M49 Africa).
AFRICA_COUNTRIES = (
    "DZ AO BJ BW BF BI CV CM CF TD KM CG CD CI DJ EG GQ ER SZ ET GA GM GH GN GW KE LS LR LY "
    "MG MW ML MR MU YT MA MZ NA NE NG RE RW SH ST SN SC SL SO ZA SS SD TZ TG TN UG EH ZM ZW"
).split()

#: Market segments SCREED reports on. "global_remote" is a remote job with no
#: stated country: SCREED does not infer eligibility it was not given.
_MARKETS = text(
    f"""
    WITH {_ELIGIBLE}
    SELECT
        count(*) AS jobs,
        count(*) FILTER (WHERE j.country_code = 'NG') AS nigeria,
        count(*) FILTER (WHERE j.country_code = ANY(:africa)) AS africa,
        count(*) FILTER (WHERE j.country_code = ANY(:africa) AND j.work_mode = 'remote')
            AS africa_remote,
        count(*) FILTER (WHERE j.work_mode = 'remote' AND j.country_code IS NULL)
            AS global_remote,
        count(*) FILTER (WHERE j.work_mode = 'remote') AS remote_any,
        count(*) FILTER (WHERE j.salary_min IS NOT NULL OR j.salary_max IS NOT NULL)
            AS salary_disclosed,
        count(*) FILTER (WHERE j.status = 'possibly_stale') AS possibly_stale
    FROM eligible_jobs e JOIN jobs j ON j.id = e.job_id
    """
)

_TOTALS = text(
    f"""
    WITH {_ELIGIBLE}
    SELECT
        (SELECT count(*) FROM eligible) AS listings,
        (SELECT count(*) FROM eligible_jobs) AS jobs,
        (SELECT count(DISTINCT source_id) FROM eligible) AS sources,
        (SELECT count(*) FROM (
            SELECT job_id FROM eligible GROUP BY job_id HAVING count(*) > 1) m
        ) AS jobs_with_multiple_listings
    """
)

#: What the scope left out (same source filter, ignoring the live/synthetic rule).
_EXCLUDED = text(
    """
    SELECT
        count(*) FILTER (WHERE s.source_kind <> 'live') AS fixture_source_listings,
        count(*) FILTER (WHERE s.source_kind = 'live' AND j.is_synthetic)
            AS synthetic_job_listings
    FROM job_sources l
    JOIN sources s ON s.id = l.source_id
    JOIN jobs j ON j.id = l.job_id
    WHERE (CAST(:source_key AS text) IS NULL OR s.source_key = :source_key)
      AND (:include_closed OR (l.missing_since IS NULL AND j.status <> 'closed'))
    """
)

_BY_SOURCE = text(
    f"""
    WITH {_ELIGIBLE}
    SELECT s.source_key, count(*) AS listings, count(DISTINCT e.job_id) AS jobs,
           s.last_success_at
    FROM eligible e JOIN sources s ON s.id = e.source_id
    GROUP BY s.source_key, s.last_success_at
    ORDER BY listings DESC, s.source_key
    """
)

_COUNTRIES = text(
    f"""
    WITH {_ELIGIBLE}
    SELECT CASE WHEN {_KNOWN_COUNTRY} THEN j.country_code END AS country,
           count(DISTINCT j.id) AS jobs, count(*) AS listings
    FROM eligible e JOIN jobs j ON j.id = e.job_id
    GROUP BY 1
    ORDER BY jobs DESC, country NULLS LAST
    """
)

_COUNTRY_BY_SOURCE = text(
    f"""
    WITH {_ELIGIBLE}
    SELECT s.source_key, CASE WHEN {_KNOWN_COUNTRY} THEN j.country_code END AS country,
           count(*) AS listings
    FROM eligible e
    JOIN jobs j ON j.id = e.job_id
    JOIN sources s ON s.id = e.source_id
    GROUP BY 1, 2
    ORDER BY 1, listings DESC, country NULLS LAST
    """
)


def _distribution(column: str) -> Any:
    """Job-level distribution of one enriched field, split by where the value came from."""
    return text(
        f"""
        WITH {_ELIGIBLE}
        SELECT j.{column} AS value,
               j.field_provenance -> '{column}' ->> 'origin' AS origin,
               count(*) AS jobs
        FROM jobs j
        WHERE j.id IN (SELECT job_id FROM eligible_jobs)
        GROUP BY 1, 2
        """  # noqa: S608 - column names are constants from this module
    )


_DISTRIBUTION_FIELDS = ("work_mode", "job_function", "employment_type")

_PUBLISHED = text(
    f"""
    WITH {_ELIGIBLE}
    SELECT
        count(*) FILTER (WHERE j.published_at IS NULL) AS missing,
        count(*) FILTER (WHERE j.published_at > :now) AS in_future,
        count(*) FILTER (WHERE j.published_at <= :now
                           AND j.published_at > :now - interval '7 days') AS days_0_7,
        count(*) FILTER (WHERE j.published_at <= :now - interval '7 days'
                           AND j.published_at > :now - interval '30 days') AS days_8_30,
        count(*) FILTER (WHERE j.published_at <= :now - interval '30 days'
                           AND j.published_at > :now - interval '90 days') AS days_31_90,
        count(*) FILTER (WHERE j.published_at <= :now - interval '90 days') AS over_90_days
    FROM jobs j
    WHERE j.id IN (SELECT job_id FROM eligible_jobs)
    """
)

_LAST_SEEN = text(
    f"""
    WITH {_ELIGIBLE}
    SELECT
        count(*) FILTER (WHERE last_seen_at > :now - interval '1 day') AS within_1_day,
        count(*) FILTER (WHERE last_seen_at <= :now - interval '1 day'
                           AND last_seen_at > :now - interval '7 days') AS days_1_7,
        count(*) FILTER (WHERE last_seen_at <= :now - interval '7 days'
                           AND last_seen_at > :now - interval '30 days') AS days_7_30,
        count(*) FILTER (WHERE last_seen_at <= :now - interval '30 days') AS over_30_days,
        count(*) FILTER (WHERE missing_since IS NOT NULL) AS marked_missing
    FROM eligible
    """
)

#: Per-source completeness of the job each listing belongs to (listing-level).
_COMPLETENESS = text(
    f"""
    WITH {_ELIGIBLE}
    SELECT s.source_key,
        count(*) AS listings,
        count(*) FILTER (WHERE NOT ({_KNOWN_COUNTRY}) OR j.country_code IS NULL)
            AS missing_country,
        count(*) FILTER (WHERE j.country_code IS NULL AND j.city IS NULL
                           AND j.location_text IS NULL) AS missing_location,
        count(*) FILTER (WHERE j.salary_min IS NULL AND j.salary_max IS NULL)
            AS missing_salary,
        count(*) FILTER (WHERE j.published_at IS NULL) AS missing_published_at,
        count(*) FILTER (WHERE j.work_mode IS NULL OR j.work_mode = 'unknown')
            AS missing_work_mode,
        count(*) FILTER (WHERE j.employment_type IS NULL) AS missing_employment_type,
        count(*) FILTER (WHERE j.job_function IS NULL) AS missing_job_function
    FROM eligible e
    JOIN jobs j ON j.id = e.job_id
    JOIN sources s ON s.id = e.source_id
    GROUP BY s.source_key
    ORDER BY s.source_key
    """
)

_COMPLETENESS_FIELDS = (
    "missing_country",
    "missing_location",
    "missing_salary",
    "missing_published_at",
    "missing_work_mode",
    "missing_employment_type",
    "missing_job_function",
)


def _params(source_key: str | None, include_closed: bool, now: datetime) -> dict[str, Any]:
    return {"source_key": source_key, "include_closed": include_closed, "now": now}


def _origin_bucket(origin: str | None) -> str:
    if origin == "source":
        return "source_declared"
    if origin in {"inferred", "extracted"}:
        return "rule_derived"
    return "no_provenance"


def _distribution_rows(session: Session, column: str, params: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, dict[str, int]] = {}
    unknown = 0
    for value, origin, jobs in session.execute(_distribution(column), params):
        if value is None or value == "unknown":
            unknown += jobs
            continue
        bucket = values.setdefault(
            value, {"jobs": 0, "source_declared": 0, "rule_derived": 0, "no_provenance": 0}
        )
        bucket["jobs"] += jobs
        bucket[_origin_bucket(origin)] += jobs
    rows = [{"value": value, **counts} for value, counts in values.items()]
    rows.sort(key=lambda row: (-row["jobs"], row["value"]))
    return {"values": rows, "unknown_jobs": unknown}


def _share(count: int, total: int) -> float | None:
    return round(count / total, 4) if total else None


def coverage_report(
    session: Session,
    *,
    now: datetime,
    source_key: str | None = None,
    include_closed: bool = False,
) -> dict[str, Any]:
    """Coverage of real (live, non-synthetic) persisted listings."""
    params = _params(source_key, include_closed, now)
    excluded = session.execute(_EXCLUDED, params).mappings().one()
    totals = session.execute(_TOTALS, params).mappings().one()
    scope = {
        "source_key": source_key,
        "include_closed": include_closed,
        "excluded_listings": dict(excluded),
    }
    if totals["listings"] == 0:
        return {
            "generated_at": now,
            "scope": scope,
            "measurable": False,
            "reason": (
                "No listings from a live source are stored in this scope, so coverage cannot "
                "be measured yet. This is not evidence that a market has no jobs."
            ),
            "totals": None,
            "by_source": None,
            "countries": None,
            "country_by_source": None,
            "distributions": None,
            "freshness": None,
            "completeness": None,
            "markets": None,
        }

    countries = list(session.execute(_COUNTRIES, params).mappings())
    known = [dict(row) for row in countries if row["country"] is not None]
    unknown = next((row for row in countries if row["country"] is None), None)
    by_source = [
        dict(row) | {"has_successful_run": row["last_success_at"] is not None}
        for row in session.execute(_BY_SOURCE, params).mappings()
    ]
    completeness = []
    for row in session.execute(_COMPLETENESS, params).mappings():
        listings = row["listings"]
        completeness.append(
            {
                "source_key": row["source_key"],
                "listings": listings,
                **{
                    name: {"count": row[name], "share": _share(row[name], listings)}
                    for name in _COMPLETENESS_FIELDS
                },
            }
        )
    warnings = [
        f"{row['source_key']} has stored listings but no successful run"
        for row in by_source
        if not row["has_successful_run"]
    ]
    return {
        "generated_at": now,
        "scope": scope,
        "measurable": True,
        "reason": None,
        "warnings": warnings,
        "totals": dict(totals),
        "by_source": by_source,
        "countries": {
            "known": known,
            "unknown": {
                "jobs": unknown["jobs"] if unknown else 0,
                "listings": unknown["listings"] if unknown else 0,
            },
            "known_country_jobs_share": _share(
                totals["jobs"] - (unknown["jobs"] if unknown else 0), totals["jobs"]
            ),
        },
        "country_by_source": [
            dict(row) for row in session.execute(_COUNTRY_BY_SOURCE, params).mappings()
        ],
        "distributions": {
            name: _distribution_rows(session, name, params) for name in _DISTRIBUTION_FIELDS
        },
        "freshness": {
            "published_at_jobs": dict(session.execute(_PUBLISHED, params).mappings().one()),
            "last_seen_listings": dict(session.execute(_LAST_SEEN, params).mappings().one()),
        },
        "completeness": completeness,
        "markets": _markets(session, params),
    }


def _markets(session: Session, params: dict[str, Any]) -> dict[str, Any]:
    row = session.execute(_MARKETS, params | {"africa": AFRICA_COUNTRIES}).mappings().one()
    jobs = row["jobs"]
    segments = (
        "nigeria",
        "africa",
        "africa_remote",
        "global_remote",
        "remote_any",
        "salary_disclosed",
        "possibly_stale",
    )
    gaps = [
        f"no live {name.replace('_', ' ')} jobs in scope"
        for name in ("nigeria", "africa", "global_remote")
        if row[name] == 0
    ]
    return {
        "jobs": jobs,
        **{name: {"count": row[name], "share": _share(row[name], jobs)} for name in segments},
        "gaps": gaps,
    }


# --- ingestion quality: runs, rejections, duplicates ---------------------------------------

_RUNS = text(
    """
    SELECT s.source_key, s.source_kind, s.last_success_at, s.last_failure_at,
        count(r.id) AS runs,
        count(r.id) FILTER (WHERE r.status = 'succeeded') AS succeeded,
        count(r.id) FILTER (WHERE r.status = 'partial') AS partial,
        count(r.id) FILTER (WHERE r.status = 'failed') AS failed,
        count(r.id) FILTER (WHERE r.status = 'running') AS running,
        coalesce(sum(r.fetched_count), 0) AS fetched,
        coalesce(sum(r.accepted_count), 0) AS accepted,
        coalesce(sum(r.rejected_count), 0) AS rejected,
        coalesce(sum(r.duplicate_count), 0) AS duplicates_in_run,
        coalesce(sum(r.merged_count), 0) AS merged_across_sources,
        max(r.started_at) FILTER (WHERE r.status IN ('failed', 'partial')) AS last_problem_at
    FROM sources s
    LEFT JOIN source_runs r ON r.source_id = s.id AND r.started_at >= :since
    WHERE (:include_synthetic OR s.source_kind = 'live')
      AND (CAST(:source_key AS text) IS NULL OR s.source_key = :source_key)
    GROUP BY s.id
    ORDER BY s.source_key
    """
)

_REJECTIONS = text(
    """
    SELECT s.source_key, x.reason_code, count(*) AS recorded
    FROM source_run_rejections x
    JOIN source_runs r ON r.id = x.source_run_id
    JOIN sources s ON s.id = r.source_id
    WHERE r.started_at >= :since
      AND (:include_synthetic OR s.source_kind = 'live')
      AND (CAST(:source_key AS text) IS NULL OR s.source_key = :source_key)
    GROUP BY 1, 2
    ORDER BY 1, recorded DESC, 2
    """
)


def quality_report(
    session: Session,
    *,
    now: datetime,
    days: int = 30,
    source_key: str | None = None,
    include_synthetic: bool = False,
) -> dict[str, Any]:
    """Run outcomes, rejection reasons and duplicate counts per source."""
    params = {
        "since": now - timedelta(days=days),
        "source_key": source_key,
        "include_synthetic": include_synthetic,
    }
    reasons: dict[str, dict[str, int]] = {}
    for key, code, count in session.execute(_REJECTIONS, params):
        reasons.setdefault(key, {})[code] = count
    sources = []
    for row in session.execute(_RUNS, params).mappings():
        recorded = reasons.get(row["source_key"], {})
        sources.append(
            dict(row)
            | {
                "synthetic": row["source_kind"] != "live",
                "rejections_by_reason": recorded,
                # Runs record at most INGESTION_MAX_REJECTIONS_RECORDED rejections each.
                "rejections_recorded": sum(recorded.values()),
                "rejection_reasons_complete": sum(recorded.values()) >= row["rejected"],
            }
        )
    return {
        "generated_at": now,
        "window_days": days,
        "since": params["since"],
        "include_synthetic": include_synthetic,
        "sources": sources,
    }

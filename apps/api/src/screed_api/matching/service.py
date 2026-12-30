"""Match persistence and recalculation.

A profile's matches are recalculated

* **fully** when its criteria fingerprint or the scoring model version differ
  from the last run, when it was never calculated, or when the last full run
  is older than ``FULL_REFRESH_AFTER`` (freshness decays with time);
* **incrementally** otherwise: only jobs whose ``content_changed_at`` is newer
  than the profile's watermark (minus ``WATERMARK_OVERLAP``, because ingestion
  stamps changes with its observation time, which can precede its commit).

Candidates are open or possibly-stale jobs recent enough to be offered
(``catalogue.freshness``): at most ``MATCH_MAX_CANDIDATES``, newest first, and beside
them the few that verified evidence from the employer keeps on offer (D-174), never synthetic jobs where fixtures are not allowed. Results with a
category of ``ineligible`` or a score below ``MATCH_MIN_STORED_SCORE`` are not
stored. Each call runs in the caller's transaction; scoring happens in memory
between one candidate query and a constant number of batched writes.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, case, delete, exists, false, func, or_, select, union_all
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, object_session

from screed_api import geo
from screed_api.catalogue import evidence
from screed_api.catalogue.eligibility import open_to
from screed_api.catalogue.freshness import is_fresh
from screed_api.config import Settings
from screed_api.intelligence import description_to_text, roles
from screed_api.intelligence.role_sql import describes
from screed_api.intelligence.titles import OUTSIDE_VOCABULARY
from screed_api.matching.engine import DEFAULT_CONFIG, JobFacts, ScoringConfig, evaluate
from screed_api.models import Job, JobMatch, PreferenceProfile, User
from screed_api.preferences import Criteria, profile_criteria

FULL_REFRESH_AFTER = timedelta(hours=24)
WATERMARK_OVERLAP = timedelta(hours=1)
WRITE_BATCH = 500

_FACT_COLUMNS = (
    Job.id,
    Job.title,
    Job.status,
    Job.listed_at,
    Job.published_at,
    Job.job_function,
    Job.skills,
    Job.seniority,
    Job.employment_type,
    Job.work_mode,
    Job.country_code,
    Job.city,
    Job.location_text,
    Job.remote_scope,
    Job.eligible_countries,
    Job.eligible_regions,
    Job.salary_currency,
    Job.salary_annual_min,
    Job.salary_annual_max,
    Job.quality_score,
    Job.content_changed_at,
    # Only the two parts matching reads: the whole document is much larger.
    Job.field_provenance["job_function"].label("function_provenance"),
    Job.field_provenance["seniority"].label("seniority_provenance"),
)


def _describing(session: Session, wanted: Iterable[str], *jobs: Any) -> dict[UUID, set[str]]:
    """Which of these roles the adverts describe (level 3 of ``roles``), by job."""
    found: dict[UUID, set[str]] = {}
    for role in wanted:
        for job_id in session.scalars(select(Job.id).where(describes(role), *jobs)):
            found.setdefault(job_id, set()).add(role)
    return found


def facts_from_row(
    row: Any, description: str | None = None, described: Iterable[str] = ()
) -> JobFacts:
    """``row`` is a row of the candidate query, or anything with the columns of ``Job``."""
    whole = getattr(row, "field_provenance", None) or {}
    function = getattr(row, "function_provenance", None) or whole.get("job_function") or {}
    level = getattr(row, "seniority_provenance", None) or whole.get("seniority") or {}
    return JobFacts(
        title=row.title,
        status=row.status,
        listed_at=row.listed_at,
        dated=row.published_at is not None,
        job_function=row.job_function,
        also_functions=tuple(function.get("also") or ()),
        function_outside=function.get("reason") == OUTSIDE_VOCABULARY,
        skills=tuple(row.skills or ()),
        seniority=row.seniority,
        also_seniorities=tuple(level.get("also") or ()),
        seniority_from_source=level.get("origin") == "source"
        and (level.get("confidence") or 1) < 1,
        employment_type=row.employment_type,
        work_mode=row.work_mode,
        country_code=row.country_code,
        city=row.city,
        location_text=row.location_text,
        remote_scope=row.remote_scope,
        eligible_countries=tuple(row.eligible_countries or ()),
        eligible_regions=tuple(row.eligible_regions or ()),
        salary_currency=row.salary_currency,
        salary_annual_min=row.salary_annual_min,
        salary_annual_max=row.salary_annual_max,
        quality_score=row.quality_score,
        description_text=description_to_text(description) if description else "",
        describes=frozenset(described),
    )


def facts_for_job(job: Job) -> JobFacts:
    session = object_session(job)
    described = _describing(session, roles.DUTIES, Job.id == job.id) if session else {}
    return facts_from_row(job, job.description, described.get(job.id, ()))


def candidate_query(
    settings: Settings, criteria: Criteria, now: datetime, *, changed_since: datetime | None
) -> Select[Any]:
    columns: list[Any] = list(_FACT_COLUMNS)
    if criteria.excluded_keywords:
        columns.append(Job.description)
    conditions = [is_fresh(now)]
    if changed_since is None:
        conditions.append(Job.status.in_(("open", "possibly_stale")))
        if (criteria.countries or criteria.remote_areas) and not criteria.willing_to_relocate:
            # Pure pre-filter for a hard constraint, so jobs the user cannot take
            # never use up the MATCH_MAX_CANDIDATES budget.
            conditions.append(
                or_(
                    Job.work_mode.is_distinct_from("remote"),
                    # Not said who may apply: the job's own country, if it gives one.
                    and_(
                        or_(Job.remote_scope.is_(None), Job.remote_scope == geo.UNSPECIFIED),
                        or_(Job.country_code.is_(None), Job.country_code.in_(criteria.countries)),
                    ),
                    open_to(criteria.countries, criteria.remote_areas),
                )
            )
    else:
        # Incremental runs also fetch jobs that just closed, so their stored
        # matches are removed.
        conditions.append(Job.content_changed_at > changed_since)
    if not settings.fixture_sources_allowed:
        conditions.append(Job.is_synthetic.is_(False))
    if criteria.employment_types and DEFAULT_CONFIG.employment_type_is_hard:
        # Pure pre-filter for a hard constraint: a known, different type is
        # ineligible anyway; unknown types still go through scoring.
        conditions.append(
            or_(Job.employment_type.is_(None), Job.employment_type.in_(criteria.employment_types))
        )
    candidates = select(*columns).where(and_(*conditions))
    kept = evidence.kept_jobs(now)
    ordinary = (
        candidates.where(Job.id.not_in(kept))
        .order_by(Job.listed_at.desc(), Job.id.desc())
        .limit(settings.match_max_candidates)
    )
    # A job that is recruiting again is as old as its advert (D-174), so among the newest it
    # would be left out, and a full run would delete its matches. An operator checked each of
    # these by hand, so they are few.
    verified = candidates.where(Job.id.in_(kept))
    every = union_all(select(ordinary.subquery()), select(verified.subquery())).subquery()
    return select(every).order_by(every.c.listed_at.desc(), every.c.id.desc())


@dataclass
class RecalculationResult:
    profile_id: UUID
    mode: str  # full | incremental | cleared
    evaluated: int = 0
    stored: int = 0
    removed: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "profile_id": str(self.profile_id),
            "mode": self.mode,
            "evaluated": self.evaluated,
            "stored": self.stored,
            "removed": self.removed,
        }


def needs_full_recalculation(
    profile: PreferenceProfile, now: datetime, config: ScoringConfig = DEFAULT_CONFIG
) -> bool:
    return (
        profile.matches_computed_at is None
        or profile.matches_fingerprint != profile.fingerprint
        or profile.matches_model_version != config.version
        or profile.matches_computed_at < now - FULL_REFRESH_AFTER
    )


def recalculate(
    session: Session,
    settings: Settings,
    profile: PreferenceProfile,
    now: datetime,
    *,
    force_full: bool = False,
    config: ScoringConfig = DEFAULT_CONFIG,
) -> RecalculationResult:
    if not profile.is_active:
        removed = _delete(session, JobMatch.preference_id == profile.id)
        profile.matches_fingerprint = None
        profile.matches_model_version = None
        profile.matches_computed_at = None
        profile.matches_job_watermark = None
        profile.matches_requested_at = None
        return RecalculationResult(profile.id, "cleared", removed=removed)

    criteria = profile_criteria(profile)
    full = force_full or needs_full_recalculation(profile, now, config)
    changed_since = None
    if not full:
        watermark = profile.matches_job_watermark or profile.matches_computed_at
        changed_since = watermark - WATERMARK_OVERLAP if watermark else None
        full = changed_since is None
    result = RecalculationResult(profile.id, "full" if full else "incremental")

    rows = session.execute(
        candidate_query(settings, criteria, now, changed_since=changed_since)
    ).all()
    wanted = {role for title in criteria.titles for role in roles.described_roles(title)}
    described = _describing(session, sorted(wanted), Job.status != "closed")
    keep: list[dict[str, Any]] = []
    drop: list[UUID] = []
    for row in rows:
        outcome = evaluate(
            facts_from_row(row, getattr(row, "description", None), described.get(row.id, ())),
            criteria,
            now,
            config,
        )
        result.evaluated += 1
        if outcome.category == "ineligible" or outcome.score < settings.match_min_stored_score:
            drop.append(row.id)
            continue
        keep.append(
            {
                "preference_id": profile.id,
                "user_id": profile.user_id,
                "job_id": row.id,
                "score": outcome.score,
                "category": outcome.category,
                "model_version": outcome.model_version,
                "preference_fingerprint": profile.fingerprint,
                "job_version": row.content_changed_at,
                "explanation": outcome.explanation(),
                "first_matched_at": now,
                "computed_at": now,
            }
        )
    result.stored = _upsert(session, keep)
    if full:
        # Anything not refreshed in this full run is no longer a match.
        result.removed = _delete(
            session, JobMatch.preference_id == profile.id, JobMatch.computed_at < now
        )
    else:
        removed = 0
        for chunk in _chunks(drop, WRITE_BATCH):
            removed += _delete(
                session, JobMatch.preference_id == profile.id, JobMatch.job_id.in_(chunk)
            )
        # Jobs that aged out of the candidate window are no longer matches.
        aged = select(Job.id).where(~func.coalesce(is_fresh(now), false()))
        removed += _delete(session, JobMatch.preference_id == profile.id, JobMatch.job_id.in_(aged))
        result.removed = removed
    _mark(profile, now, config, watermark=now)
    return result


def _mark(
    profile: PreferenceProfile, now: datetime, config: ScoringConfig, *, watermark: datetime | None
) -> None:
    profile.matches_fingerprint = profile.fingerprint
    profile.matches_model_version = config.version
    profile.matches_computed_at = now
    profile.matches_job_watermark = watermark
    profile.matches_requested_at = None


def _chunks(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _delete(session: Session, *conditions: Any) -> int:
    return session.execute(delete(JobMatch).where(*conditions)).rowcount or 0


def _upsert(session: Session, rows: list[dict[str, Any]]) -> int:
    for chunk in _chunks(rows, WRITE_BATCH):
        statement = pg_insert(JobMatch).values(list(chunk))
        excluded = statement.excluded
        session.execute(
            statement.on_conflict_do_update(
                constraint="uq_job_matches_preference_job",
                set_={
                    "score": excluded.score,
                    "category": excluded.category,
                    "model_version": excluded.model_version,
                    "preference_fingerprint": excluded.preference_fingerprint,
                    "job_version": excluded.job_version,
                    "explanation": excluded.explanation,
                    "computed_at": excluded.computed_at,
                    "previous_score": case(
                        (JobMatch.score != excluded.score, JobMatch.score),
                        else_=JobMatch.previous_score,
                    ),
                    "score_changed_at": case(
                        (JobMatch.score != excluded.score, excluded.computed_at),
                        else_=JobMatch.score_changed_at,
                    ),
                },
            )
        )
    return len(rows)


def current_match_condition(
    profile: PreferenceProfile, now: datetime, config: ScoringConfig = DEFAULT_CONFIG
) -> Any:
    """SQL condition for stored matches that still reflect live inputs."""
    return and_(
        JobMatch.preference_id == profile.id,
        JobMatch.model_version == config.version,
        JobMatch.preference_fingerprint == profile.fingerprint,
        JobMatch.job_version == Job.content_changed_at,
        # Possibly-stale jobs remain listable (their status is shown); closed
        # jobs never count as current matches.
        Job.status.in_(("open", "possibly_stale")),
        # Between two calculations a job can pass the age limit.
        is_fresh(now),
    )


def match_status(profile: PreferenceProfile, config: ScoringConfig = DEFAULT_CONFIG) -> str:
    if not profile.is_active:
        return "inactive"
    if profile.matches_computed_at is None:
        return "never_calculated"
    if (
        profile.matches_fingerprint != profile.fingerprint
        or profile.matches_model_version != config.version
    ):
        return "stale"
    return "current"


def profiles_due(
    session: Session,
    settings: Settings,
    now: datetime,
    limit: int,
    *,
    exclude: Sequence[UUID] = (),
) -> list[PreferenceProfile]:
    """Profiles needing work, least recently calculated first, locked with
    SKIP LOCKED so concurrent workers never process the same profile.

    Active profiles that are due or stale, plus inactive profiles that still
    hold matches (to clear them). ``exclude`` skips profiles already attempted
    in the current run, so one failing profile cannot starve the rest.
    """
    interval = timedelta(minutes=settings.match_refresh_interval_minutes)
    statement = select(PreferenceProfile)
    if exclude:
        statement = statement.where(PreferenceProfile.id.not_in(list(exclude)))
    return list(
        session.scalars(
            statement.join(User, User.id == PreferenceProfile.user_id)
            .where(
                User.status == "active",
                or_(
                    PreferenceProfile.is_active.is_(True),
                    PreferenceProfile.matches_computed_at.is_not(None),
                ),
                or_(
                    PreferenceProfile.matches_computed_at.is_(None),
                    PreferenceProfile.matches_computed_at <= now - interval,
                    PreferenceProfile.matches_fingerprint.is_distinct_from(
                        PreferenceProfile.fingerprint
                    ),
                    PreferenceProfile.matches_model_version.is_distinct_from(
                        DEFAULT_CONFIG.version
                    ),
                    PreferenceProfile.matches_requested_at.is_not(None),
                    # Jobs arrived since: do not leave them to a run hours later.
                    exists().where(Job.content_changed_at > PreferenceProfile.matches_computed_at),
                ),
            )
            .order_by(
                PreferenceProfile.matches_computed_at.asc().nulls_first(), PreferenceProfile.id
            )
            .limit(limit)
            .with_for_update(of=PreferenceProfile, skip_locked=True)
        )
    )

"""Personalised recommendations and match explanations.

* ``GET /v1/me/recommendations`` lists stored matches for one preference
  profile (the default unless ``preference_id`` is given), by score or by
  recency. Only *current* matches are listed: same scoring model, same
  preference fingerprint, same job content version and a job that is still
  listed. A stale or never-calculated profile therefore yields an empty or
  partial list together with ``matching.status``, never outdated scores
  presented as current.
* ``GET /v1/me/matches/{job_id}`` evaluates one job against a profile now and
  returns the full explanation, plus the stored record (with its score
  history fields) and whether that record is current.
* ``POST /v1/me/preferences/{id}/recalculate`` recalculates one profile
  synchronously (bounded by ``MATCH_MAX_CANDIDATES``) and is rate limited per
  user. Routine refreshes are the worker's ``maintenance:matching`` task.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import and_, func, or_, select

from screed_api.api.account_schemas import (
    MatchDetail,
    MatchSummary,
    RecalculationOut,
    RecommendationPage,
    StoredMatch,
)
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit, throttle
from screed_api.api.jobs import summary_fields, with_credits
from screed_api.api.preferences_api import default_profile, matching_state, owned_profile
from screed_api.api.schemas import JobSummary
from screed_api.api.search import LIST_COLUMNS, InvalidCursor, decode_cursor, encode_cursor
from screed_api.catalogue.hidden import not_hidden
from screed_api.matching.engine import DEFAULT_CONFIG, evaluate
from screed_api.matching.service import current_match_condition, facts_for_job, recalculate
from screed_api.models import Company, Job, JobMatch, PreferenceProfile
from screed_api.preferences import load_criteria

router = APIRouter(prefix="/v1/me", tags=["matching"])

Category = Literal["strong", "partial", "weak", "insufficient_information"]
LISTED_STATUSES = ("open", "possibly_stale")


def _profile(db: DbDep, user_id: UUID, preference_id: UUID | None) -> PreferenceProfile:
    if preference_id is not None:
        return owned_profile(db, user_id, preference_id)
    profile = default_profile(db, user_id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No preference profile; create one first")
    return profile


def _invalid_cursor() -> HTTPException:
    return HTTPException(422, "Invalid cursor")


@router.get(
    "/recommendations", response_model=RecommendationPage, summary="Current matches for a profile"
)
def recommendations(
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    preference_id: UUID | None = None,
    sort: Literal["score", "recent"] = "score",
    category: Annotated[list[Category] | None, Query(max_length=4)] = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> RecommendationPage:
    profile = _profile(db, principal.user_id, preference_id)
    state = matching_state(profile)
    if not profile.is_active:
        return RecommendationPage(
            preference_id=profile.id,
            matching=state,
            items=[],
            next_cursor=None,
            sort=sort,
            limit=limit,
        )
    statement = (
        select(
            *LIST_COLUMNS,
            JobMatch.score,
            JobMatch.category,
            JobMatch.explanation,
            JobMatch.first_matched_at,
            JobMatch.computed_at,
            JobMatch.previous_score,
            JobMatch.score_changed_at,
        )
        .join(Job, Job.id == JobMatch.job_id)
        .outerjoin(Company, Company.id == Job.company_id)
        .where(
            current_match_condition(profile),
            JobMatch.user_id == principal.user_id,
            not_hidden(principal.user_id),
        )
    )
    if not settings.fixture_sources_allowed:
        statement = statement.where(Job.is_synthetic.is_(False))
    if category:
        statement = statement.where(JobMatch.category.in_(category))
    if min_score is not None:
        statement = statement.where(JobMatch.score >= min_score)

    key_column: Any = JobMatch.score if sort == "score" else JobMatch.first_matched_at
    if cursor:
        try:
            payload = decode_cursor(cursor, sort)  # type: ignore[arg-type]
            after_id = UUID(payload["i"])
            raw = payload["k"]
            after_key: Any = int(raw) if sort == "score" else _parse_time(raw)
        except (InvalidCursor, KeyError, TypeError, ValueError):
            raise _invalid_cursor() from None
        statement = statement.where(
            or_(key_column < after_key, and_(key_column == after_key, JobMatch.job_id < after_id))
        )
    rows = db.execute(
        statement.order_by(key_column.desc(), JobMatch.job_id.desc()).limit(limit + 1)
    ).all()
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        key = last.score if sort == "score" else last.first_matched_at.isoformat()
        next_cursor = encode_cursor({"s": sort, "k": key, "i": str(last.id)})
    items = [
        MatchSummary(
            job=JobSummary(**summary_fields(row, row.company_name)),
            score=row.score,
            category=row.category,
            summary=row.explanation.get("summary", ""),
            matched=list(row.explanation.get("matched", [])),
            unmatched=list(row.explanation.get("unmatched", [])),
            missing_information=list(row.explanation.get("missing_information", [])),
            first_matched_at=row.first_matched_at,
            computed_at=row.computed_at,
            previous_score=row.previous_score,
            score_changed_at=row.score_changed_at,
        )
        for row in rows
    ]
    with_credits(db, [item.job for item in items])
    return RecommendationPage(
        preference_id=profile.id,
        matching=state,
        items=items,
        next_cursor=next_cursor,
        sort=sort,
        limit=limit,
    )


def _parse_time(raw: str) -> Any:
    from datetime import datetime

    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        raise ValueError("cursor time must be timezone-aware")
    return value


@router.get("/matches/{job_id}", response_model=MatchDetail, summary="Explain one job's match")
def match_detail(
    job_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    preference_id: UUID | None = None,
) -> MatchDetail:
    profile = _profile(db, principal.user_id, preference_id)
    job = db.get(Job, job_id)
    if job is None or (job.is_synthetic and not settings.fixture_sources_allowed):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    company_name = db.scalar(select(Company.name).where(Company.id == job.company_id))
    result = evaluate(facts_for_job(job), load_criteria(profile.criteria), now)
    stored_row = db.scalar(
        select(JobMatch).where(JobMatch.preference_id == profile.id, JobMatch.job_id == job.id)
    )
    stored = None
    if stored_row is not None:
        stored = StoredMatch(
            score=stored_row.score,
            category=stored_row.category,
            model_version=stored_row.model_version,
            is_current=(
                profile.is_active
                and stored_row.model_version == DEFAULT_CONFIG.version
                and stored_row.preference_fingerprint == profile.fingerprint
                and stored_row.job_version == job.content_changed_at
                and job.status in LISTED_STATUSES
            ),
            first_matched_at=stored_row.first_matched_at,
            computed_at=stored_row.computed_at,
            previous_score=stored_row.previous_score,
            score_changed_at=stored_row.score_changed_at,
        )
    return MatchDetail(
        job=with_credits(db, [JobSummary(**summary_fields(job, company_name))])[0],
        preference_id=profile.id,
        evaluation=result.explanation(),
        stored=stored,
    )


@router.post(
    "/preferences/{profile_id}/recalculate",
    response_model=RecalculationOut,
    summary="Recalculate a profile's matches now",
)
def recalculate_profile(
    profile_id: UUID,
    request: Request,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> RecalculationOut:
    profile = owned_profile(db, principal.user_id, profile_id, lock=True)
    throttle(
        request,
        "match_recalculation",
        str(principal.user_id),
        settings.match_recalculations_per_hour,
        3600.0,
    )
    result = recalculate(db, settings, profile, now, force_full=True)
    commit(db, settings)
    db.refresh(profile)
    return RecalculationOut(
        preference_id=profile.id,
        mode=result.mode,
        evaluated=result.evaluated,
        stored=result.stored,
        removed=result.removed,
        shown=db.scalar(
            select(func.count())
            .select_from(JobMatch)
            .join(Job, Job.id == JobMatch.job_id)
            .where(current_match_condition(profile), not_hidden(principal.user_id))
        )
        or 0,
        matching=matching_state(profile),
    )

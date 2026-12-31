"""Personalised recommendations and match explanations.

* ``GET /v1/me/recommendations`` lists stored matches for one preference
  profile (the default unless ``preference_id`` is given), by score or by
  recency. Only *current* matches are listed: same scoring model, same
  preference fingerprint, same job content version and a job that is still
  listed. A stale or never-calculated profile therefore yields an empty or
  partial list together with ``matching.status``, never outdated scores
  presented as current.
* ``GET /v1/me/recommendations/new`` lists the ones that are new since the previous
  visit (``matching.visits``); ``POST /v1/me/matches/visit`` records a visit.
* ``GET /v1/me/recommendations/places`` counts the current matches by location, for the
  ``place`` filter of the list.
* ``GET /v1/me/matches/{job_id}`` evaluates one job against a profile now and
  returns the full explanation, plus the stored record (with its score
  history fields) and whether that record is current.
* ``POST /v1/me/preferences/{id}/recalculate`` recalculates one profile
  synchronously (bounded by ``MATCH_MAX_CANDIDATES``) and is rate limited per
  user. Routine refreshes are the worker's ``maintenance:matching`` task.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import Select, and_, func, or_, select, tuple_
from sqlalchemy.orm import Session

from screed_api import geo
from screed_api.api.account_schemas import (
    EducationFit,
    MatchDetail,
    MatchPlace,
    MatchPlaces,
    MatchSummary,
    MatchVisitIn,
    NewMatches,
    RecalculationOut,
    RecommendationPage,
    StoredMatch,
)
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit, throttle
from screed_api.api.jobs import summary_fields, with_credits, with_marks
from screed_api.api.preferences_api import default_profile, matching_state, owned_profile
from screed_api.api.schemas import JobSummary
from screed_api.api.search import LIST_COLUMNS, InvalidCursor, decode_cursor, encode_cursor
from screed_api.catalogue.eligibility import UNSTATED, in_places, is_place, places_of
from screed_api.catalogue.freshness import availability, is_dated, posted_within
from screed_api.catalogue.hidden import not_hidden
from screed_api.catalogue.not_interested import not_unwanted
from screed_api.intelligence import education
from screed_api.matching import visits
from screed_api.matching.engine import DEFAULT_CONFIG, evaluate
from screed_api.matching.service import current_match_condition, facts_for_job, recalculate
from screed_api.models import (
    Company,
    Job,
    JobMatch,
    PreferenceProfile,
    ProfileEducation,
    UserProfile,
)
from screed_api.preferences import profile_criteria

router = APIRouter(prefix="/v1/me", tags=["matching"])

Category = Literal["strong", "partial", "weak", "insufficient_information"]
#: The order of the list by score.
BEST_FIRST = (JobMatch.score.desc(), JobMatch.job_id.desc())
_NEW = "new"
PostedWithin = Annotated[
    int | None,
    Query(ge=1, le=30, description="By publication date; leave away for every current match"),
]
_AREA_LABELS = {geo.WORLDWIDE: "Worldwide", UNSTATED: "Location not stated"}


def _profile(db: DbDep, user_id: UUID, preference_id: UUID | None) -> PreferenceProfile:
    if preference_id is not None:
        return owned_profile(db, user_id, preference_id)
    profile = default_profile(db, user_id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No preference profile; create one first")
    return profile


def _listed(profile: PreferenceProfile, settings: SettingsDep, now: datetime) -> Select[Any]:
    """The profile's current matches that its owner has not hidden, in no order yet."""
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
            current_match_condition(profile, now),
            JobMatch.user_id == profile.user_id,
            not_hidden(profile.user_id),
        )
    )
    if not settings.fixture_sources_allowed:
        statement = statement.where(Job.is_synthetic.is_(False))
    return statement


def _new_matches(
    db: DbDep, profile: PreferenceProfile, settings: SettingsDep, now: datetime
) -> Select[Any] | None:
    """Those found since the last visit, without the jobs the user is not interested in."""
    since = visits.since_last_visit(db, profile.id, now) if profile.is_active else None
    return (
        None
        if since is None
        else _listed(profile, settings, now).where(
            visits.is_new(profile, since, now), not_unwanted(profile.user_id)
        )
    )


def _narrowed(
    statement: Select[Any],
    category: Sequence[str] | None,
    min_score: int | None,
    posted_within_days: int | None,
    now: datetime,
) -> Select[Any]:
    if category:
        statement = statement.where(JobMatch.category.in_(category))
    if min_score is not None:
        statement = statement.where(JobMatch.score >= min_score)
    if posted_within_days is not None:
        statement = statement.where(posted_within(now, posted_within_days))
    return statement


def _summaries(db: DbDep, rows: Sequence[Any], user_id: UUID, now: datetime) -> list[MatchSummary]:
    items = [
        MatchSummary(
            job=JobSummary(**summary_fields(row, row.company_name, now)),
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
    with_marks(db, with_credits(db, [item.job for item in items]), user_id)
    return items


def _invalid_cursor() -> HTTPException:
    return HTTPException(422, "Invalid cursor")


@router.get(
    "/recommendations", response_model=RecommendationPage, summary="Current matches for a profile"
)
def recommendations(
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    preference_id: UUID | None = None,
    sort: Annotated[
        Literal["score", "recent", "posted"],
        Query(description="Best match, newest match, or latest date posted first"),
    ] = "score",
    category: Annotated[list[Category] | None, Query(max_length=4)] = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    posted_within_days: PostedWithin = None,
    wanted: Annotated[
        bool, Query(description='Leave out the jobs marked "Not interested", as Home does')
    ] = False,
    place: Annotated[
        list[str] | None,
        Query(
            max_length=40,
            description="Country codes, remote areas (worldwide, emea, …) or 'unstated'; any of them",
        ),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
    without_new: Annotated[
        int,
        Query(ge=0, le=50, description="Leave out the first this many of the new matches"),
    ] = 0,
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
    statement = _listed(profile, settings, now)
    if without_new:
        # Shown above the list already. The others keep their order and their pages.
        above = _new_matches(db, profile, settings, now)
        if above is not None:
            ids = db.scalars(
                above.with_only_columns(JobMatch.job_id).order_by(*BEST_FIRST).limit(without_new)
            ).all()
            statement = statement.where(JobMatch.job_id.not_in(ids))
    if wanted:
        statement = statement.where(not_unwanted(profile.user_id))
    statement = _narrowed(statement, category, min_score, posted_within_days, now)
    if place:
        if unknown := [p for p in place if not is_place(p)]:
            raise HTTPException(422, f"Unknown place: {unknown[0][:40]}")
        statement = statement.where(in_places(place))

    key_name = {"score": "score", "recent": "first_matched_at", "posted": "listed_at"}[sort]
    keys: tuple[Any, ...]
    if sort == "posted":  # the jobs whose advert states no date come last (D-174)
        keys = (is_dated(), Job.listed_at, JobMatch.job_id)
    else:
        keys = (getattr(JobMatch, key_name), JobMatch.job_id)
    if cursor:
        try:
            payload = decode_cursor(cursor, sort)  # type: ignore[arg-type]
            after_id = UUID(payload["i"])
            raw = payload["k"]
            after: tuple[Any, ...] = (int(raw) if sort == "score" else _parse_time(raw), after_id)
        except (InvalidCursor, KeyError, TypeError, ValueError):
            raise _invalid_cursor() from None
        if sort == "posted":
            after = (payload.get("d") is not False, *after)
        statement = statement.where(tuple_(*keys) < after)
    rows = db.execute(statement.order_by(*(key.desc() for key in keys)).limit(limit + 1)).all()
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        key = getattr(last, key_name)
        key = key if sort == "score" else key.isoformat()
        place = {"s": sort, "k": key, "i": str(last.id)}
        next_cursor = encode_cursor({**place, "d": last.published_at is not None})
    items = _summaries(db, rows, principal.user_id, now)
    return RecommendationPage(
        preference_id=profile.id,
        matching=state,
        items=items,
        next_cursor=next_cursor,
        sort=sort,
        limit=limit,
    )


@router.get(
    "/recommendations/places",
    response_model=MatchPlaces,
    summary="Locations to narrow the matches by, with how many each finds",
)
def match_places(
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    preference_id: UUID | None = None,
    category: Annotated[list[Category] | None, Query(max_length=4)] = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    posted_within_days: PostedWithin = None,
) -> MatchPlaces:
    """Areas first, then all countries: those with matches first, then by name."""
    profile = _profile(db, principal.user_id, preference_id)
    counts: Counter[str] = Counter()
    if profile.is_active:
        facts = (
            Job.work_mode,
            Job.remote_scope,
            Job.country_code,
            Job.eligible_countries,
            Job.eligible_regions,
        )
        matches = _narrowed(
            _listed(profile, settings, now), category, min_score, posted_within_days, now
        )
        for *row, count in db.execute(
            matches.with_only_columns(*facts, func.count()).group_by(*facts)
        ):
            for value in places_of(*row):
                counts[value] += count
    criteria = profile_criteria(profile)
    areas = [
        MatchPlace(
            value=area,
            label=_AREA_LABELS.get(area) or geo.places((), [area]),
            name=_AREA_LABELS.get(area) or geo.places((), [area]),
            kind="area",
            count=counts[area],
            in_profile=area in criteria.remote_areas,
        )
        for area in (*geo.AREAS, UNSTATED)
    ]
    countries = [
        MatchPlace(
            value=code,
            label=geo.country_name(code),
            name=name,
            kind="country",
            count=counts[code],
            in_profile=code in criteria.countries,
        )
        for code, name in geo.country_names().items()
    ]
    countries.sort(key=lambda place: (-place.count, place.label))
    return MatchPlaces(places=[*areas, *countries])


@router.get(
    "/recommendations/new",
    response_model=NewMatches,
    summary="Matches that are new since the previous visit, best first",
)
def new_recommendations(
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    preference_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 5,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> NewMatches:
    profile = _profile(db, principal.user_id, preference_id)
    after = None
    if cursor:
        try:
            payload = decode_cursor(cursor, _NEW)  # type: ignore[arg-type]
            after = (int(payload["k"]), UUID(payload["i"]))
        except (InvalidCursor, KeyError, TypeError, ValueError):
            raise _invalid_cursor() from None
    page = NewMatches(
        since=None,
        total=0,
        items=[],
        next_cursor=None,
        limit=limit,
        seen_through=profile.matches_computed_at,
    )
    statement = _new_matches(db, profile, settings, now)
    if statement is None:
        return page
    since = visits.since_last_visit(db, profile.id, now)
    page.since = since.seen_at if since else None
    page.total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    if after:
        score, job_id = after
        statement = statement.where(
            or_(JobMatch.score < score, and_(JobMatch.score == score, JobMatch.job_id < job_id))
        )
    rows = db.execute(statement.order_by(*BEST_FIRST).limit(limit + 1)).all()
    if len(rows) > limit:
        rows = rows[:limit]
        page.next_cursor = encode_cursor({"s": _NEW, "k": rows[-1].score, "i": str(rows[-1].id)})
    page.items = _summaries(db, rows, principal.user_id, now)
    return page


@router.post(
    "/matches/visit",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Say that the matches of a profile are on the screen",
)
def record_visit(
    body: MatchVisitIn, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> None:
    profile = owned_profile(db, principal.user_id, body.preference_id)
    visits.record(db, profile, seen_through=body.seen_through, now=now)
    commit(db, settings)


def _parse_time(raw: str) -> datetime:
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        raise ValueError("cursor time must be timezone-aware")
    return value


def _education(db: Session, user_id: UUID, job: Job) -> EducationFit | None:
    asks = education.asked(job.required_qualifications or ())
    if asks is None:
        return None
    level = db.scalar(select(UserProfile.education_level).where(UserProfile.user_id == user_id))
    listed = db.scalars(
        select(ProfileEducation.qualification).where(ProfileEducation.user_id == user_id)
    )
    fit = education.compare(asks, education.held(level, listed))
    return EducationFit.model_validate(fit) if fit else None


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
    result = evaluate(facts_for_job(job), profile_criteria(profile), now)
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
                and availability(job, now) == "active"
            ),
            first_matched_at=stored_row.first_matched_at,
            computed_at=stored_row.computed_at,
            previous_score=stored_row.previous_score,
            score_changed_at=stored_row.score_changed_at,
        )
    summary = with_credits(db, [JobSummary(**summary_fields(job, company_name, now))])
    return MatchDetail(
        job=with_marks(db, summary, principal.user_id)[0],
        preference_id=profile.id,
        evaluation=result.explanation(),
        stored=stored,
        education=_education(db, principal.user_id, job),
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
            .where(current_match_condition(profile, now), not_hidden(principal.user_id))
        )
        or 0,
        matching=matching_state(profile),
    )

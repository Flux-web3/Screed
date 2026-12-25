"""/v1/me/preferences — named preference profiles (at most
``MATCH_MAX_PREFERENCE_PROFILES`` per user, exactly one default while any exist).

Updates are versioned: ``version`` increments on every change and a client may
send ``expected_version`` to get 409 instead of overwriting a concurrent edit.
Changing criteria changes the profile's fingerprint, which marks its stored
matches stale until they are recalculated.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from screed_api import geo
from screed_api.api.account_schemas import (
    MatchingState,
    PreferenceCreate,
    PreferenceOut,
    PreferenceReplace,
    ProfilePlacesIn,
)
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.matching.engine import DEFAULT_CONFIG
from screed_api.matching.service import match_status
from screed_api.models import PreferenceProfile, User
from screed_api.preferences import (
    Criteria,
    NotificationSettings,
    profile_criteria,
    profile_document,
    store_criteria,
)

router = APIRouter(prefix="/v1/me/preferences", tags=["preferences"])


def preference_out(profile: PreferenceProfile) -> PreferenceOut:
    return PreferenceOut(
        id=profile.id,
        name=profile.name,
        is_default=profile.is_default,
        is_active=profile.is_active,
        version=profile.version,
        criteria=profile_document(profile),
        notifications=profile.notifications,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
        matching=matching_state(profile),
    )


def matching_state(profile: PreferenceProfile) -> MatchingState:
    return MatchingState(
        status=match_status(profile),
        computed_at=profile.matches_computed_at,
        model_version=DEFAULT_CONFIG.version,
    )


def owned_profile(
    db: DbDep, user_id: UUID, profile_id: UUID, *, lock: bool = False
) -> PreferenceProfile:
    statement = select(PreferenceProfile).where(
        PreferenceProfile.id == profile_id, PreferenceProfile.user_id == user_id
    )
    if lock:
        statement = statement.with_for_update()
    profile = db.scalar(statement)
    if profile is None:
        # 404 for both missing and foreign profiles: existence is not revealed.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Preference profile not found")
    return profile


def default_profile(db: DbDep, user_id: UUID) -> PreferenceProfile | None:
    return db.scalar(
        select(PreferenceProfile).where(
            PreferenceProfile.user_id == user_id, PreferenceProfile.is_default.is_(True)
        )
    )


def _set_default(db: DbDep, user_id: UUID, profile: PreferenceProfile) -> None:
    db.execute(
        update(PreferenceProfile)
        .where(
            PreferenceProfile.user_id == user_id,
            PreferenceProfile.is_default.is_(True),
            PreferenceProfile.id != profile.id,
        )
        .values(is_default=False)
    )
    db.flush()
    profile.is_default = True


def _apply(
    profile: PreferenceProfile, criteria: Criteria, notifications: NotificationSettings
) -> None:
    store_criteria(profile, criteria)
    profile.notifications = notifications.model_dump(mode="json")


def _bump(profile: PreferenceProfile, now) -> None:  # noqa: ANN001
    profile.version += 1
    profile.updated_at = now


def _name_conflict() -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT, "A preference profile with this name already exists"
    )


@router.get("", response_model=list[PreferenceOut], summary="List preference profiles")
def list_preferences(principal: PrincipalDep, db: DbDep) -> list[PreferenceOut]:
    rows = db.scalars(
        select(PreferenceProfile)
        .where(PreferenceProfile.user_id == principal.user_id)
        .order_by(PreferenceProfile.is_default.desc(), PreferenceProfile.created_at)
    ).all()
    return [preference_out(p) for p in rows]


@router.post(
    "",
    response_model=PreferenceOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a preference profile",
)
def create_preference(
    body: PreferenceCreate, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> PreferenceOut:
    # Serialize profile creation per user so the limit and default hold under
    # concurrent requests.
    db.get(User, principal.user_id, with_for_update=True)
    count = db.scalar(select(func.count()).where(PreferenceProfile.user_id == principal.user_id))
    if count >= settings.match_max_preference_profiles:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"At most {settings.match_max_preference_profiles} preference profiles are allowed",
        )
    profile = PreferenceProfile(
        user_id=principal.user_id,
        name=body.name,
        is_active=body.is_active,
        version=1,
        created_at=now,
        updated_at=now,
    )
    _apply(profile, body.criteria, body.notifications)
    try:
        with db.begin_nested():
            db.add(profile)
            db.flush()
            if body.make_default or count == 0:
                _set_default(db, principal.user_id, profile)
                db.flush()
    except IntegrityError:
        raise _name_conflict() from None
    commit(db, settings)
    db.refresh(profile)
    return preference_out(profile)


@router.get("/{profile_id}", response_model=PreferenceOut, summary="One preference profile")
def get_preference(profile_id: UUID, principal: PrincipalDep, db: DbDep) -> PreferenceOut:
    return preference_out(owned_profile(db, principal.user_id, profile_id))


@router.put("/{profile_id}", response_model=PreferenceOut, summary="Replace a preference profile")
def replace_preference(
    profile_id: UUID,
    body: PreferenceReplace,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> PreferenceOut:
    profile = owned_profile(db, principal.user_id, profile_id, lock=True)
    if body.expected_version is not None and body.expected_version != profile.version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Preference profile was changed (version {profile.version}); reload and retry",
        )
    try:
        with db.begin_nested():
            profile.name = body.name
            _apply(profile, body.criteria, body.notifications)
            _bump(profile, now)
            db.flush()
    except IntegrityError:
        raise _name_conflict() from None
    commit(db, settings)
    db.refresh(profile)
    return preference_out(profile)


@router.post(
    "/{profile_id}/places",
    response_model=PreferenceOut,
    summary="Add countries and remote areas to a profile",
)
def add_places(
    profile_id: UUID,
    body: ProfilePlacesIn,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> PreferenceOut:
    """Everything else in the profile stays as it is. Adding what is there changes nothing."""
    names = geo.country_names()
    if unknown := [p for p in body.places if p not in names and p not in geo.AREAS]:
        raise HTTPException(422, f"Not a country or area: {', '.join(unknown)}")
    profile = owned_profile(db, principal.user_id, profile_id, lock=True)
    before = profile_criteria(profile)
    document = before.model_dump()
    for key, wanted in (
        ("countries", [p for p in body.places if p in names]),
        ("remote_areas", [p for p in body.places if p not in names]),
    ):
        document[key] = list(dict.fromkeys([*document[key], *wanted]))
    try:
        criteria = Criteria.model_validate(document)
    except ValidationError:
        raise HTTPException(422, "A profile can hold at most 30 countries") from None
    if criteria != before:
        store_criteria(profile, criteria)
        _bump(profile, now)
        commit(db, settings)
        db.refresh(profile)
    return preference_out(profile)


@router.post(
    "/{profile_id}/reset",
    response_model=PreferenceOut,
    summary="Clear criteria and notification settings",
)
def reset_preference(
    profile_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> PreferenceOut:
    profile = owned_profile(db, principal.user_id, profile_id, lock=True)
    _apply(profile, Criteria(), NotificationSettings())
    _bump(profile, now)
    commit(db, settings)
    db.refresh(profile)
    return preference_out(profile)


def _set_active(profile_id: UUID, active: bool, principal, db, settings, now) -> PreferenceOut:  # noqa: ANN001
    profile = owned_profile(db, principal.user_id, profile_id, lock=True)
    if profile.is_active != active:
        profile.is_active = active
        # Ask the worker to (re)calculate or clear this profile's matches.
        profile.matches_requested_at = now
        _bump(profile, now)
    commit(db, settings)
    db.refresh(profile)
    return preference_out(profile)


@router.post(
    "/{profile_id}/activate", response_model=PreferenceOut, summary="Use this profile for matching"
)
def activate_preference(
    profile_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> PreferenceOut:
    return _set_active(profile_id, True, principal, db, settings, now)


@router.post(
    "/{profile_id}/deactivate",
    response_model=PreferenceOut,
    summary="Pause matching for this profile (stored matches are removed on the next run)",
)
def deactivate_preference(
    profile_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> PreferenceOut:
    return _set_active(profile_id, False, principal, db, settings, now)


@router.post(
    "/{profile_id}/default", response_model=PreferenceOut, summary="Make this the default profile"
)
def make_default(
    profile_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> PreferenceOut:
    profile = owned_profile(db, principal.user_id, profile_id, lock=True)
    if not profile.is_default:
        _set_default(db, principal.user_id, profile)
        profile.updated_at = now
    commit(db, settings)
    db.refresh(profile)
    return preference_out(profile)


@router.delete(
    "/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a preference profile and its matches",
)
def delete_preference(
    profile_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep
) -> Response:
    profile = owned_profile(db, principal.user_id, profile_id, lock=True)
    was_default = profile.is_default
    db.delete(profile)
    db.flush()
    if was_default:
        successor = db.scalar(
            select(PreferenceProfile)
            .where(PreferenceProfile.user_id == principal.user_id)
            .order_by(PreferenceProfile.created_at)
            .limit(1)
        )
        if successor is not None:
            successor.is_default = True
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

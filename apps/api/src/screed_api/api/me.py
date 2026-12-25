"""/v1/me — the authenticated user's account, sessions, profile, export and deletion.

Every route derives the user from the session token; no route accepts a user
id, so one user cannot address another user's records.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select

from screed_api.account_export import export_account
from screed_api.api.account_schemas import (
    AccountDeletion,
    AccountOut,
    IdentityOut,
    PasswordChange,
    ProfileOut,
    ProfileUpdate,
    SessionOut,
)
from screed_api.api.deps import DbDep, MailerDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.auth import service
from screed_api.auth.mailer import dispatch
from screed_api.candidate import records
from screed_api.models import (
    AuthSession,
    User,
    UserIdentity,
    UserProfile,
)
from screed_api.owner import roles

router = APIRouter(prefix="/v1/me", tags=["account"])

_EXPORT_CHUNK = 256 * 1024


def _account(db: DbDep, user_id: UUID) -> AccountOut:
    user = db.get(User, user_id)
    if user is None:  # deleted between token check and now
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    identities = db.scalars(
        select(UserIdentity)
        .where(UserIdentity.user_id == user_id)
        .order_by(UserIdentity.created_at)
    ).all()
    email = next((i for i in identities if i.provider == "email"), None)
    return AccountOut(
        id=user.id,
        status=user.status,
        email=email.provider_subject if email else None,
        email_verified=bool(email and email.verified_at),
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        has_password=service.has_password(db, user_id),
        identities=[
            IdentityOut(
                provider=i.provider,
                email=i.provider_subject if i.provider == "email" else None,
                verified=i.verified_at is not None,
                linked_at=i.created_at,
            )
            for i in identities
        ],
        roles=[roles.OWNER] if roles.is_owner(db, user_id) else [],
    )


@router.get("", response_model=AccountOut, summary="The signed-in account")
def get_account(principal: PrincipalDep, db: DbDep) -> AccountOut:
    return _account(db, principal.user_id)


@router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Permanently delete the account and all personal data",
)
def delete_account(
    body: AccountDeletion,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Response:
    """An account with a password must send it. One without a password sends
    ``confirm: "DELETE"`` from a session opened in the last 15 minutes. Every
    session of the account ends."""
    try:
        service.delete_account(db, principal, password=body.password, confirm=body.confirm, now=now)
    except (service.WrongPassword, service.ReauthenticationRequired):
        commit(db, settings)  # keep the failed-attempt audit event
        raise
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/sessions", response_model=list[SessionOut], summary="Active sessions")
def list_sessions(principal: PrincipalDep, db: DbDep, now: NowDep) -> list[SessionOut]:
    rows = db.scalars(
        select(AuthSession)
        .where(
            AuthSession.user_id == principal.user_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
        .order_by(AuthSession.created_at.desc())
    ).all()
    return [
        SessionOut(
            id=s.id,
            created_at=s.created_at,
            last_used_at=s.last_used_at,
            expires_at=s.expires_at,
            client_label=s.client_label,
            current=s.id == principal.session_id,
        )
        for s in rows
    ]


@router.delete(
    "/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke one session"
)
def revoke_session(
    session_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    if not service.revoke_session(
        db, user_id=principal.user_id, session_id=session_id, now=now, reason="user_revoked"
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change password; signs out every other session",
)
def change_password(
    body: PasswordChange,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    mailer: MailerDep,
    now: NowDep,
) -> Response:
    try:
        outcome = service.change_password(
            db,
            settings,
            principal,
            current_password=body.current_password,
            new_password=body.new_password,
            now=now,
        )
    except service.WrongPassword:
        commit(db, settings)
        raise
    commit(db, settings)
    dispatch(mailer, outcome.emails)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- profile ----------------------------------------------------------------------


def _profile_out(profile: UserProfile) -> ProfileOut:
    return ProfileOut(
        display_name=profile.display_name,
        headline=profile.headline,
        summary=profile.summary,
        years_experience=profile.years_experience,
        country_code=profile.country_code,
        preferred_locations=list(profile.preferred_locations or []),
        skills=list(profile.skills or []),
        industries=list(profile.industries or []),
        education_level=profile.education_level,
        profile_urls=list(profile.profile_urls or []),
        availability=profile.availability,
        available_from=profile.available_from,
        work_authorization_countries=list(profile.work_authorization_countries or []),
        version=profile.version or 1,
        updated_at=profile.updated_at,
    )


def _get_or_create_profile(db: DbDep, user_id: UUID) -> UserProfile:
    profile = db.get(UserProfile, user_id)
    if profile is None:
        profile = UserProfile(user_id=user_id)
        db.add(profile)
        db.flush()
        db.refresh(profile)
    return profile


@router.get("/profile", response_model=ProfileOut, summary="Professional profile")
def get_profile(principal: PrincipalDep, db: DbDep) -> ProfileOut:
    return _profile_out(_get_or_create_profile(db, principal.user_id))


@router.patch("/profile", response_model=ProfileOut, summary="Update the professional profile")
def update_profile(
    body: ProfileUpdate, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> ProfileOut:
    profile = _get_or_create_profile(db, principal.user_id)
    changes = body.model_dump(exclude_unset=True)
    list_fields = {
        "preferred_locations",
        "skills",
        "industries",
        "profile_urls",
        "work_authorization_countries",
    }
    skills = changes.pop("skills", ...)
    for name, value in changes.items():
        setattr(profile, name, [] if value is None and name in list_fields else value)
    if skills is not ...:
        # The flat list is a view of structured skills: apply the write there.
        records.adopt_legacy_skills(db, principal.user_id, now)
        records.replace_skill_names(db, principal.user_id, skills or [], now)
    elif changes:
        records.audit(db, principal.user_id, "update", "profile", None, list(changes), now)
    profile.updated_at = now
    commit(db, settings)
    db.refresh(profile)
    return _profile_out(profile)


# --- export ---------------------------------------------------------------------------


@router.get(
    "/export",
    response_model=dict[str, Any],
    summary="Export all personal data held for this account (JSON)",
)
def export_data(principal: PrincipalDep, db: DbDep) -> StreamingResponse:
    """Everything SCREED stores about the user. Secrets (password hash, token
    digests) and internal bookkeeping are left out; ``account_export.OMITTED``
    lists each such field with the reason.

    Streamed: thousands of matches with their explanations pass the 4.5 MB that
    Vercel allows a response sent in one piece."""
    user_id = principal.user_id
    account = _account(db, user_id).model_dump(mode="json")
    _get_or_create_profile(db, user_id)  # the profile section is always present
    exported = export_account(db, user_id)
    exported["account"] = {**exported["account"], **account}
    content = json.dumps(jsonable_encoder(exported), ensure_ascii=False).encode()
    return StreamingResponse(
        (content[i : i + _EXPORT_CHUNK] for i in range(0, len(content), _EXPORT_CHUNK)),
        media_type="application/json",
    )

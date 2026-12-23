"""/v1/me — the authenticated user's account, sessions, profile, export and deletion.

Every route derives the user from the session token; no route accepts a user
id, so one user cannot address another user's records.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from sqlalchemy import select

from screed_api.api.account_schemas import (
    AccountOut,
    IdentityOut,
    PasswordChange,
    PasswordConfirmation,
    ProfileOut,
    ProfileUpdate,
    SessionOut,
)
from screed_api.api.deps import DbDep, MailerDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.applications import offers
from screed_api.applications.activity import contacts
from screed_api.auth import service
from screed_api.auth.mailer import dispatch
from screed_api.candidate import records
from screed_api.captures import service as captures
from screed_api.documents import service as documents_service
from screed_api.models import (
    Application,
    ApplicationEvent,
    ApplicationInterview,
    ApplicationReminder,
    AuthSession,
    CapturedVacancy,
    JobMatch,
    Notification,
    NotificationChannel,
    PreferenceProfile,
    SavedJob,
    SecurityAuditEvent,
    User,
    UserIdentity,
    UserNotificationSettings,
    UserProfile,
)

router = APIRouter(prefix="/v1/me", tags=["account"])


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
        identities=[
            IdentityOut(
                provider=i.provider,
                email=i.provider_subject if i.provider == "email" else None,
                verified=i.verified_at is not None,
                linked_at=i.created_at,
            )
            for i in identities
        ],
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
    body: PasswordConfirmation,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Response:
    try:
        service.delete_account(db, principal, password=body.password, now=now)
    except service.WrongPassword:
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


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


@router.get("/export", summary="Export all personal data held for this account (JSON)")
def export_data(principal: PrincipalDep, db: DbDep) -> dict[str, Any]:
    """Everything SCREED stores about the user, except secrets: password
    hashes and token digests are never exported."""
    user_id = principal.user_id
    profile = _get_or_create_profile(db, user_id)
    preferences = db.scalars(
        select(PreferenceProfile)
        .where(PreferenceProfile.user_id == user_id)
        .order_by(PreferenceProfile.created_at)
    ).all()
    saved = db.scalars(
        select(SavedJob).where(SavedJob.user_id == user_id).order_by(SavedJob.saved_at)
    ).all()
    matches = db.scalars(
        select(JobMatch).where(JobMatch.user_id == user_id).order_by(JobMatch.computed_at)
    ).all()
    sessions = db.scalars(
        select(AuthSession).where(AuthSession.user_id == user_id).order_by(AuthSession.created_at)
    ).all()
    events = db.scalars(
        select(SecurityAuditEvent)
        .where(SecurityAuditEvent.user_id == user_id)
        .order_by(SecurityAuditEvent.created_at)
    ).all()
    return {
        "account": _account(db, user_id).model_dump(mode="json"),
        "profile": _profile_out(profile).model_dump(mode="json"),
        "preference_profiles": [
            {
                "id": str(p.id),
                "name": p.name,
                "is_default": p.is_default,
                "is_active": p.is_active,
                "version": p.version,
                "criteria": p.criteria,
                "notifications": p.notifications,
                "created_at": _iso(p.created_at),
                "updated_at": _iso(p.updated_at),
            }
            for p in preferences
        ],
        "saved_jobs": [
            {
                "job_id": str(s.job_id),
                "saved_at": _iso(s.saved_at),
                "unsaved_at": _iso(s.unsaved_at),
            }
            for s in saved
        ],
        "matches": [
            {
                "preference_id": str(m.preference_id),
                "job_id": str(m.job_id),
                "score": m.score,
                "category": m.category,
                "computed_at": _iso(m.computed_at),
            }
            for m in matches
        ],
        "sessions": [
            {
                "id": str(s.id),
                "created_at": _iso(s.created_at),
                "last_used_at": _iso(s.last_used_at),
                "expires_at": _iso(s.expires_at),
                "revoked_at": _iso(s.revoked_at),
                "client_label": s.client_label,
            }
            for s in sessions
        ],
        "security_events": [
            {"event_type": e.event_type, "created_at": _iso(e.created_at), "details": e.details}
            for e in events
        ],
        # Batch 7: alert settings, delivery channels (Telegram chat id) and alert
        # history are personal data too. Internal delivery bookkeeping (leases,
        # provider message ids, error text) is not.
        "notification_settings": _columns(
            db.get(UserNotificationSettings, user_id),
            (
                "enabled",
                "paused_until",
                "frequency",
                "min_score",
                "max_per_day",
                "quiet_hours_start",
                "quiet_hours_end",
                "timezone",
                "reminders_enabled",
                "updated_at",
            ),
        ),
        "notification_channels": [
            _columns(
                c,
                ("channel", "address", "display_name", "status", "created_at", "last_delivered_at"),
            )
            for c in db.scalars(
                select(NotificationChannel)
                .where(NotificationChannel.user_id == user_id)
                .order_by(NotificationChannel.created_at)
            )
        ],
        "notifications": [
            _columns(
                n,
                (
                    "job_id",
                    "kind",
                    "channel",
                    "score",
                    "status",
                    "job_facts",
                    "created_at",
                    "sent_at",
                    "read_at",
                ),
            )
            for n in db.scalars(
                select(Notification)
                .where(Notification.user_id == user_id)
                .order_by(Notification.created_at)
            )
        ],
        "applications": _export_applications(db, user_id),
        "captures_waiting_for_review": [_export_vacancy(c) for c in captures.drafts(db, user_id)],
        "candidate_profile": _export_candidate(db, user_id),
        "interview_preparation": _export_prep(db, user_id),
        "career_documents": documents_service.export_rows(db, user_id),
    }


def _export_prep(db: DbDep, user_id: UUID) -> dict[str, Any]:
    """Preparation plans with checklist and questions, STAR answers, practice
    sessions with responses, and the audit trail (field names only)."""
    from sqlalchemy.inspection import inspect as sa_inspect

    from screed_api.models import (
        PracticeResponse,
        PracticeSession,
        PrepEvent,
        PrepNote,
        PrepPlan,
        PrepQuestion,
        PrepTask,
        StarAnswer,
    )

    def rows(model: Any, *conditions: Any, order: Any) -> list[dict[str, Any]]:
        names = [c.key for c in sa_inspect(model).mapper.column_attrs if c.key != "user_id"]
        return [
            {name: _iso(getattr(obj, name)) for name in names}
            for obj in db.scalars(select(model).where(*conditions).order_by(order))
        ]

    return {
        "plans": rows(PrepPlan, PrepPlan.user_id == user_id, order=PrepPlan.created_at),
        "notes": rows(PrepNote, PrepNote.user_id == user_id, order=PrepNote.created_at),
        "tasks": rows(PrepTask, PrepTask.user_id == user_id, order=PrepTask.position),
        "questions": rows(
            PrepQuestion, PrepQuestion.user_id == user_id, order=PrepQuestion.position
        ),
        "answers": rows(StarAnswer, StarAnswer.user_id == user_id, order=StarAnswer.created_at),
        "practice_sessions": rows(
            PracticeSession, PracticeSession.user_id == user_id, order=PracticeSession.created_at
        ),
        "practice_responses": rows(
            PracticeResponse, PracticeResponse.user_id == user_id, order=PracticeResponse.position
        ),
        "change_log": rows(PrepEvent, PrepEvent.user_id == user_id, order=PrepEvent.id),
    }


_APPLICATION_COLUMNS = (
    "id",
    "job_id",
    "company_name",
    "job_title",
    "application_url",
    "location",
    "source",
    "applied_on",
    "submission_channel",
    "confirmation_reference",
    "status",
    "status_changed_at",
    "first_response_at",
    "reached_interview",
    "deadline_on",
    "notes",
    "next_follow_up_at",
    "follow_up_note",
    "employer_reply_by",
    "no_follow_up",
    "follow_up_draft",
    "resume_document_id",
    "profile_version",
    "archived_at",
    "created_at",
    "updated_at",
)


_OFFER_COLUMNS = (
    "status",
    "received_on",
    "respond_by",
    "amount",
    "currency",
    "pay_period",
    "extra_pay",
    "benefits",
    "location",
    "work_mode",
    "employment_type",
    "start_on",
    "notes",
    "created_at",
    "updated_at",
)


def _export_candidate(db: DbDep, user_id: UUID) -> dict[str, Any]:
    """Structured profile, skills with evidence, imported-resume metadata and
    any extracted items still awaiting review (the files are never stored)."""
    from screed_api.models import ProfileChangeEvent, ResumeDocument, ResumeExtraction

    def row(obj: Any, names: list[str]) -> dict[str, Any]:
        return {name: _iso(getattr(obj, name)) for name in names}

    out: dict[str, Any] = {}
    for kind, (_, schema) in records.KINDS.items():
        out[kind] = [
            {"id": str(r.id), "source": r.source, **row(r, list(schema.model_fields))}
            for r in records.list_records(db, user_id, kind)
        ]
    out["skills"] = [
        {
            "id": str(s.id),
            "source": s.source,
            "evidence": list(s.evidence or []),
            "aliases": list(s.aliases or []),
            **row(s, ["name", "proficiency", "years_experience", "last_used_on", "verification"]),
        }
        for s in records.list_skills(db, user_id)
    ]
    documents = db.scalars(
        select(ResumeDocument)
        .where(ResumeDocument.user_id == user_id)
        .order_by(ResumeDocument.created_at)
    ).all()
    out["resumes"] = [
        {
            "id": str(d.id),
            **row(
                d,
                [
                    "filename",
                    "file_type",
                    "size_bytes",
                    "page_count",
                    "status",
                    "error_code",
                    "label",
                    "created_at",
                    "reviewed_at",
                ],
            ),
            "pending_items": [
                {"section": i.section, "payload": i.payload, "confidence": i.confidence}
                for i in db.scalars(
                    select(ResumeExtraction)
                    .where(ResumeExtraction.resume_id == d.id)
                    .order_by(ResumeExtraction.position)
                )
            ],
        }
        for d in documents
    ]
    out["change_log"] = [
        {
            "action": e.action,
            "entity": e.entity,
            "fields": e.fields,
            "created_at": _iso(e.created_at),
        }
        for e in db.scalars(
            select(ProfileChangeEvent)
            .where(ProfileChangeEvent.user_id == user_id)
            .order_by(ProfileChangeEvent.created_at, ProfileChangeEvent.id)
        )
    ]
    return out


def _export_vacancy(vacancy: CapturedVacancy) -> dict[str, Any]:
    row = _columns(vacancy, ("method", "source_url", "created_at", "confirmed_at")) or {}
    for name in captures.VACANCY_FIELDS:
        value = getattr(vacancy, name)
        row[name] = str(value) if isinstance(value, Decimal) else value
    return row | {"read_from_text": vacancy.proposals, "where_from": vacancy.provenance}


def _export_applications(db: DbDep, user_id: UUID) -> list[dict[str, Any] | None]:
    """Applications with their full history, contacts, vacancy, interviews and reminders.
    Delivery bookkeeping (leases, error codes) is left out."""
    out = []
    for app in db.scalars(
        select(Application).where(Application.user_id == user_id).order_by(Application.created_at)
    ):
        row = _columns(app, _APPLICATION_COLUMNS)
        assert row is not None
        row["events"] = [
            {
                **(
                    _columns(
                        e,
                        (
                            "id",
                            "kind",
                            "corrects_id",
                            "contact_id",
                            "from_status",
                            "to_status",
                            "via",
                            "note",
                            "occurred_at",
                            "created_at",
                        ),
                    )
                    or {}
                ),
                "details": e.details,
            }
            for e in db.scalars(
                select(ApplicationEvent)
                .where(ApplicationEvent.application_id == app.id)
                .order_by(ApplicationEvent.seq)
            )
        ]
        row["contacts"] = [
            _columns(c, ("id", "role", "name", "email", "phone", "note", "created_at"))
            for c in contacts(db, app.id)
        ]
        vacancy = captures.for_application(db, app.id)
        row["vacancy"] = _export_vacancy(vacancy) if vacancy else None
        row["interviews"] = [
            _columns(
                i,
                (
                    "scheduled_at",
                    "duration_minutes",
                    "kind",
                    "location",
                    "interviewer",
                    "notes",
                    "preparation",
                    "round",
                    "label",
                    "timezone",
                    "instructions",
                    "review",
                    "status",
                    "created_at",
                ),
            )
            for i in db.scalars(
                select(ApplicationInterview)
                .where(ApplicationInterview.application_id == app.id)
                .order_by(ApplicationInterview.scheduled_at)
            )
        ]
        row["offer"] = _columns(offers.get(db, app), _OFFER_COLUMNS)
        row["reminders"] = [
            _columns(r, ("kind", "remind_at", "note", "status", "sent_at", "created_at"))
            for r in db.scalars(
                select(ApplicationReminder)
                .where(ApplicationReminder.application_id == app.id)
                .order_by(ApplicationReminder.remind_at)
            )
        ]
        out.append(row)
    return out


def _columns(row: Any, names: tuple[str, ...]) -> dict[str, Any] | None:
    if row is None:
        return None
    values = {}
    for name in names:
        value = getattr(row, name)
        values[name] = str(value) if isinstance(value, UUID) else _iso(value)
    return values

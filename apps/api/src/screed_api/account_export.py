"""What ``GET /v1/me/export`` contains, declared table by table.

Every column of every table that holds a user's data is exported unless it is
named in ``OMITTED``, or its table in ``LEFT_OUT``, with a reason. ``tests/test_account_data_postgres.py``
compares this file with the database models and fails when a new table or
column is in neither place, so an export cannot silently fall behind.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.inspection import inspect as sa_inspect
from sqlalchemy.orm import Session

from screed_api import models as m

_ACCOUNT_ID = "the account's own id, given once as account.id"
_SECRET = "a sign-in secret (only a one-way hash is stored)"
_DELIVERY = "internal message-delivery bookkeeping"
_MATCHING = "internal bookkeeping that decides when matches are recalculated"
_FILE_HASH = "a fingerprint of the uploaded file, used to recognise the same file again"
_NORMALISED = "a normalised copy of an exported value, used to find duplicates"

#: Tables that hold a user's rows and are not exported, with the reason.
LEFT_OUT: dict[str, str] = {}

#: Table -> where its rows are in the export.
SECTIONS: dict[str, str] = {
    "users": "account",
    "user_identities": "sign_in.identities",
    "user_credentials": "sign_in.password",
    "auth_sessions": "sessions",
    "auth_tokens": "sign_in.email_links",
    "telegram_link_challenges": "sign_in.telegram_link_codes",
    "telegram_login_requests": "sign_in.telegram_website_requests",
    "telegram_updates": "sign_in.telegram_bot_messages",
    "security_audit_events": "security_events",
    "user_roles": "roles",
    "user_profiles": "profile",
    "preference_profiles": "preference_profiles",
    "saved_jobs": "saved_jobs",
    "hidden_jobs": "hidden_jobs",
    "not_interested_jobs": "not_interested_jobs",
    "viewed_jobs": "viewed_jobs",
    "saved_searches": "saved_searches",
    "job_matches": "matches",
    "match_visits": "match_visits",
    "job_reports": "job_reports",
    "user_notification_settings": "notification_settings",
    "notification_channels": "notification_channels",
    "notifications": "notifications",
    "notification_transitions": "notifications[].history",
    "applications": "applications",
    "application_events": "applications[].events",
    "application_interviews": "applications[].interviews",
    "application_contacts": "applications[].contacts",
    "application_offers": "applications[].offers",
    "application_reminders": "applications[].reminders",
    "profile_experiences": "candidate_profile.experience",
    "profile_education": "candidate_profile.education",
    "profile_certifications": "candidate_profile.certifications",
    "profile_projects": "candidate_profile.projects",
    "profile_languages": "candidate_profile.languages",
    "candidate_skills": "candidate_profile.skills",
    "resume_documents": "candidate_profile.resumes",
    "resume_extractions": "candidate_profile.resumes[].pending_items",
    "profile_change_events": "candidate_profile.change_log",
    "prep_plans": "interview_preparation.plans",
    "prep_tasks": "interview_preparation.tasks",
    "prep_questions": "interview_preparation.questions",
    "star_answers": "interview_preparation.answers",
    "practice_sessions": "interview_preparation.practice_sessions",
    "practice_responses": "interview_preparation.practice_responses",
    "prep_events": "interview_preparation.change_log",
    "career_documents": "career_documents.documents",
    "document_versions": "career_documents.versions",
    "application_documents": "career_documents.application_documents",
    "document_events": "career_documents.change_log",
}

#: Table -> column -> why it is not exported. ``user_id`` is left out everywhere.
OMITTED: dict[str, dict[str, str]] = {
    "user_credentials": {"password_hash": _SECRET},
    "auth_sessions": {"token_hash": _SECRET},
    "auth_tokens": {"token_hash": _SECRET},
    "telegram_link_challenges": {"code_hash": _SECRET},
    "telegram_login_requests": {"code_hash": _SECRET, "poll_hash": _SECRET},
    "preference_profiles": {
        "fingerprint": _MATCHING,
        "matches_fingerprint": _MATCHING,
        "matches_model_version": _MATCHING,
        "matches_job_watermark": _MATCHING,
        "matches_requested_at": _MATCHING,
    },
    "hidden_jobs": {
        "title_key": _NORMALISED,
        "company_key": _NORMALISED,
        "source_ids": "internal ids of the job sources, used to tell copies apart",
    },
    "not_interested_jobs": {
        "title_key": _NORMALISED,
        "company_key": _NORMALISED,
        "source_ids": "internal ids of the job sources, used to tell copies apart",
    },
    "viewed_jobs": {
        "title_key": _NORMALISED,
        "company_key": _NORMALISED,
        "source_ids": "internal ids of the job sources, used to tell copies apart",
    },
    "job_matches": {"preference_fingerprint": _MATCHING},
    "user_notification_settings": {"generated_through": _DELIVERY},
    "notifications": {
        "episode_key": _DELIVERY,
        "template_version": _DELIVERY,
        "attempt_count": _DELIVERY,
        "last_attempt_at": _DELIVERY,
        "lease_owner": _DELIVERY,
        "lease_expires_at": _DELIVERY,
        "provider_message_id": _DELIVERY,
        "last_error_code": _DELIVERY,
        "last_error": _DELIVERY,
    },
    "notification_transitions": {"details": _DELIVERY},
    "applications": {"dedupe_key": _NORMALISED},
    "application_events": {"actor_user_id": _ACCOUNT_ID},
    "application_reminders": {
        "attempt_count": _DELIVERY,
        "lease_owner": _DELIVERY,
        "lease_expires_at": _DELIVERY,
        "last_error_code": _DELIVERY,
    },
    "candidate_skills": {"skill_key": _NORMALISED},
    "resume_documents": {"content_sha256": _FILE_HASH, "text_sha256": _FILE_HASH},
    "profile_languages": {"language_key": _NORMALISED},
}


def exported_columns(model: Any) -> list[str]:
    """Attribute names exported for a model, in table order."""
    omitted = OMITTED.get(model.__tablename__, {})
    return [
        a.key
        for a in sa_inspect(model).mapper.column_attrs
        if a.columns[0].name != "user_id" and a.columns[0].name not in omitted
    ]


def record(row: Any) -> dict[str, Any]:
    values = {name: getattr(row, name) for name in exported_columns(type(row))}
    return {name: _plain(value) for name, value in values.items()}


def _plain(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    return value.isoformat() if hasattr(value, "isoformat") else value


def export_account(db: Session, user_id: UUID) -> dict[str, Any]:
    """Everything stored about one user except what ``OMITTED`` names.

    Resume files and rendered documents are never stored, so there are none
    to export.
    """

    def rows(model: Any, *order: Any) -> list[dict[str, Any]]:
        found = db.scalars(select(model).where(model.user_id == user_id).order_by(*order))
        return [record(row) for row in found]

    def one(model: Any) -> dict[str, Any] | None:
        row = db.scalar(select(model).where(model.user_id == user_id))
        return None if row is None else record(row)

    def nested(
        parents: list[dict[str, Any]], key: str, children: Iterable[dict[str, Any]], link: str
    ) -> None:
        by_parent: dict[Any, list[dict[str, Any]]] = {p["id"]: [] for p in parents}
        for child in children:
            by_parent[child[link]].append(child)
        for parent in parents:
            parent[key] = by_parent[parent["id"]]

    user = db.get(m.User, user_id)
    assert user is not None

    applications = rows(m.Application, m.Application.created_at)
    nested(
        applications, "events", rows(m.ApplicationEvent, m.ApplicationEvent.seq), "application_id"
    )
    nested(
        applications,
        "interviews",
        rows(m.ApplicationInterview, m.ApplicationInterview.scheduled_at),
        "application_id",
    )
    nested(
        applications,
        "contacts",
        rows(m.ApplicationContact, m.ApplicationContact.created_at),
        "application_id",
    )
    nested(
        applications,
        "offers",
        rows(m.ApplicationOffer, m.ApplicationOffer.created_at),
        "application_id",
    )
    nested(
        applications,
        "reminders",
        rows(m.ApplicationReminder, m.ApplicationReminder.remind_at),
        "application_id",
    )

    notifications = rows(m.Notification, m.Notification.created_at)
    transitions = db.scalars(
        select(m.NotificationTransition)
        .join(m.Notification, m.Notification.id == m.NotificationTransition.notification_id)
        .where(m.Notification.user_id == user_id)
        .order_by(m.NotificationTransition.id)
    )
    nested(notifications, "history", [record(t) for t in transitions], "notification_id")

    resumes = rows(m.ResumeDocument, m.ResumeDocument.created_at)
    nested(
        resumes,
        "pending_items",
        rows(m.ResumeExtraction, m.ResumeExtraction.position),
        "resume_id",
    )

    # Bot messages are stored by Telegram user id, not by account.
    bot_messages = db.scalars(
        select(m.TelegramUpdate)
        .where(
            m.TelegramUpdate.telegram_user_id.in_(
                select(m.UserIdentity.provider_subject).where(
                    m.UserIdentity.user_id == user_id, m.UserIdentity.provider == "telegram"
                )
            )
        )
        .order_by(m.TelegramUpdate.received_at)
    )

    return {
        "account": record(user),
        "sign_in": {
            "identities": rows(m.UserIdentity, m.UserIdentity.created_at),
            "password": one(m.UserCredential),
            "email_links": rows(m.AuthToken, m.AuthToken.created_at),
            "telegram_link_codes": rows(
                m.TelegramLinkChallenge, m.TelegramLinkChallenge.created_at
            ),
            "telegram_website_requests": rows(
                m.TelegramLoginRequest, m.TelegramLoginRequest.created_at
            ),
            "telegram_bot_messages": [record(u) for u in bot_messages],
        },
        "sessions": rows(m.AuthSession, m.AuthSession.created_at),
        "security_events": rows(m.SecurityAuditEvent, m.SecurityAuditEvent.created_at),
        "roles": rows(m.UserRole, m.UserRole.granted_at),
        "profile": one(m.UserProfile),
        "preference_profiles": rows(m.PreferenceProfile, m.PreferenceProfile.created_at),
        "saved_jobs": rows(m.SavedJob, m.SavedJob.saved_at),
        "hidden_jobs": rows(m.HiddenJob, m.HiddenJob.hidden_at),
        "not_interested_jobs": rows(m.NotInterestedJob, m.NotInterestedJob.not_interested_at),
        "viewed_jobs": rows(m.ViewedJob, m.ViewedJob.viewed_at),
        "saved_searches": rows(m.SavedSearch, m.SavedSearch.created_at),
        "matches": rows(m.JobMatch, m.JobMatch.computed_at),
        "match_visits": rows(m.MatchVisit, m.MatchVisit.last_seen_at),
        "job_reports": rows(m.JobReport, m.JobReport.created_at),
        "notification_settings": one(m.UserNotificationSettings),
        "notification_channels": rows(m.NotificationChannel, m.NotificationChannel.created_at),
        "notifications": notifications,
        "applications": applications,
        "candidate_profile": {
            "experience": rows(m.ProfileExperience, m.ProfileExperience.created_at),
            "education": rows(m.ProfileEducation, m.ProfileEducation.created_at),
            "certifications": rows(m.ProfileCertification, m.ProfileCertification.created_at),
            "projects": rows(m.ProfileProject, m.ProfileProject.created_at),
            "languages": rows(m.ProfileLanguage, m.ProfileLanguage.created_at),
            "skills": rows(m.CandidateSkill, m.CandidateSkill.created_at),
            "resumes": resumes,
            "change_log": rows(m.ProfileChangeEvent, m.ProfileChangeEvent.created_at),
        },
        "interview_preparation": {
            "plans": rows(m.PrepPlan, m.PrepPlan.created_at),
            "tasks": rows(m.PrepTask, m.PrepTask.position),
            "questions": rows(m.PrepQuestion, m.PrepQuestion.position),
            "answers": rows(m.StarAnswer, m.StarAnswer.created_at),
            "practice_sessions": rows(m.PracticeSession, m.PracticeSession.created_at),
            "practice_responses": rows(m.PracticeResponse, m.PracticeResponse.position),
            "change_log": rows(m.PrepEvent, m.PrepEvent.id),
        },
        "career_documents": {
            "documents": rows(m.CareerDocument, m.CareerDocument.created_at),
            "versions": rows(m.DocumentVersion, m.DocumentVersion.created_at),
            "application_documents": rows(m.ApplicationDocument, m.ApplicationDocument.selected_at),
            "change_log": rows(m.DocumentEvent, m.DocumentEvent.id),
        },
    }

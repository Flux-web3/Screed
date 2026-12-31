"""Application tracking: pipeline changes with history, interviews, reminder
scheduling, the workspace overview and personal analytics.

Every function takes the owner's ``user_id`` and only ever reads or writes
that user's rows; the API never resolves an application by ID alone.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.orm import Session

from screed_api.catalogue.freshness import availability
from screed_api.config import Settings
from screed_api.models import (
    Application,
    ApplicationEvent,
    ApplicationInterview,
    ApplicationReminder,
    Company,
    Job,
    JobSource,
    SavedJob,
    User,
    UserNotificationSettings,
)
from screed_api.models.application import (
    ACTIVE_REMINDER_STATUSES,
    CLOSED_STATUSES,
    running,
)
from screed_api.notifications import schedule

#: Interview reminders go out this long before the interview (or at once when
#: the interview is booked later than that).
INTERVIEW_REMINDER_LEAD = timedelta(hours=24)
#: Statuses that count as an employer response.
RESPONSE_STATUSES = ("screening", "assessment", "interview", "offer", "rejected")
INTERVIEW_OR_LATER = ("interview", "offer")
#: Below this many applications a rate is not shown (it would mislead).
MIN_RATE_SAMPLE = 5
#: Applications younger than this are not counted as "no response" yet.
RESPONSE_WINDOW_DAYS = 14

_WORD = re.compile(r"[a-z0-9]+")


class ApplicationError(Exception):
    """A request that conflicts with stored data (mapped to 409 by the API)."""

    def __init__(self, message: str, code: str, *, existing_id: UUID | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.existing_id = existing_id


def _key(value: str | None) -> str:
    folded = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode()
    return " ".join(_WORD.findall(folded.casefold()))


def dedupe_key(company: str, title: str) -> str:
    return f"{_key(company)}|{_key(title)}"[:520]


def event(
    session: Session,
    app: Application,
    kind: str,
    now: datetime,
    *,
    actor: UUID | None,
    via: str = "web",
    from_status: str | None = None,
    to_status: str | None = None,
    **details: Any,
) -> None:
    session.add(
        ApplicationEvent(
            application_id=app.id,
            user_id=app.user_id,
            actor_user_id=actor,
            kind=kind,
            from_status=from_status,
            to_status=to_status,
            details={k: v for k, v in details.items() if v is not None},
            via=via,
            created_at=now,
        )
    )


def get_owned(session: Session, user_id: UUID, application_id: UUID) -> Application:
    app = session.scalar(
        select(Application).where(Application.id == application_id, Application.user_id == user_id)
    )
    if app is None:
        raise LookupError("application not found")
    return app


# --- create --------------------------------------------------------------------------------


@dataclass
class NewApplication:
    company_name: str | None = None
    job_title: str | None = None
    application_url: str | None = None
    location: str | None = None
    source: str | None = None
    applied_on: date | None = None
    status: str = "applied"
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    recruiter_name: str | None = None
    notes: str | None = None
    next_follow_up_at: datetime | None = None
    follow_up_note: str | None = None


def _job_facts(session: Session, job: Job) -> dict[str, Any]:
    company = session.get(Company, job.company_id) if job.company_id else None
    url = session.scalar(
        select(JobSource.original_url)
        .where(JobSource.job_id == job.id)
        # The same link as Apply on the job page: the source whose text is shown.
        .order_by(
            JobSource.missing_since.is_not(None),
            JobSource.source_id.is_distinct_from(job.primary_source_id),
            JobSource.first_seen_at,
        )
        .limit(1)
    )
    return {
        "company_name": company.name if company else "Unknown company",
        "job_title": job.title,
        "application_url": url or job.canonical_url,
        "location": job.location_text,
    }


def create(
    session: Session,
    settings: Settings,
    user_id: UUID,
    data: NewApplication,
    now: datetime,
    *,
    job: Job | None = None,
    allow_similar: bool = False,
    via: str = "web",
) -> Application:
    """Create an application, linked to ``job`` or manual.

    A second application for the same linked job is refused. A manual record
    whose normalized company and title match an existing application within
    30 days is refused unless ``allow_similar`` (two distinct applications to
    the same company and title are possible, so the user decides).
    """
    if job is not None:
        session.get(User, user_id, with_for_update=True)  # one application per job, once
        existing = session.scalar(
            select(Application.id).where(
                Application.user_id == user_id, Application.job_id == job.id
            )
        )
        if existing is not None:
            raise ApplicationError(
                "You already track an application for this job",
                "already_tracked",
                existing_id=existing,
            )
        facts = _job_facts(session, job)
        company = data.company_name or facts["company_name"]
        title = data.job_title or facts["job_title"]
        url = data.application_url or facts["application_url"]
        location = data.location or facts["location"]
        source = data.source or "SCREED"
    else:
        if not data.company_name or not data.job_title:
            raise ValueError("company_name and job_title are required for a manual application")
        company, title = data.company_name, data.job_title
        url, location, source = data.application_url, data.location, data.source
    applied_on = data.applied_on or now.date()
    key = dedupe_key(company, title)
    if job is None and not allow_similar:
        similar = session.scalar(
            select(Application.id).where(
                Application.user_id == user_id,
                Application.dedupe_key == key,
                Application.applied_on >= applied_on - timedelta(days=30),
                Application.applied_on <= applied_on + timedelta(days=30),
            )
        )
        if similar is not None:
            raise ApplicationError(
                "You already track an application to this company for this title",
                "similar_application",
                existing_id=similar,
            )
    app = Application(
        user_id=user_id,
        job_id=job.id if job else None,
        company_name=company[:200],
        job_title=title[:300],
        application_url=url,
        location=location[:200] if location else None,
        source=source,
        applied_on=applied_on,
        status=data.status,
        status_changed_at=now,
        first_response_at=now if data.status in RESPONSE_STATUSES else None,
        reached_interview=data.status in INTERVIEW_OR_LATER,
        contact_name=data.contact_name,
        contact_email=data.contact_email,
        contact_phone=data.contact_phone,
        recruiter_name=data.recruiter_name,
        notes=data.notes,
        next_follow_up_at=data.next_follow_up_at,
        follow_up_note=data.follow_up_note,
        dedupe_key=key,
        created_at=now,
        updated_at=now,
    )
    session.add(app)
    session.flush()
    event(
        session,
        app,
        "created",
        now,
        actor=user_id,
        via=via,
        to_status=app.status,
        linked_job=job is not None,
    )
    if app.next_follow_up_at:
        event(
            session,
            app,
            "follow_up_set",
            now,
            actor=user_id,
            via=via,
            at=app.next_follow_up_at.isoformat(),
        )
    sync_reminders(session, settings, app, now)
    return app


def never_sent() -> ColumnElement[bool]:
    """SQL: the user did not say that they applied. An application they gave up before
    sending it is withdrawn, and still was never sent."""
    withdrawn_from = (
        select(ApplicationEvent.from_status)
        .where(
            ApplicationEvent.application_id == Application.id,
            ApplicationEvent.kind == "status_changed",
        )
        .order_by(ApplicationEvent.seq.desc())
        .limit(1)
        .scalar_subquery()
    )
    return or_(
        Application.status == "started",
        and_(Application.status == "withdrawn", func.coalesce(withdrawn_from, "") == "started"),
    )


def never_sent_ids(session: Session, application_ids: Sequence[UUID]) -> set[UUID]:
    if not application_ids:
        return set()
    return set(
        session.scalars(
            select(Application.id).where(Application.id.in_(application_ids), never_sent())
        )
    )


def back_in_use(
    session: Session, app: Application, now: datetime, *, actor: UUID, via: str = "web"
) -> None:
    """The user goes on with an archived application: it returns from the archive."""
    if app.archived_at is not None:
        app.archived_at = None
        event(session, app, "unarchived", now, actor=actor, via=via)


def start(session: Session, settings: Settings, user_id: UUID, job: Job, now: datetime) -> UUID:
    """Track a job the user is about to apply to. Asking again changes nothing, but brings an
    archived application back."""
    session.get(User, user_id, with_for_update=True)  # two presses at once track it once
    existing = session.scalar(
        select(Application).where(Application.user_id == user_id, Application.job_id == job.id)
    )
    if existing is not None:
        if existing.archived_at is not None and existing.status == "started":
            back_in_use(session, existing, now, actor=user_id)
            existing.updated_at = now
        return existing.id
    return create(session, settings, user_id, NewApplication(status="started"), now, job=job).id


def create_from_saved(
    session: Session,
    settings: Settings,
    user_id: UUID,
    job_id: UUID,
    data: NewApplication,
    now: datetime,
    *,
    via: str = "web",
) -> Application:
    saved = session.scalar(
        select(SavedJob).where(
            SavedJob.user_id == user_id, SavedJob.job_id == job_id, SavedJob.unsaved_at.is_(None)
        )
    )
    if saved is None:
        raise LookupError("saved job not found")
    job = session.get(Job, job_id)
    assert job is not None
    return create(session, settings, user_id, data, now, job=job, via=via)


# --- update --------------------------------------------------------------------------------

DETAIL_FIELDS = (
    "company_name",
    "job_title",
    "application_url",
    "location",
    "source",
    "applied_on",
    "contact_name",
    "contact_email",
    "contact_phone",
    "recruiter_name",
)


def update_application(
    session: Session,
    settings: Settings,
    app: Application,
    changes: dict[str, Any],
    now: datetime,
    *,
    actor: UUID,
    via: str = "web",
) -> Application:
    """Apply a partial update, recording one history event per kind of change."""
    changed_details = [
        name for name in DETAIL_FIELDS if name in changes and changes[name] != getattr(app, name)
    ]
    for name in changed_details:
        setattr(app, name, changes[name])
    if changed_details:
        if "company_name" in changed_details or "job_title" in changed_details:
            app.dedupe_key = dedupe_key(app.company_name, app.job_title)
        event(session, app, "details_updated", now, actor=actor, via=via, fields=changed_details)

    if "notes" in changes and changes["notes"] != app.notes:
        app.notes = changes["notes"]
        event(session, app, "note_updated", now, actor=actor, via=via, cleared=not app.notes)

    if "status" in changes and changes["status"] != app.status:
        back_in_use(session, app, now, actor=actor, via=via)
        unsent = bool(never_sent_ids(session, [app.id]))
        previous, app.status = app.status, changes["status"]
        app.status_changed_at = now
        sent_now = unsent and app.status not in ("started", "withdrawn")
        if sent_now and "applied_on" not in changes:
            app.applied_on = now.date()  # until now it was the day the advert was opened
        if app.first_response_at is None and app.status in RESPONSE_STATUSES:
            app.first_response_at = now
        if app.status in ("started", "applied"):
            # Back to before any answer: the stage was a mistake, and so was the answer.
            app.first_response_at = None
            app.reached_interview = bool(
                session.scalar(
                    select(ApplicationInterview.id)
                    .where(
                        ApplicationInterview.application_id == app.id,
                        ApplicationInterview.status == "completed",
                    )
                    .limit(1)
                )
            )
        if app.status in INTERVIEW_OR_LATER:
            app.reached_interview = True
        event(
            session,
            app,
            "status_changed",
            now,
            actor=actor,
            via=via,
            from_status=previous,
            to_status=app.status,
        )

    follow_up_changed = False
    if "next_follow_up_at" in changes and changes["next_follow_up_at"] != app.next_follow_up_at:
        app.next_follow_up_at = changes["next_follow_up_at"]
        follow_up_changed = True
    if "follow_up_note" in changes and changes["follow_up_note"] != app.follow_up_note:
        app.follow_up_note = changes["follow_up_note"]
        follow_up_changed = True
    if follow_up_changed:
        if app.next_follow_up_at:
            event(
                session,
                app,
                "follow_up_set",
                now,
                actor=actor,
                via=via,
                at=app.next_follow_up_at.isoformat(),
            )
        else:
            event(session, app, "follow_up_cleared", now, actor=actor, via=via)

    app.updated_at = now
    sync_reminders(session, settings, app, now)
    return app


# --- interviews ------------------------------------------------------------------------------


def add_interview(
    session: Session,
    settings: Settings,
    app: Application,
    values: dict[str, Any],
    now: datetime,
    *,
    actor: UUID,
    via: str = "web",
) -> ApplicationInterview:
    interview = ApplicationInterview(
        application_id=app.id,
        user_id=app.user_id,
        status="scheduled",
        created_at=now,
        updated_at=now,
        **values,
    )
    session.add(interview)
    session.flush()
    back_in_use(session, app, now, actor=actor, via=via)
    event(
        session,
        app,
        "interview_scheduled",
        now,
        actor=actor,
        via=via,
        interview_id=str(interview.id),
        at=interview.scheduled_at.isoformat(),
        type=interview.kind,
    )
    if app.status in ("started", "applied", "screening", "assessment"):
        update_application(
            session, settings, app, {"status": "interview"}, now, actor=actor, via=via
        )
    else:
        app.updated_at = now
        sync_reminders(session, settings, app, now)
    return interview


def update_interview(
    session: Session,
    settings: Settings,
    app: Application,
    interview_id: UUID,
    values: dict[str, Any],
    now: datetime,
    *,
    actor: UUID,
    via: str = "web",
) -> ApplicationInterview:
    interview = session.scalar(
        select(ApplicationInterview).where(
            ApplicationInterview.id == interview_id,
            ApplicationInterview.application_id == app.id,
            ApplicationInterview.user_id == app.user_id,
        )
    )
    if interview is None:
        raise LookupError("interview not found")
    changed = [k for k, v in values.items() if getattr(interview, k) != v]
    for name in changed:
        setattr(interview, name, values[name])
    if changed:
        interview.updated_at = now
        kind = {
            "completed": "interview_completed",
            "cancelled": "interview_cancelled",
        }.get(values.get("status", ""), "interview_updated")
        event(
            session,
            app,
            kind,
            now,
            actor=actor,
            via=via,
            interview_id=str(interview.id),
            fields=sorted(changed),
            at=interview.scheduled_at.isoformat(),
        )
        app.updated_at = now
        sync_reminders(session, settings, app, now)
    return interview


# --- reminders -----------------------------------------------------------------------------


def _effective(session: Session, settings: Settings, user_id: UUID) -> schedule.EffectiveSettings:
    return schedule.effective(session.get(UserNotificationSettings, user_id), settings)


def _cancel(session: Session, condition: Any, reason: str, now: datetime) -> int:
    return session.execute(
        update(ApplicationReminder)
        .where(condition, ApplicationReminder.status.in_(("pending", "retrying")))
        .values(status="cancelled", status_reason=reason, updated_at=now)
    ).rowcount


def _settled(
    session: Session, app: Application, kind: str, remind_at: datetime, interview_id: UUID | None
) -> bool:
    """Whether this reminder is over: delivered, failed for good, or cancelled by the user.
    Changing something else on the application must not send it again.

    An interview is reminded of once for each time it is set to. A follow-up is reminded of
    once for its time."""
    mine = and_(
        ApplicationReminder.application_id == app.id,
        ApplicationReminder.kind == kind,
        ApplicationReminder.interview_id == interview_id
        if interview_id is not None
        else ApplicationReminder.remind_at == remind_at,
    )
    set_at = select(func.max(ApplicationEvent.created_at)).where(
        ApplicationEvent.application_id == app.id
    )
    if interview_id is not None:
        moved = func.jsonb_exists(ApplicationEvent.details["fields"], "scheduled_at")
        set_at = set_at.where(
            ApplicationEvent.details["interview_id"].as_string() == str(interview_id),
            or_(ApplicationEvent.kind == "interview_scheduled", moved),
        )
    else:
        set_at = set_at.where(ApplicationEvent.kind == "follow_up_set")
    last_set = session.scalar(set_at) or app.created_at
    over = ApplicationReminder.status.in_(("sent", "failed", "expired"))
    if interview_id is not None:
        over = and_(over, ApplicationReminder.created_at >= last_set)
    by_user = and_(
        ApplicationReminder.status == "cancelled",
        ApplicationReminder.status_reason == "cancelled_by_user",
        ApplicationReminder.updated_at >= last_set,
    )
    found = session.scalar(select(ApplicationReminder.id).where(mine, or_(over, by_user)).limit(1))
    return found is not None


def _ensure(
    session: Session,
    app: Application,
    kind: str,
    remind_at: datetime,
    eff: schedule.EffectiveSettings,
    now: datetime,
    *,
    interview_id: UUID | None = None,
    note: str | None = None,
) -> None:
    """Keep exactly one active reminder of this kind at ``remind_at``."""
    condition = and_(
        ApplicationReminder.application_id == app.id,
        ApplicationReminder.kind == kind,
        ApplicationReminder.status.in_(ACTIVE_REMINDER_STATUSES),
    )
    if interview_id is not None:
        condition = and_(condition, ApplicationReminder.interview_id == interview_id)
    current = session.scalars(select(ApplicationReminder).where(condition)).all()
    if any(r.remind_at == remind_at and r.note == note for r in current):
        return
    if _settled(session, app, kind, remind_at, interview_id):
        _cancel(session, condition, "rescheduled", now)
        return
    # A row being sent right now is left alone; its delivery re-checks eligibility.
    _cancel(session, condition, "rescheduled", now)
    if any(r.status == "processing" for r in current):
        return
    session.add(
        ApplicationReminder(
            user_id=app.user_id,
            application_id=app.id,
            interview_id=interview_id,
            kind=kind,
            remind_at=remind_at,
            deliver_at=schedule.quiet_hours_end(max(remind_at, now), eff),
            note=note,
            status="pending",
            created_at=now,
            updated_at=now,
        )
    )
    session.flush()


def sync_reminders(session: Session, settings: Settings, app: Application, now: datetime) -> None:
    """Bring this application's follow-up and interview reminders in line with
    its current state. Closed applications keep no active reminders."""
    session.flush()
    mine = ApplicationReminder.application_id == app.id
    if app.status in CLOSED_STATUSES or app.archived_at is not None:
        reason = app.status if app.status in CLOSED_STATUSES else "archived"
        _cancel(session, mine, f"application_{reason}", now)
        return
    eff = _effective(session, settings, app.user_id)
    follow_up = and_(mine, ApplicationReminder.kind == "follow_up")
    if app.next_follow_up_at is not None:
        _ensure(session, app, "follow_up", app.next_follow_up_at, eff, now, note=app.follow_up_note)
    else:
        _cancel(session, follow_up, "follow_up_cleared", now)
    for interview in session.scalars(
        select(ApplicationInterview).where(ApplicationInterview.application_id == app.id)
    ):
        own = and_(mine, ApplicationReminder.interview_id == interview.id)
        if interview.status != "scheduled" or interview.scheduled_at <= now:
            _cancel(session, own, f"interview_{interview.status}", now)
            continue
        remind_at = max(interview.scheduled_at - INTERVIEW_REMINDER_LEAD, now)
        _ensure(session, app, "interview", remind_at, eff, now, interview_id=interview.id)


def add_custom_reminder(
    session: Session,
    settings: Settings,
    app: Application,
    remind_at: datetime,
    note: str | None,
    now: datetime,
    *,
    actor: UUID,
    via: str = "web",
) -> ApplicationReminder:
    if app.status in CLOSED_STATUSES or app.archived_at is not None:
        state = app.status if app.status in CLOSED_STATUSES else "archived"
        raise ApplicationError(
            f"The application is {state}; reminders are off", "application_closed"
        )
    existing = session.scalar(
        select(ApplicationReminder).where(
            ApplicationReminder.application_id == app.id,
            ApplicationReminder.kind == "custom",
            ApplicationReminder.remind_at == remind_at,
        )
    )
    if existing is not None:
        return existing  # idempotent: the same reminder is never created twice
    eff = _effective(session, settings, app.user_id)
    reminder = ApplicationReminder(
        user_id=app.user_id,
        application_id=app.id,
        kind="custom",
        remind_at=remind_at,
        deliver_at=schedule.quiet_hours_end(max(remind_at, now), eff),
        note=note,
        status="pending",
        created_at=now,
        updated_at=now,
    )
    session.add(reminder)
    session.flush()
    event(session, app, "reminder_added", now, actor=actor, via=via, at=remind_at.isoformat())
    app.updated_at = now
    return reminder


def cancel_reminder(
    session: Session,
    app: Application,
    reminder_id: UUID,
    now: datetime,
    *,
    actor: UUID,
    via: str = "web",
) -> None:
    cancelled = _cancel(
        session,
        and_(
            ApplicationReminder.id == reminder_id,
            ApplicationReminder.application_id == app.id,
            ApplicationReminder.user_id == app.user_id,
        ),
        "cancelled_by_user",
        now,
    )
    if not cancelled:
        raise LookupError("reminder not found or no longer pending")
    event(session, app, "reminder_cancelled", now, actor=actor, via=via)


# --- overview and analytics ----------------------------------------------------------------


def job_states(session: Session, job_ids: list[UUID], now: datetime) -> dict[UUID, dict[str, Any]]:
    """Whether each linked vacancy is still offered, and if not, why."""
    if not job_ids:
        return {}
    rows = session.execute(
        select(
            Job.id,
            Job.status,
            Job.closed_reason,
            Job.closes_at,
            Job.duplicate_of_job_id,
            Job.published_at,
            Job.original_published_at,
            Job.recruited_at,
            Job.open_confirmed_at,
        ).where(Job.id.in_(job_ids))
    ).all()
    states: dict[UUID, dict[str, Any]] = {}
    for row in rows:
        if row.status != "closed":
            state = availability(row, now)
        elif row.closed_reason == "expired":
            state = "expired"
        elif row.closed_reason == "duplicate":
            state = "merged"
        else:
            state = "removed"
        states[row.id] = {
            "state": state,
            "job_status": row.status,
            "closed_reason": row.closed_reason,
            "closes_at": row.closes_at,
            "duplicate_of_job_id": row.duplicate_of_job_id,
        }
    return states


def upcoming_interviews(
    session: Session, user_id: UUID, now: datetime, *, within: timedelta | None, limit: int
) -> list[dict[str, Any]]:
    """Scheduled interviews that are still to come, the next one first."""
    rows = session.execute(
        select(ApplicationInterview, Application.company_name, Application.job_title)
        .join(Application, Application.id == ApplicationInterview.application_id)
        .where(
            ApplicationInterview.user_id == user_id,
            ApplicationInterview.status == "scheduled",
            ApplicationInterview.scheduled_at >= now,
            running(),
            *([ApplicationInterview.scheduled_at < now + within] if within else []),
        )
        .order_by(ApplicationInterview.scheduled_at, ApplicationInterview.id)
        .limit(limit)
    ).all()
    return [{"interview": i, "company_name": c, "job_title": t} for i, c, t in rows]


def overview(session: Session, user_id: UUID, now: datetime) -> dict[str, Any]:
    counts = dict(
        session.execute(
            select(Application.status, func.count())
            .where(Application.user_id == user_id, Application.archived_at.is_(None))
            .group_by(Application.status)
        ).all()
    )
    archived = session.scalar(
        select(func.count())
        .select_from(Application)
        .where(Application.user_id == user_id, Application.archived_at.is_not(None))
    )
    overdue = session.scalars(
        select(Application)
        .where(
            Application.user_id == user_id,
            Application.next_follow_up_at.is_not(None),
            Application.next_follow_up_at < now,
            running(),
        )
        .order_by(Application.next_follow_up_at)
        .limit(20)
    ).all()
    due_soon = session.scalars(
        select(Application)
        .where(
            Application.user_id == user_id,
            Application.next_follow_up_at >= now,
            Application.next_follow_up_at < now + timedelta(days=7),
            running(),
        )
        .order_by(Application.next_follow_up_at)
        .limit(20)
    ).all()
    recent = session.scalars(
        select(Application)
        .where(Application.user_id == user_id, Application.archived_at.is_(None))
        .order_by(Application.updated_at.desc(), Application.id.desc())
        .limit(5)
    ).all()
    return {
        "total": sum(counts.values()) + (archived or 0),
        "archived": archived or 0,
        "by_status": counts,
        "upcoming_interviews": upcoming_interviews(
            session, user_id, now, within=timedelta(days=30), limit=20
        ),
        "overdue_follow_ups": list(overdue),
        "follow_ups_due_soon": list(due_soon),
        "recently_updated": list(recent),
    }


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    if denominator < MIN_RATE_SAMPLE:
        return {
            "value": None,
            "numerator": numerator,
            "denominator": denominator,
            "reason": f"needs at least {MIN_RATE_SAMPLE} applications",
        }
    return {
        "value": round(numerator / denominator, 4),
        "numerator": numerator,
        "denominator": denominator,
        "reason": None,
    }


def reached_offer() -> ColumnElement[bool]:
    """SQL: an offer was made, also when it was declined or withdrawn afterwards. What counts
    is the last stage before the application was closed, so a stage set by mistake and
    corrected does not."""
    last_open = (
        select(ApplicationEvent.to_status)
        .where(
            ApplicationEvent.application_id == Application.id,
            ApplicationEvent.kind.in_(("created", "status_changed")),
            ApplicationEvent.to_status.not_in(CLOSED_STATUSES),
        )
        .order_by(ApplicationEvent.seq.desc())
        .limit(1)
        .scalar_subquery()
    )
    return func.coalesce(last_open, Application.status) == "offer"


def analytics(
    session: Session, user_id: UUID, now: datetime, start: date | None, end: date | None
) -> dict[str, Any]:
    """Personal job-search metrics for applications dated in ``[start, end]``.

    Rates are withheld (``value: null`` with a reason) below
    ``MIN_RATE_SAMPLE`` applications, so a single application never shows as
    "100%". Definitions are returned with the numbers.
    """
    conditions = [Application.user_id == user_id, ~never_sent()]
    if start:
        conditions.append(Application.applied_on >= start)
    if end:
        conditions.append(Application.applied_on <= end)
    apps = session.scalars(select(Application).where(*conditions)).all()
    total = len(apps)
    by_status = Counter(a.status for a in apps)
    weeks: Counter[str] = Counter()
    for a in apps:
        monday = a.applied_on - timedelta(days=a.applied_on.weekday())
        weeks[monday.isoformat()] += 1
    interviewed = sum(1 for a in apps if a.reached_interview)
    offers = (
        session.scalar(
            select(func.count()).select_from(Application).where(*conditions, reached_offer())
        )
        or 0
    )
    # Response rate: only applications old enough to expect an answer, and not withdrawn
    # before one came.
    window_end = now.date() - timedelta(days=RESPONSE_WINDOW_DAYS)
    eligible = [
        a
        for a in apps
        if a.first_response_at is not None
        or (a.status != "withdrawn" and a.applied_on <= window_end)
    ]
    responded = [a for a in eligible if a.first_response_at is not None]
    response_days = [
        (a.first_response_at.astimezone(UTC).date() - a.applied_on).days
        for a in responded
        if a.first_response_at is not None
    ]
    response_days = [d for d in response_days if d >= 0]
    overview_now = overview(session, user_id, now)
    return {
        "range": {"start": start, "end": end},
        "total": total,
        "by_status": dict(by_status),
        "over_time": [{"week": w, "applications": n} for w, n in sorted(weeks.items())],
        "interview_rate": _rate(interviewed, total),
        "offer_rate": _rate(offers, total),
        "response_rate": _rate(len(responded), len(eligible)),
        "average_days_to_response": (
            round(sum(response_days) / len(response_days), 1) if len(response_days) >= 3 else None
        ),
        "responses_measured": len(response_days),
        "upcoming_interviews": len(overview_now["upcoming_interviews"]),
        "outstanding_follow_ups": len(overview_now["overdue_follow_ups"])
        + len(overview_now["follow_ups_due_soon"]),
        "definitions": {
            "interview_rate": "Applications that reached the Interview or Offer stage, divided "
            "by all applications in the range.",
            "offer_rate": "Applications that brought an offer, also one you declined or that "
            "was withdrawn, divided by all applications in the range.",
            "response_rate": "Applications the employer answered (screening, assessment, interview, offer "
            f"or rejection), divided by applications older than {RESPONSE_WINDOW_DAYS} days or "
            "already answered; withdrawn applications without an answer are excluded.",
            "average_days_to_response": "Mean days from the application date to the first "
            "employer response; shown once at least 3 responses are recorded.",
            "included": "Applications you have sent. Those still at “To apply”, "
            "or withdrawn before you sent them, are left out. Archived ones count.",
            "minimum_sample": f"Rates need at least {MIN_RATE_SAMPLE} applications.",
        },
    }


def status_for_jobs(session: Session, user_id: UUID, job_ids: list[UUID]) -> dict[UUID, Any]:
    if not job_ids:
        return {}
    rows = session.execute(
        select(Application.job_id, Application.id, Application.status).where(
            Application.user_id == user_id, Application.job_id.in_(job_ids)
        )
    ).all()
    return {job_id: {"application_id": app_id, "status": s} for job_id, app_id, s in rows}


def search_condition(q: str) -> Any:
    like = f"%{q.strip()}%"
    return or_(Application.company_name.ilike(like), Application.job_title.ilike(like))

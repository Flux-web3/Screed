"""Application tracking: pipeline changes with history, interviews, reminder
scheduling, the workspace overview and personal analytics.

Every function takes the owner's ``user_id`` and only ever reads or writes
that user's rows; the API never resolves an application by ID alone.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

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
    UserNotificationSettings,
)
from screed_api.models.application import ACTIVE_REMINDER_STATUSES, CLOSED_STATUSES
from screed_api.notifications import schedule
from screed_api.notifications.outcomes import SENDING
from screed_api.notifications.service import active_channel, wants_reminders
from screed_api.telegram.client import BLOCKED, INVALID_CHAT, UNKNOWN_OUTCOME

#: Interview reminders go out this long before the interview (or at once when
#: the interview is booked later than that).
INTERVIEW_REMINDER_LEAD = timedelta(hours=24)
#: Why a reminder is cancelled when the user does it, not SCREED.
CANCELLED_BY_USER = "cancelled_by_user"
#: Why the worker does not send a reminder that older code made a second time.
ALREADY_HANDLED = "already_handled"
#: Why ``after_restore`` cancels one that was due when the backup was made: it was
#: probably sent since.
RESTORED = "database_restored"
#: SCREED does not put these back by itself.
_NOT_PUT_BACK = (CANCELLED_BY_USER, ALREADY_HANDLED, RESTORED)
#: A reminder more than this late (worker down, Telegram blocked) is not sent.
STALE_AFTER = timedelta(hours=48)
#: A reminder that failed for one of these reasons can be sent once Telegram works again.
CHAT_LOST = (BLOCKED, INVALID_CHAT)
#: Statuses that count as an employer response.
RESPONSE_STATUSES = ("assessment", "interview", "offer", "rejected")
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
        .order_by(JobSource.missing_since.is_not(None), JobSource.first_seen_at)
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
    lock(session, app)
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
        previous, app.status = app.status, changes["status"]
        app.status_changed_at = now
        if app.first_response_at is None and app.status in RESPONSE_STATUSES:
            app.first_response_at = now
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

    follow_up_changed = new_time = False
    if "next_follow_up_at" in changes and changes["next_follow_up_at"] != app.next_follow_up_at:
        app.next_follow_up_at = changes["next_follow_up_at"]
        follow_up_changed = new_time = True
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
    sync_reminders(session, settings, app, now, renew="follow_up" if new_time else None)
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
    lock(session, app)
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
    if app.status in ("applied", "assessment"):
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
    lock(session, app)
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
        sync_reminders(
            session, settings, app, now, renew=interview.id if "scheduled_at" in changed else None
        )
    return interview


# --- reminders -----------------------------------------------------------------------------


def _effective(session: Session, settings: Settings, user_id: UUID) -> schedule.EffectiveSettings:
    return schedule.effective(session.get(UserNotificationSettings, user_id), settings)


def lock(session: Session, app: Application) -> None:
    """Take the application's row lock and see what others have committed.

    Everything that changes an application or its reminders takes this lock first,
    then the reminders', so edits happen one after the other, and the last check
    before a reminder is sent (``reminders.begin_send``) waits for an open edit."""
    session.flush()
    session.refresh(app, with_for_update=True)


def last_moves(session: Session, interview_ids: Iterable[UUID]) -> dict[UUID, datetime]:
    """When each interview was last given another time, for those that were. A
    reminder made before that says nothing about the new time."""
    ids = {str(i): i for i in interview_ids}
    if not ids:
        return {}
    moves: dict[UUID, datetime] = {}
    for event_ in session.scalars(
        select(ApplicationEvent)
        .join(
            ApplicationInterview,
            ApplicationInterview.application_id == ApplicationEvent.application_id,
        )
        .where(
            ApplicationInterview.id.in_(ids.values()),
            ApplicationEvent.details["interview_id"].as_string()
            == cast(ApplicationInterview.id, String),
        )
        .order_by(ApplicationEvent.created_at)
    ):
        if "scheduled_at" in event_.details.get("fields", ()):
            moves[ids[event_.details["interview_id"]]] = event_.created_at
    return moves


def _reminders(session: Session, app: Application) -> list[ApplicationReminder]:
    """The application's reminders, locked, newest first."""
    rows = session.scalars(
        select(ApplicationReminder)
        .where(ApplicationReminder.application_id == app.id)
        .order_by(ApplicationReminder.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return sorted(rows, key=lambda r: (r.created_at, r.id), reverse=True)


def stop(reminder: ApplicationReminder, reason: str, now: datetime) -> bool:
    """Cancel a reminder that is still queued or claimed; its row must be locked.

    A worker that holds it finds its lease gone and does not send it. If the message
    is leaving at this very moment it cannot be called back, and whether it arrives
    is unknown here: ``last_error_code`` records that, so that this reminder never
    gets more than the one marked repeat, whatever the user does next (D-097).
    """
    if reminder.status not in ACTIVE_REMINDER_STATUSES:
        return False
    status = "cancelled"
    if reminder.status == "processing" and reminder.status_reason == SENDING:
        if reminder.last_error_code == UNKNOWN_OUTCOME:
            status, reason = "failed", UNKNOWN_OUTCOME  # that was the repeat
        reminder.last_error_code = UNKNOWN_OUTCOME
    reminder.status, reminder.status_reason, reminder.updated_at = status, reason, now
    reminder.lease_owner = reminder.lease_expires_at = None
    return True


def _restorable(
    reminder: ApplicationReminder, now: datetime, *, chosen: bool, reachable: bool
) -> bool:
    """Whether a reminder that ended unsent may be queued again. SCREED may undo what
    it did itself, except after a database restore; what the user cancelled needs the user
    to choose it again; and one
    that failed because Telegram was blocked needs a working chat. Sent, expired and
    otherwise failed reminders have had their chance, and so has a long overdue one."""
    if not chosen and now - reminder.remind_at > STALE_AFTER:
        return False
    if reminder.status == "cancelled":
        return chosen or reminder.status_reason not in _NOT_PUT_BACK
    return reminder.status == "failed" and reminder.status_reason in CHAT_LOST and reachable


def _restore(reminder: ApplicationReminder, eff: schedule.EffectiveSettings, now: datetime) -> None:
    """Queue the same reminder again, keeping the record of an unknown outcome."""
    reminder.status, reminder.status_reason, reminder.updated_at = "pending", "restored", now
    reminder.deliver_at = schedule.quiet_hours_end(max(reminder.remind_at, now), eff)
    reminder.attempt_count = 0
    if reminder.last_error_code != UNKNOWN_OUTCOME:
        reminder.last_error_code = None


def _ensure(
    session: Session,
    app: Application,
    rows: list[ApplicationReminder],
    kind: str,
    due: datetime,
    eff: schedule.EffectiveSettings,
    now: datetime,
    *,
    interview_id: UUID | None = None,
    note: str | None = None,
    renew: bool = False,
    reachable: bool = False,
    moved_at: datetime | None = None,
) -> int:
    """Keep one reminder of this kind for ``due``, and never a second one. Returns how
    many were queued.

    The same time is the same reminder: a new note changes it in place, and one that
    was stopped is restored, not replaced, so its history counts (D-097). ``renew``
    says the user has just chosen this time: a reminder they cancelled earlier is
    then due again, and a moved interview gets a new one.
    """
    mine = [r for r in rows if r.kind == kind and r.interview_id == interview_id]
    # An interview reminder that is already late is due at once, so its time is
    # the moment it was made, not ``due``.
    remind_at = max(due, now) if kind == "interview" else due

    def covers(r: ApplicationReminder) -> bool:
        if kind == "interview":
            return due <= r.remind_at < due + INTERVIEW_REMINDER_LEAD
        return r.remind_at == due

    moved = renew and kind == "interview"
    for r in mine:
        if r.status in ACTIVE_REMINDER_STATUSES:
            if covers(r) and not moved:
                if r.note != note:
                    r.note, r.updated_at = note, now
                return 0
            stop(r, "rescheduled", now)
    if moved_at is not None:  # also moved while the interview or application was closed
        mine = [r for r in mine if r.created_at >= moved_at]
    latest = None if moved else next((r for r in mine if covers(r)), None)
    if latest is not None:
        if not _restorable(latest, now, chosen=renew, reachable=reachable):
            return 0
        latest.note = note
        _restore(latest, eff, now)
        return 1
    session.flush()  # the stopped one makes room for the new one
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
    return 1


def sync_reminders(
    session: Session,
    settings: Settings,
    app: Application,
    now: datetime,
    *,
    renew: str | UUID | None = None,
) -> int:
    """Bring this application's reminders in line with its current state, and return
    how many were queued. Closed applications keep no active reminders. ``renew``
    names what the user has just given a new time: "follow_up" or an interview's
    id. Whether a reminder may be sent is decided when it is due (D-097)."""
    lock(session, app)
    rows = _reminders(session, app)
    if app.status in CLOSED_STATUSES:
        for r in rows:
            stop(r, f"application_{app.status}", now)
        return 0
    eff = _effective(session, settings, app.user_id)
    wanted = app.user_id in wants_reminders(session, [app.user_id])
    reachable = wanted and active_channel(session, app.user_id) is not None
    queued = 0
    if app.next_follow_up_at is not None:
        queued += _ensure(
            session,
            app,
            rows,
            "follow_up",
            app.next_follow_up_at,
            eff,
            now,
            note=app.follow_up_note,
            renew=renew == "follow_up",
            reachable=reachable,
        )
    else:
        for r in rows:
            if r.kind == "follow_up":
                stop(r, "follow_up_cleared", now)
    interviews = session.scalars(
        select(ApplicationInterview)
        .where(ApplicationInterview.application_id == app.id)
        .order_by(ApplicationInterview.id)
        .execution_options(populate_existing=True)
    ).all()
    moves = last_moves(session, [i.id for i in interviews])
    for interview in interviews:
        if interview.status != "scheduled" or interview.scheduled_at <= now:
            for r in rows:
                if r.interview_id == interview.id:
                    stop(r, f"interview_{interview.status}", now)
            continue
        queued += _ensure(
            session,
            app,
            rows,
            "interview",
            interview.scheduled_at - INTERVIEW_REMINDER_LEAD,
            eff,
            now,
            interview_id=interview.id,
            renew=renew == interview.id,
            reachable=reachable,
            moved_at=moves.get(interview.id),
        )
    # Nothing else remembers a custom reminder, so one that SCREED stopped comes back
    # here once the user wants reminders.
    for r in rows:
        if r.kind == "custom" and wanted and _restorable(r, now, chosen=False, reachable=reachable):
            _restore(r, eff, now)
            queued += 1
    session.flush()
    return queued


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
    """Add a reminder for a time the user chose, or put the one they had for that
    time back in the queue if it was cancelled."""
    lock(session, app)
    if app.status in CLOSED_STATUSES:
        raise ApplicationError(
            f"The application is {app.status}; reminders are off", "application_closed"
        )
    eff = _effective(session, settings, app.user_id)
    reminder = next(
        (r for r in _reminders(session, app) if r.kind == "custom" and r.remind_at == remind_at),
        None,
    )
    if reminder is not None:
        if reminder.status != "cancelled":
            return reminder  # idempotent: the same reminder is never created twice
        reminder.note = note
        _restore(reminder, eff, now)
    else:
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
    lock(session, app)
    reminder = next((r for r in _reminders(session, app) if r.id == reminder_id), None)
    if reminder is None or not stop(reminder, CANCELLED_BY_USER, now):
        raise LookupError("reminder not found or no longer pending")
    event(session, app, "reminder_cancelled", now, actor=actor, via=via)


# --- overview and analytics ----------------------------------------------------------------


def job_states(session: Session, job_ids: list[UUID]) -> dict[UUID, dict[str, Any]]:
    """Whether each linked vacancy is still active, expired or removed."""
    if not job_ids:
        return {}
    rows = session.execute(
        select(Job.id, Job.status, Job.closed_reason, Job.closes_at, Job.duplicate_of_job_id).where(
            Job.id.in_(job_ids)
        )
    ).all()
    states: dict[UUID, dict[str, Any]] = {}
    for row in rows:
        if row.status != "closed":
            state = "active"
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


def overview(session: Session, user_id: UUID, now: datetime) -> dict[str, Any]:
    counts = dict(
        session.execute(
            select(Application.status, func.count())
            .where(Application.user_id == user_id)
            .group_by(Application.status)
        ).all()
    )
    upcoming = session.execute(
        select(ApplicationInterview, Application.company_name, Application.job_title)
        .join(Application, Application.id == ApplicationInterview.application_id)
        .where(
            ApplicationInterview.user_id == user_id,
            ApplicationInterview.status == "scheduled",
            ApplicationInterview.scheduled_at >= now,
            ApplicationInterview.scheduled_at < now + timedelta(days=30),
        )
        .order_by(ApplicationInterview.scheduled_at)
        .limit(20)
    ).all()
    overdue = session.scalars(
        select(Application)
        .where(
            Application.user_id == user_id,
            Application.next_follow_up_at.is_not(None),
            Application.next_follow_up_at < now,
            Application.status.not_in(CLOSED_STATUSES),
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
            Application.status.not_in(CLOSED_STATUSES),
        )
        .order_by(Application.next_follow_up_at)
        .limit(20)
    ).all()
    recent = session.scalars(
        select(Application)
        .where(Application.user_id == user_id)
        .order_by(Application.updated_at.desc(), Application.id.desc())
        .limit(5)
    ).all()
    return {
        "total": sum(counts.values()),
        "by_status": counts,
        "upcoming_interviews": [
            {"interview": i, "company_name": c, "job_title": t} for i, c, t in upcoming
        ],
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


def analytics(
    session: Session, user_id: UUID, now: datetime, start: date | None, end: date | None
) -> dict[str, Any]:
    """Personal job-search metrics for applications dated in ``[start, end]``.

    Rates are withheld (``value: null`` with a reason) below
    ``MIN_RATE_SAMPLE`` applications, so a single application never shows as
    "100%". Definitions are returned with the numbers.
    """
    conditions = [Application.user_id == user_id]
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
    offers = sum(1 for a in apps if a.status == "offer")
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
            "offer_rate": "Applications currently at Offer, divided by all applications in the "
            "range.",
            "response_rate": "Applications the employer answered (assessment, interview, offer "
            f"or rejection), divided by applications older than {RESPONSE_WINDOW_DAYS} days or "
            "already answered; withdrawn applications without an answer are excluded.",
            "average_days_to_response": "Mean days from the application date to the first "
            "employer response; shown once at least 3 responses are recorded.",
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

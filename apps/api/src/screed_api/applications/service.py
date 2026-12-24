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
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from screed_api.captures.extract import same_link
from screed_api.config import Settings
from screed_api.models import (
    Application,
    ApplicationContact,
    ApplicationEvent,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationReminder,
    Company,
    Job,
    JobSource,
    SavedJob,
    UserNotificationSettings,
)
from screed_api.models.application import (
    ACTIVE_REMINDER_STATUSES,
    CLOSED_STATUSES,
    OPEN_OFFER_STATUSES,
    UNSENT_STATUSES,
)
from screed_api.notifications import schedule
from screed_api.notifications.outcomes import SENDING
from screed_api.notifications.service import active_channel, wants_reminders
from screed_api.telegram.client import BLOCKED, INVALID_CHAT, UNKNOWN_OUTCOME

#: Interview reminders go out this long before the interview (or at once when
#: the interview is booked later than that).
INTERVIEW_REMINDER_LEAD = timedelta(hours=24)
#: A nudge to prepare goes out earlier, when the interview is booked early enough.
PREPARATION_REMINDER_LEAD = timedelta(hours=72)
#: Reminders about a day (the last one to apply, or to answer an offer) go out on an
#: earlier morning, in the user's time zone.
DATE_REMINDER_TIME = time(9)
DEADLINE_REMINDER_DAYS = 1
OFFER_REMINDER_DAYS = 2
DATE_REMINDER_DAYS = {"deadline": DEADLINE_REMINDER_DAYS, "offer": OFFER_REMINDER_DAYS}
#: The same morning in another time zone is still the same reminder.
_ZONE_SLACK = timedelta(hours=14)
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

#: ``status_reason`` of a reminder the user cancelled.
CANCELLED_BY_USER = "cancelled_by_user"
#: How a follow-up can end, and how it was made.
FOLLOW_UP_OUTCOMES = ("sent", "dismissed")
FOLLOW_UP_CHANNELS = ("email", "phone", "message", "in_person", "other")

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
    note: str | None = None,
    occurred_at: datetime | None = None,
    contact_id: UUID | None = None,
    corrects_id: UUID | None = None,
    **details: Any,
) -> ApplicationEvent:
    entry = ApplicationEvent(
        application_id=app.id,
        user_id=app.user_id,
        actor_user_id=actor,
        kind=kind,
        from_status=from_status,
        to_status=to_status,
        details={k: v for k, v in details.items() if v is not None},
        via=via,
        note=note,
        occurred_at=occurred_at,
        contact_id=contact_id,
        corrects_id=corrects_id,
        created_at=now,
    )
    session.add(entry)
    return entry


def for_change(
    session: Session, user_id: UUID, application_id: UUID, *, archived_too: bool = False
) -> Application:
    """The user's own application, about to be changed. An archived one is read-only
    until it is restored."""
    app = get_owned(session, user_id, application_id, lock=True)
    if app.archived_at is not None and not archived_too:
        raise ApplicationError("Restore this application to change it", "archived")
    return app


def get_owned(
    session: Session, user_id: UUID, application_id: UUID, *, lock: bool = False
) -> Application:
    """The user's own application. ``lock`` makes simultaneous changes (a double
    tap, two devices) run one after the other, each seeing the one before."""
    statement = select(Application).where(
        Application.id == application_id, Application.user_id == user_id
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    app = session.scalar(statement)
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
    submission_channel: str | None = None
    confirmation_reference: str | None = None
    deadline_on: date | None = None
    status: str = "applied"
    contacts: list[dict[str, Any]] = field(default_factory=list)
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


SUBMISSION_FIELDS = ("applied_on", "submission_channel", "confirmation_reference")
UNSENT_HAS_NO_SUBMISSION = (
    "An application that is not sent yet has no application date, channel or reference"
)


def is_over(app: Application) -> bool:
    """Closed or set aside, so the user may start another attempt at the same job."""
    return app.archived_at is not None or app.status in CLOSED_STATUSES


def attempts(session: Session, user_id: UUID, job_ids: list[UUID]) -> dict[UUID, list[Application]]:
    """The user's applications for each job: the open one first, then the latest."""
    found: dict[UUID, list[Application]] = {}
    for app in session.scalars(
        select(Application)
        .where(Application.user_id == user_id, Application.job_id.in_(job_ids))
        .order_by(Application.created_at.desc(), Application.id.desc())
    ):
        assert app.job_id is not None
        found.setdefault(app.job_id, []).append(app)
    return {job_id: sorted(apps, key=is_over) for job_id, apps in found.items()}


def _refuse_tracked(session: Session, user_id: UUID, job_id: UUID, *, again: bool = True) -> None:
    """One open attempt per job. ``again`` says the user knows about an earlier one."""
    current = next(iter(attempts(session, user_id, [job_id]).get(job_id, [])), None)
    if current is None or (again and is_over(current)):
        return
    if is_over(current):
        raise ApplicationError(
            "You applied for this job before", "previous_attempt", existing_id=current.id
        )
    raise ApplicationError(
        "You already track an application for this job", "already_tracked", existing_id=current.id
    )


def _reopen(session: Session, app: Application, **values: Any) -> None:
    """Make a closed or archived attempt the open one for its job, if none is."""
    if app.job_id is None:
        for name, value in values.items():
            setattr(app, name, value)
        return
    user_id, job_id = app.user_id, app.job_id
    _refuse_tracked(session, user_id, job_id)
    try:
        with session.begin_nested():
            for name, value in values.items():
                setattr(app, name, value)
            session.flush()
    except IntegrityError:  # another attempt was opened at the same moment
        _refuse_tracked(session, user_id, job_id)
        raise


def _day(session: Session, settings: Settings, user_id: UUID, moment: datetime) -> date:
    """The calendar day it is for this user."""
    return moment.astimezone(_effective(session, settings, user_id).tz).date()


def _sent_at(
    session: Session, settings: Settings, user_id: UUID, day: date | None, now: datetime
) -> datetime | None:
    """The moment to file an application sent on an earlier day under: noon of that day
    where the user is, so that what happened since comes after it. None for today."""
    tz = _effective(session, settings, user_id).tz
    if day is None or day >= now.astimezone(tz).date():
        return None
    return datetime.combine(day, time(12), tzinfo=tz)


def refuse_same_link(session: Session, user_id: UUID, url: str | None) -> None:
    """The same posting pasted twice is one application until the user says otherwise."""
    if url is None:
        return
    for row in session.execute(
        select(Application.id, Application.application_url)
        .where(Application.user_id == user_id, Application.application_url.is_not(None))
        .order_by(Application.archived_at.is_not(None), Application.created_at.desc())
    ):
        if same_link(row.application_url, url):
            raise ApplicationError(
                "You already track an application with this link", "same_link", existing_id=row.id
            )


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
    captured: str | None = None,
) -> Application:
    """Create an application, linked to ``job`` or manual.

    A second application for the same linked job is refused while the first is
    open. Once that is closed or archived, another attempt needs
    ``allow_similar``. So does a manual record whose normalized company and title
    match an application within 30 days, or whose link is already tracked (two
    distinct ones are possible, so the user decides). ``captured`` says how the
    vacancy's details came in.
    """
    sent = data.status not in UNSENT_STATUSES
    if not sent and any(getattr(data, name) for name in SUBMISSION_FIELDS):
        raise ValueError(UNSENT_HAS_NO_SUBMISSION)
    if job is not None:
        _refuse_tracked(session, user_id, job.id, again=allow_similar)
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
    day = data.applied_on or _day(session, settings, user_id, now)
    key = dedupe_key(company, title)
    if job is None and not allow_similar:
        refuse_same_link(session, user_id, url)
        similar = session.scalar(
            select(Application.id)
            .where(
                Application.user_id == user_id,
                Application.dedupe_key == key,
                func.coalesce(
                    Application.applied_on, func.date(func.timezone("UTC", Application.created_at))
                ).between(day - timedelta(days=30), day + timedelta(days=30)),
            )
            .limit(1)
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
        applied_on=day if sent else None,
        submission_channel=data.submission_channel,
        confirmation_reference=data.confirmation_reference,
        status=data.status,
        status_changed_at=now,
        first_response_at=now if data.status in RESPONSE_STATUSES else None,
        reached_interview=data.status in INTERVIEW_OR_LATER,
        deadline_on=data.deadline_on,
        notes=data.notes,
        next_follow_up_at=data.next_follow_up_at,
        follow_up_note=data.follow_up_note,
        dedupe_key=key,
        created_at=now,
        updated_at=now,
    )
    try:
        with session.begin_nested():
            session.add(app)
            session.flush()
    except IntegrityError:
        # The same job was tracked at the same moment, for example by a double tap.
        if job is not None:
            _refuse_tracked(session, user_id, job.id)
        raise
    event(
        session,
        app,
        "created",
        now,
        actor=user_id,
        via=via,
        to_status=app.status,
        occurred_at=_sent_at(session, settings, user_id, app.applied_on, now),
        linked_job=job is not None,
        captured=captured,
        applied_on=app.applied_on.isoformat() if app.applied_on else None,
        channel=app.submission_channel,
    )
    for contact in data.contacts:
        session.add(
            ApplicationContact(
                application_id=app.id,
                user_id=user_id,
                created_at=now,
                updated_at=now,
                **{"role": "other", **contact},
            )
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
    allow_similar: bool = False,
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
    return create(
        session, settings, user_id, data, now, job=job, allow_similar=allow_similar, via=via
    )


# --- update --------------------------------------------------------------------------------

DETAIL_FIELDS = (
    "company_name",
    "job_title",
    "application_url",
    "location",
    "source",
    "deadline_on",
    "employer_reply_by",
    "no_follow_up",
    *SUBMISSION_FIELDS,
)


def _move(
    session: Session,
    settings: Settings,
    app: Application,
    status: str,
    changes: dict[str, Any],
    note: str | None,
    occurred_at: datetime | None,
    now: datetime,
    actor: UUID,
    via: str,
) -> None:
    """Change the status and record it. Sending an application takes its date,
    channel and reference out of ``changes``, so they are part of the same event."""
    if status == "applied" and occurred_at is None:
        occurred_at = _sent_at(session, settings, app.user_id, changes.get("applied_on"), now)
    previous, at = app.status, occurred_at or now
    details: dict[str, Any] = {}
    if status in UNSENT_STATUSES:
        # A correction: it was not sent after all. The history keeps the old date.
        if app.applied_on is not None:
            details["not_sent"] = app.applied_on.isoformat()
        values: dict[str, Any] = dict.fromkeys(SUBMISSION_FIELDS)
        values |= {"first_response_at": None, "reached_interview": False}
    else:
        values = {}
        sending = app.applied_on is None and (
            changes.get("applied_on") or status not in CLOSED_STATUSES
        )
        if sending:
            sent_on = changes.pop("applied_on", None) or _day(session, settings, app.user_id, at)
            values["applied_on"] = sent_on
            for name in ("submission_channel", "confirmation_reference"):
                values[name] = changes.pop(name, None) or getattr(app, name)
            details |= {"applied_on": sent_on.isoformat(), "channel": values["submission_channel"]}
        # An employer cannot answer an application that was never sent.
        answered = status in RESPONSE_STATUSES and (sending or app.applied_on is not None)
        if answered and app.first_response_at is None:
            values["first_response_at"] = at
        if status in INTERVIEW_OR_LATER:
            values["reached_interview"] = True
    values |= {"status": status, "status_changed_at": at}
    if previous in CLOSED_STATUSES and status not in CLOSED_STATUSES:
        _reopen(session, app, **values)
    else:
        for name, value in values.items():
            setattr(app, name, value)
    event(
        session,
        app,
        "status_changed",
        now,
        actor=actor,
        via=via,
        from_status=previous,
        to_status=status,
        note=note,
        occurred_at=occurred_at,
        **details,
    )


def set_archived(
    session: Session,
    settings: Settings,
    app: Application,
    archived: bool,
    now: datetime,
    *,
    actor: UUID,
    via: str = "web",
) -> Application:
    """Set an application aside, or bring it back. Nothing is deleted: only its
    reminders stop, and they return with it."""
    lock(session, app)
    if archived == (app.archived_at is not None):
        return app
    if archived:
        app.archived_at = now
    elif app.status in CLOSED_STATUSES:
        app.archived_at = None
    else:
        _reopen(session, app, archived_at=None)
    event(session, app, "archived" if archived else "restored", now, actor=actor, via=via)
    app.updated_at = now
    sync_reminders(session, settings, app, now)
    return app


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
    """Apply a partial update, recording one history event per kind of change.

    ``status_note`` and ``occurred_at`` describe a status change: what the user
    says about it and when it happened, if that was not now."""
    lock(session, app)
    changes = dict(changes)
    note, occurred_at = changes.pop("status_note", None), changes.pop("occurred_at", None)
    status = changes.pop("status", None) or app.status
    moving = status != app.status
    if (note or occurred_at) and not moving:
        raise ApplicationError("The application already has this status", "status_unchanged")
    if occurred_at is not None and occurred_at > now:
        raise ValueError("occurred_at cannot be in the future")
    if status in UNSENT_STATUSES and any(changes.get(name) for name in SUBMISSION_FIELDS):
        raise ValueError(UNSENT_HAS_NO_SUBMISSION)
    reason = changes.pop("follow_up_reason", None)
    if changes.get("no_follow_up", app.no_follow_up):
        if changes.get("next_follow_up_at"):
            raise ValueError(
                "You recorded that they asked not to be contacted. Change that before you set a "
                "follow-up date"
            )
        if app.next_follow_up_at is not None:
            changes["next_follow_up_at"] = changes["follow_up_note"] = None
    if changes.get("applied_on", True) is None:
        if app.applied_on is not None and status not in UNSENT_STATUSES:
            raise ValueError("applied_on cannot be empty")
        del changes["applied_on"]
    if moving:
        _move(session, settings, app, status, changes, note, occurred_at, now, actor, via)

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
                note=reason,
                at=app.next_follow_up_at.isoformat(),
            )
        else:
            event(session, app, "follow_up_cleared", now, actor=actor, via=via, note=reason)

    app.updated_at = now
    sync_reminders(session, settings, app, now, renew="follow_up" if new_time else None)
    return app


def finish_follow_up(
    session: Session,
    settings: Settings,
    app: Application,
    outcome: str,
    now: datetime,
    *,
    actor: UUID,
    channel: str | None = None,
    next_at: datetime | None = None,
    next_note: str | None = None,
    sent_at: datetime | None = None,
    reason: str | None = None,
    contact_id: UUID | None = None,
    unplanned: bool = False,
    via: str = "web",
) -> Application:
    """Record that the follow-up was sent or dismissed, and optionally set the next
    one. SCREED never contacts the employer: the user says what they did.

    ``unplanned`` lets them record one they had set no date for. Without it, a second tap
    on an old reminder finds nothing to record."""
    lock(session, app)
    due = app.next_follow_up_at
    if due is None and not (unplanned and outcome == "sent"):
        raise ApplicationError("No follow-up is set for this application", "no_follow_up")
    if due is None and _just_followed_up(session, app, now):
        raise ApplicationError("You have just recorded a follow-up", "already_recorded")
    if sent_at is not None and sent_at > now:
        raise ValueError("sent_at cannot be in the future")
    if contact_id is not None and not session.scalar(
        select(func.count()).where(
            ApplicationContact.id == contact_id, ApplicationContact.application_id == app.id
        )
    ):
        raise LookupError("contact not found")
    app.next_follow_up_at, app.follow_up_note = next_at, next_note if next_at else None
    if outcome == "sent":
        app.follow_up_draft = None  # it has served; the next message starts afresh
    event(
        session,
        app,
        "follow_up_cleared",
        now,
        actor=actor,
        via=via,
        note=reason,
        occurred_at=sent_at if outcome == "sent" else None,
        contact_id=contact_id,
        outcome=outcome,
        channel=channel,
        at=due.isoformat() if due else None,
    )
    if next_at:
        event(session, app, "follow_up_set", now, actor=actor, via=via, at=next_at.isoformat())
    app.updated_at = now
    sync_reminders(session, settings, app, now, renew="follow_up")
    return app


def _just_followed_up(session: Session, app: Application, now: datetime) -> bool:
    """The same tap twice: a follow-up recorded within the last two minutes."""
    return bool(
        session.scalar(
            select(func.count()).where(
                ApplicationEvent.application_id == app.id,
                ApplicationEvent.kind == "follow_up_cleared",
                ApplicationEvent.details["outcome"].as_string() == "sent",
                ApplicationEvent.created_at > now - timedelta(minutes=2),
            )
        )
    )


# --- interviews ------------------------------------------------------------------------------


def _own_contact(session: Session, app: Application, values: dict[str, Any]) -> None:
    contact_id = values.get("contact_id")
    if contact_id is not None and not session.scalar(
        select(func.count()).where(
            ApplicationContact.id == contact_id, ApplicationContact.application_id == app.id
        )
    ):
        raise LookupError("contact not found")


def _interview(session: Session, app: Application, interview_id: UUID) -> ApplicationInterview:
    interview = session.scalar(
        select(ApplicationInterview).where(
            ApplicationInterview.id == interview_id,
            ApplicationInterview.application_id == app.id,
            ApplicationInterview.user_id == app.user_id,
        )
    )
    if interview is None:
        raise LookupError("interview not found")
    return interview


def _interview_event(interview: ApplicationInterview, what: str) -> str:
    """An assessment is stored like an interview but named as what it is."""
    return f"{'assessment' if interview.kind == 'assessment' else 'interview'}_{what}"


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
    _own_contact(session, app, values)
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
        _interview_event(interview, "scheduled"),
        now,
        actor=actor,
        via=via,
        interview_id=str(interview.id),
        at=interview.scheduled_at.isoformat(),
        type=interview.kind,
        round=interview.round,
    )
    stage = "assessment" if interview.kind == "assessment" else "interview"
    earlier = (*UNSENT_STATUSES, "applied", "assessment")
    if app.status in earlier and app.status != stage:
        update_application(session, settings, app, {"status": stage}, now, actor=actor, via=via)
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
    reason: str | None = None,
    via: str = "web",
) -> ApplicationInterview:
    """``reason`` is why it moved or was cancelled; the history keeps it with the old time."""
    lock(session, app)
    interview = _interview(session, app, interview_id)
    _own_contact(session, app, values)
    before = interview.scheduled_at
    changed = [k for k, v in values.items() if getattr(interview, k) != v]
    for name in changed:
        setattr(interview, name, values[name])
    if changed:
        interview.updated_at = now
        ended = values.get("status") if "status" in changed else None
        kind = _interview_event(
            interview, ended if ended in ("completed", "cancelled") else "updated"
        )
        event(
            session,
            app,
            kind,
            now,
            actor=actor,
            via=via,
            interview_id=str(interview.id),
            note=reason,
            fields=sorted(changed),
            at=interview.scheduled_at.isoformat(),
            was=before.isoformat() if "scheduled_at" in changed else None,
        )
        app.updated_at = now
        sync_reminders(
            session, settings, app, now, renew=interview.id if "scheduled_at" in changed else None
        )
    return interview


def review_interview(
    session: Session,
    settings: Settings,
    app: Application,
    interview_id: UUID,
    review: dict[str, Any],
    now: datetime,
    *,
    via: str = "web",
) -> ApplicationInterview:
    """Keep the user's look back at an interview that is over. It counts as completed."""
    interview = _interview(session, app, interview_id)
    if interview.status == "cancelled" or interview.scheduled_at > now:
        raise ApplicationError(
            "You can review an interview once it has taken place", "interview_not_over"
        )
    if interview.status == "scheduled":
        update_interview(
            session,
            settings,
            app,
            interview_id,
            {"status": "completed"},
            now,
            actor=app.user_id,
            via=via,
        )
    lock(session, app)
    kept = {k: v for k, v in (interview.review or {}).items() if k != "reviewed_at"}
    if kept == review:
        return interview
    first = interview.review is None
    interview.review = review | {"reviewed_at": now.isoformat()}
    interview.updated_at = app.updated_at = now
    if first:  # what was written is private; the history says only that it was
        event(
            session,
            app,
            "interview_reviewed",
            now,
            actor=app.user_id,
            via=via,
            interview_id=str(interview.id),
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


def last_date_changes(
    session: Session, application_ids: Iterable[UUID]
) -> dict[tuple[UUID, str], datetime]:
    """The same for the last day to apply and to answer an offer, by application and
    kind of reminder."""
    changes: dict[tuple[UUID, str], datetime] = {}
    names = {
        "details_updated": ("deadline", "deadline_on"),
        "offer_updated": ("offer", "respond_by"),
    }
    for event_ in session.scalars(
        select(ApplicationEvent)
        .where(
            ApplicationEvent.application_id.in_(list(application_ids)),
            ApplicationEvent.kind.in_(names),
        )
        .order_by(ApplicationEvent.created_at)
    ):
        kind, name = names[event_.kind]
        if name in event_.details.get("fields", ()):
            changes[event_.application_id, kind] = event_.created_at
    return changes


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


def covers(kind: str, due: datetime, remind_at: datetime, now: datetime) -> bool:
    """Whether a reminder for ``remind_at`` was one for what is ``due``. Reminders about
    an interview or a last day are also made late, while the date is still to come."""
    if kind == "interview":
        return due <= remind_at < due + INTERVIEW_REMINDER_LEAD
    if kind in DATE_REMINDER_DAYS:
        return due <= remind_at <= now or abs(remind_at - due) <= _ZONE_SLACK
    return remind_at == due


def _offer(session: Session, app: Application) -> ApplicationOffer | None:
    return session.scalar(select(ApplicationOffer).where(ApplicationOffer.application_id == app.id))


def date_days(app: Application, offer: ApplicationOffer | None) -> dict[str, date | None]:
    """The last day to apply and to answer the offer, while they matter."""
    return {
        "deadline": app.deadline_on if app.status in UNSENT_STATUSES else None,
        "offer": offer.respond_by if offer and offer.status in OPEN_OFFER_STATUSES else None,
    }


def date_reminder_at(kind: str, day: date, eff: schedule.EffectiveSettings) -> datetime:
    return schedule.at_local(
        day - timedelta(days=DATE_REMINDER_DAYS[kind]), DATE_REMINDER_TIME, eff.tz
    )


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
    create: bool = True,
) -> int:
    """Keep one reminder of this kind for ``due``, and never a second one. Returns how
    many were queued.

    The same time is the same reminder: a new note changes it in place, and one that
    was stopped is restored, not replaced, so its history counts (D-097). ``renew``
    says the user has just chosen this time: a reminder they cancelled earlier is
    then due again, and a moved interview gets a new one. Without ``create`` a
    reminder is only kept or restored, never made.
    """
    mine = [r for r in rows if r.kind == kind and r.interview_id == interview_id]
    # An interview reminder that is already late is due at once, so its time is
    # the moment it was made, not ``due``.
    remind_at = due if kind in ("follow_up", "preparation") else max(due, now)

    moved = renew and kind == "interview"
    for r in mine:
        if r.status in ACTIVE_REMINDER_STATUSES:
            if covers(kind, due, r.remind_at, now) and not moved:
                if r.note != note:
                    r.note, r.updated_at = note, now
                return 0
            if not create and r.remind_at <= now:
                return 0  # due already, and still worth sending
            stop(r, "rescheduled", now)
    if moved_at is not None:  # also moved while the interview or application was closed
        mine = [r for r in mine if r.created_at >= moved_at]
    latest = None if moved else next((r for r in mine if covers(kind, due, r.remind_at, now)), None)
    if latest is not None:
        if not _restorable(latest, now, chosen=renew, reachable=reachable):
            return 0
        latest.note = note
        _restore(latest, eff, now)
        return 1
    if not create:
        return 0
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
    if is_over(app):
        reason = "archived" if app.archived_at else app.status
        for r in rows:
            stop(r, f"application_{reason}", now)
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
        prepare_at = interview.scheduled_at - PREPARATION_REMINDER_LEAD
        queued += _ensure(
            session,
            app,
            rows,
            "preparation",
            prepare_at,
            eff,
            now,
            interview_id=interview.id,
            reachable=reachable,
            moved_at=moves.get(interview.id),
            create=prepare_at > now,  # moved closer: the interview's own reminder is next
        )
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
    today = now.astimezone(eff.tz).date()
    changed = last_date_changes(session, [app.id])
    for kind, day in date_days(app, _offer(session, app)).items():
        if day is None or day < today:
            for r in rows:
                if r.kind == kind:
                    stop(r, f"{kind}_over", now)
            continue
        queued += _ensure(
            session,
            app,
            rows,
            kind,
            date_reminder_at(kind, day, eff),
            eff,
            now,
            reachable=reachable,
            moved_at=changed.get((app.id, kind)),
        )
    # Nothing else remembers a custom reminder, so one that SCREED stopped comes back
    # here once the user wants reminders.
    for r in rows:
        if r.kind == "custom" and wanted and _restorable(r, now, chosen=False, reachable=reachable):
            _restore(r, eff, now)
            queued += 1
    session.flush()
    return queued


def _reminder_event(
    session: Session,
    app: Application,
    reminder: ApplicationReminder,
    kind: str,
    now: datetime,
    actor: UUID,
    via: str,
) -> None:
    event(
        session,
        app,
        kind,
        now,
        actor=actor,
        via=via,
        reminder_id=str(reminder.id),
        at=reminder.remind_at.isoformat(),
    )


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
    _reminder_event(session, app, reminder, "reminder_added", now, actor, via)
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
    event(
        session,
        app,
        "reminder_cancelled",
        now,
        actor=actor,
        via=via,
        reminder_id=str(reminder_id),
    )


def retry_reminder(
    session: Session, settings: Settings, app: Application, reminder_id: UUID, now: datetime
) -> ApplicationReminder:
    """Queue a reminder that Telegram did not take, or that came too late, once more.

    One whose outcome is unknown keeps that mark: it goes out as a possible repeat, and
    if Telegram's answer is lost again it ends there, until the user asks again (D-097)."""
    lock(session, app)
    reminder = next((r for r in _reminders(session, app) if r.id == reminder_id), None)
    if reminder is None:
        raise LookupError("reminder not found")
    if reminder.status in ACTIVE_REMINDER_STATUSES:
        return reminder  # tapped twice, or it is being retried already
    if not undelivered(reminder):
        raise ApplicationError("This reminder did not fail", "reminder_not_failed")
    if is_over(app):
        raise ApplicationError("The application is closed; reminders are off", "application_closed")
    if app.user_id not in wants_reminders(session, [app.user_id]):
        raise ApplicationError(
            "Reminders are off in your alert settings. Turn them on, then try again",
            "reminders_disabled",
        )
    if active_channel(session, app.user_id) is None:
        raise ApplicationError(
            "Telegram cannot reach you. Open the bot and press Start, then try again",
            "telegram_unavailable",
        )
    eff = _effective(session, settings, app.user_id)
    try:
        with session.begin_nested():
            _restore(reminder, eff, now)
            reminder.status_reason, reminder.retried_at = "retried_by_user", now
            session.flush()
    except IntegrityError:
        raise ApplicationError(
            "A newer reminder for this is already planned", "reminder_replaced"
        ) from None
    return reminder


def undelivered(reminder: ApplicationReminder) -> bool:
    """Whether the user should have had this reminder and did not."""
    return reminder.status in ("failed", "expired") or (
        reminder.status == "cancelled" and reminder.status_reason == "no_active_channel"
    )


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
            .where(Application.user_id == user_id, Application.archived_at.is_(None))
            .group_by(Application.status)
        ).all()
    )
    archived = session.scalar(
        select(func.count()).where(
            Application.user_id == user_id, Application.archived_at.is_not(None)
        )
    )
    upcoming = session.execute(
        select(ApplicationInterview, Application.company_name, Application.job_title)
        .join(Application, Application.id == ApplicationInterview.application_id)
        .where(
            ApplicationInterview.user_id == user_id,
            ApplicationInterview.status == "scheduled",
            ApplicationInterview.scheduled_at >= now,
            ApplicationInterview.scheduled_at < now + timedelta(days=30),
            Application.archived_at.is_(None),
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
            Application.archived_at.is_(None),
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
            Application.archived_at.is_(None),
        )
        .order_by(Application.next_follow_up_at)
        .limit(20)
    ).all()
    today = now.date()
    deadlines = session.scalars(
        select(Application)
        .where(
            Application.user_id == user_id,
            Application.deadline_on.between(today - timedelta(days=1), today + timedelta(days=14)),
            Application.status.in_(UNSENT_STATUSES),
            Application.archived_at.is_(None),
        )
        .order_by(Application.deadline_on)
        .limit(20)
    ).all()
    to_review = session.execute(
        select(ApplicationInterview, Application.company_name, Application.job_title)
        .join(Application, Application.id == ApplicationInterview.application_id)
        .where(
            ApplicationInterview.user_id == user_id,
            ApplicationInterview.status != "cancelled",
            ApplicationInterview.review.is_(None),
            ApplicationInterview.scheduled_at < now,
            ApplicationInterview.scheduled_at > now - timedelta(days=14),
            Application.archived_at.is_(None),
        )
        .order_by(ApplicationInterview.scheduled_at.desc())
        .limit(20)
    ).all()
    missed = [
        {"reminder": r, "company_name": app.company_name, "job_title": app.job_title}
        for r, app in session.execute(
            select(ApplicationReminder, Application)
            .join(Application, Application.id == ApplicationReminder.application_id)
            .where(
                ApplicationReminder.user_id == user_id,
                # Without Telegram there is nothing that failed; the application says so.
                ApplicationReminder.status.in_(("failed", "expired")),
                ApplicationReminder.updated_at > now - timedelta(days=7),
                Application.archived_at.is_(None),
                Application.status.not_in(CLOSED_STATUSES),
            )
            .order_by(ApplicationReminder.remind_at.desc())
            .limit(20)
        )
    ]
    recent = session.scalars(
        select(Application)
        .where(Application.user_id == user_id, Application.archived_at.is_(None))
        .order_by(Application.updated_at.desc(), Application.id.desc())
        .limit(5)
    ).all()
    return {
        "total": sum(counts.values()),
        "by_status": counts,
        "archived": archived or 0,
        "upcoming_interviews": [
            {"interview": i, "company_name": c, "job_title": t} for i, c, t in upcoming
        ],
        "interviews_to_review": [
            {"interview": i, "company_name": c, "job_title": t} for i, c, t in to_review
        ],
        "undelivered_reminders": missed,
        "overdue_follow_ups": list(overdue),
        "follow_ups_due_soon": list(due_soon),
        "deadlines": list(deadlines),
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
    """Personal job-search metrics for applications sent in ``[start, end]``.
    One that was never sent has no date and is not counted; an archived one is.

    Rates are withheld (``value: null`` with a reason) below
    ``MIN_RATE_SAMPLE`` applications, so a single application never shows as
    "100%". Definitions are returned with the numbers.
    """
    conditions = [Application.user_id == user_id, Application.applied_on.is_not(None)]
    if start:
        conditions.append(Application.applied_on >= start)
    if end:
        conditions.append(Application.applied_on <= end)
    rows = session.scalars(select(Application).where(*conditions)).all()
    apps = [(a, a.applied_on) for a in rows if a.applied_on is not None]
    total = len(apps)
    by_status = Counter(a.status for a, _ in apps)
    weeks: Counter[str] = Counter()
    for _, sent_on in apps:
        monday = sent_on - timedelta(days=sent_on.weekday())
        weeks[monday.isoformat()] += 1
    interviewed = sum(1 for a, _ in apps if a.reached_interview)
    offers = sum(1 for a, _ in apps if a.status == "offer")
    # Response rate: only applications old enough to expect an answer, and not withdrawn
    # before one came.
    window_end = now.date() - timedelta(days=RESPONSE_WINDOW_DAYS)
    eligible = [
        (a, sent_on)
        for a, sent_on in apps
        if a.first_response_at is not None or (a.status != "withdrawn" and sent_on <= window_end)
    ]
    responded = [(a, sent_on) for a, sent_on in eligible if a.first_response_at is not None]
    response_days = [
        (a.first_response_at.astimezone(UTC).date() - sent_on).days
        for a, sent_on in responded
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
            "applications": "Applications you marked as sent, including archived ones. Those "
            "still at Interested or Preparing are not counted.",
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
    return {
        job_id: {
            "application_id": found[0].id,
            "status": found[0].status,
            "archived": found[0].archived_at is not None,
        }
        for job_id, found in attempts(session, user_id, job_ids).items()
    }


def search_condition(q: str) -> Any:
    like = f"%{q.strip()}%"
    return or_(Application.company_name.ilike(like), Application.job_title.ilike(like))

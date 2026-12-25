"""What the user adds to an application's history themselves: contacts, logged
activity (a call, an assessment, an offer) and corrections of earlier entries.

SCREED takes all of it as the user's word. Nothing here contacts an employer or
confirms anything with one. History is only ever added to: a correction is a new
entry that names the one it corrects, and readers get the corrected version with the
first one beside it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from screed_api.applications.service import (
    RESPONSE_STATUSES,
    ApplicationError,
    event,
    update_application,
)
from screed_api.config import Settings
from screed_api.models import (
    Application,
    ApplicationContact,
    ApplicationEvent,
    ApplicationInterview,
    CareerDocument,
)
from screed_api.models.application import ACTIVITY_KINDS

MAX_CONTACTS = 20
#: Entries whose date, note or contact can be corrected. The rest record a change that
#: SCREED itself made at that moment; those are changed by making another change.
CORRECTABLE = (*ACTIVITY_KINDS, "status_changed")
#: A phone's clock may run a little ahead of the server's.
CLOCK_SKEW = timedelta(minutes=5)


# --- contacts --------------------------------------------------------------------------------


def contacts(session: Session, application_id: UUID) -> list[ApplicationContact]:
    return list(
        session.scalars(
            select(ApplicationContact)
            .where(ApplicationContact.application_id == application_id)
            .order_by(ApplicationContact.created_at, ApplicationContact.id)
        )
    )


def _contact(session: Session, app: Application, contact_id: UUID) -> ApplicationContact:
    contact = session.scalar(
        select(ApplicationContact).where(
            ApplicationContact.id == contact_id,
            ApplicationContact.application_id == app.id,
            ApplicationContact.user_id == app.user_id,
        )
    )
    if contact is None:
        raise LookupError("contact not found")
    return contact


def _forget_old_copy(app: Application) -> None:
    """0018 left the application's former contact in place for the release before it.
    Once the user edits or deletes a contact, that copy must not outlive the change."""
    app.contact_name = app.contact_email = app.contact_phone = app.recruiter_name = None


def _forget_in_draft(app: Application, contact: ApplicationContact) -> None:
    """A deleted person must not live on in the saved message that addresses them."""
    draft = app.follow_up_draft
    written = f"{draft['subject']}\n{draft['body']}".casefold() if draft else ""
    if any(v and v.casefold() in written for v in (contact.name, contact.email, contact.phone)):
        app.follow_up_draft = None


def add_contact(
    session: Session, app: Application, values: dict[str, Any], now: datetime, *, via: str
) -> ApplicationContact:
    known = session.scalar(select(func.count()).where(ApplicationContact.application_id == app.id))
    if (known or 0) >= MAX_CONTACTS:
        raise ApplicationError(
            f"An application can have up to {MAX_CONTACTS} contacts", "contact_limit"
        )
    contact = ApplicationContact(
        application_id=app.id, user_id=app.user_id, created_at=now, updated_at=now, **values
    )
    session.add(contact)
    session.flush()
    # The history names the role only: who it is stays in the contact, which can be deleted.
    event(
        session,
        app,
        "contact_added",
        now,
        actor=app.user_id,
        via=via,
        contact_id=contact.id,
        role=contact.role,
    )
    app.updated_at = now
    return contact


def add_missing_contacts(
    session: Session, app: Application, wanted: list[dict[str, Any]], now: datetime, *, via: str
) -> None:
    """Add the contacts the application does not have yet. The website before 0018 sends
    its contact fields with every save, so most of the time there is nothing to add."""
    if not wanted:
        return
    known = {(c.name, c.email, c.phone) for c in contacts(session, app.id)}
    for values in wanted:
        if (values["name"], values["email"], values["phone"]) not in known:
            add_contact(session, app, values, now, via=via)


def update_contact(
    session: Session,
    app: Application,
    contact_id: UUID,
    values: dict[str, Any],
    now: datetime,
    *,
    via: str,
) -> ApplicationContact:
    contact = _contact(session, app, contact_id)
    changed = sorted(k for k, v in values.items() if getattr(contact, k) != v)
    if not changed:
        return contact
    after = {k: values.get(k, getattr(contact, k)) for k in ("name", "email", "phone")}
    if not any(after.values()):
        raise ValueError("A contact needs a name, an email address or a phone number")
    for name in changed:
        setattr(contact, name, values[name])
    contact.updated_at = app.updated_at = now
    _forget_old_copy(app)
    event(
        session,
        app,
        "contact_updated",
        now,
        actor=app.user_id,
        via=via,
        contact_id=contact.id,
        role=contact.role,
        fields=changed,
    )
    return contact


def remove_contact(
    session: Session, app: Application, contact_id: UUID, now: datetime, *, via: str
) -> None:
    """Deletes the person's details for good. Entries that named them stay, without them."""
    contact = _contact(session, app, contact_id)
    event(session, app, "contact_removed", now, actor=app.user_id, via=via, role=contact.role)
    _forget_old_copy(app)
    _forget_in_draft(app, contact)
    session.flush()
    session.delete(contact)
    session.flush()
    session.expire_all()
    app.updated_at = now


# --- activity --------------------------------------------------------------------------------


def _past(moment: datetime | None, now: datetime) -> datetime | None:
    if moment is not None and moment > now + CLOCK_SKEW:
        raise ValueError("occurred_at cannot be in the future")
    return moment


def log_activity(
    session: Session,
    settings: Settings,
    app: Application,
    kind: str,
    now: datetime,
    *,
    via: str,
    occurred_at: datetime | None = None,
    note: str | None = None,
    direction: str | None = None,
    contact_id: UUID | None = None,
    interview_id: UUID | None = None,
    document_id: UUID | None = None,
    status: str | None = None,
) -> ApplicationEvent:
    """Record something that happened outside SCREED, when it happened. ``status`` also
    moves the application, in the same step."""
    if kind not in ACTIVITY_KINDS:
        raise ValueError("Unknown activity")
    _past(occurred_at, now)
    if contact_id is not None:
        _contact(session, app, contact_id)
    for model, wanted in ((ApplicationInterview, interview_id), (CareerDocument, document_id)):
        if wanted is not None and not session.scalar(
            select(func.count()).where(
                model.id == wanted, model.user_id == app.user_id, model.application_id == app.id
            )
        ):
            raise LookupError("link not found")
    entry = event(
        session,
        app,
        kind,
        now,
        actor=app.user_id,
        via=via,
        note=note,
        occurred_at=occurred_at,
        contact_id=contact_id,
        direction=direction,
        interview_id=str(interview_id) if interview_id else None,
        document_id=str(document_id) if document_id else None,
    )
    app.updated_at = now
    session.flush()
    if status is not None and status != app.status:
        update_application(
            session,
            settings,
            app,
            {"status": status, "occurred_at": min(occurred_at, now) if occurred_at else None},
            now,
            actor=app.user_id,
            via=via,
        )
    return entry


# --- corrections and reading -----------------------------------------------------------------


@dataclass
class Entry:
    """One line of the history as it now reads, with how it got there."""

    event: ApplicationEvent
    occurred_at: datetime
    note: str | None
    contact_id: UUID | None
    retracted: bool = False
    corrections: list[ApplicationEvent] = field(default_factory=list)


def _apply(entry: Entry, correction: ApplicationEvent) -> None:
    """Each correction holds the whole corrected state, so the latest one is enough."""
    entry.corrections.append(correction)
    entry.occurred_at = correction.occurred_at or entry.occurred_at
    entry.note = correction.note
    entry.contact_id = correction.contact_id
    entry.retracted = bool((correction.details or {}).get("retracted"))


def read(events: Iterable[ApplicationEvent]) -> list[Entry]:
    """The history, latest occurrence first. ``events`` come in the order they were stored."""
    entries: dict[UUID, Entry] = {}
    for row in events:
        if row.corrects_id is None:
            entries[row.id] = Entry(
                row, row.occurred_at or row.created_at, row.note, row.contact_id
            )
        elif row.corrects_id in entries:
            _apply(entries[row.corrects_id], row)
    return sorted(entries.values(), key=lambda e: (e.occurred_at, e.event.seq), reverse=True)


def timeline(session: Session, app: Application) -> list[Entry]:
    return read(
        session.scalars(
            select(ApplicationEvent)
            .where(ApplicationEvent.application_id == app.id)
            .order_by(ApplicationEvent.seq)
        )
    )


def feed(
    session: Session,
    conditions: list[Any],
    *,
    kinds: list[str] | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int,
    offset: int = 0,
) -> tuple[list[tuple[Entry, Application]], int]:
    """The histories of several applications as one, latest occurrence first.
    ``conditions`` choose the applications and must name their owner."""
    fix = (
        select(ApplicationEvent.corrects_id, ApplicationEvent.occurred_at)
        .where(ApplicationEvent.corrects_id.is_not(None))
        .ext(distinct_on(ApplicationEvent.corrects_id))
        .order_by(ApplicationEvent.corrects_id, ApplicationEvent.seq.desc())
        .subquery()
    )
    happened = func.coalesce(
        fix.c.occurred_at, ApplicationEvent.occurred_at, ApplicationEvent.created_at
    )
    wanted = (
        select(ApplicationEvent.id, Application)
        .join(Application, Application.id == ApplicationEvent.application_id)
        .outerjoin(fix, fix.c.corrects_id == ApplicationEvent.id)
        .where(ApplicationEvent.corrects_id.is_(None), *conditions)
    )
    if kinds:
        wanted = wanted.where(ApplicationEvent.kind.in_(kinds))
    if since:
        wanted = wanted.where(happened >= since)
    if until:
        wanted = wanted.where(happened < until)
    total = session.scalar(select(func.count()).select_from(wanted.subquery())) or 0
    apps = dict(
        session.execute(
            wanted.order_by(happened.desc(), ApplicationEvent.seq.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    ids = list(apps)
    rows = session.scalars(
        select(ApplicationEvent)
        .where(or_(ApplicationEvent.id.in_(ids), ApplicationEvent.corrects_id.in_(ids)))
        .order_by(ApplicationEvent.seq)
    )
    return [(entry, apps[entry.event.id]) for entry in read(rows)], total


def correct(
    session: Session,
    app: Application,
    event_id: UUID,
    changes: dict[str, Any],
    now: datetime,
    *,
    via: str,
) -> Entry:
    """Change what an entry says (``occurred_at``, ``note``, ``contact_id``) or take it back
    (``retracted``). The caller holds the application's row, so corrections run in turn."""
    entry = next((e for e in timeline(session, app) if e.event.id == event_id), None)
    if entry is None:
        raise LookupError("event not found")
    kind = entry.event.kind
    if kind not in CORRECTABLE:
        raise ApplicationError(
            "SCREED recorded this when you made the change. Make another change instead",
            "not_correctable",
        )
    if kind == "status_changed" and changes.get("retracted"):
        raise ApplicationError(
            "To undo a status change, move the application to the right status",
            "not_correctable",
        )
    if changes.get("contact_id") is not None:
        _contact(session, app, changes["contact_id"])
    before = {
        "occurred_at": entry.occurred_at,
        "note": entry.note,
        "contact_id": entry.contact_id,
        "retracted": entry.retracted,
    }
    if changes.get("occurred_at", before["occurred_at"]) is None:
        raise ValueError("occurred_at cannot be empty")
    after = before | changes
    if after["occurred_at"] != before["occurred_at"]:
        _past(after["occurred_at"], now)
    changed = sorted(k for k in before if before[k] != after[k])
    if not changed:
        return entry
    correction = event(
        session,
        app,
        "correction",
        now,
        actor=app.user_id,
        via=via,
        note=after["note"],
        occurred_at=after["occurred_at"],
        contact_id=after["contact_id"],
        corrects_id=entry.event.id,
        fields=changed,
        retracted=after["retracted"] or None,
    )
    session.flush()
    _apply(entry, correction)
    if kind == "status_changed" and "occurred_at" in changed:
        _redate(app, entry, before["occurred_at"])
    app.updated_at = now
    return entry


def _redate(app: Application, entry: Entry, was: datetime) -> None:
    """The application keeps the dates of its latest change and first answer: both follow."""
    if app.status_changed_at == was and app.status == entry.event.to_status:
        app.status_changed_at = entry.occurred_at
    if app.first_response_at == was and entry.event.to_status in RESPONSE_STATUSES:
        app.first_response_at = entry.occurred_at

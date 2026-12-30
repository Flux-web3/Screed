"""The archive, the people and the offer of an application (D-179).

Everything here is what the user enters. Amounts are kept as entered: SCREED knows no
exchange rates or taxes, so it converts nothing and does not say which offer is better.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.orm import Session

from screed_api.applications.service import ApplicationError, event, sync_reminders
from screed_api.config import Settings
from screed_api.models import (
    Application,
    ApplicationContact,
    ApplicationEvent,
    ApplicationOffer,
    CareerDocument,
)

MAX_CONTACTS = 20
#: An advert that was opened, and nothing else, leaves the board after this long.
UNTOUCHED_AFTER = timedelta(days=30)
#: Pay periods with a fixed number in a year. A day or an hour has none: it depends on how
#: much one works.
PER_YEAR = {"year": 1, "month": 12, "week": 52}
OPEN_DECISIONS = ("open", "negotiating")


# --- archive -------------------------------------------------------------------------------


def set_archived(
    session: Session,
    settings: Settings,
    app: Application,
    archived: bool,
    now: datetime,
    *,
    actor: UUID | None,
) -> None:
    """Put an application out of the way, or back. Stage, history and figures stay."""
    if archived == (app.archived_at is not None):
        return
    app.archived_at = now if archived else None
    app.updated_at = now
    event(session, app, "archived" if archived else "unarchived", now, actor=actor)
    sync_reminders(session, settings, app, now)


def archive_untouched(session: Session, now: datetime, limit: int = 500) -> int:
    """Archive what is still at "To apply" ``UNTOUCHED_AFTER`` its last change, unless the user
    planned or prepared something for it. The user finds it in the archive and can put it back."""
    due = (
        select(Application.id)
        .where(
            Application.status == "started",
            Application.archived_at.is_(None),
            Application.updated_at < now - UNTOUCHED_AFTER,
            Application.notes.is_(None),
            or_(Application.next_follow_up_at.is_(None), Application.next_follow_up_at < now),
            ~exists().where(CareerDocument.application_id == Application.id),
        )
        .order_by(Application.updated_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    rows = session.execute(
        update(Application)
        .where(Application.id.in_(due))
        .values(archived_at=now)
        .returning(Application.id, Application.user_id)
        .execution_options(synchronize_session=False)
    ).all()
    session.add_all(
        ApplicationEvent(
            application_id=app_id, user_id=user_id, actor_user_id=None, kind="archived",
            details={"reason": "untouched"}, via="system", created_at=now,
        )
        for app_id, user_id in rows
    )  # fmt: skip
    return len(rows)


# --- contacts ------------------------------------------------------------------------------


def contacts(session: Session, app: Application) -> list[ApplicationContact]:
    return list(
        session.scalars(
            select(ApplicationContact)
            .where(ApplicationContact.application_id == app.id)
            .order_by(ApplicationContact.created_at, ApplicationContact.id)
        )
    )


def _contact(session: Session, app: Application, contact_id: UUID) -> ApplicationContact:
    found = session.scalar(
        select(ApplicationContact).where(
            ApplicationContact.id == contact_id,
            ApplicationContact.application_id == app.id,
            ApplicationContact.user_id == app.user_id,
        )
    )
    if found is None:
        raise LookupError("contact not found")
    return found


def add_contact(
    session: Session, app: Application, values: dict[str, Any], now: datetime, *, actor: UUID
) -> ApplicationContact:
    session.scalar(select(Application.id).where(Application.id == app.id).with_for_update())
    have = session.scalar(
        select(func.count())
        .select_from(ApplicationContact)
        .where(ApplicationContact.application_id == app.id)
    )
    if (have or 0) >= MAX_CONTACTS:
        raise ApplicationError(
            f"An application holds at most {MAX_CONTACTS} contacts", "too_many_contacts"
        )
    contact = ApplicationContact(
        application_id=app.id, user_id=app.user_id, created_at=now, updated_at=now, **values
    )
    session.add(contact)
    app.updated_at = now
    event(session, app, "contact_added", now, actor=actor)
    return contact


def update_contact(
    session: Session,
    app: Application,
    contact_id: UUID,
    values: dict[str, Any],
    now: datetime,
    *,
    actor: UUID,
) -> None:
    contact = _contact(session, app, contact_id)
    changed = [name for name, value in values.items() if getattr(contact, name) != value]
    if not changed:
        return
    for name in changed:
        setattr(contact, name, values[name])
    contact.updated_at = app.updated_at = now
    event(session, app, "contact_updated", now, actor=actor, fields=sorted(changed))


def remove_contact(
    session: Session, app: Application, contact_id: UUID, now: datetime, *, actor: UUID
) -> None:
    session.delete(_contact(session, app, contact_id))
    app.updated_at = now
    event(session, app, "contact_removed", now, actor=actor)


# --- offer ---------------------------------------------------------------------------------


def offer(session: Session, app: Application) -> ApplicationOffer | None:
    return session.scalar(select(ApplicationOffer).where(ApplicationOffer.application_id == app.id))


def save_offer(
    session: Session,
    app: Application,
    values: dict[str, Any],
    now: datetime,
    *,
    today: date,
    actor: UUID,
) -> ApplicationOffer:
    """Write down the offer, or change it. The stage is the user's to set: an offer in writing
    and "Offer" on the board are recorded separately, and neither changes the other."""
    session.scalar(select(Application.id).where(Application.id == app.id).with_for_update())
    found = offer(session, app)
    if found is None:
        found = ApplicationOffer(
            application_id=app.id, user_id=app.user_id, decision="open", created_at=now
        )
    before = {name: getattr(found, name) for name in values}
    for name, value in values.items():
        setattr(found, name, value)
    if found.amount is None:
        found.currency = found.pay_period = None
    elif not (found.currency and found.pay_period):
        raise ValueError("An amount needs a currency and a period")
    if found.received_on and found.respond_by and found.respond_by < found.received_on:
        raise ValueError("The last day to answer is before the day of the offer")
    decided = found.decision not in OPEN_DECISIONS
    if decided and before.get("decision", found.decision) != found.decision:
        found.decided_on = today
    elif not decided:
        found.decided_on = None
    changed = sorted(name for name in values if getattr(found, name) != before[name])
    if found.id is not None and not changed:
        return found
    found.updated_at = app.updated_at = now
    session.add(found)
    details = {"decision": found.decision} if "decision" in changed else {}
    event(session, app, "offer_updated", now, actor=actor, fields=changed, **details)
    return found


def remove_offer(session: Session, app: Application, now: datetime, *, actor: UUID) -> None:
    found = offer(session, app)
    if found is None:
        raise LookupError("offer not found")
    session.delete(found)
    app.updated_at = now
    event(session, app, "offer_removed", now, actor=actor)


def per_year(found: ApplicationOffer) -> int | None:
    """The amount for a whole year, where the period says how often it is paid."""
    if found.amount is None or found.pay_period not in PER_YEAR:
        return None
    return round(found.amount * PER_YEAR[found.pay_period])


def offers(session: Session, user_id: UUID) -> list[tuple[ApplicationOffer, Application]]:
    """Every offer: those still to answer first, the most urgent at the top."""
    rows = session.execute(
        select(ApplicationOffer, Application)
        .join(Application, Application.id == ApplicationOffer.application_id)
        .where(ApplicationOffer.user_id == user_id)
        .order_by(
            ApplicationOffer.decision.not_in(OPEN_DECISIONS),
            ApplicationOffer.respond_by.asc().nulls_last(),
            ApplicationOffer.created_at.desc(),
        )
        .limit(100)
    )
    return [(found, app) for found, app in rows]

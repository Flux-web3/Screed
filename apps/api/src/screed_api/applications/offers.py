"""The offer an application led to, and offers side by side.

Everything is what the user enters. Amounts are compared only as entered: SCREED knows no
exchange rates, taxes or hours, so it converts nothing between currencies and does not say
which offer is better.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api.applications import activity
from screed_api.applications.service import (
    ApplicationError,
    _day,
    _sent_at,
    event,
    is_over,
    lock,
    sync_reminders,
)
from screed_api.config import Settings
from screed_api.models import Application, ApplicationOffer
from screed_api.models.application import APPLICATION_STATUSES, OPEN_OFFER_STATUSES

#: What each new status is called in the history.
_EVENTS = {
    "negotiating": "offer_negotiated",
    "accepted": "offer_accepted",
    "declined": "offer_declined",
}
#: Pay periods with a fixed number in a year. A day or an hour has none: it depends on how
#: much one works.
_PER_YEAR = {"year": 1, "month": 12, "week": 52}


def get(session: Session, app: Application) -> ApplicationOffer | None:
    return session.scalar(
        select(ApplicationOffer).where(
            ApplicationOffer.application_id == app.id, ApplicationOffer.user_id == app.user_id
        )
    )


def _check(offer: ApplicationOffer, today: date) -> None:
    if offer.amount is not None and not (offer.currency and offer.pay_period):
        raise ValueError("An amount needs a currency and a period")
    if offer.received_on and offer.received_on > today:
        raise ValueError("received_on cannot be in the future")
    if offer.received_on and offer.respond_by and offer.respond_by < offer.received_on:
        raise ValueError("The last day to answer is before the day of the offer")


def save(
    session: Session,
    settings: Settings,
    app: Application,
    values: dict[str, Any],
    now: datetime,
    *,
    via: str = "web",
) -> ApplicationOffer:
    """Add or change the offer. The first time also moves the application to "offer"."""
    lock(session, app)
    offer = get(session, app)
    today = _day(session, settings, app.user_id, now)
    if offer is None:
        if is_over(app):
            raise ApplicationError(
                f"The application is {app.status}. Reopen it to add an offer", "application_closed"
            )
        offer = ApplicationOffer(
            application_id=app.id,
            user_id=app.user_id,
            created_at=now,
            updated_at=now,
            **{"status": "open", "received_on": today} | values,
        )
        _check(offer, today)
        session.add(offer)
        session.flush()
        _received(session, settings, app, offer, now, via)
        _decided(session, app, offer, now, via, before="open")
    else:
        before = offer.status
        changed = sorted(k for k, v in values.items() if getattr(offer, k) != v)
        if not changed:
            return offer
        for name in changed:
            setattr(offer, name, values[name])
        _check(offer, today)
        offer.updated_at = now
        # The history names what changed. The figures stay in the offer.
        if changed != ["status"] or offer.status not in _EVENTS:
            event(
                session,
                app,
                "offer_updated",
                now,
                actor=app.user_id,
                via=via,
                fields=changed,
                status=offer.status,
            )
        _decided(session, app, offer, now, via, before=before)
    app.updated_at = now
    sync_reminders(session, settings, app, now)
    return offer


def _received(
    session: Session,
    settings: Settings,
    app: Application,
    offer: ApplicationOffer,
    now: datetime,
    via: str,
) -> None:
    known = any(
        e.event.kind == "offer_received" and not e.retracted
        for e in activity.timeline(session, app)
    )
    # Only ever forward, like recording it from chat.
    stages = APPLICATION_STATUSES
    status = "offer" if stages.index(app.status) < stages.index("offer") else None
    if known:  # recorded before, for example from chat; these are its details
        event(session, app, "offer_updated", now, actor=app.user_id, via=via, status=offer.status)
        return
    at = _sent_at(session, settings, app.user_id, offer.received_on, now)
    if at is not None and app.applied_on is not None and offer.received_on < app.applied_on:
        raise ValueError("The offer is dated before you applied")
    activity.log_activity(
        session,
        settings,
        app,
        "offer_received",
        now,
        via=via,
        occurred_at=at.astimezone(UTC) if at else None,
        status=status,
    )


def _decided(
    session: Session,
    app: Application,
    offer: ApplicationOffer,
    now: datetime,
    via: str,
    *,
    before: str,
) -> None:
    if offer.status != before and offer.status in _EVENTS:
        event(session, app, _EVENTS[offer.status], now, actor=app.user_id, via=via)


def remove(
    session: Session, settings: Settings, app: Application, now: datetime, *, via: str = "web"
) -> None:
    """Delete the offer's details for good, for example after a mistake."""
    lock(session, app)
    offer = get(session, app)
    if offer is None:
        raise LookupError("offer not found")
    session.delete(offer)
    session.flush()
    event(session, app, "offer_updated", now, actor=app.user_id, via=via, removed=True)
    app.updated_at = now
    sync_reminders(session, settings, app, now)


def yearly(offer: ApplicationOffer) -> Decimal | None:
    """The base amount for a full year, where the period says how many there are."""
    times = _PER_YEAR.get(offer.pay_period or "")
    return offer.amount * times if offer.amount is not None and times else None


def listing(session: Session, user_id: UUID) -> list[tuple[ApplicationOffer, Application]]:
    """All of the user's offers: the ones to answer first, by their last day."""
    rows = session.execute(
        select(ApplicationOffer, Application)
        .join(Application, Application.id == ApplicationOffer.application_id)
        .where(ApplicationOffer.user_id == user_id, Application.user_id == user_id)
        .order_by(
            ApplicationOffer.status.in_(OPEN_OFFER_STATUSES).desc(),
            ApplicationOffer.respond_by.asc().nulls_last(),
            ApplicationOffer.created_at.desc(),
        )
        .limit(100)
    ).all()
    return [(offer, app) for offer, app in rows]


def to_answer(session: Session, user_id: UUID) -> list[tuple[ApplicationOffer, Application]]:
    return [
        (offer, app)
        for offer, app in listing(session, user_id)
        if offer.status in OPEN_OFFER_STATUSES and not is_over(app)
    ]

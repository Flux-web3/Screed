"""Everything with a date, for the calendar: interviews, assessments, follow-ups, the
user's own reminders, and the last days to apply or to answer an offer. Read from the records that hold them,
so the calendar can never disagree with an application."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from screed_api.models import (
    Application,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationReminder,
    Company,
    Job,
    SavedJob,
)
from screed_api.models.application import (
    ACTIVE_REMINDER_STATUSES,
    CLOSED_STATUSES,
    OPEN_OFFER_STATUSES,
    UNSENT_STATUSES,
)

#: Per kind. Far more than anyone has in the two months a request may cover.
LIMIT = 300


def items(session: Session, user_id: UUID, start: datetime, end: datetime) -> list[dict[str, Any]]:
    """Items from ``start`` up to ``end``. An item has a moment (``at``), or only a day
    (``on``) when the source gives no time. Past interviews stay; closed and archived
    applications show nothing but those."""
    mine = Application.user_id == user_id
    running = (
        Application.archived_at.is_(None),
        Application.status.not_in(CLOSED_STATUSES),
    )
    found: list[dict[str, Any]] = []

    def add(app: Application, kind: str, **values: Any) -> None:
        found.append(
            {
                "kind": kind,
                "application_id": app.id,
                "job_id": app.job_id,
                "company_name": app.company_name,
                "job_title": app.job_title,
                "application_status": app.status,
                **values,
            }
        )

    for interview, app in session.execute(
        select(ApplicationInterview, Application)
        .join(Application, Application.id == ApplicationInterview.application_id)
        .where(
            mine,
            ApplicationInterview.scheduled_at >= start,
            ApplicationInterview.scheduled_at < end,
            ApplicationInterview.status != "cancelled",
        )
        .order_by(ApplicationInterview.scheduled_at)
        .limit(LIMIT)
    ):
        over = app.archived_at is not None or app.status in CLOSED_STATUSES
        if over and interview.status == "scheduled":
            continue
        add(
            app,
            "assessment" if interview.kind == "assessment" else "interview",
            at=interview.scheduled_at,
            detail=interview.kind,
            duration_minutes=interview.duration_minutes,
            note=interview.label,
            done=interview.status == "completed",
        )
    for app in session.scalars(
        select(Application)
        .where(
            mine,
            *running,
            Application.next_follow_up_at >= start,
            Application.next_follow_up_at < end,
        )
        .order_by(Application.next_follow_up_at)
        .limit(LIMIT)
    ):
        add(app, "follow_up", at=app.next_follow_up_at, note=app.follow_up_note)
    for reminder, app in session.execute(
        select(ApplicationReminder, Application)
        .join(Application, Application.id == ApplicationReminder.application_id)
        .where(
            mine,
            *running,
            ApplicationReminder.kind == "custom",
            ApplicationReminder.status.in_(ACTIVE_REMINDER_STATUSES),
            ApplicationReminder.remind_at >= start,
            ApplicationReminder.remind_at < end,
        )
        .order_by(ApplicationReminder.remind_at)
        .limit(LIMIT)
    ):
        add(app, "reminder", at=reminder.remind_at, note=reminder.note)

    # Last days to apply matter only until the application is sent. The user's own date
    # goes before the one the listing gives.
    first, last = start.date(), end.date()
    listed = func.date(func.timezone("UTC", Job.closes_at))
    deadline = func.coalesce(Application.deadline_on, listed)
    for app, on in session.execute(
        select(Application, deadline)
        .outerjoin(Job, Job.id == Application.job_id)
        .where(
            mine,
            Application.archived_at.is_(None),
            Application.status.in_(UNSENT_STATUSES),
            deadline.between(first, last),
        )
        .order_by(deadline)
        .limit(LIMIT)
    ):
        add(app, "deadline", on=on)
    for app, on in session.execute(
        select(Application, ApplicationOffer.respond_by)
        .join(ApplicationOffer, ApplicationOffer.application_id == Application.id)
        .where(
            mine,
            *running,
            ApplicationOffer.status.in_(OPEN_OFFER_STATUSES),
            ApplicationOffer.respond_by.between(first, last),
        )
        .order_by(ApplicationOffer.respond_by)
        .limit(LIMIT)
    ):
        add(app, "offer_deadline", on=on)
    tracked = select(Application.job_id).where(mine, Application.job_id.is_not(None))
    for job, company, on in session.execute(
        select(Job, Company.name, listed)
        .join(SavedJob, SavedJob.job_id == Job.id)
        .outerjoin(Company, Company.id == Job.company_id)
        .where(
            SavedJob.user_id == user_id,
            SavedJob.unsaved_at.is_(None),
            Job.status != "closed",
            Job.id.not_in(tracked),
            listed.between(first, last),
        )
        .order_by(listed)
        .limit(LIMIT)
    ):
        found.append(
            {
                "kind": "saved_deadline",
                "application_id": None,
                "job_id": job.id,
                "company_name": company or "Unknown company",
                "job_title": job.title,
                "on": on,
            }
        )
    return sorted(found, key=lambda i: (_day(i), i.get("at") is not None, str(i.get("at") or "")))


def _day(item: dict[str, Any]) -> date:
    return item["at"].date() if item.get("at") else item["on"]

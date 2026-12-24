"""Telegram delivery of application reminders (follow-ups, interviews, custom).

Runs inside the existing worker as the ``applications:reminders`` task and
reuses the job-alert delivery building blocks: the Telegram channel and
client, error classification, quiet hours, pause, timezone, retry back-off
and unreachable-channel handling. Each reminder is claimed under a lease
(``FOR UPDATE SKIP LOCKED``) so two workers never send the same row.

Reminders are opt-in (D-097): one is sent only to a user who turned reminders
on. No settings row, or job alerts alone, means no reminder.

Eligibility is decided twice, by the same rules (``Facts``): when a reminder is
claimed, and again in the transaction right before its message leaves. A reminder
is cancelled, not sent, when its application was deleted or closed, its follow-up
or interview was moved, cleared, cancelled or has passed, the user has not turned
reminders on, the account is not active, or no Telegram chat is linked. A pause or
quiet hours hold it back. A user's edit can also take a reminder away from the
worker that holds it (``service.stop``); that worker then sends nothing.

``restore`` runs first and queues reminders again whose reason for stopping has
passed, such as a blocked bot that the user has unblocked.

Unknown outcomes (``notifications.outcomes``) are treated differently from job
alerts. A missed alert is still in the app; a missed interview reminder may cost
the interview. So a reminder that may not have arrived is sent **once** more,
after the full eligibility check, and says that it may be a repeat. If that
outcome is unknown too, it ends as ``failed`` / ``delivery_unknown`` and shows
on the application. ``last_error_code`` stays ``delivery_unknown`` from the first
unknown outcome on, through every later error, edit, switch and restart, so no
reminder earns a second repeat.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from screed_api.applications.service import (
    ALREADY_HANDLED,
    CANCELLED_BY_USER,
    CHAT_LOST,
    DATE_REMINDER_DAYS,
    INTERVIEW_REMINDER_LEAD,
    PREPARATION_REMINDER_LEAD,
    STALE_AFTER,
    covers,
    date_days,
    date_reminder_at,
    last_date_changes,
    last_moves,
    sync_reminders,
)
from screed_api.config import Settings
from screed_api.models import (
    Application,
    ApplicationInterview,
    ApplicationOffer,
    ApplicationReminder,
    NotificationChannel,
    User,
    UserNotificationSettings,
)
from screed_api.models.application import (
    CLOSED_STATUSES,
    INTERVIEW_REMINDER_KINDS,
    UNSENT_STATUSES,
)
from screed_api.notifications import schedule
from screed_api.notifications.outcomes import SENDING, Breaker, T, persist
from screed_api.notifications.render import due_buttons, esc, miniapp_button
from screed_api.notifications.service import (
    mark_channel_unreachable,
    reminders_on,
    wants_reminders,
)
from screed_api.telegram.client import (
    BLOCKED,
    CONFIGURATION,
    INVALID_CHAT,
    RATE_LIMITED,
    UNKNOWN_OUTCOME,
    SendThrottle,
    TelegramClient,
    TelegramError,
)

logger = logging.getLogger(__name__)

#: Reasons for a cancelled reminder that can pass: it is queued again when they have
#: (``restore``). The reasons for a failed one are in ``service.CHAT_LOST``.
PASSING = ("no_active_channel", "channel_inactive", "reminders_disabled", "account_inactive")
#: Applications looked at per run by ``restore``.
RESTORE_LIMIT = 500
QUEUED = ("pending", "retrying")
MAYBE_REPEATED = (
    "<i>You may have this reminder already: Telegram did not confirm the first one.</i>"
)
#: Telegram's limit is 4,096 characters after entities are parsed; markup counts here too,
#: so a message never comes near it.
MAX_MESSAGE = 3800
#: One button each; more than this is not readable in one message.
MAX_PER_MESSAGE = 10


@dataclass
class ReminderResult:
    recovered_leases: int = 0
    #: Reminders put (back) in the queue: see ``restore``.
    restored: int = 0
    claimed: int = 0
    sent: int = 0
    #: Messages the sent reminders went out in.
    messages: int = 0
    retrying: int = 0
    failed: int = 0
    cancelled: int = 0
    expired: int = 0
    deferred: int = 0
    released: int = 0
    #: Messages that may or may not have arrived (each reminder is repeated at most once).
    unknown: int = 0
    lost_leases: int = 0
    errors: dict[str, int] = field(default_factory=dict)
    stopped: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class Outbound:
    """One message: the reminders in it, and what it says once ``begin_send`` wrote it."""

    reminder_ids: tuple[UUID, ...]
    user_id: UUID
    application_ids: tuple[UUID, ...]
    channel_id: UUID
    chat_id: str
    text: str = ""
    reply_markup: dict[str, Any] | None = None


def _chat(address: str) -> int | str:
    return int(address) if address.lstrip("-").isdigit() else address


def _local(moment: datetime, eff: schedule.EffectiveSettings) -> str:
    return moment.astimezone(eff.tz).strftime("%a %d %b %Y, %H:%M ") + eff.timezone


def render(
    reminder: ApplicationReminder,
    app: Application,
    interview: ApplicationInterview | None,
    eff: schedule.EffectiveSettings,
    prep: tuple[UUID, int, int] | None = None,
    offer: ApplicationOffer | None = None,
) -> str:
    """Telegram HTML text. Private notes are never included, only the short
    reminder note the user wrote for the reminder itself. ``prep`` is the
    interview's preparation plan as (id, tasks done, tasks total): counts only,
    never answers or notes. An offer's pay and terms are never included."""
    head = f"<b>{esc(app.job_title)}</b> · {esc(app.company_name)}"
    if reminder.kind == "interview" and interview is not None:
        lines = [
            "📝 <b>Assessment reminder</b>"
            if interview.kind == "assessment"
            else "🗓 <b>Interview reminder</b>",
            head,
            f"When: {esc(_local(interview.scheduled_at, eff))}",
            f"Type: {esc(interview.kind)}{_round(interview)}",
        ]
        if theirs := their_time(interview, eff):
            lines.insert(3, f"Their time: {esc(theirs)}")
        if interview.location:
            lines.append(f"Where: {esc(interview.location)}")
        if prep is not None:
            lines.append(f"Preparation: {prep[1]} of {prep[2]} checklist tasks done")
    elif reminder.kind == "preparation" and interview is not None:
        what = "assessment" if interview.kind == "assessment" else "interview"
        lines = [
            f"🎯 <b>Prepare for your {what}</b>",
            head,
            f"When: {esc(_local(interview.scheduled_at, eff))}",
            f"{prep[1]} of {prep[2]} checklist tasks done" if prep else "No preparation plan yet",
        ]
    elif reminder.kind == "deadline" and app.deadline_on is not None:
        lines = ["⏳ <b>Last day to apply</b>", head, f"Apply by {_day(app.deadline_on)}"]
    elif reminder.kind == "offer" and offer is not None and offer.respond_by is not None:
        lines = ["📨 <b>Answer the offer</b>", head, f"Answer by {_day(offer.respond_by)}"]
    elif reminder.kind == "follow_up":
        unsent = app.status in UNSENT_STATUSES
        lines = [f"🔔 <b>{'Not sent yet' if unsent else 'Follow-up due'}</b>", head]
        if app.employer_reply_by and app.employer_reply_by >= reminder.remind_at.date():
            lines.append(f"They said they would answer by {_day(app.employer_reply_by)}")
        if reminder.note:
            lines.append(esc(reminder.note))
    else:
        lines = ["🔔 <b>Reminder</b>", head]
        if reminder.note:
            lines.append(esc(reminder.note))
    return "\n".join(lines)


def _day(day: date) -> str:
    return day.strftime("%a %d %b %Y")


def _round(interview: ApplicationInterview) -> str:
    parts = [f"round {interview.round}"] if interview.round else []
    parts += [esc(interview.label)] if interview.label else []
    return f" ({', '.join(parts)})" if parts else ""


def their_time(interview: ApplicationInterview, eff: schedule.EffectiveSettings) -> str | None:
    """The time where the employer is, when the user gave their zone and it differs."""
    if not interview.timezone or interview.timezone == eff.timezone:
        return None
    there = interview.scheduled_at.astimezone(ZoneInfo(interview.timezone))
    if there.utcoffset() == interview.scheduled_at.astimezone(eff.tz).utcoffset():
        return None
    return there.strftime("%a %d %b %Y, %H:%M ") + interview.timezone


def keyboard(
    settings: Settings,
    reminder: ApplicationReminder,
    app: Application,
    prep: tuple[UUID, int, int] | None = None,
) -> dict[str, Any] | None:
    """What to do about it. Pages open in the Mini App, where the user is signed
    in; a plain link would open a browser that may not be."""
    web = settings.public_web_url
    rows = []
    if reminder.kind == "follow_up":
        rows.append(due_buttons(app.id, unsent=app.status in UNSENT_STATUSES))
    pages = [miniapp_button(web, f"app_{app.id}", "Open application")]
    if prep is not None:
        pages.append(miniapp_button(web, f"prep_{prep[0]}", "Open preparation plan"))
    rows += [[button] for button in pages if button]
    return {"inline_keyboard": rows} if rows else None


def _prep_for(
    session: Session, reminder: ApplicationReminder, interview: ApplicationInterview | None
) -> tuple[UUID, int, int] | None:
    """The active plan for this interview (or its application), as counts."""
    if reminder.kind not in INTERVIEW_REMINDER_KINDS or interview is None:
        return None
    from screed_api.models import PrepPlan
    from screed_api.prep.service import progress

    plan = session.scalar(
        select(PrepPlan)
        .where(
            PrepPlan.user_id == reminder.user_id,
            PrepPlan.status == "active",
            (PrepPlan.interview_id == interview.id)
            | (
                (PrepPlan.application_id == interview.application_id)
                & PrepPlan.interview_id.is_(None)
            ),
        )
        .order_by(PrepPlan.interview_id.is_(None), PrepPlan.updated_at.desc())
        .limit(1)
    )
    if plan is None:
        return None
    counts = progress(session, [plan.id])[plan.id]
    return plan.id, counts["tasks_done"], counts["tasks_total"]


def recover_leases(session: Session, settings: Settings, now: datetime) -> int:
    """Rows whose lease ran out (worker crash or timeout). One that was only claimed
    was never sent and is retried; one marked ``SENDING`` has an unknown outcome."""
    rows = session.scalars(
        select(ApplicationReminder)
        .where(
            ApplicationReminder.status == "processing",
            ApplicationReminder.lease_expires_at < now,
        )
        .with_for_update(skip_locked=True)
        .limit(1000)
    ).all()
    for r in rows:
        if r.status_reason == SENDING:
            _unknown(r, now, retry_at=now)
        elif r.attempt_count >= settings.notify_max_attempts:
            _close(r, "failed", "attempts_exhausted", now)
        else:
            _close(r, "retrying", "lease_expired", now)
            r.deliver_at = now
    return len(rows)


def _unknown(r: ApplicationReminder, now: datetime, *, retry_at: datetime) -> None:
    """The one repeat of a reminder that may not have arrived, or the end of it. The
    repeat has attempts of its own: neither the failures before it nor a worker that
    stops before sending it use it up."""
    again = r.last_error_code != UNKNOWN_OUTCOME
    r.last_error_code = UNKNOWN_OUTCOME
    _close(r, "retrying" if again else "failed", UNKNOWN_OUTCOME, now)
    if again:
        r.deliver_at, r.attempt_count = retry_at, 0


def _close(r: ApplicationReminder, status: str, reason: str, now: datetime) -> None:
    r.status, r.status_reason, r.updated_at = status, reason, now
    r.lease_owner = r.lease_expires_at = None


def restore(session_factory: Callable[[], Session], settings: Settings, now: datetime) -> int:
    """Queue reminders that ought to be waiting and are not. Returns how many.

    * One that was stopped for a reason that has passed: Telegram was blocked,
      disconnected or not yet linked, reminders were off, the account was disabled.
      It goes out if its time was at most ``STALE_AFTER`` ago; an older one stays
      as it ended, visible on the application.
    * One that is due and has no row, because older code left it out when the user
      moved the time during a delivery.
    * One held by a pause that the user ended early.
    """
    recent = now - STALE_AFTER
    stopped = exists().where(
        ApplicationReminder.application_id == Application.id,
        ApplicationReminder.remind_at >= recent,
        (ApplicationReminder.kind != "follow_up")
        | (ApplicationReminder.remind_at == Application.next_follow_up_at),
        and_(
            ApplicationReminder.status == "cancelled",
            ApplicationReminder.status_reason.in_(PASSING),
        )
        | and_(
            ApplicationReminder.status == "failed", ApplicationReminder.status_reason.in_(CHAT_LOST)
        ),
    )
    follow_up_missing = Application.next_follow_up_at.between(recent, now) & ~exists().where(
        ApplicationReminder.application_id == Application.id,
        ApplicationReminder.kind == "follow_up",
        ApplicationReminder.remind_at == Application.next_follow_up_at,
    )
    interview_missing = exists().where(
        ApplicationInterview.application_id == Application.id,
        ApplicationInterview.status == "scheduled",
        ApplicationInterview.scheduled_at > now,
        ApplicationInterview.scheduled_at <= now + INTERVIEW_REMINDER_LEAD,
        ~exists().where(
            ApplicationReminder.interview_id == ApplicationInterview.id,
            ApplicationReminder.kind == "interview",
            ApplicationReminder.remind_at
            >= ApplicationInterview.scheduled_at - INTERVIEW_REMINDER_LEAD,
        ),
    )
    with session_factory() as session:
        due = session.scalars(
            select(Application.id)
            .join(User, User.id == Application.user_id)
            .join(UserNotificationSettings, UserNotificationSettings.user_id == User.id)
            .where(
                User.status == "active",
                reminders_on(),
                exists().where(
                    NotificationChannel.user_id == User.id,
                    NotificationChannel.channel == "telegram",
                    NotificationChannel.status == "active",
                ),
                Application.status.not_in(CLOSED_STATUSES),
                Application.archived_at.is_(None),
                stopped | follow_up_missing | interview_missing,
            )
            .order_by(Application.id)
            .limit(RESTORE_LIMIT)
        ).all()
        held = session.scalars(
            select(ApplicationReminder)
            .where(
                ApplicationReminder.status == "pending",
                ApplicationReminder.status_reason == "paused",
                ApplicationReminder.deliver_at > now,
                ~exists().where(
                    UserNotificationSettings.user_id == ApplicationReminder.user_id,
                    UserNotificationSettings.paused_until > now,
                ),
            )
            .with_for_update(skip_locked=True)
            .limit(RESTORE_LIMIT)
        ).all()
        for r in held:
            r.deliver_at, r.updated_at = now, now
        session.commit()
    queued = len(held)
    for application_id in due:
        with session_factory() as session:
            app = session.scalar(
                select(Application)
                .where(Application.id == application_id)
                .with_for_update(skip_locked=True)
            )
            if app is not None:  # being edited: that edit, or the next run, sees to it
                queued += sync_reminders(session, settings, app, now)
            session.commit()
    return queued


@dataclass
class Facts:
    """What decides whether a reminder may be sent, read at that moment."""

    app: Application | None
    interview: ApplicationInterview | None
    account_active: bool
    wanted: bool
    channel: NotificationChannel | None
    eff: schedule.EffectiveSettings
    #: Earlier reminders for the same time (``_history``): one had its chance; the
    #: outcome of one is unknown.
    handled: bool
    uncertain: bool
    offer: ApplicationOffer | None
    #: The interview's preparation plan: id, tasks done, tasks.
    prep: tuple[UUID, int, int] | None

    def refusal(self, r: ApplicationReminder, now: datetime) -> str | None:
        """Why the reminder must not be sent at all."""
        if self.app is None:
            return "application_deleted"
        if self.app.archived_at is not None:
            return "application_archived"
        if self.app.status in CLOSED_STATUSES:
            return f"application_{self.app.status}"
        if not self.account_active:
            return "account_inactive"
        if not self.wanted:
            return "reminders_disabled"
        if self.channel is None:
            return "no_active_channel"
        if r.kind == "follow_up" and self.app.next_follow_up_at != r.remind_at:
            return "rescheduled" if self.app.next_follow_up_at else "follow_up_cleared"
        if r.kind == "follow_up" and self.app.no_follow_up:
            return "no_follow_up"
        if r.kind in INTERVIEW_REMINDER_KINDS:
            if (
                self.interview is None
                or self.interview.status != "scheduled"
                or self.interview.scheduled_at <= now
            ):
                return "interview_not_upcoming"
            early = r.kind == "preparation"
            lead = PREPARATION_REMINDER_LEAD if early else INTERVIEW_REMINDER_LEAD
            if r.remind_at < self.interview.scheduled_at - lead:
                return "rescheduled"
            if early and self.prep is not None and self.prep[2] and self.prep[1] == self.prep[2]:
                return "preparation_done"
        if r.kind in DATE_REMINDER_DAYS:
            day = date_days(self.app, self.offer)[r.kind]
            if day is None or day < now.astimezone(self.eff.tz).date():
                return f"{r.kind}_over"
            due = date_reminder_at(r.kind, day, self.eff)
            if r.remind_at < due and not covers(r.kind, due, r.remind_at, now):
                return "rescheduled"
        return ALREADY_HANDLED if self.handled else None

    def late(self, r: ApplicationReminder, now: datetime) -> timedelta:
        """How late it is, counted from when the user asked for it again if they did. A
        pause that has ended does not count as lateness."""
        due, pause_end = max(r.remind_at, r.retried_at or r.remind_at), self.eff.paused_until
        return now - (max(due, pause_end) if pause_end and pause_end <= now else due)

    def hold(self, now: datetime) -> tuple[str, datetime] | None:
        """Why, and until when, the user does not want messages now."""
        if self.eff.paused_until is not None and self.eff.is_paused(now):
            return "paused", self.eff.paused_until
        if schedule.in_quiet_hours(now, self.eff):
            return "quiet_hours", schedule.quiet_hours_end(now, self.eff)
        return None


def _history(
    r: ApplicationReminder,
    due: datetime,
    others: Sequence[ApplicationReminder],
    now: datetime,
    moved_at: datetime | None = None,
) -> tuple[bool, bool]:
    """Whether an earlier reminder for the same time had its chance, and whether the
    outcome of one is unknown. SCREED now keeps one reminder per time, but older code
    replaces it on every edit; what happened to the replaced one still counts. A time
    the user moved away from and back to is a new choice, so the search ends there.
    So is every new time for an interview or a last day (``moved_at``, the latest): a
    reminder for the old time says nothing about the new one, however close they are."""
    handled = uncertain = False
    for o in others:  # newest first
        if (o.kind, o.interview_id) != (r.kind, r.interview_id) or (o.created_at, o.id) >= (
            r.created_at,
            r.id,
        ):
            continue
        if moved_at is not None and o.created_at < moved_at <= r.created_at:
            break
        if not covers(r.kind, due, o.remind_at, now):
            break
        handled |= (
            o.status in ("sent", "expired")
            or (o.status == "failed" and o.status_reason not in CHAT_LOST)
            or (o.status == "cancelled" and o.status_reason in (CANCELLED_BY_USER, ALREADY_HANDLED))
        )
        uncertain |= o.last_error_code == UNKNOWN_OUTCOME
    return handled, uncertain


def _facts(
    session: Session, settings: Settings, rows: Sequence[ApplicationReminder], now: datetime
) -> dict[UUID, Facts]:
    """The current facts for each of ``rows``, by reminder id."""
    user_ids = {r.user_id for r in rows}
    active = set(
        session.scalars(select(User.id).where(User.id.in_(user_ids), User.status == "active"))
    )
    wanted = wants_reminders(session, user_ids)
    prefs = {
        p.user_id: p
        for p in session.scalars(
            select(UserNotificationSettings).where(UserNotificationSettings.user_id.in_(user_ids))
        )
    }
    channels = {
        c.user_id: c
        for c in session.scalars(
            select(NotificationChannel).where(
                NotificationChannel.user_id.in_(user_ids),
                NotificationChannel.channel == "telegram",
                NotificationChannel.status == "active",
            )
        )
    }
    apps = {
        a.id: a
        for a in session.scalars(
            select(Application).where(Application.id.in_({r.application_id for r in rows}))
        )
    }
    interview_ids = {r.interview_id for r in rows if r.interview_id}
    interviews = {
        i.id: i
        for i in session.scalars(
            select(ApplicationInterview).where(ApplicationInterview.id.in_(interview_ids))
        )
    }
    others: dict[UUID, list[ApplicationReminder]] = {}
    for o in session.scalars(
        select(ApplicationReminder)
        .where(
            ApplicationReminder.application_id.in_(
                {r.application_id for r in rows if r.kind != "custom"}
            )
        )
        .order_by(ApplicationReminder.created_at.desc(), ApplicationReminder.id.desc())
    ):
        others.setdefault(o.application_id, []).append(o)
    offers = {
        o.application_id: o
        for o in session.scalars(
            select(ApplicationOffer).where(ApplicationOffer.application_id.in_(apps))
        )
    }
    moved = last_moves(session, interviews)
    changed = last_date_changes(
        session, {r.application_id for r in rows if r.kind in DATE_REMINDER_DAYS}
    )
    known = {}
    for r in rows:
        app, offer = apps.get(r.application_id), offers.get(r.application_id)
        interview = interviews.get(r.interview_id) if r.interview_id else None
        eff = schedule.effective(prefs.get(r.user_id), settings)
        due = r.remind_at
        if r.kind == "interview" and interview is not None:
            due = interview.scheduled_at - INTERVIEW_REMINDER_LEAD
        elif r.kind in DATE_REMINDER_DAYS and app is not None:
            day = date_days(app, offer)[r.kind]
            due = date_reminder_at(r.kind, day, eff) if day is not None else due
        moved_at = (
            moved.get(r.interview_id) if r.interview_id else changed.get((r.application_id, r.kind))
        )
        handled, uncertain = (
            (False, False)
            if r.kind == "custom"  # already one per time in older code
            else _history(r, due, others.get(r.application_id, []), now, moved_at)
        )
        known[r.id] = Facts(
            app=app,
            interview=interview,
            account_active=r.user_id in active,
            wanted=r.user_id in wanted,
            channel=channels.get(r.user_id),
            eff=eff,
            handled=handled,
            uncertain=uncertain,
            offer=offer,
            prep=_prep_for(session, r, interview),
        )
    return known


def claim(
    session: Session,
    settings: Settings,
    now: datetime,
    worker_id: str,
    limit: int,
    result: ReminderResult,
) -> list[Outbound]:
    due = session.scalars(
        select(ApplicationReminder)
        .where(ApplicationReminder.status.in_(QUEUED), ApplicationReminder.deliver_at <= now)
        .order_by(ApplicationReminder.deliver_at, ApplicationReminder.id)
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).all()
    if not due:
        return []
    # The rest of what is due for these users, so that it fits in the same message.
    due = [
        *due,
        *session.scalars(
            select(ApplicationReminder)
            .where(
                ApplicationReminder.status.in_(QUEUED),
                ApplicationReminder.deliver_at <= now,
                ApplicationReminder.user_id.in_({r.user_id for r in due}),
                ApplicationReminder.id.not_in([r.id for r in due]),
            )
            .order_by(ApplicationReminder.deliver_at, ApplicationReminder.id)
            .with_for_update(skip_locked=True)
            .limit(min(limit, len(due) * (MAX_PER_MESSAGE - 1)))
        ),
    ]
    facts = _facts(session, settings, due, now)
    ready: dict[UUID, list[ApplicationReminder]] = {}
    for r in due:
        known = facts[r.id]
        if reason := known.refusal(r, now):
            _close(r, "cancelled", reason, now)
            result.cancelled += 1
            continue
        if known.late(r, now) > STALE_AFTER:
            _close(r, "expired", "stale", now)
            result.expired += 1
            continue
        if hold := known.hold(now):
            (r.status_reason, r.deliver_at), r.updated_at = hold, now
            result.deferred += 1
            continue
        assert known.channel is not None
        r.status, r.status_reason, r.updated_at = "processing", "claimed", now
        r.attempt_count += 1
        r.lease_owner = worker_id
        r.lease_expires_at = now + timedelta(seconds=settings.notify_lease_seconds)
        result.claimed += 1
        ready.setdefault(r.user_id, []).append(r)
    batch: list[Outbound] = []
    for user_id, rows in ready.items():
        channel = facts[rows[0].id].channel
        assert channel is not None
        rows.sort(key=lambda r: (r.remind_at, r.id))
        for i in range(0, len(rows), MAX_PER_MESSAGE):
            part = rows[i : i + MAX_PER_MESSAGE]
            batch.append(
                Outbound(
                    tuple(r.id for r in part),
                    user_id,
                    tuple(sorted({r.application_id for r in part})),
                    channel.id,
                    channel.address,
                )
            )
    return batch


def _leased(session: Session, out: Outbound, worker_id: str) -> list[ApplicationReminder]:
    """The message's reminders that this worker still holds."""
    return list(
        session.scalars(
            select(ApplicationReminder)
            .where(
                ApplicationReminder.id.in_(out.reminder_ids),
                ApplicationReminder.status == "processing",
                ApplicationReminder.lease_owner == worker_id,
            )
            .order_by(ApplicationReminder.id)
            .with_for_update()
        )
    )


def release(
    session: Session,
    out: Outbound,
    worker_id: str,
    now: datetime,
    reason: str,
    result: ReminderResult,
    *,
    when: datetime | None = None,
) -> None:
    """Hand claimed but unsent reminders back. No attempt is counted."""
    for r in _leased(session, out, worker_id):
        _hand_back(r, now, reason, result, when=when)


def _hand_back(
    r: ApplicationReminder,
    now: datetime,
    reason: str,
    result: ReminderResult,
    *,
    when: datetime | None = None,
    cancel: bool = False,
) -> None:
    r.attempt_count = max(0, r.attempt_count - 1)
    _close(r, "cancelled" if cancel else "pending", reason, now)
    if cancel:
        result.cancelled += 1
    else:
        r.deliver_at = when or now
        result.released += 1


def begin_send(
    session: Session,
    settings: Settings,
    out: Outbound,
    worker_id: str,
    now: datetime,
    result: ReminderResult,
) -> Outbound | None:
    """The last check before a message leaves, and the mark that it is leaving. Each
    reminder in it is checked by itself: one that must not go out does not stop the
    others. Returns what to send, written from what is true now, or None. Safe to repeat.

    The applications are locked first, as an edit does (``service.lock``): an edit that
    is under way is waited for and respected, and one that comes later finds the mark."""
    session.scalars(
        select(Application.id)
        .where(Application.id.in_(out.application_ids))
        .order_by(Application.id)
        .with_for_update(read=True)
    ).all()
    rows = _leased(session, out, worker_id)
    result.lost_leases += len(out.reminder_ids) - len(rows)  # recovered or cancelled meanwhile
    facts = _facts(session, settings, rows, now) if rows else {}
    ready: list[tuple[ApplicationReminder, str]] = []
    size = 0
    for r in sorted(rows, key=lambda r: (r.remind_at, r.id)):
        known = facts[r.id]
        reason, channel = known.refusal(r, now), known.channel
        if reason is None and (
            channel is None or (channel.id, channel.address) != (out.channel_id, out.chat_id)
        ):
            reason = "channel_inactive"
        if reason:
            _hand_back(r, now, reason, result, cancel=True)
            continue
        if hold := known.hold(now):
            _hand_back(r, now, hold[0], result, when=hold[1])
            continue
        assert known.app is not None
        text = render(r, known.app, known.interview, known.eff, known.prep, known.offer)
        if known.uncertain or r.last_error_code == UNKNOWN_OUTCOME:
            r.last_error_code = UNKNOWN_OUTCOME
            text += "\n" + MAYBE_REPEATED
        if ready and size + len(text) > MAX_MESSAGE:
            _hand_back(r, now, "next_message", result)  # claimed again at once
            continue
        ready.append((r, text))
        size += len(text) + 8
    if not ready:
        return None
    for r, _ in ready:
        r.status_reason, r.updated_at = SENDING, now
        r.lease_expires_at = now + timedelta(seconds=settings.notify_lease_seconds)
    text, markup = _message(settings, ready, facts)
    return replace(out, reminder_ids=tuple(r.id for r, _ in ready), text=text, reply_markup=markup)


def _message(
    settings: Settings, ready: list[tuple[ApplicationReminder, str]], facts: dict[UUID, Facts]
) -> tuple[str, dict[str, Any] | None]:
    """One reminder alone keeps its own buttons; several are numbered."""
    if len(ready) == 1:
        [(r, text)] = ready
        known = facts[r.id]
        assert known.app is not None
        return text, keyboard(settings, r, known.app, known.prep)
    # A number opens that application's card in the chat, with everything one can do.
    buttons = [
        {"text": str(number), "callback_data": f"app:{r.application_id}"}
        for number, (r, _) in enumerate(ready, start=1)
    ]
    rows = [buttons[i : i + 5] for i in range(0, len(buttons), 5)]
    page = miniapp_button(settings.public_web_url, "applications", "Open applications")
    text = f"<b>{len(ready)} reminders</b>\n\n" + "\n\n".join(
        f"{number}. {text}" for number, (_, text) in enumerate(ready, start=1)
    )
    return text, {"inline_keyboard": rows + ([[page]] if page else [])}


def record_sent(
    session: Session, out: Outbound, worker_id: str, now: datetime, result: ReminderResult
) -> None:
    """Telegram confirmed the message. Safe to repeat. A confirmation that comes late
    settles a reminder whose outcome was unknown, whatever has become of it since: a
    repeat that is only claimed is then not sent, because its lease is gone."""
    for r in session.scalars(
        select(ApplicationReminder)
        .where(
            ApplicationReminder.id.in_(out.reminder_ids),
            and_(
                ApplicationReminder.status == "processing",
                ApplicationReminder.lease_owner == worker_id,
            )
            | and_(
                ApplicationReminder.status != "sent",
                ApplicationReminder.last_error_code == UNKNOWN_OUTCOME,
            ),
        )
        .order_by(ApplicationReminder.id)
        .with_for_update()
    ).all():
        _close(r, "sent", "delivered", now)
        r.sent_at = now
    result.sent += len(out.reminder_ids)
    result.messages += 1


def record_failure(
    session: Session,
    settings: Settings,
    out: Outbound,
    worker_id: str,
    error: TelegramError,
    now: datetime,
    result: ReminderResult,
) -> None:
    result.errors[error.kind] = result.errors.get(error.kind, 0) + 1
    result.unknown += error.kind == UNKNOWN_OUTCOME
    for r in _leased(session, out, worker_id):
        retry_at = now + schedule.retry_delay(r.attempt_count, settings, error.retry_after)
        if error.kind == UNKNOWN_OUTCOME:
            _unknown(r, now, retry_at=retry_at)
        else:
            if r.last_error_code != UNKNOWN_OUTCOME:
                r.last_error_code = error.kind
            if error.kind == RATE_LIMITED:
                r.attempt_count = max(0, r.attempt_count - 1)
            if error.permanent:
                _close(r, "failed", error.kind, now)
            elif r.attempt_count >= settings.notify_max_attempts:
                _close(r, "failed", "attempts_exhausted", now)
            else:
                _close(r, "retrying", error.kind, now)
                r.deliver_at = retry_at
        if r.status == "failed":
            result.failed += 1
        else:
            result.retrying += 1
    if error.kind in (BLOCKED, INVALID_CHAT):
        mark_channel_unreachable(session, channel_id=out.channel_id, reason=error.kind, now=now)


def deliver(
    session_factory: Callable[[], Session],
    settings: Settings,
    client: TelegramClient,
    *,
    clock: Callable[[], datetime],
    worker_id: str,
    throttle: SendThrottle,
    remaining: Callable[[], float],
    breaker: Breaker | None = None,
) -> ReminderResult:
    """Send due reminders until none are due, the run's limit or time budget is
    reached, or ``breaker`` (the worker's own, shared by all its runs) opens."""
    result = ReminderResult()
    breaker = breaker or Breaker(settings.notify_retry_max_seconds, throttle.monotonic)
    with session_factory() as session:
        result.recovered_leases = recover_leases(session, settings, clock())
        session.commit()
    result.restored = restore(session_factory, settings, clock())
    cap = settings.notify_delivery_max_per_run
    while result.claimed < cap:
        if breaker.is_open:
            result.stopped = "telegram_unavailable"
            break
        if remaining() <= 0:
            result.stopped = "time_budget"
            break
        with session_factory() as session:
            batch = claim(
                session,
                settings,
                clock(),
                worker_id,
                min(settings.notify_claim_batch_size, cap - result.claimed),
                result,
            )
            session.commit()
        if not batch:
            break
        if not _send_batch(
            session_factory,
            settings,
            client,
            batch,
            clock,
            worker_id,
            throttle,
            remaining,
            result,
            breaker,
        ):
            break
    return result


def _send_batch(
    session_factory: Callable[[], Session],
    settings: Settings,
    client: TelegramClient,
    batch: list[Outbound],
    clock: Callable[[], datetime],
    worker_id: str,
    throttle: SendThrottle,
    remaining: Callable[[], float],
    result: ReminderResult,
    breaker: Breaker | None = None,
) -> bool:
    """Send one claimed batch; False when the run must stop."""
    breaker = breaker or Breaker(settings.notify_retry_max_seconds, throttle.monotonic)

    def save(work: Callable[[Session], T]) -> T:
        return persist(session_factory, work, result, throttle.sleep)

    def hand_back(rest: list[Outbound], reason: str, seconds: float) -> None:
        # One transaction each: an edit may hold several of these rows in another order.
        result.stopped = reason
        for out in rest:
            when = clock() + timedelta(seconds=seconds)
            save(
                lambda session, out=out, when=when: release(
                    session, out, worker_id, clock(), reason, result, when=when
                )
            )

    for index, out in enumerate(batch):
        if remaining() <= throttle.paused_for() + 1:
            hand_back(batch[index:], "backpressure", throttle.paused_for())
            return False
        throttle.wait(out.chat_id)
        message = save(  # some of its reminders may have been stopped or handed back
            lambda session, out=out: begin_send(session, settings, out, worker_id, clock(), result)
        )
        if message is None:
            continue
        out = message
        try:
            sent = client.send_message(_chat(out.chat_id), out.text, reply_markup=out.reply_markup)
        except TelegramError as error:
            logger.warning("application reminder delivery failed", extra={"kind": error.kind})
            if error.kind == RATE_LIMITED:
                throttle.pause(error.retry_after or settings.notify_retry_base_seconds)
            if error.kind == CONFIGURATION:
                # A wrong or revoked token says nothing about these reminders: keep them all.
                result.errors[error.kind] = result.errors.get(error.kind, 0) + 1
                hand_back(
                    [out, *batch[index + 1 :]],
                    "configuration_error",
                    settings.notify_retry_max_seconds,
                )
                return False
            save(
                lambda session, out=out, error=error: record_failure(
                    session, settings, out, worker_id, error, clock(), result
                )
            )
            if breaker.record(error.kind):
                hand_back(
                    batch[index + 1 :], "telegram_unavailable", settings.notify_retry_base_seconds
                )
                return False
            continue
        breaker.record(None)
        try:
            save(lambda session, out=out: record_sent(session, out, worker_id, clock(), result))
        except SQLAlchemyError:
            logger.error(
                "telegram confirmed a reminder that could not be saved",
                extra={
                    "message_id": sent.message_id,
                    "reminders": [str(i) for i in out.reminder_ids],
                },
            )
            raise
    return True

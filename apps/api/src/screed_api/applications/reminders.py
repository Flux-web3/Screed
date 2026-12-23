"""Telegram delivery of application reminders: follow-ups, interviews and preparing for
them, last days to apply, offers to answer, and the user's own.

Runs inside the existing worker as the ``applications:reminders`` task and
reuses the job-alert delivery building blocks: the Telegram channel and
client, error classification, quiet hours, pause, timezone, retry back-off
and unreachable-channel handling. Each reminder is claimed under a lease
(``FOR UPDATE SKIP LOCKED``) so two workers never send the same row; a
worker that dies mid-send leaves a lease that is recovered as a retry.

Everything due for one user at that moment goes out as one message, split only where
Telegram's length limit requires it. A reminder is recorded as sent only when Telegram
accepted the message it was in; otherwise all of that message's reminders are retried
together, or stay visible as failed.

Eligibility is re-checked at claim time: a reminder for a deleted, closed
(rejected/withdrawn) application, a cancelled or past interview, a user who
turned reminders off or whose account is not active, or a user without an
active Telegram channel is cancelled, never sent.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import Session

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
    OPEN_OFFER_STATUSES,
    UNSENT_STATUSES,
)
from screed_api.notifications import schedule
from screed_api.notifications.render import due_buttons, esc, miniapp_button
from screed_api.notifications.service import mark_channel_unreachable
from screed_api.telegram.client import (
    BLOCKED,
    INVALID_CHAT,
    RATE_LIMITED,
    SendThrottle,
    TelegramClient,
    TelegramError,
)

logger = logging.getLogger(__name__)

#: A reminder more than this late (worker down, long pause) is not sent.
STALE_AFTER = timedelta(hours=48)
QUEUED = ("pending", "retrying")
#: Telegram's limit is 4,096 characters after entities are parsed; markup counts here too,
#: so a message never comes near it.
MAX_MESSAGE = 3800
#: One button each; more than this is not readable in one message.
MAX_PER_MESSAGE = 10


@dataclass
class ReminderResult:
    recovered_leases: int = 0
    claimed: int = 0
    sent: int = 0
    #: Messages the sent reminders went out in.
    messages: int = 0
    retrying: int = 0
    failed: int = 0
    cancelled: int = 0
    expired: int = 0
    deferred: int = 0
    errors: dict[str, int] = field(default_factory=dict)
    stopped: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class Outbound:
    reminder_ids: tuple[UUID, ...]
    channel_id: UUID
    chat_id: str
    text: str
    reply_markup: dict[str, Any] | None = None


def _chat(address: str) -> int | str:
    return int(address) if address.lstrip("-").isdigit() else address


@dataclass
class _Item:
    """One reminder that may go out, with what its text needs."""

    reminder: ApplicationReminder
    app: Application
    interview: ApplicationInterview | None
    offer: ApplicationOffer | None
    prep: tuple[UUID, int, int] | None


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


def _messages(
    settings: Settings, channel: NotificationChannel, items: list[_Item], eff: Any
) -> list[Outbound]:
    """One user's due reminders as few messages: one alone keeps its own buttons."""
    web, out = settings.public_web_url, []
    texts = [render(i.reminder, i.app, i.interview, eff, i.prep, i.offer) for i in items]
    groups: list[list[int]] = []
    size = 0
    for index, text in enumerate(texts):
        if not groups or size + len(text) > MAX_MESSAGE or len(groups[-1]) == MAX_PER_MESSAGE:
            groups.append([])
            size = 0
        groups[-1].append(index)
        size += len(text) + 8
    for group in groups:
        ids = tuple(items[i].reminder.id for i in group)
        if len(group) == 1:
            only = items[group[0]]
            text = texts[group[0]]
            markup = keyboard(settings, only.reminder, only.app, only.prep)
        else:
            text = f"<b>{len(group)} reminders</b>\n\n" + "\n\n".join(
                f"{number}. {texts[i]}" for number, i in enumerate(group, start=1)
            )
            # A number opens that application's card in the chat, with everything one can do.
            buttons = [
                {"text": str(number), "callback_data": f"app:{items[i].app.id}"}
                for number, i in enumerate(group, start=1)
            ]
            rows = [buttons[i : i + 5] for i in range(0, len(buttons), 5)]
            page = miniapp_button(web, "applications", "Open applications")
            markup = {"inline_keyboard": rows + ([[page]] if page else [])}
        out.append(Outbound(ids, channel.id, channel.address, text, markup))
    return out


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


def recover_leases(session: Session, now: datetime) -> int:
    return session.execute(
        update(ApplicationReminder)
        .where(
            ApplicationReminder.status == "processing",
            ApplicationReminder.lease_expires_at < now,
        )
        .values(
            status="retrying",
            status_reason="lease_expired",
            lease_owner=None,
            lease_expires_at=None,
            deliver_at=now,
            updated_at=now,
        )
    ).rowcount


def _close(r: ApplicationReminder, status: str, reason: str, now: datetime) -> None:
    r.status, r.status_reason, r.updated_at = status, reason, now
    r.lease_owner = r.lease_expires_at = None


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
    user_ids = {r.user_id for r in due}
    # The rest of what is due for these users, so that it fits in the same message.
    due = [
        *due,
        *session.scalars(
            select(ApplicationReminder)
            .where(
                ApplicationReminder.status.in_(QUEUED),
                ApplicationReminder.deliver_at <= now,
                ApplicationReminder.user_id.in_(user_ids),
                ApplicationReminder.id.not_in([r.id for r in due]),
            )
            .order_by(ApplicationReminder.deliver_at, ApplicationReminder.id)
            .with_for_update(skip_locked=True)
            .limit(limit)
        ),
    ]
    users = dict(session.execute(select(User.id, User.status).where(User.id.in_(user_ids))).all())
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
            select(Application).where(Application.id.in_({r.application_id for r in due}))
        )
    }
    interview_ids = {r.interview_id for r in due if r.interview_id}
    interviews = (
        {
            i.id: i
            for i in session.scalars(
                select(ApplicationInterview).where(ApplicationInterview.id.in_(interview_ids))
            )
        }
        if interview_ids
        else {}
    )
    offers = {
        o.application_id: o
        for o in session.scalars(
            select(ApplicationOffer).where(ApplicationOffer.application_id.in_(apps))
        )
    }
    ready: dict[UUID, list[_Item]] = {}
    for r in due:
        app = apps.get(r.application_id)
        pref = prefs.get(r.user_id)
        eff = schedule.effective(pref, settings)
        interview = interviews.get(r.interview_id) if r.interview_id else None
        reason = None
        if app is None:
            reason = "application_deleted"
        elif app.archived_at is not None:
            reason = "application_archived"
        elif app.status in CLOSED_STATUSES:
            reason = f"application_{app.status}"
        elif users.get(r.user_id) != "active":
            reason = "account_inactive"
        elif pref is not None and not pref.reminders_enabled:
            reason = "reminders_disabled"
        elif r.user_id not in channels:
            reason = "no_active_channel"
        elif r.kind in INTERVIEW_REMINDER_KINDS and (
            interview is None or interview.status != "scheduled" or interview.scheduled_at <= now
        ):
            reason = "interview_not_upcoming"
        elif r.kind == "follow_up" and app.no_follow_up:
            reason = "no_follow_up"
        elif r.kind in ("deadline", "offer") and not _still_due(
            r.kind, app, offers.get(app.id), now.astimezone(eff.tz).date()
        ):
            reason = f"{r.kind}_over"
        if reason:
            _close(r, "cancelled", reason, now)
            result.cancelled += 1
            continue
        if now - max(r.remind_at, r.retried_at or r.remind_at) > STALE_AFTER:
            _close(r, "expired", "stale", now)
            result.expired += 1
            continue
        if eff.is_paused(now):
            assert eff.paused_until is not None
            r.deliver_at, r.status_reason, r.updated_at = eff.paused_until, "paused", now
            result.deferred += 1
            continue
        if schedule.in_quiet_hours(now, eff):
            r.deliver_at = schedule.quiet_hours_end(now, eff)
            r.status_reason, r.updated_at = "quiet_hours", now
            result.deferred += 1
            continue
        assert app is not None
        prep = _prep_for(session, r, interview)
        if r.kind == "preparation" and prep is not None and prep[2] and prep[1] == prep[2]:
            _close(r, "cancelled", "preparation_done", now)
            result.cancelled += 1
            continue
        r.status, r.status_reason, r.updated_at = "processing", "claimed", now
        r.attempt_count += 1
        r.lease_owner = worker_id
        r.lease_expires_at = now + timedelta(seconds=settings.notify_lease_seconds)
        result.claimed += 1
        item = _Item(r, app, interview, offers.get(app.id), prep)
        ready.setdefault(r.user_id, []).append(item)
    return [
        message
        for user_id, items in ready.items()
        for message in _messages(
            settings,
            channels[user_id],
            sorted(items, key=lambda i: (i.reminder.remind_at, str(i.reminder.id))),
            schedule.effective(prefs.get(user_id), settings),
        )
    ]


def _still_due(kind: str, app: Application, offer: ApplicationOffer | None, today: date) -> bool:
    if kind == "deadline":
        day = app.deadline_on if app.status in UNSENT_STATUSES else None
    else:
        day = offer.respond_by if offer and offer.status in OPEN_OFFER_STATUSES else None
    return day is not None and day >= today


def _leased(session: Session, out: Outbound, worker_id: str) -> list[ApplicationReminder]:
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


def record_sent(session: Session, out: Outbound, worker_id: str, now: datetime) -> None:
    for r in _leased(session, out, worker_id):
        _close(r, "sent", "delivered", now)
        r.sent_at = now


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
    for r in _leased(session, out, worker_id):
        r.last_error_code = error.kind
        if error.kind == RATE_LIMITED:
            r.attempt_count = max(0, r.attempt_count - 1)
        if error.permanent:
            _close(r, "failed", error.kind, now)
            result.failed += 1
        elif r.attempt_count >= settings.notify_max_attempts:
            _close(r, "failed", "attempts_exhausted", now)
            result.failed += 1
        else:
            r.lease_owner = r.lease_expires_at = None
            r.status, r.status_reason, r.updated_at = "retrying", error.kind, now
            r.deliver_at = now + schedule.retry_delay(r.attempt_count, settings, error.retry_after)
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
) -> ReminderResult:
    result = ReminderResult()
    with session_factory() as session:
        result.recovered_leases = recover_leases(session, clock())
        session.commit()
    cap = settings.notify_delivery_max_per_run
    while result.claimed < cap:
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
        for out in batch:
            throttle.wait(out.chat_id)
            try:
                client.send_message(_chat(out.chat_id), out.text, reply_markup=out.reply_markup)
            except TelegramError as error:
                logger.warning("application reminder delivery failed", extra={"kind": error.kind})
                if error.kind == RATE_LIMITED and error.retry_after:
                    throttle.pause(error.retry_after)
                with session_factory() as session:
                    record_failure(session, settings, out, worker_id, error, clock(), result)
                    session.commit()
                continue
            with session_factory() as session:
                record_sent(session, out, worker_id, clock())
                session.commit()
            result.sent += len(out.reminder_ids)
            result.messages += 1
    return result

"""Telegram delivery of application reminders (follow-ups, interviews, custom).

Runs inside the existing worker as the ``applications:reminders`` task and
reuses the job-alert delivery building blocks: the Telegram channel and
client, error classification, quiet hours, pause, timezone, retry back-off
and unreachable-channel handling. Each reminder is claimed under a lease
(``FOR UPDATE SKIP LOCKED``) so two workers never send the same row.

Reminders are opt-in (D-097): one is sent only to a user who turned reminders
on. No settings row, or job alerts alone, means no reminder.

Eligibility is re-checked at claim time: a reminder for a deleted, closed
(rejected/withdrawn) application, a cancelled or past interview, a user who
has not turned reminders on or whose account is not active, or a user without
an active Telegram channel is cancelled, never sent. Consent, account, pause
and channel are checked again right before each message.

Unknown outcomes (``notifications.outcomes``) are treated differently from job
alerts. A missed alert is still in the app; a missed interview reminder may cost
the interview. So a reminder that may not have arrived is sent **once** more,
after the full eligibility check, and says that it may be a repeat. If that
outcome is unknown too, it ends as ``failed`` / ``delivery_unknown`` and shows
on the application. ``last_error_code`` stays ``delivery_unknown`` from the first
unknown outcome on, so no later error earns the reminder another repeat.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from screed_api.config import Settings
from screed_api.models import (
    Application,
    ApplicationInterview,
    ApplicationReminder,
    NotificationChannel,
    User,
    UserNotificationSettings,
)
from screed_api.models.application import CLOSED_STATUSES
from screed_api.notifications import schedule
from screed_api.notifications.outcomes import MAX_UNKNOWN_IN_A_ROW, SENDING, T, persist
from screed_api.notifications.render import esc
from screed_api.notifications.service import mark_channel_unreachable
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

#: A reminder more than this late (worker down, long pause) is not sent.
STALE_AFTER = timedelta(hours=48)
QUEUED = ("pending", "retrying")
MAYBE_REPEATED = (
    "<i>You may have this reminder already: Telegram did not confirm the first one.</i>"
)


@dataclass
class ReminderResult:
    recovered_leases: int = 0
    claimed: int = 0
    sent: int = 0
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
    reminder_id: UUID
    user_id: UUID
    channel_id: UUID
    chat_id: str
    text: str


def _chat(address: str) -> int | str:
    return int(address) if address.lstrip("-").isdigit() else address


def _local(moment: datetime, eff: schedule.EffectiveSettings) -> str:
    return moment.astimezone(eff.tz).strftime("%a %d %b %Y, %H:%M ") + eff.timezone


def render(
    settings: Settings,
    reminder: ApplicationReminder,
    app: Application,
    interview: ApplicationInterview | None,
    eff: schedule.EffectiveSettings,
    prep: tuple[UUID, int, int] | None = None,
) -> str:
    """Telegram HTML text. Private notes are never included, only the short
    reminder note the user wrote for the reminder itself. ``prep`` is the
    interview's preparation plan as (id, tasks done, tasks total): counts only,
    never answers or notes."""
    head = f"<b>{esc(app.job_title)}</b> · {esc(app.company_name)}"
    if reminder.kind == "interview" and interview is not None:
        lines = [
            "🗓 <b>Interview reminder</b>",
            head,
            f"When: {esc(_local(interview.scheduled_at, eff))}",
            f"Type: {esc(interview.kind)}",
        ]
        if interview.location:
            lines.append(f"Where: {esc(interview.location)}")
        if prep is not None:
            lines.append(f"Preparation: {prep[1]} of {prep[2]} checklist tasks done")
    elif reminder.kind == "follow_up":
        lines = ["🔔 <b>Follow-up due</b>", head]
        if reminder.note:
            lines.append(esc(reminder.note))
    else:
        lines = ["🔔 <b>Reminder</b>", head]
        if reminder.note:
            lines.append(esc(reminder.note))
    base = settings.public_web_url.rstrip("/")
    lines.append(f'<a href="{esc(base)}/applications/{app.id}">Open application</a>')
    if prep is not None:
        lines.append(f'<a href="{esc(base)}/prep/{prep[0]}">Open preparation plan</a>')
    return "\n".join(lines)


def _prep_for(
    session: Session, reminder: ApplicationReminder, interview: ApplicationInterview | None
) -> tuple[UUID, int, int] | None:
    """The active plan for this interview (or its application), as counts."""
    if reminder.kind != "interview" or interview is None:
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
            _unknown(r, settings, now, retry_at=now)
        elif r.attempt_count >= settings.notify_max_attempts:
            _close(r, "failed", "attempts_exhausted", now)
        else:
            _close(r, "retrying", "lease_expired", now)
            r.deliver_at = now
    return len(rows)


def _unknown(
    r: ApplicationReminder, settings: Settings, now: datetime, *, retry_at: datetime
) -> None:
    """The one repeat of a reminder that may not have arrived, or the end of it."""
    again = r.last_error_code != UNKNOWN_OUTCOME and r.attempt_count < settings.notify_max_attempts
    r.last_error_code = UNKNOWN_OUTCOME
    _close(r, "retrying" if again else "failed", UNKNOWN_OUTCOME, now)
    if again:
        r.deliver_at = retry_at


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
    batch: list[Outbound] = []
    for r in due:
        app = apps.get(r.application_id)
        pref = prefs.get(r.user_id)
        eff = schedule.effective(pref, settings)
        interview = interviews.get(r.interview_id) if r.interview_id else None
        reason = None
        if app is None:
            reason = "application_deleted"
        elif app.status in CLOSED_STATUSES:
            reason = f"application_{app.status}"
        elif users.get(r.user_id) != "active":
            reason = "account_inactive"
        elif pref is None or not pref.reminders_enabled:
            reason = "reminders_disabled"
        elif r.user_id not in channels:
            reason = "no_active_channel"
        elif r.kind == "interview" and (
            interview is None or interview.status != "scheduled" or interview.scheduled_at <= now
        ):
            reason = "interview_not_upcoming"
        if reason:
            _close(r, "cancelled", reason, now)
            result.cancelled += 1
            continue
        if now - r.remind_at > STALE_AFTER:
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
        channel = channels[r.user_id]
        r.status, r.status_reason, r.updated_at = "processing", "claimed", now
        r.attempt_count += 1
        r.lease_owner = worker_id
        r.lease_expires_at = now + timedelta(seconds=settings.notify_lease_seconds)
        result.claimed += 1
        text = render(settings, r, app, interview, eff, _prep_for(session, r, interview))
        if r.last_error_code == UNKNOWN_OUTCOME:
            text += "\n" + MAYBE_REPEATED
        batch.append(Outbound(r.id, r.user_id, channel.id, channel.address, text))
    return batch


def _leased(session: Session, reminder_id: UUID, worker_id: str) -> ApplicationReminder | None:
    return session.scalar(
        select(ApplicationReminder)
        .where(
            ApplicationReminder.id == reminder_id,
            ApplicationReminder.status == "processing",
            ApplicationReminder.lease_owner == worker_id,
        )
        .with_for_update()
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
    cancel: bool = False,
) -> None:
    """Hand a claimed but unsent reminder back, or cancel it. No attempt is counted."""
    r = _leased(session, out.reminder_id, worker_id)
    if r is None:
        return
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
) -> bool:
    """The last check before a reminder leaves, and the mark that it is leaving.
    False when it must not be sent. Safe to repeat."""
    r = _leased(session, out.reminder_id, worker_id)
    if r is None:
        result.lost_leases += 1  # recovered meanwhile; whoever has it now decides
        return False
    pref = session.get(UserNotificationSettings, out.user_id)
    channel = session.scalar(
        select(NotificationChannel.id).where(
            NotificationChannel.id == out.channel_id,
            NotificationChannel.user_id == out.user_id,
            NotificationChannel.status == "active",
            NotificationChannel.address == out.chat_id,
        )
    )
    reason = None
    if session.scalar(select(User.status).where(User.id == out.user_id)) != "active":
        reason = "account_inactive"
    elif pref is None or not pref.reminders_enabled:
        reason = "reminders_disabled"
    elif channel is None:
        reason = "channel_inactive"
    if reason:
        release(session, out, worker_id, now, reason, result, cancel=True)
        return False
    if schedule.effective(pref, settings).is_paused(now):
        release(session, out, worker_id, now, "paused", result)  # the next claim defers it
        return False
    r.status_reason, r.updated_at = SENDING, now
    r.lease_expires_at = now + timedelta(seconds=settings.notify_lease_seconds)
    return True


def record_sent(
    session: Session, out: Outbound, worker_id: str, now: datetime, result: ReminderResult
) -> None:
    """Telegram confirmed the message. Safe to repeat. A confirmation that comes after
    the lease ran out still settles a reminder whose outcome was unknown, unless a
    repeat of it is on its way already."""
    r = _leased(session, out.reminder_id, worker_id) or session.scalar(
        select(ApplicationReminder)
        .where(
            ApplicationReminder.id == out.reminder_id,
            ApplicationReminder.status.in_((*QUEUED, "failed")),
            ApplicationReminder.last_error_code == UNKNOWN_OUTCOME,
        )
        .with_for_update()
    )
    result.sent += 1
    if r is not None:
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
    result.unknown += error.kind == UNKNOWN_OUTCOME
    r = _leased(session, out.reminder_id, worker_id)
    if r is not None:
        retry_at = now + schedule.retry_delay(r.attempt_count, settings, error.retry_after)
        if error.kind == UNKNOWN_OUTCOME:
            _unknown(r, settings, now, retry_at=retry_at)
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
) -> ReminderResult:
    result = ReminderResult()
    with session_factory() as session:
        result.recovered_leases = recover_leases(session, settings, clock())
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
        if not _send_batch(
            session_factory, settings, client, batch, clock, worker_id, throttle, remaining, result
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
) -> bool:
    """Send one claimed batch; False when the run must stop."""

    def save(work: Callable[[Session], T]) -> T:
        return persist(session_factory, work, result, throttle.sleep)

    def hand_back(rest: list[Outbound], reason: str, seconds: float) -> None:
        def work(session: Session) -> None:
            now = clock()
            for out in rest:
                when = now + timedelta(seconds=seconds)
                release(session, out, worker_id, now, reason, result, when=when)

        result.stopped = reason
        save(work)

    unknown_in_a_row = 0
    for index, out in enumerate(batch):
        if remaining() <= throttle.paused_for() + 1:
            hand_back(batch[index:], "backpressure", throttle.paused_for())
            return False
        throttle.wait(out.chat_id)
        if not save(
            lambda session, out=out: begin_send(session, settings, out, worker_id, clock(), result)
        ):
            continue
        try:
            sent = client.send_message(_chat(out.chat_id), out.text)
        except TelegramError as error:
            logger.warning("application reminder delivery failed", extra={"kind": error.kind})
            if error.kind == RATE_LIMITED and error.retry_after:
                throttle.pause(error.retry_after)
            if error.kind == CONFIGURATION:
                # A wrong or revoked token says nothing about these reminders: keep them all.
                result.errors[error.kind] = result.errors.get(error.kind, 0) + 1
                hand_back(batch[index:], "configuration_error", settings.notify_retry_max_seconds)
                return False
            save(
                lambda session, out=out, error=error: record_failure(
                    session, settings, out, worker_id, error, clock(), result
                )
            )
            unknown_in_a_row = unknown_in_a_row + 1 if error.kind == UNKNOWN_OUTCOME else 0
            if unknown_in_a_row >= MAX_UNKNOWN_IN_A_ROW:
                hand_back(
                    batch[index + 1 :], "telegram_unavailable", settings.notify_retry_base_seconds
                )
                return False
            continue
        unknown_in_a_row = 0
        try:
            save(lambda session, out=out: record_sent(session, out, worker_id, clock(), result))
        except SQLAlchemyError:
            logger.error(
                "telegram confirmed a reminder that could not be saved",
                extra={"message_id": sent.message_id, "reminder": str(out.reminder_id)},
            )
            raise
    return True

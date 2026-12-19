"""Pure delivery-time rules: frequency, quiet hours, digests, time zones.

All functions take ``now`` explicitly and return timezone-aware UTC datetimes.
Local wall times are resolved with ``zoneinfo``: a wall time that does not
exist (spring-forward gap) resolves to the equivalent instant just after the
gap, and an ambiguous one (fall-back) to its first occurrence, so a delivery is
never scheduled *before* the requested local time and never skipped.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from screed_api.config import Settings


def parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


@dataclass(frozen=True)
class EffectiveSettings:
    """A user's alert settings with configured defaults applied."""

    enabled: bool
    paused_until: datetime | None
    frequency: str
    min_score: int
    max_per_day: int
    quiet_start: time | None
    quiet_end: time | None
    timezone: str
    digest_time: time

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def is_paused(self, now: datetime) -> bool:
        return self.paused_until is not None and self.paused_until > now

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "paused_until": self.paused_until.isoformat() if self.paused_until else None,
            "frequency": self.frequency,
            "min_score": self.min_score,
            "max_per_day": self.max_per_day,
            "quiet_hours_start": self.quiet_start.strftime("%H:%M") if self.quiet_start else None,
            "quiet_hours_end": self.quiet_end.strftime("%H:%M") if self.quiet_end else None,
            "timezone": self.timezone,
            "digest_time": self.digest_time.strftime("%H:%M"),
        }


def effective(row: Any | None, settings: Settings) -> EffectiveSettings:
    """``row`` is a ``UserNotificationSettings`` (or any object with its
    attributes) or ``None`` for a user who never changed anything."""

    def pick(name: str, default: Any) -> Any:
        value = getattr(row, name, None) if row is not None else None
        return default if value is None else value

    start = pick("quiet_hours_start", None)
    end = pick("quiet_hours_end", None)
    return EffectiveSettings(
        enabled=bool(pick("enabled", False)),
        paused_until=pick("paused_until", None),
        frequency=pick("frequency", settings.notify_default_frequency),
        min_score=int(pick("min_score", settings.notify_default_min_score)),
        max_per_day=int(pick("max_per_day", settings.notify_default_max_per_day)),
        quiet_start=parse_hhmm(start) if start and end else None,
        quiet_end=parse_hhmm(end) if start and end else None,
        timezone=pick("timezone", settings.notify_default_timezone),
        digest_time=parse_hhmm(settings.notify_digest_local_time),
    )


def at_local(day: date, wall: time, tz: ZoneInfo) -> datetime:
    """The UTC instant of a local wall time (see module docstring for DST)."""
    return datetime.combine(day, wall, tzinfo=tz).astimezone(UTC)


def in_quiet_hours(moment: datetime, s: EffectiveSettings) -> bool:
    if s.quiet_start is None or s.quiet_end is None:
        return False
    local = moment.astimezone(s.tz).time().replace(tzinfo=None)
    if s.quiet_start < s.quiet_end:
        return s.quiet_start <= local < s.quiet_end
    return local >= s.quiet_start or local < s.quiet_end  # window crosses midnight


def quiet_hours_end(moment: datetime, s: EffectiveSettings) -> datetime:
    """The first instant at or after ``moment`` outside quiet hours."""
    if not in_quiet_hours(moment, s):
        return moment
    assert s.quiet_end is not None
    tz = s.tz
    local = moment.astimezone(tz)
    candidate = at_local(local.date(), s.quiet_end, tz)
    if candidate <= moment:
        candidate = at_local(local.date() + timedelta(days=1), s.quiet_end, tz)
    return candidate


def next_digest(moment: datetime, s: EffectiveSettings) -> datetime:
    """Next daily (or weekly: Monday) digest time strictly after ``moment``,
    moved past quiet hours when it falls inside them."""
    tz = s.tz
    local_day = moment.astimezone(tz).date()
    for offset in range(0, 9):
        day = local_day + timedelta(days=offset)
        if s.frequency == "weekly" and day.weekday() != 0:
            continue
        candidate = at_local(day, s.digest_time, tz)
        if candidate > moment:
            return quiet_hours_end(candidate, s)
    raise AssertionError("unreachable: a digest day exists within 8 days")


def delivery_time(now: datetime, s: EffectiveSettings) -> datetime:
    """When a notification created ``now`` should be delivered."""
    if s.frequency == "immediate":
        return quiet_hours_end(now, s)
    return next_digest(now, s)


def expiry_time(
    scheduled_at: datetime, now: datetime, s: EffectiveSettings, settings: Settings
) -> datetime:
    """Immediate alerts expire ``NOTIFY_EXPIRY_HOURS`` after creation (at least
    after their delivery time); digest items one day after their digest."""
    window = timedelta(hours=settings.notify_expiry_hours)
    if s.frequency == "immediate":
        return max(now + window, scheduled_at + timedelta(hours=1))
    return scheduled_at + max(window, timedelta(hours=24))


def retry_delay(attempt: int, settings: Settings, retry_after: float | None = None) -> timedelta:
    """Capped exponential backoff; Telegram's ``retry_after`` wins when larger."""
    base = settings.notify_retry_base_seconds * (2 ** max(0, attempt - 1))
    seconds = min(settings.notify_retry_max_seconds, base)
    if retry_after is not None:
        seconds = max(seconds, retry_after)
    return timedelta(seconds=seconds)

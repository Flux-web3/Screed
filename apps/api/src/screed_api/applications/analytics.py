"""What a user's own applications add up to.

Everything is worked out from the applications and their history when it is asked for;
nothing is stored. The history is replayed as it now reads: corrected dates count, and a
stage the user moved back out of (Interview, then Applied again) was a mistake and does
not count. A number that would mislead on few applications is withheld, with the reason.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from statistics import median
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from screed_api.applications.activity import Entry, read
from screed_api.applications.service import (
    INTERVIEW_OR_LATER,
    RESPONSE_STATUSES,
    user_timezone,
)
from screed_api.config import Settings
from screed_api.models import Application, ApplicationEvent, ApplicationInterview
from screed_api.models.application import CLOSED_STATUSES, UNSENT_STATUSES

#: Below this many applications a rate is not shown (it would mislead).
MIN_RATE_SAMPLE = 5
#: Below this many a typical duration is not shown.
MIN_DURATION_SAMPLE = 3
#: Applications younger than this are not counted as "no response" yet.
RESPONSE_WINDOW_DAYS = 14
#: Follow-ups due within this many days are outstanding.
FOLLOW_UPS_AHEAD = timedelta(days=7)
#: Sources listed one by one; the rest are only counted.
MAX_SOURCES = 8
STAGES = (*UNSENT_STATUSES, "applied", "assessment", "interview", "offer")
_OFFER_EVENTS = ("offer_received", "offer_negotiated", "offer_accepted", "offer_declined")
_KINDS = ("created", "status_changed", "follow_up_cleared", "correction", *_OFFER_EVENTS)


@dataclass
class _Stay:
    """One stretch in a stage. ``start`` is None when nobody recorded when it began."""

    stage: str
    start: datetime | None
    end: datetime | None = None

    @property
    def days(self) -> float | None:
        if self.start is None or self.end is None or self.end < self.start:
            return None
        return (self.end - self.start).total_seconds() / 86400


@dataclass
class _Path:
    """One application's way through the stages, as its history now reads."""

    app: Application
    sent_on: date
    stays: list[_Stay] = field(default_factory=list)
    offered: bool = False
    #: When the first follow-up went out while no answer had come.
    followed_up_at: datetime | None = None

    @property
    def answer(self) -> _Stay | None:
        return next((s for s in self.stays if s.stage in RESPONSE_STATUSES), None)

    @property
    def answered(self) -> bool:
        return self.answer is not None or self.offered

    @property
    def interviewed(self) -> bool:
        return self.offered or any(s.stage in INTERVIEW_OR_LATER for s in self.stays)

    @property
    def answered_at(self) -> datetime | None:
        """Only known when the application was waiting and then moved on. One added when
        it was already further along says nothing about how long the answer took."""
        for before, after in zip(self.stays, self.stays[1:], strict=False):
            if after.stage in RESPONSE_STATUSES:
                return after.start if before.stage == "applied" else None
        return None


def _enter(stays: list[_Stay], stage: str, at: datetime) -> None:
    """Move on to ``stage``, or back: then what came after it is taken out."""
    last = stays[-1] if stays else None
    if last is not None and last.stage in CLOSED_STATUSES and stage not in CLOSED_STATUSES:
        stays.pop()  # reopened: it was not over
        last = stays[-1] if stays else None
    if stage in UNSENT_STATUSES:  # not sent after all
        while stays and stays[-1].stage not in UNSENT_STATUSES:
            stays.pop()
    elif stage == "applied":  # still waiting after all
        while stays and stays[-1].stage not in (*UNSENT_STATUSES, "applied"):
            stays.pop()
    elif last is not None and last.stage == "offer" and stage in ("assessment", "interview"):
        stays.pop()
    if stays and stays[-1].stage == stage:
        stays[-1].end = None
        return
    if stays:
        stays[-1].end = at
    stays.append(_Stay(stage, at))


def _path(app: Application, sent_on: date, entries: Iterable[Entry], tz: ZoneInfo) -> _Path:
    path = _Path(app, sent_on)
    follow_ups: list[datetime] = []
    for entry in sorted(entries, key=lambda e: e.event.seq):
        kind, stage, at = entry.event.kind, entry.event.to_status, entry.occurred_at
        if entry.retracted:
            continue
        if kind in _OFFER_EVENTS:
            path.offered = True
        elif kind == "follow_up_cleared":
            if (entry.event.details or {}).get("outcome") == "sent":
                follow_ups.append(at)
        elif stage is not None:
            if stage == "applied" and at.astimezone(tz).date() != sent_on:
                at = datetime.combine(sent_on, time(12), tzinfo=tz)
            _enter(path.stays, stage, at)
            if kind == "created" and stage not in (*UNSENT_STATUSES, "applied"):
                path.stays[-1].start = None  # it had been there for an unknown time
    path.offered = path.offered or any(s.stage == "offer" for s in path.stays)
    if not path.answered or path.answered_at is not None:
        waiting = [at for at in follow_ups if at.astimezone(tz).date() >= sent_on]
        first = min(waiting, default=None)
        if first is not None and (path.answered_at is None or first <= path.answered_at):
            path.followed_up_at = first
    return path


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    enough = denominator >= MIN_RATE_SAMPLE
    return {
        "value": round(numerator / denominator, 4) if enough else None,
        "numerator": numerator,
        "denominator": denominator,
        "reason": None if enough else f"needs at least {MIN_RATE_SAMPLE} applications",
    }


def _rates(paths: list[_Path], today: date) -> dict[str, Any]:
    # Response rate: only applications old enough to expect an answer, and not withdrawn
    # before one came.
    old = today - timedelta(days=RESPONSE_WINDOW_DAYS)
    answered = sum(p.answered for p in paths)
    silent = sum(not p.answered and p.app.status != "withdrawn" and p.sent_on <= old for p in paths)
    return {
        "response_rate": _rate(answered, answered + silent),
        "interview_rate": _rate(sum(p.interviewed for p in paths), len(paths)),
        "offer_rate": _rate(sum(p.offered for p in paths), len(paths)),
    }


def _by_source(paths: list[_Path], today: date) -> tuple[list[dict[str, Any]], int]:
    """Sources are the user's own words: "LinkedIn" and "linkedin " are one."""
    groups: dict[str, list[_Path]] = defaultdict(list)
    names: dict[str, Counter[str]] = defaultdict(Counter)
    for path in paths:
        name = " ".join((path.app.source or "").split())
        groups[name.casefold()].append(path)
        names[name.casefold()][name] += 1
    ranked = sorted(groups.items(), key=lambda g: (-len(g[1]), g[0]))
    shown = [
        {"name": names[key].most_common(1)[0][0] or None, "total": len(group)}
        | _rates(group, today)
        for key, group in ranked[:MAX_SOURCES]
    ]
    return shown, sum(len(group) for _, group in ranked[MAX_SOURCES:])


def _by_channel(paths: list[_Path], today: date) -> list[dict[str, Any]]:
    groups: dict[str | None, list[_Path]] = defaultdict(list)
    for path in paths:
        groups[path.app.submission_channel].append(path)
    ranked = sorted(groups.items(), key=lambda g: (-len(g[1]), g[0] or ""))
    return [{"name": k, "total": len(group)} | _rates(group, today) for k, group in ranked]


def _time_in_stage(paths: list[_Path], now: datetime, tz: ZoneInfo) -> list[dict[str, Any]]:
    result = []
    for stage in STAGES:
        stays = [(p, s) for p in paths for s in p.stays if s.stage == stage]
        done = [s.days for _, s in stays if s.days is not None]
        # Still there: the last stay of an application that is open and not set aside.
        waiting = [
            (now.astimezone(tz).date() - s.start.astimezone(tz).date()).days
            for p, s in stays
            if s is p.stays[-1] and s.start is not None and p.app.archived_at is None
        ]
        result.append(
            {
                "stage": stage,
                "median_days": (
                    round(median(done), 1) if len(done) >= MIN_DURATION_SAMPLE else None
                ),
                "measured": len(done),
                "there_now": sum(
                    1 for p, s in stays if s is p.stays[-1] and p.app.archived_at is None
                ),
                "longest_now_days": max(0, *waiting) if waiting else None,
            }
        )
    return result


def _follow_ups(paths: list[_Path], now: datetime) -> dict[str, Any]:
    old = now - timedelta(days=RESPONSE_WINDOW_DAYS)
    followed = [p for p in paths if p.followed_up_at is not None]
    answered = sum(p.answered for p in followed)
    silent = sum(
        not p.answered
        and p.app.status != "withdrawn"
        and p.followed_up_at is not None
        and p.followed_up_at <= old
        for p in followed
    )
    return {"applications": len(followed), "answered": _rate(answered, answered + silent)}


def _outstanding(session: Session, user_id: UUID, now: datetime) -> dict[str, int]:
    interviews = select(func.count()).where(
        ApplicationInterview.application_id == Application.id,
        ApplicationInterview.user_id == user_id,
        ApplicationInterview.status == "scheduled",
        ApplicationInterview.scheduled_at >= now,
        Application.archived_at.is_(None),
    )
    follow_ups = select(func.count()).where(
        Application.user_id == user_id,
        Application.next_follow_up_at < now + FOLLOW_UPS_AHEAD,
        Application.status.not_in(CLOSED_STATUSES),
        Application.archived_at.is_(None),
    )
    return {
        "upcoming_interviews": session.scalar(interviews) or 0,
        "outstanding_follow_ups": session.scalar(follow_ups) or 0,
    }


def analytics(
    session: Session,
    settings: Settings,
    user_id: UUID,
    now: datetime,
    start: date | None,
    end: date | None,
) -> dict[str, Any]:
    """Personal job-search metrics for applications sent in ``[start, end]``.
    One that was never sent has no date and is not counted; an archived one is."""
    tz = user_timezone(session, settings, user_id)
    today = now.astimezone(tz).date()
    conditions = [Application.user_id == user_id, Application.applied_on.is_not(None)]
    if start:
        conditions.append(Application.applied_on >= start)
    if end:
        conditions.append(Application.applied_on <= end)
    apps = session.scalars(select(Application).where(*conditions)).all()
    history: dict[UUID, list[ApplicationEvent]] = defaultdict(list)
    for row in session.scalars(
        select(ApplicationEvent)
        .where(
            ApplicationEvent.user_id == user_id,
            ApplicationEvent.application_id.in_(select(Application.id).where(*conditions)),
            ApplicationEvent.kind.in_(_KINDS),
        )
        .order_by(ApplicationEvent.seq)
    ):
        history[row.application_id].append(row)
    paths = [
        _path(a, a.applied_on, read(history[a.id]), tz) for a in apps if a.applied_on is not None
    ]
    weeks = Counter(p.sent_on - timedelta(days=p.sent_on.weekday()) for p in paths)
    waits = [
        (at.astimezone(tz).date() - p.sent_on).days
        for p in paths
        if (at := p.answered_at) is not None
    ]
    waits = [d for d in waits if d >= 0]
    sources, other_sources = _by_source(paths, today)
    return {
        "range": {"start": start, "end": end},
        "total": len(paths),
        "by_status": dict(Counter(p.app.status for p in paths)),
        "over_time": [
            {"week": week.isoformat(), "applications": n} for week, n in sorted(weeks.items())
        ],
        **_rates(paths, today),
        "average_days_to_response": (
            round(sum(waits) / len(waits), 1) if len(waits) >= MIN_DURATION_SAMPLE else None
        ),
        "responses_measured": len(waits),
        "time_in_stage": _time_in_stage(paths, now, tz),
        "by_source": sources,
        "other_sources": other_sources,
        "by_channel": _by_channel(paths, today),
        "follow_ups": _follow_ups(paths, now),
        **_outstanding(session, user_id, now),
        "definitions": DEFINITIONS,
    }


DEFINITIONS = {
    "applications": "Applications you marked as sent, including archived ones. Those "
    "still at Interested or Preparing are not counted.",
    "interview_rate": "Applications that reached the Interview or Offer stage, divided "
    "by all applications in the range.",
    "offer_rate": "Applications that ever got an offer, also if it was declined or ended "
    "later, divided by all applications in the range.",
    "response_rate": "Applications the employer answered (assessment, interview, offer "
    f"or rejection), divided by applications older than {RESPONSE_WINDOW_DAYS} days or "
    "already answered; withdrawn applications without an answer are excluded.",
    "average_days_to_response": "Mean days from the application date to the first "
    f"employer response; shown once at least {MIN_DURATION_SAMPLE} responses are recorded. "
    "Applications you added after the employer had answered are left out.",
    "time_in_stage": "Half of the finished stays were shorter than this, half longer. "
    f"Shown once {MIN_DURATION_SAMPLE} are recorded. Applications still in a stage are not in "
    "it, so waiting now can take longer.",
    "breakdown": "The same rates for each group. Groups differ in more than their name, so "
    "a higher rate is a hint, not proof that it works better.",
    "follow_ups": "Applications you followed up on before any answer, and how many were "
    f"answered later. Those followed up on less than {RESPONSE_WINDOW_DAYS} days ago count once "
    "they are answered. It does not show that the follow-up was the reason.",
    "minimum_sample": f"Rates need at least {MIN_RATE_SAMPLE} applications.",
}

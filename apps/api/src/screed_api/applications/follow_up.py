"""When to write to an employer again, why, and what to write.

The date comes from fixed rules over what is recorded, in this order: what the employer
said (through the user, or in the posting), what the user planned, and otherwise a general
interval after the last thing that happened. A date is never suggested before the
employer's own answer time is over, nor when they asked not to be contacted. Each
suggestion carries its reason and the facts it is based on, and says when it is only
general guidance.

Nothing is sent. A message is a text for the user to change and copy.
"""

from __future__ import annotations

import html
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api.applications import activity
from screed_api.applications.service import (
    RESPONSE_STATUSES,
    ApplicationError,
    event,
    is_over,
)
from screed_api.captures.extract import read_date
from screed_api.config import Settings
from screed_api.models import (
    Application,
    ApplicationContact,
    ApplicationEvent,
    ApplicationInterview,
    ApplicationOffer,
    CapturedVacancy,
    Job,
    UserNotificationSettings,
    UserProfile,
)
from screed_api.models.application import (
    CLOSED_STATUSES,
    UNSENT_STATUSES,
)
from screed_api.notifications import schedule

#: The local time of day a suggested follow-up is planned for.
MORNING = time(9)
#: A message this soon after an interview is a thank-you, not a question for news.
THANK_YOU_WITHIN = timedelta(days=2)
#: How far ahead the overview looks for suggestions.
SOON = timedelta(days=7)
MAX_QUOTE = 240

#: Entries that show the employer was in touch.
HEARD = (
    "meeting",
    "assessment_received",
    "offer_received",
    "interview_scheduled",
    "assessment_scheduled",
)


# --- what the posting says ----------------------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+|•|\u2022")
#: Someone else is meant: agencies are asked not to call, candidates are not.
_OTHERS = re.compile(r"\b(agenc|recruiter|recruitment|third[- ]part|vendor|sales|supplier)", re.I)
_NO_CONTACT = re.compile(
    r"\b(?:do not|don['’]t|please refrain from|kindly refrain from)\s+(?:follow(?:ing)?[ -]?up|"
    r"(?:contact|call|phone|e-?mail|chas)(?:ing|e)?\s+(?:us|the\s+(?:\w+\s+)?(?:team|manager|office|"
    r"company|department|employer)))\b"
    r"|\bno\s+(?:phone\s+calls|telephone\s+calls|calls|follow[ -]?ups?|follow[ -]up\s+(?:calls|e-?mails))\b",
    re.I,
)
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8, "ten": 10}
_ANSWER = (
    r"\b(?:contact|respond|reply|replied|get back|hear|heard|notif|inform|reach out|be in touch)"
    r"\w*\b"
)
_WITHIN = re.compile(
    rf"{_ANSWER}[^.\n]{{0,80}}?\bwithin\s+(?:the\s+next\s+)?(?P<n>\d{{1,2}}|{'|'.join(_NUMBERS)})"
    r"(?:\s*(?:-|–|to)\s*(?P<m>\d{1,2}))?\s*(?P<work>working|business)?\s*(?P<unit>day|week|month)s?\b",
    re.I,
)
_BY = re.compile(
    rf"{_ANSWER}[^.\n]{{0,40}}?\b(?:by|before|no later than)\s+(?P<when>[^.\n]+)", re.I
)


@dataclass(frozen=True)
class Posting:
    """The employer's own words about contact and answers, if the posting has any."""

    no_contact: str | None = None
    answer_by: date | None = None
    answer_days: int | None = None
    working_days: bool = False
    answer_quote: str | None = None


def _quote(sentence: str) -> str:
    text = " ".join(sentence.split())
    return text if len(text) <= MAX_QUOTE else text[: MAX_QUOTE - 1].rstrip() + "…"


def read_posting(text: str | None) -> Posting:
    """Only plain statements are read. What is not clear is left alone."""
    if not text:
        return Posting()
    plain = html.unescape(re.sub(r"<[^>]+>", "\n", text))
    no_contact: str | None = None
    found: dict[str, Any] = {}
    for sentence in _SENTENCE.split(plain):
        if not sentence.strip() or _OTHERS.search(sentence):
            continue
        if no_contact is None and _NO_CONTACT.search(sentence):
            no_contact = _quote(sentence)
        if found:
            continue
        if m := _WITHIN.search(sentence):
            raw = m["m"] or m["n"]
            number = int(raw) if raw.isdigit() else _NUMBERS[raw.lower()]
            unit = {"day": 1, "week": 7, "month": 30}[m["unit"].lower()]
            found = {
                "answer_days": number * unit,
                "working_days": bool(m["work"]) and unit == 1,
                "answer_quote": _quote(sentence),
            }
        elif (m := _BY.search(sentence)) and (day := read_date(m["when"])):
            found = {"answer_by": day, "answer_quote": _quote(sentence)}
    return Posting(no_contact=no_contact, **found)


def workday(day: date) -> date:
    """The day itself, or the Monday after a weekend."""
    return day + timedelta(days=max(0, 7 - day.weekday()) if day.weekday() > 4 else 0)


def _after(day: date, days: int, working: bool) -> date:
    if not working:
        return day + timedelta(days=days)
    while days:
        day += timedelta(days=1)
        days -= day.weekday() < 5
    return day


# --- what happened -----------------------------------------------------------------------------


@dataclass
class Sent:
    """A follow-up the user made, and the first sign of an answer after it."""

    event_id: UUID
    at: datetime
    channel: str | None
    note: str | None
    answer: activity.Entry | None = None


@dataclass
class Facts:
    """Everything the rules look at, for one application."""

    app: Application
    posting: Posting = field(default_factory=Posting)
    sent: list[Sent] = field(default_factory=list)
    #: The last time the user wrote, and the last time the employer did.
    wrote_at: datetime | None = None
    heard_at: datetime | None = None
    next_interview: ApplicationInterview | None = None
    last_interview: ApplicationInterview | None = None
    offer: ApplicationOffer | None = None
    dismissed: frozenset[str] = frozenset()


def _is_heard(entry: activity.Entry) -> bool:
    e = entry.event
    if e.kind == "status_changed":
        return e.to_status in RESPONSE_STATUSES
    if e.kind in ("email", "message", "call"):
        direction = (e.details or {}).get("direction")
        return direction == "received" or (e.kind == "call" and direction is None)
    return e.kind in HEARD


def _is_written(entry: activity.Entry) -> bool:
    e, details = entry.event, entry.event.details or {}
    return (e.kind == "follow_up_cleared" and details.get("outcome") == "sent") or (
        e.kind in ("email", "message", "call") and details.get("direction") == "sent"
    )


def _read_history(facts: Facts, events: Iterable[ApplicationEvent]) -> None:
    entries = [e for e in reversed(activity.read(events)) if not e.retracted]
    dismissed = set()
    for entry in entries:
        details = entry.event.details or {}
        if entry.event.kind == "follow_up_dismissed":
            dismissed.add(str(details.get("basis")))
        elif _is_heard(entry):
            facts.heard_at = entry.occurred_at
            for sent in facts.sent:
                if sent.answer is None:
                    sent.answer = entry
        elif _is_written(entry):
            facts.wrote_at = entry.occurred_at
            if entry.event.kind == "follow_up_cleared":
                facts.sent.append(
                    Sent(entry.event.id, entry.occurred_at, details.get("channel"), entry.note)
                )
    facts.dismissed = frozenset(dismissed)


def load(session: Session, apps: list[Application], now: datetime) -> dict[UUID, Facts]:
    """The facts for several applications of one user, in a fixed number of queries."""
    out = {app.id: Facts(app) for app in apps}
    if not out:
        return out
    ids = list(out)
    events: dict[UUID, list[ApplicationEvent]] = defaultdict(list)
    for row in session.scalars(
        select(ApplicationEvent)
        .where(ApplicationEvent.application_id.in_(ids))
        .order_by(ApplicationEvent.seq)
    ):
        events[row.application_id].append(row)
    for app_id, rows in events.items():
        _read_history(out[app_id], rows)
    for interview in session.scalars(
        select(ApplicationInterview)
        .where(
            ApplicationInterview.application_id.in_(ids),
            ApplicationInterview.status != "cancelled",
        )
        .order_by(ApplicationInterview.scheduled_at)
    ):
        facts = out[interview.application_id]
        if interview.status == "completed" or interview.scheduled_at <= now:
            facts.last_interview = interview
        elif facts.next_interview is None:
            facts.next_interview = interview
    for offer in session.scalars(
        select(ApplicationOffer).where(ApplicationOffer.application_id.in_(ids))
    ):
        out[offer.application_id].offer = offer
    captured = dict(
        session.execute(
            select(CapturedVacancy.application_id, CapturedVacancy.description).where(
                CapturedVacancy.application_id.in_(ids)
            )
        ).all()
    )
    jobs = dict(
        session.execute(
            select(Job.id, Job.description).where(Job.id.in_({a.job_id for a in apps if a.job_id}))
        ).all()
    )
    for facts in out.values():
        text = captured.get(facts.app.id) or jobs.get(facts.app.job_id)
        facts.posting = read_posting(text)
    return out


# --- the rules ---------------------------------------------------------------------------------


@dataclass
class Suggestion:
    rule: str
    #: The day, and the moment the reminder would be set for.
    on: date
    at: datetime
    due: bool
    reason: str
    #: General advice, because the employer gave no timeline.
    general: bool
    #: Changes when something new happens, so that a dismissal does not outlive its reason.
    basis: str
    evidence: list[dict[str, Any]]


@dataclass
class Plan:
    #: over, not_sent, blocked, planned, answer_offer, waiting, enough, dismissed, suggested
    state: str
    message: str
    suggestion: Suggestion | None = None
    warnings: list[str] = field(default_factory=list)


def _date(day: date) -> str:
    return f"{day.day} {day.strftime('%B %Y')}"


def _fact(label: str, source: str, quote: str | None = None) -> dict[str, Any]:
    return {"label": label, "source": source, "quote": quote}


def no_contact(facts: Facts) -> str | None:
    """Why the employer should not be contacted: the user's word goes before the posting."""
    if facts.app.no_follow_up is not None:
        return (
            "You recorded that they asked not to be contacted." if facts.app.no_follow_up else None
        )
    return "The posting asks applicants not to get in touch." if facts.posting.no_contact else None


def _window(facts: Facts, tz: Any) -> tuple[date, str, dict[str, Any]] | None:
    """The day the employer said they would answer by, unless they have been in touch or
    were written to since that day."""
    app, posting = facts.app, facts.posting
    latest = max((m for m in (facts.heard_at, facts.wrote_at) if m), default=None)
    since = latest.astimezone(tz).date() if latest else None
    if app.employer_reply_by is not None:
        day = app.employer_reply_by
        if since is None or since < day:
            fact = _fact(f"You recorded that they would answer by {_date(day)}", "you")
            return day, "employer_timeline", fact
        return None
    if facts.heard_at or app.applied_on is None or posting.answer_quote is None:
        return None
    if posting.answer_by is not None:
        day = posting.answer_by
        if day < app.applied_on:
            return None  # an old posting
    else:
        start = max(app.applied_on, app.deadline_on or app.applied_on)
        day = _after(start, posting.answer_days or 0, posting.working_days)
    if since is not None and since > day:
        return None
    fact = _fact(f"The posting gives an answer time, until {_date(day)}", "posting")
    return day, "posting_timeline", fact | {"quote": posting.answer_quote}


def _general(facts: Facts, settings: Settings, tz: Any) -> tuple[date, str, str, date, str] | None:
    """(day, rule, what happened, its day, advice) counted from the latest thing that happened."""
    app = facts.app
    contact = settings.follow_up_after_contact_days
    happened: list[tuple[datetime, int, str, str]] = []
    if app.applied_on is not None:
        moment = datetime.combine(app.applied_on, time(0), tzinfo=tz)
        days = settings.follow_up_after_application_days
        happened.append((moment, days, "after_application", "You applied on"))
    if facts.heard_at is not None:
        happened.append((facts.heard_at, contact, "after_reply", "They were last in touch on"))
    if facts.last_interview is not None:
        test = facts.last_interview.kind == "assessment"
        happened.append(
            (
                facts.last_interview.scheduled_at,
                contact,
                "after_assessment" if test else "after_interview",
                "Your assessment was on" if test else "Your last interview was on",
            )
        )
    if facts.wrote_at is not None:
        happened.append((facts.wrote_at, contact, "after_message", "You last wrote on"))
    if not happened:
        return None
    moment, days, rule, what = max(happened, key=lambda h: h[0])
    start = moment.astimezone(tz).date()
    day = start + timedelta(days=days)
    advice = f"a follow-up about {days} days later is common"
    if rule == "after_application" and app.deadline_on and app.deadline_on >= day:
        day = app.deadline_on + timedelta(days=1)
        advice = "applications are still open until the last day to apply"
    return day, rule, what, start, advice


def plan(facts: Facts, eff: schedule.EffectiveSettings, settings: Settings, now: datetime) -> Plan:
    app, tz = facts.app, eff.tz
    if is_over(app):
        return Plan("over", "This application is closed.")
    if app.status in UNSENT_STATUSES:
        return Plan("not_sent", "Follow-ups start once you have applied.")
    blocked, window = no_contact(facts), _window(facts, tz)
    if app.next_follow_up_at is not None:
        warnings = [blocked] if blocked else []
        planned = app.next_follow_up_at.astimezone(tz).date()
        if window and planned <= window[0]:
            warnings.append(
                f"This is before the day they said they would answer by ({_date(window[0])})."
            )
        return Plan("planned", "You planned a follow-up.", warnings=warnings)
    if blocked:
        return Plan("blocked", blocked)
    if facts.offer is not None and facts.offer.status == "open":
        by = facts.offer.respond_by
        return Plan(
            "answer_offer",
            f"They wait for your answer to the offer{f' until {_date(by)}' if by else ''}.",
        )
    if facts.next_interview is not None:
        when = facts.next_interview.scheduled_at.astimezone(tz).date()
        what = "assessment" if facts.next_interview.kind == "assessment" else "interview"
        return Plan("waiting", f"Your next {what} is on {_date(when)}. Follow up after it.")
    unanswered = 0
    for sent in reversed(facts.sent):
        if sent.answer is not None:
            break
        unanswered += 1
    if unanswered >= settings.follow_up_max_unanswered:
        return Plan(
            "enough",
            f"You have followed up {unanswered} times without an answer. Another message rarely "
            "helps; you can set a date yourself, or close the application.",
        )
    if window:
        day, rule, fact = window
        on = workday(day + timedelta(days=1))
        reason = f"They said they would answer by {_date(day)}. Write only after that."
        basis, evidence, general = f"{rule}:{day.isoformat()}", [fact], False
    else:
        found = _general(facts, settings, tz)
        if found is None:
            return Plan("waiting", "There is no date to count from yet.")
        day, rule, what, start, advice = found
        on, general = workday(day), True
        reason = f"{what} {_date(start)}, and they gave no answer time: {advice}."
        basis = f"{rule}:{start.isoformat()}"
        evidence = [_fact(f"{what} {_date(start)}", "history"), _fact(GUIDANCE, "guidance")]
    today = now.astimezone(tz).date()
    # The day is past: the next working morning is as soon as it can be planned.
    planned_day, at = max(on, today), None
    while at is None or at <= now:
        at = schedule.at_local(workday(planned_day), MORNING, tz)
        planned_day += timedelta(days=1)
    suggestion = Suggestion(rule, on, at, on <= today, reason, general, basis, evidence)
    if basis in facts.dismissed:
        return Plan("dismissed", "You dismissed the suggestion for this stage.", suggestion)
    return Plan("suggested", reason, suggestion)


GUIDANCE = (
    "General guidance, not this employer's rule. Surveys of hiring managers mostly name one to "
    "two weeks after applying, and about a week after an interview; some prefer no message at all"
)


# --- one application, and all of them ------------------------------------------------------------


def _settings(session: Session, settings: Settings, user_id: UUID) -> schedule.EffectiveSettings:
    return schedule.effective(session.get(UserNotificationSettings, user_id), settings)


def for_application(
    session: Session, settings: Settings, app: Application, now: datetime
) -> tuple[Plan, Facts]:
    facts = load(session, [app], now)[app.id]
    return plan(facts, _settings(session, settings, app.user_id), settings, now), facts


def suggestions(
    session: Session, settings: Settings, user_id: UUID, now: datetime, *, limit: int = 20
) -> list[tuple[Application, Suggestion]]:
    """Follow-ups to plan or make within a week, earliest first."""
    apps = list(
        session.scalars(
            select(Application)
            .where(
                Application.user_id == user_id,
                Application.archived_at.is_(None),
                Application.next_follow_up_at.is_(None),
                Application.status.not_in((*UNSENT_STATUSES, *CLOSED_STATUSES)),
            )
            .order_by(Application.updated_at.desc())
            .limit(200)
        )
    )
    eff = _settings(session, settings, user_id)
    until = (now + SOON).astimezone(eff.tz).date()
    found = []
    for facts in load(session, apps, now).values():
        result = plan(facts, eff, settings, now)
        if result.state == "suggested" and result.suggestion and result.suggestion.on <= until:
            found.append((facts.app, result.suggestion))
    return sorted(found, key=lambda f: (f[1].on, str(f[0].id)))[:limit]


def dismiss(
    session: Session,
    settings: Settings,
    app: Application,
    now: datetime,
    *,
    note: str | None = None,
    via: str = "web",
) -> None:
    """Put the current suggestion away. A new one comes when something new happens."""
    result, _ = for_application(session, settings, app, now)
    if result.state == "dismissed":
        return
    if result.state != "suggested" or result.suggestion is None:
        raise ApplicationError("There is no suggestion to dismiss", "no_suggestion")
    event(
        session,
        app,
        "follow_up_dismissed",
        now,
        actor=app.user_id,
        via=via,
        note=note,
        basis=result.suggestion.basis,
        rule=result.suggestion.rule,
        at=result.suggestion.at.isoformat(),
    )
    app.updated_at = now


# --- the message ---------------------------------------------------------------------------------

PURPOSES = ("application", "interview", "thank_you", "assessment", "again")
_KINDS = {
    "phone": "phone interview",
    "video": "video interview",
    "onsite": "interview",
    "technical": "technical interview",
    "assessment": "assessment",
}


def purpose_of(facts: Facts, now: datetime) -> str:
    last = facts.last_interview
    since = max((m for m in (facts.wrote_at, facts.heard_at) if m), default=None)
    if last is not None and (facts.wrote_at is None or facts.wrote_at < last.scheduled_at):
        if last.kind == "assessment":
            return "assessment"
        return "thank_you" if now - last.scheduled_at < THANK_YOU_WITHIN else "interview"
    if facts.sent and facts.sent[-1].answer is None and since == facts.wrote_at:
        return "again"
    return "application"


def compose(
    session: Session,
    settings: Settings,
    app: Application,
    now: datetime,
    *,
    purpose: str | None = None,
    contact_id: UUID | None = None,
) -> dict[str, Any]:
    """A message from recorded facts only. What is not recorded is left out, and
    ``missing`` says what would make it better."""
    _, facts = for_application(session, settings, app, now)
    tz = _settings(session, settings, app.user_id).tz
    people = activity.contacts(session, app.id)
    if contact_id is not None and all(c.id != contact_id for c in people):
        raise LookupError("contact not found")
    purpose = purpose or purpose_of(facts, now)
    contact = _addressee(people, contact_id, facts, purpose)
    profile = session.get(UserProfile, app.user_id)
    sender = profile.display_name if profile else None
    role, company, last = app.job_title, app.company_name, facts.last_interview
    based_on, missing = [f"{role} at {company}"], []

    if purpose in ("thank_you", "interview", "assessment"):
        if last is None or (last.kind == "assessment") != (purpose == "assessment"):
            raise ValueError("No past interview or assessment is recorded for this message")
        day = _date(last.scheduled_at.astimezone(tz).date())
        kind = _KINDS.get(last.kind, "interview")
        based_on.append(f"{kind} on {day}".capitalize())
        lead = {
            "thank_you": f"Thank you for your time in the {kind} on {day} for the {role} role.",
            "interview": f"Thank you again for the {kind} on {day} for the {role} role.",
            "assessment": f"I completed the assessment for the {role} role on {day}.",
        }[purpose]
        subject = {
            "thank_you": f"Thank you: {role} interview",
            "interview": f"{role} interview: next steps",
            "assessment": f"{role} assessment: next steps",
        }[purpose]
    else:
        if app.applied_on is None:
            raise ValueError("The application is not sent yet")
        day = _date(app.applied_on)
        based_on.append(f"Applied on {day}")
        reference = (
            f" (reference {app.confirmation_reference})" if app.confirmation_reference else ""
        )
        if reference:
            based_on.append(f"Reference {app.confirmation_reference}")
        lead = f"I applied for the {role} role at {company} on {day}{reference}."
        subject = f"{role}: my application of {day}"
        if purpose == "again" and facts.sent:
            wrote = _date(facts.sent[-1].at.astimezone(tz).date())
            lead += f" I also wrote on {wrote}."
            based_on.append(f"Followed up on {wrote}")

    today = now.astimezone(tz).date()
    window = _window(facts, tz)
    if window and window[0] < today:
        who = "You mentioned" if window[1] == "employer_timeline" else "The posting said"
        lead += f" {who} that I could expect an answer by {_date(window[0])}."
        based_on.append(window[2]["label"])
    ask = {
        "thank_you": "I am still interested in the role. If you need anything else from me, please "
        "let me know.",
        "interview": "I am still interested in the role. Could you tell me what the next steps "
        "are, and when I can expect to hear from you?",
        "assessment": "Could you tell me what the next steps are, and when I can expect to hear "
        "from you?",
        "application": "I am still interested in the role. Is there any news on my application, "
        "or anything else you need from me?",
        "again": "I am still interested in the role. If the position is filled, I would be glad "
        "to know that too.",
    }[purpose]
    if contact is None or not contact.name:
        missing.append("The name of the person you write to: add a contact")
    if not sender:
        missing.append("Your name: add it to your profile")
    greeting = f"Dear {contact.name}" if contact and contact.name else "Dear hiring team"
    body = "\n\n".join((f"{greeting},", lead, ask, f"Kind regards,\n{sender or '[your name]'}"))
    return {
        "purpose": purpose,
        "contact_id": contact.id if contact else None,
        "contact_name": contact.name if contact else None,
        "contact_email": contact.email if contact else None,
        "subject": subject[:200],
        "body": body,
        "based_on": based_on,
        "missing": missing,
    }


def _addressee(
    people: list[ApplicationContact], wanted: UUID | None, facts: Facts, purpose: str
) -> ApplicationContact | None:
    if wanted is not None:
        return next(c for c in people if c.id == wanted)
    if purpose != "application" and facts.last_interview is not None:
        met = next((c for c in people if c.id == facts.last_interview.contact_id), None)
        if met is not None:
            return met
    for role in ("recruiter", "hiring_manager", "interviewer"):
        found = next((c for c in people if c.role == role), None)
        if found is not None:
            return found
    return None


def save_draft(
    session: Session,
    app: Application,
    draft: dict[str, str] | None,
    now: datetime,
    *,
    via: str,
) -> None:
    """Keep the user's own text with the application, or throw it away."""
    before = app.follow_up_draft
    if draft is None:
        app.follow_up_draft = None
        if before is not None:
            app.updated_at = now
        return
    if before and (before["subject"], before["body"]) == (draft["subject"], draft["body"]):
        return
    app.follow_up_draft = draft | {"updated_at": now.astimezone(UTC).isoformat()}
    if before is None:  # each later save changes the same draft
        event(session, app, "follow_up_drafted", now, actor=app.user_id, via=via)
    app.updated_at = now

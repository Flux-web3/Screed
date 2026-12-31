"""Telegram message templates (HTML parse mode).

Every dynamic value is passed through ``html.escape``; only the fixed tags
``<b>``, ``<i>`` and ``<a href>`` are produced, with http(s) URLs only. Missing
values are omitted, never shown as if known. Messages are kept within
Telegram's 4096-character limit (``chunk`` splits on line boundaries).
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from screed_api import geo
from screed_api.catalogue.freshness import Availability
from screed_api.telegram.client import MAX_MESSAGE_LENGTH, text_length

TEMPLATE_VERSION = "tg-alert-1"
MAX_EXPLANATION_ITEMS = 2
#: Room kept for a consolidated message's heading and closing line.
DIGEST_FRAME = 160
#: Telegram also limits bold text and links per message. It does not publish the
#: number; 100 is the widely reported one, and beyond it links stop working.
MAX_ENTITIES = 100
#: Room for the heading and the two commands in the closing line.
FRAME_ENTITIES = 3
#: Upper bound for the raw HTML, link addresses included.
MAX_RAW_BYTES = 30_000
#: Visible text Telegram may turn into a link by itself: @name, #tag, $TAG,
#: /command and bare host names ("ASP.NET").
AUTO_LINK = re.compile(r"(?<!\w)[@#$/][A-Za-z]|\w\.[A-Za-z]{2}")

WORK_MODES = {"remote": "Remote", "hybrid": "Hybrid", "on_site": "On-site"}
#: The mark in a list and the sentence on the card of a job that is no longer offered.
NO_LONGER = {
    "closed": ("Closed", "This job is closed."),
    "aged_out": (
        "No longer active",
        "No longer active: it was first published more than 30 days ago.",
    ),
    "undated": ("No longer active", "No longer active: its publication date is not known."),
}
PERIODS = {"year": "year", "month": "month", "week": "week", "day": "day", "hour": "hour"}


@dataclass(frozen=True)
class JobCard:
    id: UUID
    title: str
    company: str | None = None
    location_text: str | None = None
    city: str | None = None
    country_code: str | None = None
    work_mode: str | None = None
    #: Who may apply to a remote job (``geo.summary``), when the source says.
    eligibility: str | None = None
    employment_type: str | None = None
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    published_at: datetime | None = None
    apply_url: str | None = None
    status: str = "open"
    #: ``catalogue.freshness``: whether the job is still offered.
    availability: Availability = "active"
    recruiting_since: datetime | None = None
    open_confirmed_at: datetime | None = None
    #: Required source credit (e.g. "Jobicy"), shown wherever the job is shown.
    source_credit: str | None = None
    #: Where the credit links, when the provider requires a link.
    source_credit_url: str | None = None


@dataclass(frozen=True)
class AlertItem:
    job: JobCard
    score: int
    category: str
    matched: tuple[str, ...] = ()
    kind: str = "new_match"
    #: For update alerts: labels of the material facts that changed.
    changes: tuple[str, ...] = ()


HEADINGS = {
    # The match is new, the job need not be: it can have been published days before
    # an import found it. The date is always stated.
    "new_match": "🎯 Job match",
    "job_reopened": "🔁 Reopened job",
    "job_updated": "✏️ Updated job",
    "saved_search": "🔎 Saved search",
}


@dataclass
class OutboundMessage:
    text: str
    reply_markup: dict[str, Any] | None = None
    #: Notification ids this message delivers (alerts and digests).
    notification_ids: list[UUID] = field(default_factory=list)


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def safe_url(url: str | None) -> str | None:
    if not url or len(url) > 2048:
        return None
    lowered = url.lower()
    if not (lowered.startswith("https://") or lowered.startswith("http://")):
        return None
    return url


def _amount(value: Decimal) -> str:
    whole = value.to_integral_value() if value == value.to_integral_value() else value
    return f"{whole:,}"


def salary_text(job: JobCard) -> str | None:
    if not job.salary_currency or (job.salary_min is None and job.salary_max is None):
        return None
    currency = job.salary_currency.upper()
    if (
        job.salary_min is not None
        and job.salary_max is not None
        and job.salary_min != job.salary_max
    ):
        amount = f"{_amount(job.salary_min)}–{_amount(job.salary_max)}"
    elif job.salary_min is not None:
        amount = (
            _amount(job.salary_min)
            if job.salary_max is not None
            else f"from {_amount(job.salary_min)}"
        )
    else:
        assert job.salary_max is not None
        amount = f"up to {_amount(job.salary_max)}"
    period = PERIODS.get(job.salary_period or "")
    return f"{currency} {amount}" + (f" / {period}" if period else "")


def credit_html(job: JobCard) -> str | None:
    """The required source credit as single-line Telegram HTML, linked."""
    if not job.source_credit:
        return None
    name = esc(job.source_credit)
    url = safe_url(job.source_credit_url)
    return f'via <a href="{esc(url)}">{name}</a>' if url else f"via {name}"


def location_text(job: JobCard) -> str | None:
    if job.location_text:
        return job.location_text
    parts = [p for p in (job.city, job.country_code) if p]
    return ", ".join(parts) or None


def _day(date: datetime) -> str:
    return date.strftime("%d %b %Y")


def _facts(job: JobCard) -> list[str]:
    lines = []
    if job.company:
        lines.append(f"🏢 {esc(job.company)}")
    place = location_text(job)
    arrangement = WORK_MODES.get(job.work_mode or "")
    if place or arrangement:
        lines.append("📍 " + " · ".join(esc(p) for p in (place, arrangement) if p))
    if job.eligibility:
        lines.append(f"🌍 {esc(job.eligibility)}")
    if job.employment_type:
        lines.append(f"🕒 {esc(job.employment_type.replace('_', '-').capitalize())}")
    salary = salary_text(job)
    if salary:
        lines.append(f"💰 {esc(salary)}")
    if job.published_at:
        lines.append(f"🗓 Published {_day(job.published_at)}")
    # What an employer said once is no statement about a job that is no longer offered.
    if job.recruiting_since and job.availability == "active":
        lines.append(f"🔁 Recruiting again since {_day(job.recruiting_since)}")
    if job.open_confirmed_at and job.availability == "active":
        lines.append(f"✅ Employer confirmed it is open on {_day(job.open_confirmed_at)}")
    credit = credit_html(job)
    if credit:
        lines.append(f"🔗 {credit}")
    return lines


def _title(job: JobCard) -> str:
    return esc(job.title)


def job_keyboard(job: JobCard, *, web_url: str | None, saved: bool = False) -> dict[str, Any]:
    rows: list[list[dict[str, Any]]] = []
    first: list[dict[str, Any]] = []
    apply = safe_url(job.apply_url) if job.availability == "active" else None
    if apply and web_url and web_url.startswith("https://"):
        # The job's page in the Mini App: documents, "Apply" and tracking are there (D-169).
        app = {"url": f"{web_url.rstrip('/')}/miniapp?start=job_{job.id}"}
        first.append({"text": "Apply", "web_app": app})
    elif apply:
        first.append({"text": "Apply", "url": apply})
    first.append({"text": "Why this match?", "callback_data": f"why:{job.id}"})
    rows.append(first)
    second = [{"text": "Saved ✓" if saved else "Save", "callback_data": f"save:{job.id}"}]
    if web_url:
        second.append({"text": "View on SCREED", "url": f"{web_url.rstrip('/')}/jobs/{job.id}"})
    rows.append(second)
    return {"inline_keyboard": rows}


#: Opens the alert settings panel in the chat (handled by the bot).
EDIT_ALERTS = {"text": "⚙️ Edit alerts", "callback_data": "alerts:open"}


def _with_edit(markup: dict[str, Any]) -> dict[str, Any]:
    return {"inline_keyboard": [*markup["inline_keyboard"], [EDIT_ALERTS]]}


def _digest_markup(web_url: str | None) -> dict[str, Any]:
    row: list[dict[str, Any]] = []
    if web_url and web_url.startswith("https://"):  # Telegram opens Mini Apps over HTTPS only
        app = {"url": f"{web_url.rstrip('/')}/miniapp?start=matches"}
        row.append({"text": "✨ All matches", "web_app": app})
    return {"inline_keyboard": [[*row, EDIT_ALERTS]]}


def render_alert(item: AlertItem, *, web_url: str | None) -> OutboundMessage:
    heading = HEADINGS.get(item.kind, HEADINGS["new_match"])
    score = "" if item.kind == "saved_search" else f" · {item.score}/100"
    lines = [f"<b>{heading}{score}</b>", "", f"<b>{_title(item.job)}</b>"]
    lines += _facts(item.job)
    if item.changes:
        lines += ["", "<b>Changed:</b> " + esc(", ".join(item.changes))]
    reasons = [esc(r) for r in item.matched[:MAX_EXPLANATION_ITEMS]]
    if reasons:
        lines += ["", "<i>Why: " + "; ".join(reasons) + "</i>"]
    text = "\n".join(lines)
    if text_length(text) > MAX_MESSAGE_LENGTH and reasons:
        text = "\n".join(lines[:-2])  # keep the job's facts; "Why this match?" has the rest
    return OutboundMessage(
        text=text, reply_markup=_with_edit(job_keyboard(item.job, web_url=web_url))
    )


def _digest_entry(index: int, item: AlertItem, web_url: str | None) -> str:
    job = item.job
    # "Only for candidates in EMEA" already says what the source's "EMEA" says.
    stated = job.eligibility not in (None, geo.UNSPECIFIED_SUMMARY)
    place = None if stated and not job.city else location_text(job)
    details = [p for p in (job.company, place, job.eligibility, salary_text(job)) if p]
    if job.published_at:  # an advert can be days older than the alert about it
        details.append(f"Published {_day(job.published_at)}")
    if job.recruiting_since:
        details.append(f"🔁 Recruiting again since {_day(job.recruiting_since)}")
    score = "" if item.kind == "saved_search" else f" · {item.score}/100"
    entry = f"\n{index}. <b>{_title(job)}</b>{score}"
    if item.kind == "job_updated":
        entry += " · ✏️ updated"
        if item.changes:
            entry += ": " + esc(", ".join(item.changes))
    elif item.kind == "job_reopened":
        entry += " · 🔁 reopened"
    elif item.kind == "saved_search":
        entry += " · 🔎 Saved search"
    facts = [esc(p) for p in details] + [c for c in (credit_html(job),) if c]
    if facts:
        entry += "\n" + " · ".join(facts)
    links = []
    apply = safe_url(job.apply_url)
    if apply and not web_url:  # otherwise through the job's page, which tracks it (D-169)
        links.append(f'<a href="{esc(apply)}">Apply</a>')
    if web_url:
        links.append(f'<a href="{esc(web_url.rstrip("/"))}/jobs/{job.id}">Details</a>')
    if links:
        entry += "\n" + " · ".join(links)
    return entry


def digest_parts(items: list[AlertItem], *, web_url: str | None) -> list[int]:
    """How many of ``items`` go in each consolidated message, in order: as many
    as Telegram accepts in one message, so that no job is ever cut off."""
    sizes: list[int] = []
    room = (0, 0, 0)
    for index, item in enumerate(items, start=1):
        entry = _digest_entry(index, item, web_url)
        visible = html.unescape(re.sub(r"<[^>]*>", "", entry))
        needs = (
            text_length(entry) + 1,
            entry.count("<b>") + entry.count("<a ") + len(AUTO_LINK.findall(visible)),
            len(entry.encode()) + 1,
        )
        if not sizes or any(need > left for need, left in zip(needs, room, strict=True)):
            sizes.append(0)
            room = (
                MAX_MESSAGE_LENGTH - DIGEST_FRAME,
                MAX_ENTITIES - FRAME_ENTITIES,
                MAX_RAW_BYTES,
            )
        sizes[-1] += 1
        room = (room[0] - needs[0], room[1] - needs[1], room[2] - needs[2])
    return sizes


def render_digest(
    items: list[AlertItem],
    *,
    frequency: str,
    web_url: str | None = None,
    first: int = 1,
    total: int | None = None,
) -> OutboundMessage:
    """Several alerts in one message (see ``digest_parts`` for how many fit).
    When they continue over several messages, ``first`` is the number of this
    message's first job and ``total`` the number of jobs in all of them. Nothing
    is cut here: a message that is too long is refused by the client, and its
    alerts are recorded as failed, never as sent."""
    label = {"weekly": "Weekly job digest · ", "daily": "Daily job digest · "}.get(frequency, "")
    count = total or len(items)
    if all(item.kind == "new_match" for item in items):
        noun = f"job match{'es' if count != 1 else ''}"
    else:
        noun = f"job alert{'s' if count != 1 else ''}"
    span = f" · {first}–{first + len(items) - 1}" if count > len(items) else ""
    lines = [f"<b>📬 {label}{count} {noun}{span}</b>"]
    lines += [_digest_entry(index, item, web_url) for index, item in enumerate(items, start=first)]
    lines.append("\nSend /recommendations for details or /alerts to change settings.")
    return OutboundMessage(text="\n".join(lines), reply_markup=_digest_markup(web_url))


def job_detail(
    job: JobCard, *, score: int | None = None, web_url: str | None = None, saved: bool = False
) -> OutboundMessage:
    lines = [f"<b>{_title(job)}</b>"] + _facts(job)
    if job.availability != "active":
        lines.append(f"⚠️ {NO_LONGER[job.availability][1]}")
    elif job.status != "open":
        lines.append(f"⚠️ Status: {esc(job.status.replace('_', ' '))}")
    if score is not None:
        lines.append(f"🎯 Match {score}/100")
    return OutboundMessage(
        text=_truncate("\n".join(lines)),
        reply_markup=job_keyboard(job, web_url=web_url, saved=saved),
    )


def explanation_text(job: JobCard, explanation: dict[str, Any]) -> str:
    credit = credit_html(job)
    lines = [
        f"<b>Why “{_title(job)}”?</b>",
        *([f"🔗 {credit}"] if credit else []),
        f"Score {esc(explanation.get('score'))}/100 · {esc(str(explanation.get('category', '')).replace('_', ' '))}",
    ]
    for label, key in (
        ("✅ Matched", "matched"),
        ("➗ Partly", "partially_matched"),
        ("❌ Not matched", "unmatched"),
        ("❔ Unknown", "missing_information"),
    ):
        values = explanation.get(key) or []
        if values:
            lines.append(f"\n<b>{label}</b>")
            lines += [f"• {esc(v)}" for v in values[:8]]
    failures = explanation.get("hard_constraints_failed") or []
    if failures:
        lines.append("\n<b>⛔ Requirements not met</b>")
        lines += [f"• {esc(f.get('message', ''))}" for f in failures[:5]]
    notes = explanation.get("notes") or []
    if notes:
        lines.append("")
        lines += [f"ℹ️ {esc(note)}" for note in notes[:3]]
    return _truncate("\n".join(lines))


def _truncate(text: str, limit: int = MAX_MESSAGE_LENGTH) -> str:
    if len(text) <= limit:
        return text
    # Cut on a line boundary so no HTML tag (all are single-line) is split.
    cut = text.rfind("\n", 0, limit - 2)
    return text[: cut if cut > 0 else limit - 2] + "\n…"


def chunk(text: str, limit: int = MAX_MESSAGE_LENGTH) -> list[str]:
    """Split plain or single-line-tag HTML text into messages within ``limit``,
    on line boundaries (a single over-long line is hard-split)."""
    parts: list[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if current:
                parts.append(current)
                current = ""
            parts.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            parts.append(current)
            current = line
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts

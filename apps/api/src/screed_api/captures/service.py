"""Captured vacancies: a draft the user reviews, then the private record beside their
application.

A capture belongs to one user. It never becomes a job in the catalogue and is never
matched, searched or shown to anyone else. Files are read and discarded; only their
text is kept.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from screed_api.applications import service as applications
from screed_api.applications.service import NewApplication
from screed_api.captures import extract
from screed_api.config import Settings
from screed_api.ingestion.normalization import canonicalize_url
from screed_api.models import Application, CapturedVacancy, Job, JobSource

DRAFT_DAYS = 7
MAX_DRAFTS = 20
#: Held by the application itself; the rest is held by the captured vacancy.
APPLICATION_FIELDS = (
    "job_title",
    "company_name",
    "location",
    "source",
    "application_url",
    "deadline_on",
)
VACANCY_FIELDS = (
    "description",
    "work_mode",
    "employment_type",
    "salary_text",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "responsibilities",
    "requirements",
    "preferred",
    "skills",
)
_LISTS = ("responsibilities", "requirements", "preferred", "skills")


def prune_drafts(session: Session, *, now: datetime) -> int:
    """Delete drafts nobody confirmed within a week."""
    return session.execute(
        delete(CapturedVacancy)
        .where(
            CapturedVacancy.application_id.is_(None),
            CapturedVacancy.created_at < now - timedelta(days=DRAFT_DAYS),
        )
        .execution_options(synchronize_session=False)
    ).rowcount


def draft(
    session: Session,
    user_id: UUID,
    now: datetime,
    *,
    method: str,
    url: str | None = None,
    text: str | None = None,
    via: str = "web",
) -> CapturedVacancy:
    """Read what the user gave and keep it for their review. Creates no application."""
    link = extract.check_link(url) if url else None
    body = extract.clean(text) if text else None
    if not link and not body:
        raise ValueError("Give a link or the text of the vacancy")
    old = select(CapturedVacancy.id).where(
        CapturedVacancy.user_id == user_id, CapturedVacancy.application_id.is_(None)
    )
    session.execute(
        delete(CapturedVacancy)
        .where(
            or_(
                CapturedVacancy.id.in_(
                    old.order_by(CapturedVacancy.created_at.desc()).offset(MAX_DRAFTS - 1)
                ),
                CapturedVacancy.id.in_(old)
                & (CapturedVacancy.created_at < now - timedelta(days=DRAFT_DAYS)),
            )
        )
        .execution_options(synchronize_session=False)
    )
    capture = CapturedVacancy(
        user_id=user_id,
        method=method,
        source_url=link,
        description=body,
        responsibilities=[],
        requirements=[],
        preferred=[],
        skills=[],
        proposals=extract.read(link, body),
        provenance={},
        extractor_version=extract.VERSION,
        via=via,
        created_at=now,
        updated_at=now,
    )
    session.add(capture)
    session.flush()
    return capture


def owned(
    session: Session, user_id: UUID, capture_id: UUID, *, lock: bool = False
) -> CapturedVacancy:
    statement = select(CapturedVacancy).where(
        CapturedVacancy.id == capture_id, CapturedVacancy.user_id == user_id
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    capture = session.scalar(statement)
    if capture is None:
        raise LookupError("capture not found")
    return capture


def for_application(session: Session, application_id: UUID) -> CapturedVacancy | None:
    return session.scalar(
        select(CapturedVacancy).where(CapturedVacancy.application_id == application_id)
    )


# --- matches ---------------------------------------------------------------------------------


def _links(capture: CapturedVacancy) -> set[str]:
    links = {capture.source_url, (capture.proposals.get("application_url") or {}).get("value")}
    out = set()
    for link in links - {None}:
        try:
            out.add(canonicalize_url(str(link)))
        except ValueError:
            continue
    return out


def _own_job_id(settings: Settings, link: str) -> UUID | None:
    """A link to a job's page on SCREED itself."""
    if not settings.public_web_url:
        return None
    here, there = urlsplit(settings.public_web_url), urlsplit(link)
    parts = [p for p in there.path.split("/") if p]
    if here.hostname != there.hostname or len(parts) != 2 or parts[0] != "jobs":
        return None
    try:
        return UUID(parts[1])
    except ValueError:
        return None


def matching_job(session: Session, settings: Settings, capture: CapturedVacancy) -> Job | None:
    """A job SCREED already lists under the same link. Offered to the user, never assumed."""
    links = _links(capture)
    if not links:
        return None
    own = [j for j in (_own_job_id(settings, link) for link in links) if j]
    sources = select(JobSource.job_id).where(JobSource.canonical_url.in_(links))
    job = session.scalar(
        select(Job)
        .where(or_(Job.id.in_(own), Job.canonical_url.in_(links), Job.id.in_(sources)))
        .order_by(Job.duplicate_of_job_id.is_not(None), Job.status == "closed", Job.id)
        .limit(1)
    )
    if job is not None and job.duplicate_of_job_id is not None:
        job = session.get(Job, job.duplicate_of_job_id) or job
    if job is not None and job.is_synthetic and not settings.fixture_sources_allowed:
        return None
    return job


def tracked(session: Session, capture: CapturedVacancy) -> list[Application]:
    """The user's applications that look like this vacancy: same link, or same company
    and title."""
    links = _links(capture)
    company, title = (
        (capture.proposals.get(n) or {}).get("value") for n in ("company_name", "job_title")
    )
    key = applications.dedupe_key(company, title) if company and title else None
    return [
        app
        for app in session.scalars(
            select(Application)
            .where(Application.user_id == capture.user_id)
            .order_by(Application.archived_at.is_not(None), Application.created_at.desc())
        )
        if (key and app.dedupe_key == key)
        or any(extract.same_link(app.application_url, link) for link in links)
    ][:5]


# --- saving ----------------------------------------------------------------------------------


def _plain(value: Any) -> Any:
    """A comparable, storable form: a date or an amount equals its text."""
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _same(name: str, one: Any, other: Any) -> bool:
    if name in ("salary_min", "salary_max") and one is not None and other is not None:
        return Decimal(str(one)) == Decimal(str(other))
    return _plain(one) == _plain(other)


def provenance(
    values: dict[str, Any], proposals: dict[str, Any], earlier: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Where each saved value comes from. Decided here from what the rules read, never
    taken from the request: a value the user changed is the user's, and says what it
    replaced. ``earlier`` keeps the origin of values that did not change."""
    out: dict[str, Any] = dict(earlier or {})
    for name, value in values.items():
        proposal = proposals.get(name)
        if value in (None, "", []):
            out.pop(name, None)
            if proposal:
                out[name] = {"origin": "user", "cleared": True}
        elif name == "description":
            out[name] = {"origin": "given"}
        elif proposal and _same(name, proposal["value"], value):
            out[name] = {
                "origin": "extracted",
                "confidence": proposal["confidence"],
                "rule": proposal["rule"],
                "excerpt": proposal.get("excerpt", ""),
                "by": extract.VERSION,
            }
        elif proposal:
            out[name] = {"origin": "user", "replaced": _plain(proposal["value"])}
        else:
            out[name] = {"origin": "user"}
    return out


def _set(capture: CapturedVacancy, values: dict[str, Any]) -> list[str]:
    changed = []
    for name in VACANCY_FIELDS:
        if name not in values:
            continue
        value = values[name] if values[name] is not None or name not in _LISTS else []
        if not _same(name, getattr(capture, name), value):
            setattr(capture, name, value)
            changed.append(name)
    return changed


def _check_pay(capture: CapturedVacancy) -> None:
    low, high = capture.salary_min, capture.salary_max
    if low is not None and high is not None and Decimal(low) > Decimal(high):
        raise ValueError("The lowest pay is higher than the highest")


def confirm(
    session: Session,
    settings: Settings,
    user_id: UUID,
    capture_id: UUID,
    values: dict[str, Any],
    data: NewApplication,
    now: datetime,
    *,
    job: Job | None = None,
    allow_similar: bool = False,
    via: str = "web",
) -> Application:
    """Turn a reviewed draft into an application. ``values`` is what the user confirmed;
    a field that is not in it was not shown to them, and stays a suggestion. Confirming twice (a double tap, two tabs) gives the same application."""
    capture = owned(session, user_id, capture_id, lock=True)
    if capture.application_id is not None:
        return applications.get_owned(session, user_id, capture.application_id)
    if job is None:
        for name in APPLICATION_FIELDS:
            setattr(data, name, values.get(name))
    elif values.get("deadline_on"):
        data.deadline_on = values["deadline_on"]
    app = applications.create(
        session,
        settings,
        user_id,
        data,
        now,
        job=job,
        allow_similar=allow_similar,
        via=via,
        captured=capture.method,
    )
    _set(capture, values)
    _check_pay(capture)
    known = (*APPLICATION_FIELDS, *VACANCY_FIELDS)
    capture.provenance = provenance(
        {name: values[name] for name in known if name in values}, capture.proposals
    )
    capture.application_id = app.id
    capture.confirmed_at = capture.updated_at = now
    session.flush()
    return app


def edit(
    session: Session,
    app: Application,
    values: dict[str, Any],
    now: datetime,
    *,
    via: str = "web",
) -> CapturedVacancy:
    """Change the vacancy kept with an application, or write one down by hand."""
    capture = for_application(session, app.id)
    if capture is None:
        capture = CapturedVacancy(
            user_id=app.user_id,
            application_id=app.id,
            method="manual",
            source_url=app.application_url,
            responsibilities=[],
            requirements=[],
            preferred=[],
            skills=[],
            proposals={},
            provenance={},
            via=via,
            created_at=now,
            confirmed_at=now,
            updated_at=now,
        )
        session.add(capture)
    changed = _set(capture, values)
    _check_pay(capture)
    if changed:
        capture.provenance = provenance(
            {name: getattr(capture, name) for name in changed},
            capture.proposals,
            capture.provenance,
        )
        capture.updated_at = app.updated_at = now
        applications.event(
            session, app, "vacancy_updated", now, actor=app.user_id, via=via, fields=changed
        )
    session.flush()
    return capture


def suggestions(capture: CapturedVacancy) -> dict[str, Any]:
    """What the rules read that the user has neither saved nor turned down."""
    return {
        name: proposal
        for name, proposal in capture.proposals.items()
        if name in VACANCY_FIELDS and name not in capture.provenance
    }


def requirements(session: Session, app: Application | None, now: datetime) -> dict[str, Any] | None:
    """What the captured vacancy asks for, in the shape preparation and documents use."""
    capture = for_application(session, app.id) if app is not None else None
    if capture is None or not any(getattr(capture, name) for name in _LISTS):
        return None
    return {
        "responsibilities": list(capture.responsibilities),
        "required": list(capture.requirements),
        "preferred": list(capture.preferred),
        "skills": list(capture.skills),
        "captured_at": now.isoformat(),
    }


def drafts(session: Session, user_id: UUID) -> Iterable[CapturedVacancy]:
    return session.scalars(
        select(CapturedVacancy)
        .where(CapturedVacancy.user_id == user_id, CapturedVacancy.application_id.is_(None))
        .order_by(CapturedVacancy.created_at.desc())
        .limit(MAX_DRAFTS)
    )

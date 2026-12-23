"""Career documents service. Every lookup includes the owner's id."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from screed_api.applications import service as applications
from screed_api.captures import service as captures
from screed_api.documents import builder, fit, render
from screed_api.models import (
    Application,
    ApplicationDocument,
    CareerDocument,
    Company,
    DocumentEvent,
    DocumentVersion,
    Job,
    ResumeDocument,
    User,
)
from screed_api.prep.service import _requirements

#: Two for each application, for up to 200 of them.
MAX_DOCUMENTS = 400
MAX_VERSIONS = 50


class DocumentError(Exception):
    def __init__(self, message: str, code: str, status: int = 422) -> None:
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


def audit(
    db: Session,
    user_id: UUID,
    action: str,
    entity: str,
    entity_id: UUID | None,
    now: datetime,
    via: str = "web",
    detail: str | None = None,
) -> None:
    db.add(
        DocumentEvent(
            user_id=user_id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            detail=detail,
            via=via,
            created_at=now,
        )
    )


def get_document(db: Session, user_id: UUID, document_id: UUID) -> CareerDocument | None:
    return db.scalar(
        select(CareerDocument).where(
            CareerDocument.id == document_id, CareerDocument.user_id == user_id
        )
    )


def list_documents(
    db: Session,
    user_id: UUID,
    *,
    kind: str | None = None,
    application_id: UUID | None = None,
    include_archived: bool = False,
) -> list[CareerDocument]:
    q = select(CareerDocument).where(CareerDocument.user_id == user_id)
    if kind:
        q = q.where(CareerDocument.kind == kind)
    if application_id:
        q = q.where(CareerDocument.application_id == application_id)
    if not include_archived:
        q = q.where(CareerDocument.status == "active")
    return list(db.scalars(q.order_by(CareerDocument.updated_at.desc())))


def versions(db: Session, document: CareerDocument) -> list[DocumentVersion]:
    return list(
        db.scalars(
            select(DocumentVersion)
            .where(
                DocumentVersion.document_id == document.id,
                DocumentVersion.user_id == document.user_id,
            )
            .order_by(DocumentVersion.number.desc())
        )
    )


def latest(db: Session, document: CareerDocument) -> DocumentVersion:
    return db.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.number.desc())
        .limit(1)
    ).one()


def first(db: Session, document: CareerDocument) -> DocumentVersion:
    return db.scalars(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.number)
        .limit(1)
    ).one()


def get_version(
    db: Session, user_id: UUID, document_id: UUID, version_id: UUID
) -> tuple[CareerDocument, DocumentVersion] | None:
    document = get_document(db, user_id, document_id)
    if document is None:
        return None
    version = db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == document.id,
            DocumentVersion.user_id == user_id,
        )
    )
    return (document, version) if version else None


def target(document: CareerDocument) -> builder.Target:
    return builder.Target.from_snapshot(
        document.job_title, document.company_name, document.requirements or {}
    )


def _latest_resume(db: Session, user_id: UUID) -> UUID | None:
    return db.scalar(
        select(ResumeDocument.id)
        .where(ResumeDocument.user_id == user_id, ResumeDocument.status == "reviewed")
        .order_by(ResumeDocument.created_at.desc())
        .limit(1)
    )


def _add_version(
    db: Session,
    document: CareerDocument,
    content: dict[str, Any],
    profile_version: int,
    now: datetime,
    *,
    origin: str,
    note: str | None = None,
) -> DocumentVersion:
    count = db.scalar(select(func.count()).where(DocumentVersion.document_id == document.id)) or 0
    if count >= MAX_VERSIONS:
        raise DocumentError(
            f"A document can keep up to {MAX_VERSIONS} versions. Start a new document from this one.",
            "version_limit",
        )
    number = (
        db.scalar(
            select(func.max(DocumentVersion.number)).where(
                DocumentVersion.document_id == document.id
            )
        )
        or 0
    ) + 1
    version = DocumentVersion(
        document_id=document.id,
        user_id=document.user_id,
        number=number,
        content=content,
        profile_version=profile_version,
        source_resume_id=_latest_resume(db, document.user_id),
        note=(note or None) and note.strip()[:300],
        origin=origin,
        created_at=now,
    )
    db.add(version)
    document.updated_at = now
    db.flush()
    return version


def create_document(
    db: Session,
    user_id: UUID,
    now: datetime,
    *,
    kind: str,
    job_id: UUID | None = None,
    application_id: UUID | None = None,
    based_on_id: UUID | None = None,
    title: str | None = None,
    via: str = "web",
) -> CareerDocument:
    if db.scalar(select(func.count()).where(CareerDocument.user_id == user_id)) >= MAX_DOCUMENTS:
        raise DocumentError(f"You can keep up to {MAX_DOCUMENTS} documents.", "document_limit")
    base: CareerDocument | None = None
    if based_on_id is not None:
        base = get_document(db, user_id, based_on_id)
        if base is None:
            raise DocumentError("Document not found", "not_found", 404)
        kind = base.kind
    app: Application | None = None
    if application_id is not None:
        try:
            app = applications.get_owned(db, user_id, application_id)
        except LookupError:
            raise DocumentError("Application not found", "not_found", 404) from None
        job_id = job_id or app.job_id
    job = db.get(Job, job_id) if job_id else None
    if job_id and job is None and app is None:
        raise DocumentError("Job not found", "not_found", 404)

    company = app.company_name if app else None
    if company is None and job is not None and job.company_id:
        row = db.get(Company, job.company_id)
        company = row.name if row else None
    job_title = (app.job_title if app else None) or (job.title if job else None)
    if job is None and app is None and base is not None:
        job_title, company = base.job_title, base.company_name
    captured = captures.requirements(db, app, now)
    if captured is not None:
        requirements = captured
    elif job is not None:
        requirements = _requirements(job, now)
    else:
        requirements = dict(base.requirements) if base else {}
    label = "Cover letter" if kind == "cover_letter" else "Resume"
    document = CareerDocument(
        user_id=user_id,
        kind=kind,
        title=(title or (f"{label} · {job_title}" if job_title else f"{label} (general)"))[:200],
        application_id=app.id if app else None,
        job_id=job.id if job else None,
        job_title=job_title[:300] if job_title else None,
        company_name=company,
        requirements=requirements,
        based_on_id=base.id if base else None,
        status="active",
        created_at=now,
        updated_at=now,
    )
    db.add(document)
    db.flush()
    profile = builder.load_profile(db, user_id)
    if base is not None:
        # Reuse: carry the user's approved wording over as the starting point.
        content = latest(db, base).content
        _add_version(db, document, content, profile.version, now, origin="edited", note="Copied")
    else:
        content = _generate(document, profile)
        _add_version(db, document, content, profile.version, now, origin="generated")
    audit(db, user_id, "create", "document", document.id, now, via, kind)
    db.flush()
    return document


def _generate(document: CareerDocument, profile: builder.Profile) -> dict[str, Any]:
    t = target(document)
    if document.kind == "cover_letter":
        return fit.fit(builder.build_cover_letter(profile, t))
    return fit.fit(builder.build_resume(profile, t))


def prepare_application(
    db: Session, user_id: UUID, application_id: UUID, now: datetime
) -> list[CareerDocument]:
    """A tailored resume and cover letter for an application, each made only
    if the application has none yet, so asking twice changes nothing."""
    try:
        applications.get_owned(db, user_id, application_id)
    except LookupError:
        raise DocumentError("Application not found", "not_found", 404) from None
    db.get(User, user_id, with_for_update=True)  # two taps at once make one pair
    have = {d.kind: d for d in list_documents(db, user_id, application_id=application_id)}
    for kind in ("resume", "cover_letter"):
        if kind not in have:
            have[kind] = create_document(db, user_id, now, kind=kind, application_id=application_id)
    return [have["resume"], have["cover_letter"]]


def fit_to_pages(db: Session, document: CareerDocument, now: datetime) -> DocumentVersion:
    """A new version of the latest one with lines hidden until it fits."""
    previous = latest(db, document)
    fitted = fit.fit(previous.content)
    if fitted is previous.content:
        return previous
    version = _add_version(
        db,
        document,
        fitted,
        previous.profile_version,
        now,
        origin="edited",
        note="Fitted to two pages",
    )
    audit(db, document.user_id, "fit", "version", version.id, now)
    return version


def check_length(content: dict[str, Any]) -> None:
    pages = render.page_count(content)
    if pages > render.MAX_PAGES:
        raise DocumentError(
            f"This version is {pages} pages long and the limit is {render.MAX_PAGES}. "
            "Hide some lines, or use “Fit to two pages”.",
            "too_long",
        )


def sends_in_last_hour(db: Session, user_id: UUID, now: datetime) -> int:
    return (
        db.scalar(
            select(func.count()).where(
                DocumentEvent.user_id == user_id,
                DocumentEvent.action == "send",
                DocumentEvent.created_at > now - timedelta(hours=1),
            )
        )
        or 0
    )


def regenerate(db: Session, document: CareerDocument, now: datetime) -> DocumentVersion:
    """A new version rebuilt from the current profile; earlier versions stay."""
    profile = builder.load_profile(db, document.user_id)
    version = _add_version(
        db, document, _generate(document, profile), profile.version, now, origin="generated"
    )
    audit(db, document.user_id, "regenerate", "document", document.id, now)
    return version


def save_version(
    db: Session,
    document: CareerDocument,
    submitted: dict[str, Any],
    note: str | None,
    now: datetime,
) -> DocumentVersion:
    previous = latest(db, document)
    content = builder.merge_content(previous.content, submitted)
    profile = builder.load_profile(db, document.user_id)
    version = _add_version(db, document, content, profile.version, now, origin="edited", note=note)
    audit(db, document.user_id, "save", "version", version.id, now)
    return version


def update_document(
    db: Session, document: CareerDocument, *, title: str | None, status: str | None, now: datetime
) -> None:
    if title is not None:
        if not title.strip():
            raise DocumentError("Title is required", "title_required")
        document.title = title.strip()[:200]
    if status is not None:
        document.status = status
    document.updated_at = now
    audit(db, document.user_id, "update", "document", document.id, now)


def submitted_ids(db: Session, user_id: UUID) -> set[UUID]:
    return set(
        db.scalars(
            select(ApplicationDocument.version_id).where(ApplicationDocument.user_id == user_id)
        )
    )


def delete_document(db: Session, document: CareerDocument, now: datetime) -> None:
    used = db.scalar(
        select(func.count())
        .select_from(ApplicationDocument)
        .join(DocumentVersion, DocumentVersion.id == ApplicationDocument.version_id)
        .where(DocumentVersion.document_id == document.id)
    )
    if used:
        raise DocumentError(
            "A version of this document is recorded as submitted with an application. "
            "Archive it instead, or clear the application's selection first.",
            "document_submitted",
            409,
        )
    audit(db, document.user_id, "delete", "document", document.id, now)
    db.delete(document)


# --- application association ----------------------------------------------------------


def application_selection(
    db: Session, user_id: UUID, application_id: UUID
) -> list[tuple[ApplicationDocument, DocumentVersion, CareerDocument]]:
    rows = db.execute(
        select(ApplicationDocument, DocumentVersion, CareerDocument)
        .join(DocumentVersion, DocumentVersion.id == ApplicationDocument.version_id)
        .join(CareerDocument, CareerDocument.id == DocumentVersion.document_id)
        .where(
            ApplicationDocument.user_id == user_id,
            ApplicationDocument.application_id == application_id,
        )
    ).all()
    return [tuple(r) for r in rows]  # type: ignore[misc]


def select_version(
    db: Session, user_id: UUID, application_id: UUID, kind: str, version_id: UUID, now: datetime
) -> ApplicationDocument:
    try:
        applications.get_owned(db, user_id, application_id)
    except LookupError:
        raise DocumentError("Application not found", "not_found", 404) from None
    found = db.execute(
        select(DocumentVersion, CareerDocument)
        .join(CareerDocument, CareerDocument.id == DocumentVersion.document_id)
        .where(DocumentVersion.id == version_id, DocumentVersion.user_id == user_id)
    ).first()
    if found is None:
        raise DocumentError("Version not found", "not_found", 404)
    version, document = found
    if document.kind != kind:
        raise DocumentError("That version is not a document of this kind.", "wrong_kind")
    row = db.scalar(
        select(ApplicationDocument).where(
            ApplicationDocument.application_id == application_id,
            ApplicationDocument.kind == kind,
        )
    )
    if row is None:
        row = ApplicationDocument(user_id=user_id, application_id=application_id, kind=kind)
        db.add(row)
    row.version_id = version.id
    row.profile_version = version.profile_version
    row.selected_at = now
    audit(db, user_id, "select", "application", application_id, now, detail=kind)
    db.flush()
    return row


def clear_selection(
    db: Session, user_id: UUID, application_id: UUID, kind: str, now: datetime
) -> bool:
    row = db.scalar(
        select(ApplicationDocument).where(
            ApplicationDocument.user_id == user_id,
            ApplicationDocument.application_id == application_id,
            ApplicationDocument.kind == kind,
        )
    )
    if row is None:
        return False
    db.delete(row)
    audit(db, user_id, "clear", "application", application_id, now, detail=kind)
    return True

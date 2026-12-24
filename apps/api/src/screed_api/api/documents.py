"""/v1/me/documents/*: tailored resumes, cover letters, their versions, the
job-to-resume comparison, PDF/DOCX downloads and the version submitted with
each application.

Private to the signed-in user: every record is looked up with its owner's id,
so another user's document or version answers 404. Content comes only from the
user's own profile and the job listing (deterministic rules, no AI). Audit
events never contain document text.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.api.telegram_webhook import telegram_client
from screed_api.applications import service as applications
from screed_api.documents import analysis, builder, render, service
from screed_api.models import CareerDocument, DocumentVersion
from screed_api.notifications.service import active_channel
from screed_api.telegram.client import BLOCKED, UNKNOWN_OUTCOME, TelegramError

logger = logging.getLogger(__name__)

#: PDFs one person can have sent to their chat in an hour.
MAX_SENDS_PER_HOUR = 20

router = APIRouter(prefix="/v1/me/documents", tags=["career documents"])

Kind = Literal["resume", "cover_letter"]


def _error(exc: service.DocumentError) -> JSONResponse:
    return JSONResponse({"detail": exc.message, "code": exc.code}, status_code=exc.status)


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, what)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- content shapes ------------------------------------------------------------------


class DocSource(BaseModel):
    kind: str
    id: str | None = None
    field: str | None = None


class DocLine(BaseModel):
    id: str
    text: str
    source: DocSource | None = None
    original: str | None = None
    included: bool = True
    placeholder: bool = False


class DocEntry(BaseModel):
    id: str
    heading: str | None = None
    meta: str | None = None
    source: DocSource | None = None
    included: bool = True
    lines: list[DocLine] = []


class DocSection(BaseModel):
    key: str
    title: str
    included: bool = True
    entries: list[DocEntry] = []


class DocHeader(BaseModel):
    name: str | None = None
    headline: str | None = None
    links: list[str] = []


class DocContent(BaseModel):
    kind: str
    header: DocHeader
    sections: list[DocSection]
    recipient: dict[str, Any] | None = None


class DocLineIn(_Strict):
    id: str | None = Field(default=None, max_length=40)
    text: str = Field(max_length=builder.MAX_LINE_CHARS)
    included: bool = True


class DocEntryIn(_Strict):
    id: str | None = Field(default=None, max_length=40)
    heading: str | None = Field(default=None, max_length=builder.MAX_HEADING_CHARS)
    meta: str | None = Field(default=None, max_length=builder.MAX_HEADING_CHARS)
    included: bool = True
    lines: list[DocLineIn] = Field(default=[], max_length=builder.MAX_LINES)


class DocSectionIn(_Strict):
    key: str = Field(max_length=40)
    title: str = Field(max_length=80)
    included: bool = True
    entries: list[DocEntryIn] = Field(default=[], max_length=builder.MAX_ENTRIES)


class DocHeaderIn(_Strict):
    name: str | None = Field(default=None, max_length=120)
    headline: str | None = Field(default=None, max_length=200)
    links: list[Annotated[str, Field(max_length=300)]] = Field(default=[], max_length=4)


class DocContentIn(_Strict):
    header: DocHeaderIn
    sections: list[DocSectionIn] = Field(max_length=builder.MAX_SECTIONS)


# --- other shapes ---------------------------------------------------------------------


class DocVersionSummary(BaseModel):
    id: UUID
    number: int
    origin: str
    note: str | None
    profile_version: int
    created_at: datetime
    submitted: bool


class CareerDocumentOut(BaseModel):
    id: UUID
    kind: Kind
    title: str
    status: str
    application_id: UUID | None
    job_id: UUID | None
    job_title: str | None
    company_name: str | None
    based_on_id: UUID | None
    latest_version: int
    latest_version_id: UUID
    created_at: datetime
    updated_at: datetime


class DocClaim(BaseModel):
    line_id: str
    section: str
    kind: str
    message: str


class DocSuggestion(BaseModel):
    code: str
    message: str
    section: str | None
    ref: str | None
    source: str


class DocComparison(BaseModel):
    edited: list[dict[str, Any]]
    added: list[dict[str, Any]]
    excluded: list[dict[str, Any]]
    removed: list[dict[str, Any]]
    hidden_sections: list[str]
    order: list[str]
    first_order: list[str]


class DocVersionOut(BaseModel):
    id: UUID
    number: int
    origin: str
    note: str | None
    profile_version: int
    created_at: datetime
    submitted: bool
    content: DocContent


class CareerDocumentDetailOut(CareerDocumentOut):
    #: Length of ``current`` as a PDF; it can be downloaded up to ``max_pages``.
    pages: int
    max_pages: int
    requirements: dict[str, Any]
    current: DocVersionOut
    versions: list[DocVersionSummary]
    claims: list[DocClaim]
    suggestions: list[DocSuggestion]
    comparison: DocComparison
    profile_version_now: int
    generator: str
    generator_note: str


class DocAnalysisOut(BaseModel):
    available: bool
    message: str | None
    skills: list[dict[str, Any]]
    requirements: list[dict[str, Any]]
    experience_to_strengthen: list[dict[str, Any]]
    sections_to_review: list[dict[str, Any]]
    counts: dict[str, int]
    note: str
    labels: dict[str, str]


class CareerDocumentIn(_Strict):
    kind: Kind = "resume"
    job_id: UUID | None = None
    application_id: UUID | None = None
    based_on_id: UUID | None = None
    title: str | None = Field(default=None, max_length=200)


class CareerDocumentUpdate(_Strict):
    title: str | None = Field(default=None, max_length=200)
    status: Literal["active", "archived"] | None = None


class DocVersionIn(_Strict):
    content: DocContentIn
    note: str | None = Field(default=None, max_length=300)


class ApplicationDocumentOut(BaseModel):
    kind: Kind
    document_id: UUID
    document_title: str
    version_id: UUID
    version_number: int
    profile_version: int
    selected_at: datetime


class ApplicationDocumentIn(_Strict):
    version_id: UUID


# --- helpers ----------------------------------------------------------------------------


def _doc_or_404(db: Any, user_id: UUID, document_id: UUID) -> CareerDocument:
    document = service.get_document(db, user_id, document_id)
    if document is None:
        raise _not_found("Document not found")
    return document


def _out(db: Any, document: CareerDocument) -> CareerDocumentOut:
    return CareerDocumentOut(
        id=document.id,
        kind=document.kind,  # type: ignore[arg-type]
        title=document.title,
        status=document.status,
        application_id=document.application_id,
        job_id=document.job_id,
        job_title=document.job_title,
        company_name=document.company_name,
        based_on_id=document.based_on_id,
        latest_version=(newest := service.latest(db, document)).number,
        latest_version_id=newest.id,
        created_at=document.created_at,
        updated_at=document.updated_at,
    )


def _version_out(version: DocumentVersion, submitted: set[UUID]) -> DocVersionOut:
    return DocVersionOut(
        id=version.id,
        number=version.number,
        origin=version.origin,
        note=version.note,
        profile_version=version.profile_version,
        created_at=version.created_at,
        submitted=version.id in submitted,
        content=DocContent.model_validate(version.content),
    )


def _detail(
    db: Any, document: CareerDocument, version: DocumentVersion | None = None
) -> CareerDocumentDetailOut:
    current = version or service.latest(db, document)
    profile = builder.load_profile(db, document.user_id)
    target = service.target(document)
    submitted = service.submitted_ids(db, document.user_id)
    return CareerDocumentDetailOut(
        **_out(db, document).model_dump(),
        pages=render.page_count(current.content),
        max_pages=render.MAX_PAGES,
        requirements=document.requirements or {},
        current=_version_out(current, submitted),
        versions=[
            DocVersionSummary(
                id=v.id,
                number=v.number,
                origin=v.origin,
                note=v.note,
                profile_version=v.profile_version,
                created_at=v.created_at,
                submitted=v.id in submitted,
            )
            for v in service.versions(db, document)
        ],
        claims=[DocClaim(**c) for c in builder.claims(current.content, profile.known_skill_keys)],
        suggestions=[
            DocSuggestion(**s) for s in builder.suggestions(current.content, profile, target)
        ],
        comparison=DocComparison(
            **builder.comparison(service.first(db, document).content, current.content)
        ),
        profile_version_now=profile.version,
        generator=builder.BUILDER_VERSION,
        generator_note=builder.GENERATOR_NOTE,
    )


# --- documents -------------------------------------------------------------------------


@router.get("", response_model=list[CareerDocumentOut], summary="Your resumes and cover letters")
def list_documents(
    principal: PrincipalDep,
    db: DbDep,
    kind: Kind | None = None,
    application_id: UUID | None = None,
    include_archived: bool = False,
) -> list[CareerDocumentOut]:
    rows = service.list_documents(
        db,
        principal.user_id,
        kind=kind,
        application_id=application_id,
        include_archived=include_archived,
    )
    return [_out(db, d) for d in rows]


@router.post(
    "",
    response_model=CareerDocumentDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a resume or cover letter from your profile (or copy one)",
)
def create_document(
    body: CareerDocumentIn, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    try:
        document = service.create_document(
            db,
            principal.user_id,
            now,
            kind=body.kind,
            job_id=body.job_id,
            application_id=body.application_id,
            based_on_id=body.based_on_id,
            title=body.title,
        )
    except service.DocumentError as exc:
        return _error(exc)
    commit(db, settings)
    return _detail(db, document)


@router.get(
    "/{document_id}",
    response_model=CareerDocumentDetailOut,
    summary="A document with its latest version, checks and suggestions",
)
def get_document(document_id: UUID, principal: PrincipalDep, db: DbDep) -> CareerDocumentDetailOut:
    return _detail(db, _doc_or_404(db, principal.user_id, document_id))


@router.patch("/{document_id}", response_model=CareerDocumentOut, summary="Rename or archive")
def update_document(
    document_id: UUID,
    body: CareerDocumentUpdate,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    document = _doc_or_404(db, principal.user_id, document_id)
    try:
        service.update_document(db, document, title=body.title, status=body.status, now=now)
    except service.DocumentError as exc:
        return _error(exc)
    commit(db, settings)
    return _out(db, document)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a document and all its versions",
)
def delete_document(
    document_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    document = _doc_or_404(db, principal.user_id, document_id)
    try:
        service.delete_document(db, document, now)
    except service.DocumentError as exc:
        return _error(exc)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{document_id}/versions",
    response_model=CareerDocumentDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Save your edits as a new version (earlier versions are kept)",
)
def save_version(
    document_id: UUID,
    body: DocVersionIn,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    document = _doc_or_404(db, principal.user_id, document_id)
    try:
        version = service.save_version(db, document, body.content.model_dump(), body.note, now)
    except service.DocumentError as exc:
        return _error(exc)
    commit(db, settings)
    return _detail(db, document, version)


@router.post(
    "/{document_id}/regenerate",
    response_model=CareerDocumentDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Rebuild from your current profile as a new version",
)
def regenerate(
    document_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    document = _doc_or_404(db, principal.user_id, document_id)
    try:
        version = service.regenerate(db, document, now)
    except service.DocumentError as exc:
        return _error(exc)
    commit(db, settings)
    return _detail(db, document, version)


@router.post(
    "/{document_id}/fit",
    response_model=CareerDocumentDetailOut,
    summary="Hide the least relevant lines until it fits in two pages",
)
def fit_document(
    document_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    document = _doc_or_404(db, principal.user_id, document_id)
    try:
        version = service.fit_to_pages(db, document, now)
    except service.DocumentError as exc:
        return _error(exc)
    commit(db, settings)
    return _detail(db, document, version)


@router.get(
    "/{document_id}/versions/{version_id}",
    response_model=CareerDocumentDetailOut,
    summary="An earlier version, read-only",
)
def get_version(
    document_id: UUID, version_id: UUID, principal: PrincipalDep, db: DbDep
) -> CareerDocumentDetailOut:
    found = service.get_version(db, principal.user_id, document_id, version_id)
    if found is None:
        raise _not_found("Version not found")
    return _detail(db, *found)


@router.get(
    "/{document_id}/analysis",
    response_model=DocAnalysisOut,
    summary="How the latest version covers the job's requirements",
)
def get_analysis(
    document_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    version_id: UUID | None = None,
) -> DocAnalysisOut:
    document = _doc_or_404(db, principal.user_id, document_id)
    version = service.latest(db, document)
    if version_id is not None:
        found = service.get_version(db, principal.user_id, document_id, version_id)
        if found is None:
            raise _not_found("Version not found")
        version = found[1]
    return DocAnalysisOut(
        **analysis.analyse(db, principal.user_id, service.target(document), version.content, now)
    )


@router.get(
    "/{document_id}/versions/{version_id}/export",
    summary="Download a version as PDF or DOCX",
    responses={
        200: {
            "content": {
                "application/pdf": {},
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {},
            }
        }
    },
)
def export_version(
    document_id: UUID,
    version_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    format: Annotated[Literal["pdf", "docx"], Query()] = "pdf",
) -> Response:
    found = service.get_version(db, principal.user_id, document_id, version_id)
    if found is None:
        raise _not_found("Version not found")
    document, version = found
    title = document.title
    try:
        service.check_length(version.content)
    except service.DocumentError as exc:
        return _error(exc)
    if format == "pdf":
        body = render.render_pdf(version.content, title)
        media = "application/pdf"
    else:
        body = render.render_docx(version.content, title)
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    name = render.filename(version.content, document.kind, document.job_title, format)
    service.audit(db, principal.user_id, "export", "version", version.id, now, detail=format)
    commit(db, settings)
    return Response(
        body,
        media_type=media,
        headers={
            "Content-Disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{quote(name)}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/{document_id}/versions/{version_id}/send",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Send a version as a PDF to your own Telegram chat",
)
def send_version(
    document_id: UUID,
    version_id: UUID,
    request: Request,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Response:
    """Only on request, only to the chat of the signed-in user. Files cannot be
    downloaded reliably inside Telegram's Mini App window."""
    found = service.get_version(db, principal.user_id, document_id, version_id)
    if found is None:
        raise _not_found("Version not found")
    document, version = found
    channel = active_channel(db, principal.user_id)
    client = telegram_client(request)
    try:
        service.check_length(version.content)
        if channel is None or client is None:
            raise service.DocumentError(
                "Start the SCREED bot in Telegram first, then try again.", "no_active_channel", 409
            )
        if service.sends_in_last_hour(db, principal.user_id, now) >= MAX_SENDS_PER_HOUR:
            raise service.DocumentError(
                "That is a lot of files for one hour. Try again later.", "too_many_sends", 429
            )
    except service.DocumentError as exc:
        return _error(exc)
    name = render.filename(version.content, document.kind, document.job_title, "pdf")
    body = render.render_pdf(version.content, document.title)
    chat_id = channel.address
    service.audit(db, principal.user_id, "send", "version", version.id, now, detail="telegram")
    commit(db, settings)  # nothing stays locked while Telegram answers
    try:
        client.send_document(chat_id, name, body)
    except TelegramError as error:
        logger.warning("document not sent", extra={"kind": error.kind, "status": error.status})
        message = {
            BLOCKED: "Telegram says the SCREED bot is blocked. Unblock it, then try again.",
            UNKNOWN_OUTCOME: "Telegram did not confirm the file. "
            "Look in the chat before you try again: it may have arrived.",
        }.get(error.kind, "Telegram did not accept the file. Please try again.")
        return _error(service.DocumentError(message, "telegram_failed", 502))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- application association ------------------------------------------------------------


@router.post(
    "/applications/{application_id}/prepare",
    response_model=list[CareerDocumentOut],
    summary="Make a tailored resume and cover letter for an application, to review",
)
def prepare_application(
    application_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    try:
        documents = service.prepare_application(db, principal.user_id, application_id, now)
    except service.DocumentError as exc:
        return _error(exc)
    commit(db, settings)
    return [_out(db, d) for d in documents]


def _selection(db: Any, user_id: UUID, application_id: UUID) -> list[ApplicationDocumentOut]:
    return [
        ApplicationDocumentOut(
            kind=row.kind,  # type: ignore[arg-type]
            document_id=document.id,
            document_title=document.title,
            version_id=version.id,
            version_number=version.number,
            profile_version=row.profile_version,
            selected_at=row.selected_at,
        )
        for row, version, document in service.application_selection(db, user_id, application_id)
    ]


@router.get(
    "/applications/{application_id}",
    response_model=list[ApplicationDocumentOut],
    summary="The document versions recorded as submitted with an application",
)
def application_documents(
    application_id: UUID, principal: PrincipalDep, db: DbDep
) -> list[ApplicationDocumentOut]:
    try:
        applications.get_owned(db, principal.user_id, application_id)
    except LookupError:
        raise _not_found("Application not found") from None
    return _selection(db, principal.user_id, application_id)


@router.put(
    "/applications/{application_id}/{kind}",
    response_model=list[ApplicationDocumentOut],
    summary="Record which version was submitted with an application",
)
def select_version(
    application_id: UUID,
    kind: Kind,
    body: ApplicationDocumentIn,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    try:
        service.select_version(db, principal.user_id, application_id, kind, body.version_id, now)
    except service.DocumentError as exc:
        return _error(exc)
    commit(db, settings)
    return _selection(db, principal.user_id, application_id)


@router.delete(
    "/applications/{application_id}/{kind}",
    response_model=list[ApplicationDocumentOut],
    summary="Clear the recorded version",
)
def clear_selection(
    application_id: UUID,
    kind: Kind,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> list[ApplicationDocumentOut]:
    try:
        applications.get_owned(db, principal.user_id, application_id)
    except LookupError:
        raise _not_found("Application not found") from None
    service.clear_selection(db, principal.user_id, application_id, kind, now)
    commit(db, settings)
    return _selection(db, principal.user_id, application_id)

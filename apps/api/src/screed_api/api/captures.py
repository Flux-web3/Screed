"""/v1/me/captures — a vacancy from elsewhere, read and reviewed before it is saved.

SCREED does not open the link or contact the site. A draft is the user's alone, creates
no job and no application, and is deleted after a week unless they confirm it.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator
from starlette.concurrency import run_in_threadpool

from screed_api.api.applications import (
    ApplicationDetail,
    Channel,
    ContactIn,
    Status,
    VacancyFields,
    _aware,
    conflict,
    detail,
)
from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit, throttle
from screed_api.applications.service import ApplicationError, NewApplication
from screed_api.captures import checks, service
from screed_api.captures.extract import MAX_TEXT_CHARS, LinkError
from screed_api.config import Settings
from screed_api.models import CapturedVacancy, Company
from screed_api.resume import documents

router = APIRouter(prefix="/v1/me/captures", tags=["captures"])

NO_TEXT = (
    "No text could be found in this file. It may be a scan: upload it as an image instead, "
    "or paste the text of the vacancy."
)


class CaptureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str | None = Field(default=None, max_length=2048)
    text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    #: "image": the text was read from a picture on the user's own device.
    method: Literal["url", "text", "image"] | None = None


class ProposalOut(BaseModel):
    value: Any
    confidence: float
    rule: str
    #: The words it was read from.
    excerpt: str = ""


class MatchedJob(BaseModel):
    id: UUID
    title: str
    company_name: str | None
    status: str


class TrackedApplication(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_title: str
    company_name: str
    status: str
    archived_at: datetime | None


class OriginOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    #: What kind of place the link leads to, told from its address alone.
    kind: Literal["employer_system", "community", "short_link", "form", "website"]
    name: str
    note: str | None


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    level: Literal["high", "caution", "info"]
    message: str
    #: The posting's own words, or the address.
    excerpt: str


class CaptureOut(BaseModel):
    id: UUID
    method: str
    source_url: str | None
    description: str | None
    proposals: dict[str, ProposalOut]
    #: Set once it was confirmed.
    application_id: UUID | None
    #: A job SCREED lists under the same link.
    matched_job: MatchedJob | None
    #: The user's own applications that look like the same vacancy.
    already_tracked: list[TrackedApplication]
    #: Where the link leads. None if no link was given.
    origin: OriginOut | None
    #: Wording to be careful about, the most serious first. An empty list does not mean
    #: that the vacancy is genuine.
    warnings: list[FindingOut]
    created_at: datetime


class CaptureConfirm(VacancyFields):
    """Everything as the user reviewed it. An empty field is saved as unknown."""

    company_name: str | None = Field(default=None, min_length=1, max_length=200)
    job_title: str | None = Field(default=None, min_length=1, max_length=300)
    application_url: HttpUrl | None = None
    location: str | None = Field(default=None, max_length=200)
    source: str | None = Field(default=None, max_length=100)
    deadline_on: date | None = None
    job_id: UUID | None = Field(
        default=None, description="Track the job SCREED lists under this link instead."
    )
    status: Status = "preparing"
    applied_on: date | None = None
    submission_channel: Channel | None = None
    confirmation_reference: str | None = Field(default=None, max_length=200)
    contacts: list[ContactIn] = Field(default_factory=list, max_length=10)
    notes: str | None = Field(default=None, max_length=20000)
    next_follow_up_at: datetime | None = None
    follow_up_note: str | None = Field(default=None, max_length=200)
    confirm_distinct: bool = False

    _tz = field_validator("next_follow_up_at")(_aware)


def _out(db: DbDep, settings: Settings, capture: CapturedVacancy) -> CaptureOut:
    open_ = capture.application_id is None
    job = service.matching_job(db, settings, capture) if open_ else None
    company = db.get(Company, job.company_id) if job and job.company_id else None
    origin = checks.origin(capture.source_url)
    return CaptureOut(
        id=capture.id,
        method=capture.method,
        source_url=capture.source_url,
        description=capture.description,
        proposals={name: ProposalOut(**p) for name, p in capture.proposals.items()},
        application_id=capture.application_id,
        matched_job=MatchedJob(
            id=job.id,
            title=job.title,
            company_name=company.name if company else None,
            status=job.status,
        )
        if job
        else None,
        already_tracked=[TrackedApplication.model_validate(a) for a in service.tracked(db, capture)]
        if open_
        else [],
        origin=OriginOut.model_validate(origin) if origin else None,
        warnings=[
            FindingOut.model_validate(f)
            for f in checks.findings(capture.source_url, capture.description)
        ],
        created_at=capture.created_at,
    )


def _owned(db: DbDep, user_id: UUID, capture_id: UUID) -> CapturedVacancy:
    try:
        return service.owned(db, user_id, capture_id)
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Capture not found") from None


def _limit(request: Request, settings: Settings, user_id: UUID) -> None:
    throttle(request, "capture", str(user_id), settings.captures_per_hour, 3600)


def _error(message: str, code: str, status_code: int) -> JSONResponse:
    return JSONResponse({"detail": message, "code": code}, status_code=status_code)


@router.post(
    "",
    response_model=CaptureOut,
    status_code=status.HTTP_201_CREATED,
    summary="Read a vacancy from a link or its text, for review",
)
def create_capture(
    body: CaptureIn,
    request: Request,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> Any:
    _limit(request, settings, principal.user_id)
    url = (body.url or "").strip() or None
    text = (body.text or "").strip() or None
    try:
        capture = service.draft(
            db,
            principal.user_id,
            now,
            method=body.method if body.method == "image" and text else "text" if text else "url",
            url=url,
            text=text,
            via=principal.via,
        )
    except LinkError as error:
        db.rollback()
        return _error(str(error), "invalid_link", 422)
    except ValueError as error:
        db.rollback()
        return _error(str(error), "empty", 422)
    commit(db, settings)
    return _out(db, settings, capture)


@router.post(
    "/file",
    response_model=CaptureOut,
    status_code=status.HTTP_201_CREATED,
    summary="Read a vacancy from a PDF or Word file (raw request body), for review",
    description="The file is read on the server and discarded; only its text is kept.",
    responses={413: {"description": "Too large"}},
)
async def create_capture_from_file(
    request: Request,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
    x_source_url: Annotated[str | None, Header(max_length=2048)] = None,
) -> Any:
    await run_in_threadpool(_limit, request, settings, principal.user_id)
    limit = settings.resume_max_bytes
    declared = request.headers.get("content-length")
    chunks: list[bytes] = []
    size = int(declared) if declared and declared.isdigit() else 0
    if size <= limit:
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                break
            chunks.append(chunk)
    if size > limit:
        return _error(documents.DocumentError.MESSAGES["too_large"], "too_large", 413)

    def read() -> Any:
        try:
            text = documents.extract(b"".join(chunks), max_bytes=limit).text
            capture = service.draft(
                db,
                principal.user_id,
                now,
                method="file",
                url=(x_source_url or "").strip() or None,
                text=text,
                via=principal.via,
            )
        except documents.DocumentError as error:
            db.rollback()
            message = NO_TEXT if error.code == "no_text" else str(error)
            return _error(message, error.code, 422)
        except LinkError as error:
            db.rollback()
            return _error(str(error), "invalid_link", 422)
        commit(db, settings)
        return _out(db, settings, capture)

    return await run_in_threadpool(read)


@router.get("", response_model=list[CaptureOut], summary="Captures waiting for review")
def list_captures(principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> list[CaptureOut]:
    return [_out(db, settings, c) for c in list(service.drafts(db, principal.user_id))]


@router.get("/{capture_id}", response_model=CaptureOut, summary="One capture")
def get_capture(
    capture_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep
) -> CaptureOut:
    return _out(db, settings, _owned(db, principal.user_id, capture_id))


@router.delete(
    "/{capture_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Discard a capture that was not confirmed",
)
def discard_capture(
    capture_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep
) -> Response:
    capture = _owned(db, principal.user_id, capture_id)
    if capture.application_id is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This vacancy is part of an application")
    db.delete(capture)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{capture_id}/confirm",
    response_model=ApplicationDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Save the reviewed vacancy as an application",
    responses={409: {"description": "Already tracked, or a similar application exists"}},
)
def confirm_capture(
    capture_id: UUID,
    body: CaptureConfirm,
    principal: PrincipalDep,
    db: DbDep,
    now: NowDep,
    settings: SettingsDep,
) -> ApplicationDetail:
    """The status is what the user reports. SCREED does not submit or verify anything."""
    # Everything, also what was left empty: the user has seen the whole form.
    values = body.model_dump()
    if body.application_url is not None:
        values["application_url"] = str(body.application_url)
    job_id = values.pop("job_id", None)
    confirm = values.pop("confirm_distinct", False)
    data = NewApplication(
        **{
            name: values.pop(name)
            for name in (
                "applied_on",
                "submission_channel",
                "confirmation_reference",
                "contacts",
                "notes",
                "next_follow_up_at",
                "follow_up_note",
            )
        },
        status=values.pop("status"),
    )
    try:
        job = None
        if job_id is not None:
            job = service.matching_job(db, settings, _owned(db, principal.user_id, capture_id))
            if job is None or job.id != job_id:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
        app = service.confirm(
            db,
            settings,
            principal.user_id,
            capture_id,
            values,
            data,
            now,
            job=job,
            allow_similar=confirm,
            via=principal.via,
        )
    except ApplicationError as error:
        db.rollback()
        return conflict(error)  # type: ignore[return-value]
    except LookupError:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Capture not found") from None
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from None
    commit(db, settings)
    return detail(db, settings, app, now)

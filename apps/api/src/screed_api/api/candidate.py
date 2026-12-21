"""/v1/me/profile/*, /v1/me/resumes, /v1/me/career-fit, /v1/me/skill-gaps.

The signed-in user's structured profile, resume import and review, and
career insights. Every record is looked up together with its owner's id, so
another user's record answers 404 (no existence oracle). Resume files are
parsed in-process and discarded; no document content is logged.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit, throttle
from screed_api.candidate import insights, records, resumes
from screed_api.models import Job, ResumeDocument, ResumeExtraction

router = APIRouter(prefix="/v1/me", tags=["candidate profile"])

Kind = Literal["experience", "education", "certifications", "projects", "languages"]


def _error(message: str, code: str, status_code: int, **extra: Any) -> JSONResponse:
    return JSONResponse({"detail": message, "code": code, **extra}, status_code=status_code)


def _not_found(what: str = "Not found") -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, what)


# --- output shapes -------------------------------------------------------------------


class RecordOut(BaseModel):
    """One profile record; fields depend on ``kind``."""

    id: UUID
    kind: str
    source: Literal["manual", "resume"]
    resume_id: UUID | None
    data: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class EvidenceOut(BaseModel):
    kind: str
    id: str
    label: str
    linked_by: Literal["user", "detected"]


class SkillOut(BaseModel):
    id: UUID
    name: str
    skill_key: str
    aliases: list[str]
    proficiency: str | None
    years_experience: float | None
    last_used_on: date | None
    source: Literal["manual", "resume"]
    verification: Literal["confirmed", "unconfirmed"]
    evidence: list[EvidenceOut]
    known_skill: bool
    updated_at: datetime


class ExtractionOut(BaseModel):
    id: UUID
    section: str
    payload: dict[str, Any]
    confidence: float
    rule: str
    source_excerpt: str | None
    decision: Literal["pending", "accepted", "rejected"]
    applied_record_id: UUID | None


class ResumeOut(BaseModel):
    id: UUID
    filename: str
    file_type: str
    size_bytes: int
    page_count: int | None
    status: Literal["parsed", "failed", "reviewed"]
    error_code: str | None
    error_message: str | None
    warnings: list[str]
    parser_version: str
    label: str | None
    created_at: datetime
    reviewed_at: datetime | None
    counts: dict[str, int]


class ResumeDetailOut(ResumeOut):
    items: list[ExtractionOut]


class OverviewOut(BaseModel):
    profile_version: int
    counts: dict[str, int]
    completeness: dict[str, Any]
    resumes_pending_review: int


def _record_out(kind: str, row: Any) -> RecordOut:
    schema = records.KINDS[kind][1]
    data = {name: getattr(row, name) for name in schema.model_fields}
    return RecordOut(
        id=row.id,
        kind=kind,
        source=row.source,
        resume_id=row.resume_id,
        data=data,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _skill_out(skill: Any, texts: list[Any]) -> SkillOut:
    from screed_api.intelligence import taxonomy

    return SkillOut(
        id=skill.id,
        name=skill.name,
        skill_key=skill.skill_key,
        aliases=list(skill.aliases or []),
        proficiency=skill.proficiency,
        years_experience=skill.years_experience,
        last_used_on=skill.last_used_on,
        source=skill.source,
        verification=skill.verification,
        evidence=[EvidenceOut(**e) for e in records.evidence_for(skill, texts)],
        known_skill=skill.skill_key in taxonomy.SKILLS,
        updated_at=skill.updated_at,
    )


def _resume_out(doc: ResumeDocument, counts: dict[str, int] | None) -> dict[str, Any]:
    from screed_api.resume.documents import DocumentError

    return {
        "id": doc.id,
        "filename": doc.filename,
        "file_type": doc.file_type,
        "size_bytes": doc.size_bytes,
        "page_count": doc.page_count,
        "status": doc.status,
        "error_code": doc.error_code,
        "error_message": DocumentError.MESSAGES.get(doc.error_code) if doc.error_code else None,
        "warnings": list(doc.warnings or []),
        "parser_version": doc.parser_version,
        "label": doc.label,
        "created_at": doc.created_at,
        "reviewed_at": doc.reviewed_at,
        "counts": counts or {"pending": 0, "accepted": 0, "rejected": 0},
    }


# --- overview and completeness ----------------------------------------------------------


@router.get("/profile/overview", response_model=OverviewOut, summary="Profile overview")
def overview(principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep) -> OverviewOut:
    records.adopt_legacy_skills(db, principal.user_id, now)
    profile = records.get_or_create_profile(db, principal.user_id)
    counts = {
        kind: len(records.list_records(db, principal.user_id, kind)) for kind in records.KINDS
    }
    counts["skills"] = len(records.list_skills(db, principal.user_id))
    pending = sum(
        1 for c in resumes.counts(db, principal.user_id).values() if c.get("pending", 0) > 0
    )
    result = OverviewOut(
        profile_version=profile.version,
        counts=counts,
        completeness=insights.completeness(db, principal.user_id),
        resumes_pending_review=pending,
    )
    commit(db, settings)
    return result


@router.get("/profile/completeness", summary="How complete the profile is, and why")
def get_completeness(principal: PrincipalDep, db: DbDep) -> dict[str, Any]:
    return insights.completeness(db, principal.user_id)


# --- skills (before /profile/{kind} so the literal path wins) ---------------------------


class MergeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keep_id: UUID
    merge_ids: list[UUID] = Field(min_length=1, max_length=20)


def _owned_skill(db: DbDep, user_id: UUID, skill_id: UUID) -> Any:
    from screed_api.models import CandidateSkill

    skill = db.get(CandidateSkill, skill_id)
    if skill is None or skill.user_id != user_id:
        raise _not_found("Skill not found")
    return skill


@router.get("/profile/skills", response_model=list[SkillOut], summary="Skills with evidence")
def list_skills(
    principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> list[SkillOut]:
    records.adopt_legacy_skills(db, principal.user_id, now)
    texts = records.record_texts(db, principal.user_id)
    out = [_skill_out(s, texts) for s in records.list_skills(db, principal.user_id)]
    commit(db, settings)
    return out


@router.post(
    "/profile/skills",
    response_model=SkillOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a skill (merges into an existing one with the same canonical name)",
)
def add_skill(
    body: records.SkillIn, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    try:
        skill, _ = records.add_skill(db, principal.user_id, body, now)
    except records.RecordError as exc:
        return _error(str(exc), exc.code, exc.status)
    commit(db, settings)
    return _skill_out(skill, records.record_texts(db, principal.user_id))


@router.post("/profile/skills/merge", response_model=SkillOut, summary="Merge duplicate skills")
def merge_skills(
    body: MergeIn, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> SkillOut:
    keep = _owned_skill(db, principal.user_id, body.keep_id)
    others = [_owned_skill(db, principal.user_id, i) for i in body.merge_ids if i != body.keep_id]
    records.merge_skills(db, keep, others, now)
    commit(db, settings)
    return _skill_out(keep, records.record_texts(db, principal.user_id))


@router.patch("/profile/skills/{skill_id}", response_model=SkillOut, summary="Update a skill")
def update_skill(
    skill_id: UUID,
    body: records.SkillUpdate,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    skill = _owned_skill(db, principal.user_id, skill_id)
    try:
        records.update_skill(db, skill, body, now)
    except records.RecordError as exc:
        return _error(str(exc), exc.code, exc.status)
    commit(db, settings)
    return _skill_out(skill, records.record_texts(db, principal.user_id))


@router.delete(
    "/profile/skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a skill"
)
def delete_skill(
    skill_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    records.delete_skill(db, _owned_skill(db, principal.user_id, skill_id), now)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- generic records -----------------------------------------------------------------------


@router.get("/profile/{kind}", response_model=list[RecordOut], summary="List profile records")
def list_records(kind: Kind, principal: PrincipalDep, db: DbDep) -> list[RecordOut]:
    return [_record_out(kind, row) for row in records.list_records(db, principal.user_id, kind)]


def _validate(kind: str, body: dict[str, Any]) -> Any:
    from pydantic import ValidationError

    try:
        return records.KINDS[kind][1].model_validate(body)
    except ValidationError as exc:
        raise HTTPException(
            422,
            [{k: v for k, v in e.items() if k in ("loc", "msg", "type")} for e in exc.errors()],
        ) from None


@router.post(
    "/profile/{kind}",
    response_model=RecordOut,
    status_code=status.HTTP_201_CREATED,
    summary="Add a profile record",
    description="Body: the record's fields (see ExperienceIn, EducationIn, CertificationIn, "
    "ProjectIn, LanguageIn).",
)
def create_record(
    kind: Kind,
    body: dict[str, Any],
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    data = _validate(kind, body)
    try:
        row = records.create_record(db, principal.user_id, kind, data, now)
    except records.RecordError as exc:
        return _error(str(exc), exc.code, exc.status)
    commit(db, settings)
    return _record_out(kind, row)


@router.put("/profile/{kind}/{record_id}", response_model=RecordOut, summary="Replace a record")
def update_record(
    kind: Kind,
    record_id: UUID,
    body: dict[str, Any],
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    row = records.get_record(db, principal.user_id, kind, record_id)
    if row is None:
        raise _not_found("Record not found")
    data = _validate(kind, body)
    try:
        records.update_record(db, row, kind, data, now)
    except records.RecordError as exc:
        return _error(str(exc), exc.code, exc.status)
    commit(db, settings)
    return _record_out(kind, row)


@router.delete(
    "/profile/{kind}/{record_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a record"
)
def delete_record(
    kind: Kind,
    record_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Response:
    row = records.get_record(db, principal.user_id, kind, record_id)
    if row is None:
        raise _not_found("Record not found")
    records.delete_record(db, row, kind, now)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- resumes --------------------------------------------------------------------------------


@router.get("/resumes", response_model=list[ResumeOut], summary="Imported resumes")
def list_resumes(principal: PrincipalDep, db: DbDep) -> list[dict[str, Any]]:
    counts = resumes.counts(db, principal.user_id)
    rows = db.scalars(
        select(ResumeDocument)
        .where(ResumeDocument.user_id == principal.user_id)
        .order_by(ResumeDocument.created_at.desc())
    )
    return [_resume_out(row, counts.get(row.id)) for row in rows]


def _import(
    db: Any, settings: Any, user_id: UUID, data: bytes, filename: str | None, now: datetime
) -> Any:
    try:
        document = resumes.import_resume(
            db, user_id, data, filename, now, max_bytes=settings.resume_max_bytes
        )
    except resumes.ResumeError as exc:
        db.rollback()
        return exc
    commit(db, settings)
    return document


@router.post(
    "/resumes",
    response_model=ResumeDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Import a resume (PDF or DOCX, raw request body)",
    description="Send the file's bytes as the request body (application/pdf or "
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document) and its "
    "name in X-Filename. The file is parsed on the server and discarded; extracted items "
    "wait for your review and nothing enters the profile until you accept it.",
    responses={409: {"description": "Duplicate"}, 413: {"description": "Too large"}},
)
async def import_resume(
    request: Request,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    x_filename: Annotated[str | None, Header(max_length=300)] = None,
) -> Any:
    await run_in_threadpool(
        throttle,
        request,
        "resume_upload",
        str(principal.user_id),
        settings.resume_uploads_per_hour,
        3600,
    )
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > settings.resume_max_bytes:
        return _error("The file is larger than the upload limit.", "too_large", 413)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > settings.resume_max_bytes:
            return _error("The file is larger than the upload limit.", "too_large", 413)
        chunks.append(chunk)
    data = b"".join(chunks)
    outcome = await run_in_threadpool(
        _import, db, settings, principal.user_id, data, x_filename, now
    )
    if isinstance(outcome, resumes.ResumeError):
        extra = {"existing_resume_id": str(outcome.existing_id)} if outcome.existing_id else {}
        return _error(str(outcome), outcome.code, outcome.status, **extra)
    return await run_in_threadpool(_detail, db, outcome)


def _detail(db: Any, document: ResumeDocument) -> dict[str, Any]:
    items = resumes.items(db, document.id)
    counts = {"pending": 0, "accepted": 0, "rejected": 0}
    for item in items:
        counts[item.decision] += 1
    return {
        **_resume_out(document, counts),
        "items": [
            ExtractionOut(
                id=i.id,
                section=i.section,
                payload=i.payload,
                confidence=i.confidence,
                rule=i.rule,
                source_excerpt=i.source_excerpt,
                decision=i.decision,
                applied_record_id=i.applied_record_id,
            )
            for i in items
        ],
    }


def _owned_resume(db: DbDep, user_id: UUID, resume_id: UUID) -> ResumeDocument:
    document = resumes.owned_resume(db, user_id, resume_id)
    if document is None:
        raise _not_found("Resume not found")
    return document


@router.get(
    "/resumes/{resume_id}", response_model=ResumeDetailOut, summary="A resume and its items"
)
def get_resume(resume_id: UUID, principal: PrincipalDep, db: DbDep) -> dict[str, Any]:
    return _detail(db, _owned_resume(db, principal.user_id, resume_id))


class ResumeLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str | None = Field(default=None, max_length=80)


@router.patch(
    "/resumes/{resume_id}", response_model=ResumeDetailOut, summary="Name a resume version"
)
def label_resume(
    resume_id: UUID, body: ResumeLabel, principal: PrincipalDep, db: DbDep, settings: SettingsDep
) -> dict[str, Any]:
    document = _owned_resume(db, principal.user_id, resume_id)
    document.label = (body.label or "").strip() or None
    commit(db, settings)
    return _detail(db, document)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accept", "reject"]
    #: Corrected values; keys as in the item's payload.
    edits: dict[str, Any] | None = None
    #: Skills only: false keeps the skill as unconfirmed.
    confirm: bool = True


@router.post(
    "/resumes/{resume_id}/items/{item_id}",
    response_model=ExtractionOut,
    summary="Accept (optionally edited) or reject an extracted item",
)
def decide_item(
    resume_id: UUID,
    item_id: UUID,
    body: Decision,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    _owned_resume(db, principal.user_id, resume_id)
    item = db.get(ResumeExtraction, item_id)
    if item is None or item.user_id != principal.user_id or item.resume_id != resume_id:
        raise _not_found("Item not found")
    try:
        resumes.decide(db, item, body.decision, now, edits=body.edits, confirm=body.confirm)
    except resumes.ResumeError as exc:
        db.rollback()
        return _error(str(exc), exc.code, exc.status)
    commit(db, settings)
    return ExtractionOut(
        id=item.id,
        section=item.section,
        payload=item.payload,
        confidence=item.confidence,
        rule=item.rule,
        source_excerpt=item.source_excerpt,
        decision=item.decision,
        applied_record_id=item.applied_record_id,
    )


@router.post(
    "/resumes/{resume_id}/finish",
    response_model=ResumeDetailOut,
    summary="Finish the review: discard every remaining extracted item",
)
def finish_review(
    resume_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    document = _owned_resume(db, principal.user_id, resume_id)
    resumes.finish(db, document, now)
    commit(db, settings)
    return _detail(db, document)


@router.delete(
    "/resumes/{resume_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an imported resume and its extracted items",
)
def delete_resume(
    resume_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    remove_records: Annotated[
        bool, Query(description="Also delete profile records accepted from this resume.")
    ] = False,
) -> Response:
    document = _owned_resume(db, principal.user_id, resume_id)
    resumes.delete_resume(db, document, now, remove_records=remove_records)
    commit(db, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- insights -------------------------------------------------------------------------------


def _visible_job(db: DbDep, settings: SettingsDep, job_id: UUID) -> Job:
    job = db.get(Job, job_id)
    if job is None or (job.is_synthetic and not settings.fixture_sources_allowed):
        raise _not_found("Job not found")
    return job


@router.get("/career-fit/jobs/{job_id}", summary="How your profile lines up with one job")
def career_fit(
    job_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    return insights.job_fit(db, principal.user_id, _visible_job(db, settings, job_id), now)


@router.get("/career-fit", summary="Skill evidence counts for several jobs (search results)")
def career_fit_counts(
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    job_ids: Annotated[list[UUID], Query(max_length=50)],
) -> dict[str, dict[str, int]]:
    conditions = [Job.id.in_(job_ids)]
    if not settings.fixture_sources_allowed:
        conditions.append(Job.is_synthetic.is_(False))
    jobs = list(db.scalars(select(Job).where(*conditions)))
    return insights.fit_counts(db, principal.user_id, jobs)


@router.get("/skill-gaps", summary="Skills in demand for your target roles, and your evidence")
def skill_gaps(
    principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> dict[str, Any]:
    return insights.skill_gaps(db, principal.user_id, settings, now)

"""/v1/me/prep/*: interview preparation plans, checklist, question bank, STAR
answer library and text-based practice sessions.

Private to the signed-in user: every record is looked up with its owner's id,
so another user's record answers 404. Questions and coaching notes come from
deterministic rules (labelled ``rules``); nothing is sent to an AI provider.
Audit events record field names only, never answer text.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from screed_api.api.deps import DbDep, NowDep, PrincipalDep, SettingsDep, commit
from screed_api.models import PrepPlan, PrepQuestion, StarAnswer
from screed_api.prep import coach, fit, questions, service

router = APIRouter(prefix="/v1/me/prep", tags=["interview preparation"])

Category = Literal["behavioural", "technical", "situational", "collaboration", "experience"]
SessionCategory = Literal[
    "mixed", "behavioural", "technical", "situational", "collaboration", "experience"
]
Priority = Literal["high", "normal", "low"]
NoteKind = Literal["research", "talking_point", "ask"]
Text = Annotated[str, Field(max_length=5000)]


def _error(exc: service.PrepError) -> JSONResponse:
    return JSONResponse({"detail": exc.message, "code": exc.code}, status_code=exc.status)


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, what)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- shapes --------------------------------------------------------------------------


class PrepProgress(BaseModel):
    tasks_done: int
    tasks_total: int
    questions: int
    answered: int
    practice_sessions: int


class PrepInterviewRef(BaseModel):
    id: UUID
    scheduled_at: datetime
    kind: str
    status: str


class PrepPlanOut(BaseModel):
    id: UUID
    title: str
    job_id: UUID | None
    application_id: UUID | None
    interview: PrepInterviewRef | None
    job_title: str
    company_name: str | None
    status: Literal["active", "archived"]
    profile_version: int | None
    resume_document_id: UUID | None
    progress: PrepProgress
    created_at: datetime
    updated_at: datetime


class PrepTaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    done: bool
    priority: Priority
    source: Literal["suggested", "user"]


class PrepEvidenceOut(BaseModel):
    kind: str
    label: str
    id: str | None = None


class PrepQuestionOut(BaseModel):
    id: UUID
    category: Category
    text: str
    competency: str
    rationale: str
    evidence: list[PrepEvidenceOut]
    source: Literal["rules", "user"]
    rule: str | None
    answer_id: UUID | None


class PrepNoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: NoteKind
    text: str
    #: For research: where it was found, and when. SCREED did not check it.
    source_name: str | None
    source_url: str | None
    found_on: date | None
    source: Literal["rules", "user"]
    evidence: list[PrepEvidenceOut]
    created_at: datetime
    updated_at: datetime


class PrepSuggestionOut(BaseModel):
    kind: NoteKind
    text: str
    #: What it was built from. Empty: general advice.
    evidence: list[PrepEvidenceOut]


class PrepListingOut(BaseModel):
    """Whether the job description behind the plan can still be relied on."""

    state: Literal["current", "missing", "changed", "closed", "old"]
    message: str
    checked_at: datetime


class PrepFitItem(BaseModel):
    text: str
    importance: Literal["listed", "required", "preferred"]
    group: Literal["skills", "experience", "qualifications", "other"]
    category: Literal["supported", "not_shown", "partial", "not_found", "undetermined"]
    detail: str | None
    evidence: list[dict[str, Any]]


class PrepFitDocument(BaseModel):
    id: UUID
    title: str
    version: int


class PrepFitOut(BaseModel):
    #: The resume version chosen for the application, if any.
    document: PrepFitDocument | None
    items: list[PrepFitItem]
    strengths: int
    gaps: int
    note: str


class PrepSkillLine(BaseModel):
    skill: str
    status: Literal["confirmed", "unconfirmed", "missing"]
    evidence: list[dict[str, Any]]


class PrepPlanDetailOut(PrepPlanOut):
    notes: str | None
    requirements: dict[str, Any]
    skills: list[PrepSkillLine]
    related_experience: list[dict[str, Any]]
    tasks: list[PrepTaskOut]
    questions: list[PrepQuestionOut]
    listing: PrepListingOut
    fit: PrepFitOut
    entries: list[PrepNoteOut]
    suggestions: list[PrepSuggestionOut]
    generator: str
    generator_note: str


class AnswerLinkIn(_Strict):
    kind: Literal["experience", "project", "skill"]
    id: UUID


class AnswerLinkOut(BaseModel):
    kind: str
    id: str
    label: str


class StarAnswerOut(BaseModel):
    id: UUID
    title: str
    situation: str | None
    task: str | None
    action: str | None
    result: str | None
    competencies: list[str]
    links: list[AnswerLinkOut]
    plan_id: UUID | None
    base_answer_id: UUID | None
    feedback: list[dict[str, Any]]
    created_at: datetime
    updated_at: datetime


class PracticeResponseOut(BaseModel):
    position: int
    question_id: UUID | None
    question_text: str
    category: str
    competency: str
    response: str | None
    self_scores: dict[str, int]
    feedback: list[dict[str, Any]]
    answered_at: datetime | None


class PracticeSessionOut(BaseModel):
    id: UUID
    plan_id: UUID | None
    title: str
    category: str
    status: Literal["in_progress", "completed"]
    created_at: datetime
    completed_at: datetime | None
    answered: int
    total: int


class PracticeSessionDetailOut(PracticeSessionOut):
    responses: list[PracticeResponseOut]
    summary: dict[str, Any]
    rubric: list[dict[str, Any]]


class PrepUpcomingOut(BaseModel):
    interview_id: UUID
    application_id: UUID
    job_title: str
    company_name: str
    scheduled_at: datetime
    kind: str
    plan_id: UUID | None
    progress: PrepProgress | None


class PrepOverviewOut(BaseModel):
    plans: list[PrepPlanOut]
    upcoming: list[PrepUpcomingOut]
    answers: int
    practice_sessions: int


# --- inputs --------------------------------------------------------------------------


class PrepPlanIn(_Strict):
    job_id: UUID | None = None
    application_id: UUID | None = None
    interview_id: UUID | None = None
    title: str | None = Field(default=None, max_length=200)


class PrepPlanUpdate(_Strict):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    notes: Text | None = None
    status: Literal["active", "archived"] | None = None
    interview_id: UUID | None = None


class PrepTaskIn(_Strict):
    label: str = Field(min_length=1, max_length=300)
    priority: Priority = "normal"


class PrepTaskUpdate(_Strict):
    label: str | None = Field(default=None, min_length=1, max_length=300)
    done: bool | None = None
    priority: Priority | None = None


class PrepNoteIn(_Strict):
    kind: NoteKind
    text: str = Field(min_length=1, max_length=2000)
    source_name: str | None = Field(default=None, max_length=200)
    source_url: HttpUrl | None = None
    found_on: date | None = Field(default=None, description="Today, if you leave it out.")


class PrepNoteUpdate(_Strict):
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    source_name: str | None = Field(default=None, max_length=200)
    source_url: HttpUrl | None = None
    found_on: date | None = None


class PrepQuestionIn(_Strict):
    category: Category
    text: str = Field(min_length=5, max_length=600)
    competency: str | None = Field(default=None, max_length=80)


class StarAnswerIn(_Strict):
    title: str = Field(min_length=1, max_length=200)
    situation: Text | None = None
    task: Text | None = None
    action: Text | None = None
    result: Text | None = None
    competencies: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=10
    )
    links: list[AnswerLinkIn] = Field(default_factory=list, max_length=20)
    plan_id: UUID | None = None


class StarAnswerUpdate(_Strict):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    situation: Text | None = None
    task: Text | None = None
    action: Text | None = None
    result: Text | None = None
    competencies: list[Annotated[str, Field(min_length=1, max_length=80)]] | None = Field(
        default=None, max_length=10
    )
    links: list[AnswerLinkIn] | None = Field(default=None, max_length=20)


class QuestionAnswerIn(_Strict):
    answer_id: UUID | None


class PracticeSessionIn(_Strict):
    plan_id: UUID | None = None
    category: SessionCategory = "mixed"
    count: int = Field(default=5, ge=1, le=service.MAX_SESSION_QUESTIONS)


class PracticeResponseIn(_Strict):
    response: Text | None = None
    self_scores: dict[str, int] | None = None

    @field_validator("self_scores")
    @classmethod
    def _check_scores(cls, value: dict[str, int] | None) -> dict[str, int] | None:
        if value is None:
            return value
        for key, score in value.items():
            if key not in coach.RUBRIC_KEYS:
                raise ValueError(f"unknown rubric criterion: {key}")
            if not 1 <= score <= 4:
                raise ValueError("scores go from 1 to 4")
        return value


# --- helpers -------------------------------------------------------------------------


def _plan_outs(db: Any, user_id: UUID, plans: list[PrepPlan]) -> list[PrepPlanOut]:
    prog = service.progress(db, [p.id for p in plans])
    interviews = service.interviews_for(
        db, user_id, [p.interview_id for p in plans if p.interview_id]
    )
    out = []
    for p in plans:
        iv = interviews.get(p.interview_id) if p.interview_id else None
        out.append(
            PrepPlanOut(
                id=p.id,
                title=p.title,
                job_id=p.job_id,
                application_id=p.application_id,
                interview=PrepInterviewRef(
                    id=iv.id, scheduled_at=iv.scheduled_at, kind=iv.kind, status=iv.status
                )
                if iv
                else None,
                job_title=p.job_title,
                company_name=p.company_name,
                status=p.status,  # type: ignore[arg-type]
                profile_version=p.profile_version,
                resume_document_id=p.resume_document_id,
                progress=PrepProgress(**prog[p.id]),
                created_at=p.created_at,
                updated_at=p.updated_at,
            )
        )
    return out


def _question_out(q: PrepQuestion) -> PrepQuestionOut:
    return PrepQuestionOut(
        id=q.id,
        category=q.category,  # type: ignore[arg-type]
        text=q.text,
        competency=q.competency,
        rationale=q.rationale,
        evidence=[
            PrepEvidenceOut(**{k: e.get(k) for k in ("kind", "label", "id") if k in e})
            for e in q.evidence or []
        ],
        source=q.source,  # type: ignore[arg-type]
        rule=q.rule,
        answer_id=q.answer_id,
    )


def _detail(db: Any, user_id: UUID, plan: PrepPlan, now: datetime) -> PrepPlanDetailOut:
    base = _plan_outs(db, user_id, [plan])[0]
    ctx = service.context(db, user_id, plan, now)
    related = [e for e in ctx.experience if e["id"] in set(ctx.related_experience_ids)]
    return PrepPlanDetailOut(
        **base.model_dump(),
        notes=plan.notes,
        requirements=plan.requirements or {},
        skills=[PrepSkillLine(**s) for s in ctx.skills],
        related_experience=[
            {"id": e["id"], "title": e["title"], "company": e["company"]} for e in related
        ],
        tasks=[PrepTaskOut.model_validate(t) for t in service.tasks(db, plan.id)],
        listing=PrepListingOut(**fit.listing_state(db, plan, now)),
        fit=PrepFitOut(**fit.compare(db, user_id, plan, now)),
        entries=[PrepNoteOut.model_validate(n) for n in service.notes(db, plan.id)],
        suggestions=[PrepSuggestionOut(**s) for s in service.suggestions(db, plan, ctx)],
        questions=[_question_out(q) for q in service.plan_questions(db, plan.id)],
        generator=questions.RULES_VERSION,
        generator_note=(
            "Questions are built by fixed rules from this listing and your own profile, not by AI."
            " Each one shows why it was chosen and what it is based on."
        ),
    )


def _answer_out(db: Any, a: StarAnswer) -> StarAnswerOut:
    return StarAnswerOut(
        id=a.id,
        title=a.title,
        situation=a.situation,
        task=a.task,
        action=a.action,
        result=a.result,
        competencies=list(a.competencies or []),
        links=[AnswerLinkOut(**link) for link in a.links or []],
        plan_id=a.plan_id,
        base_answer_id=a.base_answer_id,
        feedback=service.answer_feedback(db, a),
        created_at=a.created_at,
        updated_at=a.updated_at,
    )


def _session_out(s: Any, rows: list[Any]) -> PracticeSessionOut:
    answered = sum(1 for r in rows if r.response and r.response.strip())
    return PracticeSessionOut(
        id=s.id,
        plan_id=s.plan_id,
        title=s.title,
        category=s.category,
        status=s.status,
        created_at=s.created_at,
        completed_at=s.completed_at,
        answered=answered,
        total=len(rows),
    )


def _session_detail(s: Any, rows: list[Any]) -> PracticeSessionDetailOut:
    return PracticeSessionDetailOut(
        **_session_out(s, rows).model_dump(),
        responses=[
            PracticeResponseOut(
                position=r.position,
                question_id=r.question_id,
                question_text=r.question_text,
                category=r.category,
                competency=r.competency,
                response=r.response,
                self_scores=dict(r.self_scores or {}),
                feedback=list(r.feedback or []),
                answered_at=r.answered_at,
            )
            for r in rows
        ],
        summary=service.summary(rows),
        rubric=coach.RUBRIC,
    )


def _plan_or_404(db: Any, user_id: UUID, plan_id: UUID) -> PrepPlan:
    plan = service.get_plan(db, user_id, plan_id)
    if plan is None:
        raise _not_found("Plan not found")
    return plan


# --- overview and plans --------------------------------------------------------------


@router.get("", response_model=PrepOverviewOut, summary="Plans, upcoming interviews and counts")
def overview(principal: PrincipalDep, db: DbDep, now: NowDep) -> PrepOverviewOut:
    from sqlalchemy import func, select

    from screed_api.models import PracticeSession

    uid = principal.user_id
    return PrepOverviewOut(
        plans=_plan_outs(db, uid, service.list_plans(db, uid)),
        upcoming=[PrepUpcomingOut(**u) for u in service.upcoming(db, uid, now)],
        answers=db.scalar(select(func.count()).where(StarAnswer.user_id == uid)) or 0,
        practice_sessions=db.scalar(select(func.count()).where(PracticeSession.user_id == uid))
        or 0,
    )


@router.get("/rubric", summary="The practice self-assessment rubric")
def rubric() -> list[dict[str, Any]]:
    return coach.RUBRIC


@router.get("/plans", response_model=list[PrepPlanOut], summary="Preparation plans")
def list_plans(
    principal: PrincipalDep,
    db: DbDep,
    application_id: UUID | None = None,
    include_archived: bool = False,
) -> list[PrepPlanOut]:
    plans = service.list_plans(
        db, principal.user_id, include_archived or application_id is not None
    )
    if application_id is not None:
        plans = [p for p in plans if p.application_id == application_id]
    return _plan_outs(db, principal.user_id, plans)


@router.post(
    "/plans", response_model=PrepPlanDetailOut, status_code=201, summary="Start a preparation plan"
)
def create_plan(
    body: PrepPlanIn, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    try:
        plan = service.create_plan(
            db,
            principal.user_id,
            now,
            job_id=body.job_id,
            application_id=body.application_id,
            interview_id=body.interview_id,
            title=body.title,
        )
    except service.PrepError as exc:
        return _error(exc)
    commit(db, settings)
    return _detail(db, principal.user_id, plan, now)


@router.get(
    "/plans/{plan_id}",
    response_model=PrepPlanDetailOut,
    summary="A plan with its checklist and questions",
)
def get_plan(plan_id: UUID, principal: PrincipalDep, db: DbDep, now: NowDep) -> PrepPlanDetailOut:
    return _detail(db, principal.user_id, _plan_or_404(db, principal.user_id, plan_id), now)


@router.patch(
    "/plans/{plan_id}",
    response_model=PrepPlanDetailOut,
    summary="Rename, add notes, archive or link an interview",
)
def update_plan(
    plan_id: UUID,
    body: PrepPlanUpdate,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    plan = _plan_or_404(db, principal.user_id, plan_id)
    try:
        service.update_plan(db, plan, body.model_dump(exclude_unset=True), now)
    except service.PrepError as exc:
        return _error(exc)
    commit(db, settings)
    return _detail(db, principal.user_id, plan, now)


@router.post(
    "/plans/{plan_id}/refresh",
    response_model=PrepPlanDetailOut,
    summary="Rebuild suggested questions from the listing and your profile as they are now",
)
def refresh_plan(
    plan_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> PrepPlanDetailOut:
    plan = _plan_or_404(db, principal.user_id, plan_id)
    service.refresh_questions(db, plan, now)
    commit(db, settings)
    return _detail(db, principal.user_id, plan, now)


@router.post(
    "/plans/{plan_id}/confirm-listing",
    response_model=PrepPlanDetailOut,
    summary="Say that the saved job description is still right",
)
def confirm_listing(
    plan_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> PrepPlanDetailOut:
    plan = _plan_or_404(db, principal.user_id, plan_id)
    fit.confirm_listing(db, plan, now)
    service.audit(db, principal.user_id, "update", "plan", plan.id, ["requirements"], now)
    commit(db, settings)
    return _detail(db, principal.user_id, plan, now)


@router.delete("/plans/{plan_id}", status_code=204, summary="Delete a plan")
def delete_plan(
    plan_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    service.delete_plan(db, _plan_or_404(db, principal.user_id, plan_id), now)
    commit(db, settings)
    return Response(status_code=204)


# --- checklist -----------------------------------------------------------------------


@router.post(
    "/plans/{plan_id}/tasks",
    response_model=PrepTaskOut,
    status_code=201,
    summary="Add a checklist task",
)
def add_task(
    plan_id: UUID,
    body: PrepTaskIn,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    plan = _plan_or_404(db, principal.user_id, plan_id)
    try:
        task = service.add_task(db, plan, body.label, now, body.priority)
    except service.PrepError as exc:
        return _error(exc)
    commit(db, settings)
    return PrepTaskOut.model_validate(task)


@router.patch(
    "/plans/{plan_id}/tasks/{task_id}",
    response_model=PrepTaskOut,
    summary="Tick, untick or rename a task",
)
def update_task(
    plan_id: UUID,
    task_id: UUID,
    body: PrepTaskUpdate,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> PrepTaskOut:
    plan = _plan_or_404(db, principal.user_id, plan_id)
    task = service.get_task(db, principal.user_id, plan_id, task_id)
    if task is None:
        raise _not_found("Task not found")
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    for key, value in changes.items():
        setattr(task, key, value)
    task.updated_at = plan.updated_at = now
    service.audit(db, principal.user_id, "update", "task", task.id, list(changes), now)
    commit(db, settings)
    return PrepTaskOut.model_validate(task)


@router.delete("/plans/{plan_id}/tasks/{task_id}", status_code=204, summary="Remove a task")
def delete_task(
    plan_id: UUID,
    task_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Response:
    _plan_or_404(db, principal.user_id, plan_id)
    task = service.get_task(db, principal.user_id, plan_id, task_id)
    if task is None:
        raise _not_found("Task not found")
    service.audit(db, principal.user_id, "delete", "task", task.id, [], now)
    db.delete(task)
    commit(db, settings)
    return Response(status_code=204)


# --- research, talking points and questions to ask -------------------------------------


def _note_values(body: BaseModel) -> dict[str, Any]:
    values = body.model_dump(exclude_unset=True)
    if values.get("source_url") is not None:
        values["source_url"] = str(values["source_url"])[:2048]
    return values


@router.post(
    "/plans/{plan_id}/notes",
    response_model=PrepNoteOut,
    status_code=201,
    summary="Keep research (with its source), a talking point or a question to ask",
)
def add_note(
    plan_id: UUID,
    body: PrepNoteIn,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    plan = _plan_or_404(db, principal.user_id, plan_id)
    try:
        note = service.add_note(db, plan, _note_values(body), now)
    except service.PrepError as exc:
        db.rollback()
        return _error(exc)
    commit(db, settings)
    return PrepNoteOut.model_validate(note)


@router.patch(
    "/plans/{plan_id}/notes/{note_id}", response_model=PrepNoteOut, summary="Change a note"
)
def update_note(
    plan_id: UUID,
    note_id: UUID,
    body: PrepNoteUpdate,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    plan = _plan_or_404(db, principal.user_id, plan_id)
    note = service.get_note(db, principal.user_id, plan_id, note_id)
    if note is None:
        raise _not_found("Note not found")
    values = _note_values(body)
    if values.get("text", "") is None:
        raise HTTPException(422, "text cannot be empty")
    try:
        service.update_note(db, plan, note, values, now)
    except service.PrepError as exc:
        db.rollback()
        return _error(exc)
    commit(db, settings)
    return PrepNoteOut.model_validate(note)


@router.delete("/plans/{plan_id}/notes/{note_id}", status_code=204, summary="Remove a note")
def delete_note(
    plan_id: UUID,
    note_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Response:
    note = service.get_note(db, principal.user_id, plan_id, note_id)
    if note is None:
        raise _not_found("Note not found")
    service.audit(db, principal.user_id, "delete", "note", note.id, [], now)
    db.delete(note)
    commit(db, settings)
    return Response(status_code=204)


# --- questions -----------------------------------------------------------------------


@router.post(
    "/plans/{plan_id}/questions",
    response_model=PrepQuestionOut,
    status_code=201,
    summary="Add your own question",
)
def add_question(
    plan_id: UUID,
    body: PrepQuestionIn,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    plan = _plan_or_404(db, principal.user_id, plan_id)
    try:
        q = service.add_question(db, plan, body.category, body.text, body.competency, now)
    except service.PrepError as exc:
        return _error(exc)
    commit(db, settings)
    return _question_out(q)


@router.delete("/questions/{question_id}", status_code=204, summary="Remove a question")
def delete_question(
    question_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    q = service.get_question(db, principal.user_id, question_id)
    if q is None:
        raise _not_found("Question not found")
    service.audit(db, principal.user_id, "delete", "question", q.id, [], now)
    db.delete(q)
    commit(db, settings)
    return Response(status_code=204)


@router.put(
    "/questions/{question_id}/answer",
    response_model=PrepQuestionOut,
    summary="Link a STAR answer to a question",
)
def link_answer(
    question_id: UUID,
    body: QuestionAnswerIn,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> PrepQuestionOut:
    q = service.get_question(db, principal.user_id, question_id)
    if q is None:
        raise _not_found("Question not found")
    answer = None
    if body.answer_id is not None:
        answer = service.get_answer(db, principal.user_id, body.answer_id)
        if answer is None:
            raise _not_found("Answer not found")
    service.link_answer(db, q, answer, now)
    commit(db, settings)
    return _question_out(q)


# --- answers -------------------------------------------------------------------------


@router.get("/answers", response_model=list[StarAnswerOut], summary="Your STAR answer library")
def list_answers(
    principal: PrincipalDep, db: DbDep, plan_id: UUID | None = None
) -> list[StarAnswerOut]:
    return [_answer_out(db, a) for a in service.list_answers(db, principal.user_id, plan_id)]


@router.post(
    "/answers",
    response_model=StarAnswerOut,
    status_code=201,
    summary="Save a STAR answer (drafts allowed)",
)
def create_answer(
    body: StarAnswerIn, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    data = body.model_dump()
    data["links"] = [{"kind": link.kind, "id": str(link.id)} for link in body.links]
    try:
        answer = service.save_answer(db, principal.user_id, data, now)
    except service.PrepError as exc:
        return _error(exc)
    commit(db, settings)
    return _answer_out(db, answer)


@router.get(
    "/answers/{answer_id}", response_model=StarAnswerOut, summary="One answer, with coaching notes"
)
def get_answer(answer_id: UUID, principal: PrincipalDep, db: DbDep) -> StarAnswerOut:
    answer = service.get_answer(db, principal.user_id, answer_id)
    if answer is None:
        raise _not_found("Answer not found")
    return _answer_out(db, answer)


@router.patch("/answers/{answer_id}", response_model=StarAnswerOut, summary="Edit an answer")
def update_answer(
    answer_id: UUID,
    body: StarAnswerUpdate,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    answer = service.get_answer(db, principal.user_id, answer_id)
    if answer is None:
        raise _not_found("Answer not found")
    data = body.model_dump(exclude_unset=True)
    if body.links is not None:
        data["links"] = [{"kind": link.kind, "id": str(link.id)} for link in body.links]
    try:
        service.save_answer(db, principal.user_id, data, now, answer)
    except service.PrepError as exc:
        return _error(exc)
    commit(db, settings)
    return _answer_out(db, answer)


@router.post(
    "/answers/{answer_id}/adapt",
    response_model=StarAnswerOut,
    status_code=201,
    summary="Make a job-specific version for a plan",
)
def adapt_answer(
    answer_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
    plan_id: Annotated[UUID, Query()],
) -> Any:
    answer = service.get_answer(db, principal.user_id, answer_id)
    if answer is None:
        raise _not_found("Answer not found")
    plan = _plan_or_404(db, principal.user_id, plan_id)
    try:
        copy = service.adapt_answer(db, answer, plan, now)
    except service.PrepError as exc:
        return _error(exc)
    commit(db, settings)
    return _answer_out(db, copy)


@router.delete("/answers/{answer_id}", status_code=204, summary="Delete an answer")
def delete_answer(
    answer_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    answer = service.get_answer(db, principal.user_id, answer_id)
    if answer is None:
        raise _not_found("Answer not found")
    service.audit(db, principal.user_id, "delete", "answer", answer.id, [], now)
    db.delete(answer)
    commit(db, settings)
    return Response(status_code=204)


# --- practice ------------------------------------------------------------------------


@router.get("/practice", response_model=list[PracticeSessionOut], summary="Practice history")
def list_sessions(
    principal: PrincipalDep, db: DbDep, plan_id: UUID | None = None
) -> list[PracticeSessionOut]:
    from sqlalchemy import select

    from screed_api.models import PracticeSession

    query = select(PracticeSession).where(PracticeSession.user_id == principal.user_id)
    if plan_id is not None:
        query = query.where(PracticeSession.plan_id == plan_id)
    sessions = list(db.scalars(query.order_by(PracticeSession.created_at.desc()).limit(100)))
    return [_session_out(s, service.responses(db, s.id)) for s in sessions]


@router.post(
    "/practice",
    response_model=PracticeSessionDetailOut,
    status_code=201,
    summary="Start a practice session",
)
def start_session(
    body: PracticeSessionIn, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Any:
    plan = _plan_or_404(db, principal.user_id, body.plan_id) if body.plan_id else None
    try:
        session = service.start_session(
            db, principal.user_id, now, plan=plan, category=body.category, count=body.count
        )
    except service.PrepError as exc:
        return _error(exc)
    commit(db, settings)
    return _session_detail(session, service.responses(db, session.id))


@router.get(
    "/practice/{session_id}", response_model=PracticeSessionDetailOut, summary="A practice session"
)
def get_session(session_id: UUID, principal: PrincipalDep, db: DbDep) -> PracticeSessionDetailOut:
    session = service.get_session(db, principal.user_id, session_id)
    if session is None:
        raise _not_found("Session not found")
    return _session_detail(session, service.responses(db, session.id))


@router.put(
    "/practice/{session_id}/responses/{position}",
    response_model=PracticeSessionDetailOut,
    summary="Save a response and self-assessment",
)
def save_response(
    session_id: UUID,
    position: int,
    body: PracticeResponseIn,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> Any:
    session = service.get_session(db, principal.user_id, session_id)
    if session is None:
        raise _not_found("Session not found")
    try:
        service.save_response(db, session, position, body.response, body.self_scores, now)
    except service.PrepError as exc:
        return _error(exc)
    commit(db, settings)
    return _session_detail(session, service.responses(db, session.id))


@router.post(
    "/practice/{session_id}/complete",
    response_model=PracticeSessionDetailOut,
    summary="Finish a session",
)
def complete_session(
    session_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> PracticeSessionDetailOut:
    session = service.get_session(db, principal.user_id, session_id)
    if session is None:
        raise _not_found("Session not found")
    if session.status != "completed":
        session.status, session.completed_at = "completed", now
        service.audit(db, principal.user_id, "complete", "practice", session.id, [], now)
        commit(db, settings)
    return _session_detail(session, service.responses(db, session.id))


@router.delete("/practice/{session_id}", status_code=204, summary="Delete a practice session")
def delete_session(
    session_id: UUID, principal: PrincipalDep, db: DbDep, settings: SettingsDep, now: NowDep
) -> Response:
    session = service.get_session(db, principal.user_id, session_id)
    if session is None:
        raise _not_found("Session not found")
    service.audit(db, principal.user_id, "delete", "practice", session.id, [], now)
    db.delete(session)
    commit(db, settings)
    return Response(status_code=204)

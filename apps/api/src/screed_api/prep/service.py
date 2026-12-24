"""Interview preparation service: plans, checklist, questions, STAR answers and
practice sessions. Every lookup includes the owner's id."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from screed_api.applications import service as applications
from screed_api.candidate import insights, records
from screed_api.captures import service as captures
from screed_api.models import (
    Application,
    ApplicationInterview,
    Company,
    Job,
    PracticeResponse,
    PracticeSession,
    PrepEvent,
    PrepNote,
    PrepPlan,
    PrepQuestion,
    PrepTask,
    ResumeDocument,
    StarAnswer,
)
from screed_api.prep import coach, fit, questions

MAX_PLANS = 50
MAX_TASKS = 40
MAX_NOTES = 100
MAX_USER_QUESTIONS = 40
MAX_ANSWERS = 200
MAX_SESSION_QUESTIONS = 10
MAX_SESSIONS = 200
UPCOMING_DAYS = 30


class PrepError(Exception):
    def __init__(self, message: str, code: str, status: int = 422) -> None:
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


def audit(
    db: Session,
    user_id: UUID,
    action: str,
    entity: str,
    entity_id: UUID | None,
    fields: list[str],
    now: datetime,
    via: str = "web",
) -> None:
    db.add(
        PrepEvent(
            user_id=user_id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            fields=sorted(fields),
            via=via,
            created_at=now,
        )
    )


# --- plans ---------------------------------------------------------------------------


def get_plan(db: Session, user_id: UUID, plan_id: UUID) -> PrepPlan | None:
    return db.scalar(select(PrepPlan).where(PrepPlan.id == plan_id, PrepPlan.user_id == user_id))


def list_plans(db: Session, user_id: UUID, include_archived: bool = False) -> list[PrepPlan]:
    query = select(PrepPlan).where(PrepPlan.user_id == user_id)
    if not include_archived:
        query = query.where(PrepPlan.status == "active")
    return list(db.scalars(query.order_by(PrepPlan.updated_at.desc())))


def _requirements(job: Job | None, now: datetime) -> dict[str, Any]:
    if job is None:
        return {
            "responsibilities": [],
            "required": [],
            "preferred": [],
            "skills": [],
            "captured_at": now.isoformat(),
        }
    return {
        "responsibilities": list(job.responsibilities or [])[:20],
        "required": list(job.required_qualifications or [])[:20],
        "preferred": list(job.preferred_qualifications or [])[:20],
        "skills": list(job.skills or [])[:30],
        "captured_at": now.isoformat(),
    }


def _next_interview(
    db: Session, user_id: UUID, application_id: UUID, now: datetime
) -> ApplicationInterview | None:
    return db.scalar(
        select(ApplicationInterview)
        .where(
            ApplicationInterview.user_id == user_id,
            ApplicationInterview.application_id == application_id,
            ApplicationInterview.status == "scheduled",
            ApplicationInterview.scheduled_at > now,
        )
        .order_by(ApplicationInterview.scheduled_at)
        .limit(1)
    )


def _latest_resume(db: Session, user_id: UUID) -> UUID | None:
    return db.scalar(
        select(ResumeDocument.id)
        .where(ResumeDocument.user_id == user_id, ResumeDocument.status == "reviewed")
        .order_by(ResumeDocument.created_at.desc())
        .limit(1)
    )


def create_plan(
    db: Session,
    user_id: UUID,
    now: datetime,
    *,
    job_id: UUID | None = None,
    application_id: UUID | None = None,
    interview_id: UUID | None = None,
    title: str | None = None,
    via: str = "web",
) -> PrepPlan:
    """A plan for a job (before applying), an application, or one interview."""
    if db.scalar(select(func.count()).where(PrepPlan.user_id == user_id)) >= MAX_PLANS:
        raise PrepError(f"You can keep up to {MAX_PLANS} preparation plans.", "plan_limit")
    app: Application | None = None
    interview: ApplicationInterview | None = None
    if interview_id is not None:
        interview = db.scalar(
            select(ApplicationInterview).where(
                ApplicationInterview.id == interview_id, ApplicationInterview.user_id == user_id
            )
        )
        if interview is None:
            raise PrepError("Interview not found", "not_found", 404)
        application_id = interview.application_id
    if application_id is not None:
        try:
            app = applications.get_owned(db, user_id, application_id)
        except LookupError:
            raise PrepError("Application not found", "not_found", 404) from None
        job_id = job_id or app.job_id
        if interview is None:
            interview = _next_interview(db, user_id, app.id, now)
    job = db.get(Job, job_id) if job_id else None
    if job_id and job is None:
        raise PrepError("Job not found", "not_found", 404)
    if app is None and job is None:
        raise PrepError("Choose a job or an application to prepare for.", "target_required")

    company = None
    if app is not None:
        company = app.company_name
    elif job is not None and job.company_id:
        row = db.get(Company, job.company_id)
        company = row.name if row else None
    job_title = (app.job_title if app else None) or (job.title if job else "")
    profile = records.get_or_create_profile(db, user_id)
    plan = PrepPlan(
        user_id=user_id,
        job_id=job.id if job else None,
        application_id=app.id if app else None,
        interview_id=interview.id if interview else None,
        title=(title or f"{job_title}" + (f" · {company}" if company else ""))[:200],
        job_title=job_title[:300],
        company_name=company,
        requirements=captures.requirements(db, app, now) or _requirements(job, now),
        profile_version=profile.version,
        resume_document_id=(app.resume_document_id if app else None) or _latest_resume(db, user_id),
        status="active",
        created_at=now,
        updated_at=now,
    )
    db.add(plan)
    db.flush()
    ctx = context(db, user_id, plan, now)
    _store_questions(db, plan, ctx, now)
    suggested = questions.suggested_tasks(ctx, interview is not None)
    for position, (label, priority) in enumerate(suggested):
        db.add(
            PrepTask(
                plan_id=plan.id,
                user_id=user_id,
                label=label,
                position=position,
                source="suggested",
                priority=priority,
                created_at=now,
                updated_at=now,
            )
        )
    audit(db, user_id, "create", "plan", plan.id, [], now, via)
    db.flush()
    return plan


def context(db: Session, user_id: UUID, plan: PrepPlan, now: datetime) -> questions.PrepContext:
    req = plan.requirements or {}
    state = insights.skill_state(db, user_id)
    texts = records.record_texts(db, user_id)
    skills = [
        insights._skill_status(records.skill_key(s), state, texts)  # noqa: SLF001
        for s in req.get("skills", [])
    ]
    experience = [
        {
            "id": str(row.id),
            "title": row.title,
            "company": row.company,
            "achievements": list(row.achievements or []),
        }
        for row in records.list_records(db, user_id, "experience")
    ]
    related = [
        e["id"] for e in experience if insights.title_similarity(e["title"], plan.job_title) >= 0.5
    ]
    return questions.PrepContext(
        job_title=plan.job_title,
        company_name=plan.company_name,
        responsibilities=list(req.get("responsibilities", [])),
        required=list(req.get("required", [])),
        preferred=list(req.get("preferred", [])),
        skills=skills,
        experience=experience,
        related_experience_ids=related,
    )


def _store_questions(db: Session, plan: PrepPlan, ctx: questions.PrepContext, now: datetime) -> int:
    drafts = questions.provider().generate(ctx)
    for position, d in enumerate(drafts):
        db.add(
            PrepQuestion(
                plan_id=plan.id,
                user_id=plan.user_id,
                category=d.category,
                text=d.text,
                competency=d.competency[:80],
                rationale=d.rationale,
                evidence=d.evidence,
                source="rules",
                rule=d.rule[:48],
                position=position,
                created_at=now,
            )
        )
    return len(drafts)


def refresh_questions(db: Session, plan: PrepPlan, now: datetime, via: str = "web") -> int:
    """Rebuild rule questions from the listing as it is now and the current profile.
    Questions the user wrote, or linked to an answer, are kept. A listing that has lost
    its requirements does not take them out of the plan."""
    found, _ = fit.current_requirements(db, plan, now)
    if found is not None:
        plan.requirements = found
    db.execute(
        delete(PrepQuestion).where(
            PrepQuestion.plan_id == plan.id,
            PrepQuestion.source == "rules",
            PrepQuestion.answer_id.is_(None),
        )
    )
    kept = {
        q.text.casefold()
        for q in db.scalars(select(PrepQuestion).where(PrepQuestion.plan_id == plan.id))
    }
    profile = records.get_or_create_profile(db, plan.user_id)
    plan.profile_version = profile.version
    plan.updated_at = now
    ctx = context(db, plan.user_id, plan, now)
    drafts = [d for d in questions.provider().generate(ctx) if d.text.casefold() not in kept]
    base = len(kept)
    for i, d in enumerate(drafts):
        db.add(
            PrepQuestion(
                plan_id=plan.id,
                user_id=plan.user_id,
                category=d.category,
                text=d.text,
                competency=d.competency[:80],
                rationale=d.rationale,
                evidence=d.evidence,
                source="rules",
                rule=d.rule[:48],
                position=base + i,
                created_at=now,
            )
        )
    audit(db, plan.user_id, "refresh", "plan", plan.id, ["questions"], now, via)
    return len(drafts)


def update_plan(db: Session, plan: PrepPlan, changes: dict[str, Any], now: datetime) -> None:
    if "interview_id" in changes and changes["interview_id"] is not None:
        interview = db.scalar(
            select(ApplicationInterview).where(
                ApplicationInterview.id == changes["interview_id"],
                ApplicationInterview.user_id == plan.user_id,
            )
        )
        if interview is None or (
            plan.application_id and interview.application_id != plan.application_id
        ):
            raise PrepError("Interview not found", "not_found", 404)
    for key, value in changes.items():
        setattr(plan, key, value)
    plan.updated_at = now
    audit(db, plan.user_id, "update", "plan", plan.id, list(changes), now)


def delete_plan(db: Session, plan: PrepPlan, now: datetime) -> None:
    audit(db, plan.user_id, "delete", "plan", plan.id, [], now)
    db.delete(plan)


def progress(db: Session, plan_ids: list[UUID]) -> dict[UUID, dict[str, int]]:
    out = {
        pid: {
            "tasks_done": 0,
            "tasks_total": 0,
            "questions": 0,
            "answered": 0,
            "practice_sessions": 0,
        }
        for pid in plan_ids
    }
    if not plan_ids:
        return out
    for pid, done, total in db.execute(
        select(PrepTask.plan_id, func.count().filter(PrepTask.done.is_(True)), func.count())
        .where(PrepTask.plan_id.in_(plan_ids))
        .group_by(PrepTask.plan_id)
    ):
        out[pid].update(tasks_done=done, tasks_total=total)
    for pid, answered, total in db.execute(
        select(
            PrepQuestion.plan_id,
            func.count().filter(PrepQuestion.answer_id.is_not(None)),
            func.count(),
        )
        .where(PrepQuestion.plan_id.in_(plan_ids))
        .group_by(PrepQuestion.plan_id)
    ):
        out[pid].update(answered=answered, questions=total)
    for pid, count in db.execute(
        select(PracticeSession.plan_id, func.count())
        .where(PracticeSession.plan_id.in_(plan_ids))
        .group_by(PracticeSession.plan_id)
    ):
        out[pid]["practice_sessions"] = count
    return out


def interviews_for(db: Session, user_id: UUID, ids: list[UUID]) -> dict[UUID, ApplicationInterview]:
    if not ids:
        return {}
    rows = db.scalars(
        select(ApplicationInterview).where(
            ApplicationInterview.id.in_(ids), ApplicationInterview.user_id == user_id
        )
    )
    return {r.id: r for r in rows}


def upcoming(db: Session, user_id: UUID, now: datetime) -> list[dict[str, Any]]:
    """Scheduled interviews in the next 30 days, with the plan prepared for them."""
    rows = db.execute(
        select(ApplicationInterview, Application)
        .join(Application, Application.id == ApplicationInterview.application_id)
        .where(
            ApplicationInterview.user_id == user_id,
            ApplicationInterview.status == "scheduled",
            ApplicationInterview.scheduled_at > now,
            ApplicationInterview.scheduled_at <= now + timedelta(days=UPCOMING_DAYS),
            Application.archived_at.is_(None),
        )
        .order_by(ApplicationInterview.scheduled_at)
        .limit(20)
    ).all()
    plans = list(
        db.scalars(
            select(PrepPlan).where(
                PrepPlan.user_id == user_id,
                PrepPlan.status == "active",
                PrepPlan.application_id.in_([a.id for _, a in rows] or [None]),
            )
        )
    )
    by_interview = {p.interview_id: p for p in plans if p.interview_id}
    by_app: dict[UUID, PrepPlan] = {}
    for p in plans:
        if p.application_id:
            by_app.setdefault(p.application_id, p)
    prog = progress(db, [p.id for p in plans])
    out = []
    for interview, app in rows:
        plan = by_interview.get(interview.id) or by_app.get(app.id)
        out.append(
            {
                "interview_id": interview.id,
                "application_id": app.id,
                "job_title": app.job_title,
                "company_name": app.company_name,
                "scheduled_at": interview.scheduled_at,
                "kind": interview.kind,
                "plan_id": plan.id if plan else None,
                "progress": prog.get(plan.id) if plan else None,
            }
        )
    return out


# --- tasks ---------------------------------------------------------------------------


def tasks(db: Session, plan_id: UUID) -> list[PrepTask]:
    return list(
        db.scalars(
            select(PrepTask)
            .where(PrepTask.plan_id == plan_id)
            .order_by(PrepTask.position, PrepTask.created_at)
        )
    )


def get_task(db: Session, user_id: UUID, plan_id: UUID, task_id: UUID) -> PrepTask | None:
    return db.scalar(
        select(PrepTask).where(
            PrepTask.id == task_id, PrepTask.plan_id == plan_id, PrepTask.user_id == user_id
        )
    )


def add_task(
    db: Session, plan: PrepPlan, label: str, now: datetime, priority: str = "normal"
) -> PrepTask:
    count = db.scalar(select(func.count()).where(PrepTask.plan_id == plan.id)) or 0
    if count >= MAX_TASKS:
        raise PrepError(f"A plan can have up to {MAX_TASKS} tasks.", "task_limit")
    task = PrepTask(
        plan_id=plan.id,
        user_id=plan.user_id,
        label=label,
        position=count,
        source="user",
        priority=priority,
        created_at=now,
        updated_at=now,
    )
    db.add(task)
    plan.updated_at = now
    db.flush()
    audit(db, plan.user_id, "create", "task", task.id, [], now)
    return task


# --- research, talking points and questions to ask -------------------------------------


def notes(db: Session, plan_id: UUID) -> list[PrepNote]:
    return list(
        db.scalars(
            select(PrepNote)
            .where(PrepNote.plan_id == plan_id)
            .order_by(PrepNote.created_at, PrepNote.id)
        )
    )


def suggestions(db: Session, plan: PrepPlan, ctx: questions.PrepContext) -> list[dict[str, Any]]:
    """Points and questions the rules offer and the user has not kept."""
    kept = {(n.kind, n.text.casefold()) for n in notes(db, plan.id)}
    offered = [{"kind": "talking_point", **p} for p in questions.talking_points(ctx)]
    offered += [{"kind": "ask", **q} for q in questions.employer_questions(ctx)]
    return [s for s in offered if (s["kind"], s["text"].casefold()) not in kept]


def _check_note(note: PrepNote, now: datetime) -> None:
    if note.kind != "research":
        return
    if not (note.source_url or note.source_name):
        raise PrepError("Say where you found it: a link or a name.", "source_required")
    if note.found_on is None:
        raise PrepError("Say when you found it.", "date_required")
    if note.found_on > (now + timedelta(days=1)).date():
        raise PrepError("The date cannot be in the future.", "date_in_future")


def add_note(db: Session, plan: PrepPlan, values: dict[str, Any], now: datetime) -> PrepNote:
    if (db.scalar(select(func.count()).where(PrepNote.plan_id == plan.id)) or 0) >= MAX_NOTES:
        raise PrepError(f"A plan can have up to {MAX_NOTES} notes.", "note_limit")
    same = db.scalar(
        select(PrepNote).where(
            PrepNote.plan_id == plan.id,
            PrepNote.kind == values["kind"],
            PrepNote.text == values["text"],
        )
    )
    if same is not None:
        return same  # tapped twice
    ctx = context(db, plan.user_id, plan, now)
    offered = next(
        (
            s
            for s in suggestions(db, plan, ctx)
            if (s["kind"], s["text"]) == (values["kind"], values["text"])
        ),
        None,
    )
    if values["kind"] == "research":
        values = {"found_on": now.date()} | {k: v for k, v in values.items() if v is not None}
    note = PrepNote(
        plan_id=plan.id,
        user_id=plan.user_id,
        source="rules" if offered else "user",
        evidence=offered["evidence"] if offered else [],
        created_at=now,
        updated_at=now,
        **values,
    )
    _check_note(note, now)
    db.add(note)
    plan.updated_at = now
    db.flush()
    audit(db, plan.user_id, "create", "note", note.id, [], now)
    return note


def get_note(db: Session, user_id: UUID, plan_id: UUID, note_id: UUID) -> PrepNote | None:
    return db.scalar(
        select(PrepNote).where(
            PrepNote.id == note_id, PrepNote.plan_id == plan_id, PrepNote.user_id == user_id
        )
    )


def update_note(
    db: Session, plan: PrepPlan, note: PrepNote, changes: dict[str, Any], now: datetime
) -> None:
    changed = [k for k, v in changes.items() if getattr(note, k) != v]
    if not changed:
        return
    for name in changed:
        setattr(note, name, changes[name])
    if "text" in changed:  # the user's words now, not what the rules offered
        note.source, note.evidence = "user", []
    _check_note(note, now)
    note.updated_at = plan.updated_at = now
    audit(db, plan.user_id, "update", "note", note.id, changed, now)


# --- questions -----------------------------------------------------------------------


def plan_questions(db: Session, plan_id: UUID) -> list[PrepQuestion]:
    return list(
        db.scalars(
            select(PrepQuestion)
            .where(PrepQuestion.plan_id == plan_id)
            .order_by(PrepQuestion.position, PrepQuestion.created_at)
        )
    )


def get_question(db: Session, user_id: UUID, question_id: UUID) -> PrepQuestion | None:
    return db.scalar(
        select(PrepQuestion).where(PrepQuestion.id == question_id, PrepQuestion.user_id == user_id)
    )


def add_question(
    db: Session, plan: PrepPlan, category: str, text: str, competency: str | None, now: datetime
) -> PrepQuestion:
    count = (
        db.scalar(
            select(func.count()).where(
                PrepQuestion.plan_id == plan.id, PrepQuestion.source == "user"
            )
        )
        or 0
    )
    if count >= MAX_USER_QUESTIONS:
        raise PrepError(
            f"You can add up to {MAX_USER_QUESTIONS} questions to a plan.", "question_limit"
        )
    position = (
        db.scalar(
            select(func.coalesce(func.max(PrepQuestion.position), -1)).where(
                PrepQuestion.plan_id == plan.id
            )
        )
        + 1
    )
    q = PrepQuestion(
        plan_id=plan.id,
        user_id=plan.user_id,
        category=category,
        text=text,
        competency=(competency or "Your own question")[:80],
        rationale="Added by you.",
        evidence=[],
        source="user",
        position=position,
        created_at=now,
    )
    db.add(q)
    plan.updated_at = now
    db.flush()
    audit(db, plan.user_id, "create", "question", q.id, [], now)
    return q


# --- STAR answers --------------------------------------------------------------------


def get_answer(db: Session, user_id: UUID, answer_id: UUID) -> StarAnswer | None:
    return db.scalar(
        select(StarAnswer).where(StarAnswer.id == answer_id, StarAnswer.user_id == user_id)
    )


def list_answers(db: Session, user_id: UUID, plan_id: UUID | None = None) -> list[StarAnswer]:
    query = select(StarAnswer).where(StarAnswer.user_id == user_id)
    if plan_id is not None:
        query = query.where((StarAnswer.plan_id == plan_id) | StarAnswer.plan_id.is_(None))
    return list(db.scalars(query.order_by(StarAnswer.updated_at.desc())))


def validate_links(db: Session, user_id: UUID, links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only links to the user's own records, with labels from the record."""
    out = []
    for link in links[:20]:
        kind, ref = link.get("kind"), link.get("id")
        try:
            rid = UUID(str(ref))
        except ValueError:
            raise PrepError("Unknown profile record", "bad_link") from None
        if kind == "skill":
            skill = next((s for s in records.list_skills(db, user_id) if s.id == rid), None)
            if skill is None:
                raise PrepError("Unknown profile record", "bad_link")
            out.append({"kind": "skill", "id": str(rid), "label": skill.name})
            continue
        table = {"experience": "experience", "project": "projects"}.get(str(kind))
        if table is None:
            raise PrepError("Links can point to experience, projects or skills.", "bad_link")
        row = records.get_record(db, user_id, table, rid)
        if row is None:
            raise PrepError("Unknown profile record", "bad_link")
        label = (
            row.title + (f" at {row.company}" if row.company else "")
            if kind == "experience"
            else row.name
        )
        out.append({"kind": kind, "id": str(rid), "label": label[:200]})
    return out


def save_answer(
    db: Session,
    user_id: UUID,
    data: dict[str, Any],
    now: datetime,
    answer: StarAnswer | None = None,
) -> StarAnswer:
    if "links" in data:
        data["links"] = validate_links(db, user_id, data["links"] or [])
    if (
        "plan_id" in data
        and data["plan_id"] is not None
        and get_plan(db, user_id, data["plan_id"]) is None
    ):
        raise PrepError("Plan not found", "not_found", 404)
    if answer is None:
        if (
            db.scalar(select(func.count()).where(StarAnswer.user_id == user_id)) or 0
        ) >= MAX_ANSWERS:
            raise PrepError(f"Your library can hold up to {MAX_ANSWERS} answers.", "answer_limit")
        answer = StarAnswer(
            user_id=user_id, created_at=now, updated_at=now, competencies=[], links=[]
        )
        db.add(answer)
        action = "create"
    else:
        action = "update"
    for key, value in data.items():
        setattr(answer, key, value)
    answer.updated_at = now
    db.flush()
    audit(db, user_id, action, "answer", answer.id, list(data), now)
    return answer


def adapt_answer(db: Session, base: StarAnswer, plan: PrepPlan, now: datetime) -> StarAnswer:
    """A job-specific copy of a library answer, linked back to it."""
    copy = save_answer(
        db,
        base.user_id,
        {
            "title": f"{base.title} ({plan.job_title})"[:200],
            "situation": base.situation,
            "task": base.task,
            "action": base.action,
            "result": base.result,
            "competencies": list(base.competencies or []),
            "plan_id": plan.id,
            "base_answer_id": base.id,
        },
        now,
    )
    copy.links = list(base.links or [])
    return copy


def answer_feedback(db: Session, answer: StarAnswer) -> list[dict[str, Any]]:
    terms = list(answer.competencies or [])
    if answer.plan_id:
        plan = db.get(PrepPlan, answer.plan_id)
        if plan is not None:
            terms += list((plan.requirements or {}).get("skills", []))
    return coach.star_feedback(
        {
            "situation": answer.situation,
            "task": answer.task,
            "action": answer.action,
            "result": answer.result,
        },
        links=len(answer.links or []),
        focus_terms=list(dict.fromkeys(terms)),
    )


def link_answer(
    db: Session, question: PrepQuestion, answer: StarAnswer | None, now: datetime
) -> None:
    question.answer_id = answer.id if answer else None
    audit(
        db,
        question.user_id,
        "link" if answer else "unlink",
        "question",
        question.id,
        ["answer_id"],
        now,
    )


# --- practice ------------------------------------------------------------------------


_GENERAL = questions.RulesProvider()._core  # noqa: SLF001


def start_session(
    db: Session,
    user_id: UUID,
    now: datetime,
    *,
    plan: PrepPlan | None,
    category: str,
    count: int,
) -> PracticeSession:
    if (
        db.scalar(select(func.count()).where(PracticeSession.user_id == user_id)) or 0
    ) >= MAX_SESSIONS:
        raise PrepError(
            f"You can keep up to {MAX_SESSIONS} practice sessions; delete old ones first.",
            "session_limit",
        )
    count = max(1, min(count, MAX_SESSION_QUESTIONS))
    picked: list[tuple[UUID | None, str, str, str]] = []
    if plan is not None:
        pool = plan_questions(db, plan.id)
        if category != "mixed":
            pool = [q for q in pool if q.category == category]
        else:
            # Round-robin over categories so a mixed session covers them all.
            buckets: dict[str, list[PrepQuestion]] = {}
            for q in pool:
                buckets.setdefault(q.category, []).append(q)
            pool = []
            while any(buckets.values()):
                for key in list(buckets):
                    if buckets[key]:
                        pool.append(buckets[key].pop(0))
        picked = [(q.id, q.text, q.category, q.competency) for q in pool[:count]]
    else:
        picked = [
            (None, d.text, d.category, d.competency)
            for d in _GENERAL()
            if category in ("mixed", d.category)
        ][:count]
    if not picked:
        raise PrepError("No questions match that choice. Try a mixed session.", "no_questions")
    session = PracticeSession(
        user_id=user_id,
        plan_id=plan.id if plan else None,
        title=(plan.title if plan else "General practice")[:200],
        category=category,
        status="in_progress",
        created_at=now,
    )
    db.add(session)
    db.flush()
    for position, (qid, text, cat, competency) in enumerate(picked):
        db.add(
            PracticeResponse(
                session_id=session.id,
                user_id=user_id,
                position=position,
                question_id=qid,
                question_text=text,
                category=cat,
                competency=competency,
                self_scores={},
                feedback=[],
            )
        )
    audit(db, user_id, "create", "practice", session.id, [], now)
    db.flush()
    return session


def get_session(db: Session, user_id: UUID, session_id: UUID) -> PracticeSession | None:
    return db.scalar(
        select(PracticeSession).where(
            PracticeSession.id == session_id, PracticeSession.user_id == user_id
        )
    )


def responses(db: Session, session_id: UUID) -> list[PracticeResponse]:
    return list(
        db.scalars(
            select(PracticeResponse)
            .where(PracticeResponse.session_id == session_id)
            .order_by(PracticeResponse.position)
        )
    )


def save_response(
    db: Session,
    session: PracticeSession,
    position: int,
    text: str | None,
    scores: dict[str, int] | None,
    now: datetime,
) -> PracticeResponse:
    row = db.scalar(
        select(PracticeResponse).where(
            PracticeResponse.session_id == session.id, PracticeResponse.position == position
        )
    )
    if row is None:
        raise PrepError("Question not found", "not_found", 404)
    if text is not None:
        row.response = text
        focus = [row.competency]
        if session.plan_id:
            plan = db.get(PrepPlan, session.plan_id)
            if plan is not None:
                focus += list((plan.requirements or {}).get("skills", []))
        row.feedback = coach.response_feedback(text, list(dict.fromkeys(focus)))
        row.answered_at = now
    if scores is not None:
        row.self_scores = {k: v for k, v in scores.items() if k in coach.RUBRIC_KEYS}
    audit(
        db,
        session.user_id,
        "answer",
        "practice",
        session.id,
        [
            f
            for f, given in (("response", text is not None), ("self_scores", scores is not None))
            if given
        ],
        now,
    )
    return row


def summary(rows: list[PracticeResponse]) -> dict[str, Any]:
    answered = [r for r in rows if r.response and r.response.strip()]
    notes: dict[str, int] = {}
    for r in answered:
        for n in r.feedback or []:
            if n.get("status") == "improve":
                notes[n["criterion"]] = notes.get(n["criterion"], 0) + 1
    return {
        "answered": len(answered),
        "total": len(rows),
        "self_assessment": coach.improvement_areas([r.self_scores or {} for r in rows]),
        "coaching_counts": dict(sorted(notes.items(), key=lambda kv: -kv[1])),
    }

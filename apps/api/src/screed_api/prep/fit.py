"""What the employer asks for next to what the user can show, and whether the listing the
plan was made from can still be trusted.

The comparison itself is the one the document builder uses. Nothing is inferred: what the
profile does not record is a gap in the record, and what cannot be checked says so.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from screed_api.captures import service as captures
from screed_api.documents import analysis, builder
from screed_api.models import Application, Job, PrepPlan

LISTS = ("responsibilities", "required", "preferred", "skills")
#: A listing read this long ago is worth checking again before an interview.
OLD_AFTER = timedelta(days=30)
_GROUPS = {"skills": "skills", "years": "experience", "education": "qualifications"}


def _selected(
    db: Session, user_id: UUID, plan: PrepPlan
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The resume version the user chose for this application, if they chose one."""
    from screed_api.documents import service as documents

    if plan.application_id is not None:
        for _, version, document in documents.application_selection(
            db, user_id, plan.application_id
        ):
            if document.kind == "resume":
                return version.content, {
                    "id": document.id,
                    "title": document.title,
                    "version": version.number,
                }
    return {}, None


def compare(db: Session, user_id: UUID, plan: PrepPlan, now: datetime) -> dict[str, Any]:
    req = plan.requirements or {}
    content, document = _selected(db, user_id, plan)

    def look(**lists: Any) -> dict[str, Any]:
        target = builder.Target(plan.job_title, plan.company_name, **lists)
        return analysis.analyse(db, user_id, target, content, now)

    def category(value: str) -> str:
        # Without a resume version there is nothing it could be missing from.
        return "supported" if value == "not_shown" and document is None else value

    must = look(skills=list(req.get("skills") or []), required=list(req.get("required") or []))
    plus = look(required=list(req.get("preferred") or []))
    items = [
        {
            "text": s["requirement"],
            "importance": "listed",
            "group": "skills",
            "category": category(s["category"]),
            "detail": None,
            "evidence": s["evidence"],
        }
        for s in must["skills"]
    ]
    for importance, found in (("required", must), ("preferred", plus)):
        items += [
            {
                "text": r["requirement"],
                "importance": importance,
                "group": _GROUPS.get(r["kind"], "other"),
                "category": category(r["category"]),
                "detail": r["detail"],
                "evidence": [],
            }
            for r in found["requirements"]
        ]
    return {
        "document": document,
        "items": items,
        "strengths": sum(i["category"] == "supported" for i in items),
        "gaps": sum(i["category"] in ("not_found", "partial", "not_shown") for i in items),
        "note": analysis.NOT_FOUND_NOTE,
    }


def current_requirements(
    db: Session, plan: PrepPlan, now: datetime
) -> tuple[dict[str, Any] | None, Job | None]:
    """What the listing says today, and where that comes from."""
    from screed_api.prep.service import _requirements

    app = db.get(Application, plan.application_id) if plan.application_id else None
    job = db.get(Job, plan.job_id) if plan.job_id else None
    found = captures.requirements(db, app, now) or (_requirements(job, now) if job else None)
    if found is not None and not any(found[name] for name in LISTS):
        found = None
    return found, job


def listing_state(db: Session, plan: PrepPlan, now: datetime) -> dict[str, Any]:
    """Whether the plan still rests on a listing. When it does not, the user is asked to
    supply or confirm it; requirements are never made up."""
    req = plan.requirements or {}
    found, job = current_requirements(db, plan, now)
    read_at = datetime.fromisoformat(req["captured_at"]) if req.get("captured_at") else None
    confirmed = datetime.fromisoformat(req["confirmed_at"]) if req.get("confirmed_at") else None
    checked = max((m for m in (read_at, confirmed) if m), default=plan.created_at)
    state, message = "current", "Based on the listing as saved with this plan."
    if not any(req.get(name) for name in LISTS):
        if found:
            state, message = (
                "changed",
                "The listing now has requirements. Update the plan to use them.",
            )
        else:
            state = "missing"
            message = (
                "There is no job description to prepare from. Add what the employer asks for; "
                "until then, only general questions are shown."
            )
    elif found and any(found[name] != list(req.get(name) or []) for name in LISTS):
        state, message = "changed", "The listing changed since this plan was made."
    elif job is not None and job.status == "closed" and confirmed is None:
        state = "closed"
        message = "The listing is closed. Check with the employer that the role is still the same."
    elif now - checked > OLD_AFTER:
        state = "old"
        message = "The listing was read more than 30 days ago. Check that it still says the same."
    return {"state": state, "message": message, "checked_at": checked}


def confirm_listing(db: Session, plan: PrepPlan, now: datetime) -> None:
    """The user says the saved description is still right."""
    plan.requirements = (plan.requirements or {}) | {"confirmed_at": now.isoformat()}
    plan.updated_at = now

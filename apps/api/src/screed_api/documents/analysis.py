"""Job-to-resume comparison.

Reuses the career-fit layer (``candidate.insights``: skill status, requirement
checks, title similarity) without changing it, then adds one question it does
not answer: does *this document version* show the evidence?

"Not found" always means the profile does not record it: missing information,
not proof that the candidate lacks it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from screed_api.candidate import insights, records
from screed_api.documents import builder
from screed_api.matching.engine import title_similarity

NOT_FOUND_NOTE = (
    "“Not found” means your profile does not record it. That is missing information, "
    "not a judgement that you lack it: if you have it, add it to your profile."
)

CATEGORY_LABELS = {
    "supported": "Supported by confirmed evidence and shown",
    "not_shown": "In your profile but not shown in this version",
    "partial": "Partial evidence (not yet confirmed)",
    "not_found": "Not found in your profile",
    "undetermined": "Cannot be checked automatically",
}


def analyse(
    db: Session,
    user_id: UUID,
    target: builder.Target,
    content: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    if not (target.skills or target.required):
        return {
            "available": False,
            "message": "This document has no job listing to compare against.",
            "skills": [],
            "requirements": [],
            "experience_to_strengthen": [],
            "sections_to_review": [],
            "counts": {},
            "note": NOT_FOUND_NOTE,
            "labels": CATEGORY_LABELS,
        }
    state = insights.skill_state(db, user_id)
    texts = records.record_texts(db, user_id)
    shown = builder.included_text(content)
    keys = target.skill_keys()

    skills = []
    for name in target.skills[:30]:
        key = records.skill_key(name)
        status = insights._skill_status(key, state, texts)
        in_doc = bool(builder.mentions(shown, [key]))
        category = {
            "confirmed": "supported" if in_doc else "not_shown",
            "unconfirmed": "partial",
            "missing": "not_found",
        }[status["status"]]
        skills.append(
            {
                "requirement": name,
                "category": category,
                "profile_status": status["status"],
                "shown_in_document": in_doc,
                "evidence": status["evidence"][:5],
            }
        )

    months, undated = insights.stated_experience_months(db, user_id, now.date())
    education = records.list_records(db, user_id, "education")
    requirements = []
    for text in target.required[:20]:
        req = insights._requirement(text, state, months, undated, education)
        category = {
            "confirmed": "supported",
            "unconfirmed": "partial",
            "partial": "partial",
            "missing": "not_found",
        }.get(req["status"], "undetermined")
        if category == "supported" and req["kind"] == "skills":
            if not all(builder.mentions(shown, [k]) for k in req["skills"]):
                category = "not_shown"
        requirements.append(
            {
                "requirement": req["text"],
                "category": category,
                "kind": req["kind"],
                "skills": req["skills"],
                "detail": req["detail"],
            }
        )

    to_strengthen = []
    exp_section = next(
        (s for s in content.get("sections", []) if s.get("key") == "experience"), None
    )
    entries = {
        e.get("source", {}).get("id") if e.get("source") else None: e
        for e in (exp_section or {}).get("entries", [])
    }
    for row in records.list_records(db, user_id, "experience"):
        similarity = title_similarity(row.title, target.job_title or "") if target.job_title else 0
        e = entries.get(str(row.id))
        lines = [i["text"] for i in (e or {}).get("lines", []) if i.get("included", True)]
        names_skill = any(builder.mentions(t, keys) for t in lines)
        if similarity >= 0.5 and (e is None or not e.get("included", True)):
            to_strengthen.append(
                {
                    "record": {"kind": "experience", "id": str(row.id), "label": row.title},
                    "reason": "Closely related to this role but hidden in this version.",
                }
            )
        elif (similarity >= 0.5 or names_skill) and not lines:
            to_strengthen.append(
                {
                    "record": {"kind": "experience", "id": str(row.id), "label": row.title},
                    "reason": "Relevant, but has no achievements to show. Add them in your profile.",
                }
            )
        elif similarity >= 0.5 and not names_skill and keys:
            to_strengthen.append(
                {
                    "record": {"kind": "experience", "id": str(row.id), "label": row.title},
                    "reason": "Related title, but no line names a skill the listing asks for.",
                }
            )

    sections_to_review = []
    gaps = [s for s in skills if s["category"] == "not_shown"]
    if gaps:
        sections_to_review.append(
            {
                "section": "skills",
                "reason": f"{len(gaps)} confirmed skill(s) the listing asks for are not shown.",
            }
        )
    if to_strengthen:
        sections_to_review.append(
            {"section": "experience", "reason": "Some related experience needs more detail."}
        )
    summary = next((s for s in content.get("sections", []) if s.get("key") == "summary"), None)
    if summary is not None and not summary.get("entries"):
        sections_to_review.append(
            {"section": "summary", "reason": "No summary. Add one to your profile."}
        )

    counts: dict[str, int] = {}
    for item in skills + requirements:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    return {
        "available": True,
        "message": None,
        "skills": skills,
        "requirements": requirements,
        "experience_to_strengthen": to_strengthen,
        "sections_to_review": sections_to_review,
        "counts": counts,
        "note": NOT_FOUND_NOTE,
        "labels": CATEGORY_LABELS,
    }

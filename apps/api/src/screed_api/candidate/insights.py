"""Explainable career insights built on the candidate's own records.

An enrichment layer: it reads the job's enriched fields and calls the
existing matching engine unchanged (for location and employment alignment),
and never writes match rows or scores. Each requirement is reported as
``confirmed`` (a skill the candidate confirmed), ``unconfirmed`` (found in a
resume and not confirmed), ``missing`` (no evidence in the profile) or
``undetermined`` (cannot be assessed from the job text). A missing item says
only that the profile does not show it, never that the candidate lacks it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from screed_api.candidate import records, resumes
from screed_api.catalogue.freshness import is_fresh
from screed_api.config import Settings
from screed_api.intelligence import taxonomy
from screed_api.matching.engine import evaluate, title_similarity
from screed_api.matching.service import facts_for_job
from screed_api.models import CandidateSkill, Job, PreferenceProfile, ResumeExtraction
from screed_api.preferences import Criteria, profile_criteria

GAP_NOTE = (
    "A requirement marked missing means your profile does not show it yet. "
    "It is not an assessment of whether you are qualified."
)
MIN_MARKET_SAMPLE = 10
GAP_MIN_SHARE = 0.1
SIMILAR_TITLE = 0.6
_YEARS_REQ = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?years?", re.I)
_DEGREE_REQ = re.compile(r"\b(degree|bachelor|master|phd|bsc|msc|ba|bs)\b", re.I)


@dataclass
class SkillState:
    confirmed: dict[str, CandidateSkill]
    unconfirmed: dict[str, str]  # key -> name (stored as unconfirmed, or pending review)


def skill_state(db: Session, user_id: UUID) -> SkillState:
    confirmed: dict[str, CandidateSkill] = {}
    unconfirmed: dict[str, str] = {}
    for skill in records.list_skills(db, user_id):
        if skill.verification == "confirmed":
            confirmed[skill.skill_key] = skill
        else:
            unconfirmed[skill.skill_key] = skill.name
    for key, name in resumes.pending_skill_names(db, user_id).items():
        if key not in confirmed:
            unconfirmed.setdefault(key, name)
    return SkillState(confirmed, unconfirmed)


def _months(start: date | None, end: date | None, today: date) -> int | None:
    if start is None:
        return None
    end = end or today
    return max(0, (end.year - start.year) * 12 + end.month - start.month)


def stated_experience_months(db: Session, user_id: UUID, today: date) -> tuple[int, int]:
    """Total months across roles with stated dates (overlaps merged), and how
    many roles had no usable dates."""
    spans: list[tuple[int, int]] = []
    undated = 0
    for row in records.list_records(db, user_id, "experience"):
        if row.start_date is None or (row.end_date is None and not row.is_current):
            undated += 1
            continue
        end = row.end_date or today
        spans.append((row.start_date.year * 12 + row.start_date.month, end.year * 12 + end.month))
    spans.sort()
    total = 0
    current: tuple[int, int] | None = None
    for start, end in spans:
        if current is None or start > current[1]:
            if current:
                total += current[1] - current[0]
            current = (start, end)
        else:
            current = (current[0], max(current[1], end))
    if current:
        total += current[1] - current[0]
    return total, undated


def _skill_status(key: str, state: SkillState, texts: list[Any]) -> dict[str, Any]:
    name = key
    if key in state.confirmed:
        skill = state.confirmed[key]
        evidence = records.evidence_for(skill, texts)
        return {"skill": skill.name, "status": "confirmed", "evidence": evidence}
    if key in state.unconfirmed:
        return {"skill": state.unconfirmed[key], "status": "unconfirmed", "evidence": []}
    return {"skill": name, "status": "missing", "evidence": []}


def _criteria(db: Session, user_id: UUID) -> Criteria | None:
    profile = db.scalar(
        select(PreferenceProfile).where(
            PreferenceProfile.user_id == user_id, PreferenceProfile.is_default.is_(True)
        )
    )
    return profile_criteria(profile) if profile is not None else None


def job_fit(db: Session, user_id: UUID, job: Job, now: datetime) -> dict[str, Any]:
    state = skill_state(db, user_id)
    texts = records.record_texts(db, user_id)
    skills = [_skill_status(records.skill_key(s), state, texts) for s in (job.skills or [])]

    requirements: list[dict[str, Any]] = []
    months, undated = stated_experience_months(db, user_id, now.date())
    education = records.list_records(db, user_id, "education")
    for line in (job.required_qualifications or [])[:20]:
        requirements.append(_requirement(line, state, months, undated, education))

    experience = []
    for row in records.list_records(db, user_id, "experience"):
        similarity = title_similarity(row.title, job.title)
        if similarity >= 0.5:
            experience.append(
                {
                    "id": str(row.id),
                    "title": row.title,
                    "company": row.company,
                    "similarity": round(similarity, 2),
                }
            )
    experience.sort(key=lambda e: -e["similarity"])

    alignment = _alignment(db, user_id, job, now)
    counts = Counter(s["status"] for s in skills)
    return {
        "job_id": str(job.id),
        "job_title": job.title,
        "skills": skills,
        "requirements": requirements,
        "related_experience": experience[:5],
        "stated_experience_months": months,
        "roles_without_dates": undated,
        "alignment": alignment,
        "counts": {k: counts.get(k, 0) for k in ("confirmed", "unconfirmed", "missing")},
        "explanation": _explain(counts, len(skills), experience, alignment),
        "note": GAP_NOTE,
    }


def _requirement(
    line: str, state: SkillState, months: int, undated: int, education: list[Any]
) -> dict[str, Any]:
    text = line.strip()[:300]
    found = [canonical for canonical, pattern in taxonomy.SKILL_PATTERNS if pattern.search(text)]
    found = list(dict.fromkeys(found))
    if found:
        statuses = [
            "confirmed"
            if k in state.confirmed
            else "unconfirmed"
            if k in state.unconfirmed
            else "missing"
            for k in found
        ]
        status = (
            "confirmed"
            if all(s == "confirmed" for s in statuses)
            else "missing"
            if all(s == "missing" for s in statuses)
            else "unconfirmed"
            if "missing" not in statuses
            else "partial"
        )
        return {"text": text, "kind": "skills", "status": status, "skills": found, "detail": None}
    if m := _YEARS_REQ.search(text):
        wanted = int(m.group(1)) * 12
        if months == 0 and undated:
            return {
                "text": text,
                "kind": "years",
                "status": "undetermined",
                "skills": [],
                "detail": "Add start and end dates to your roles to compare.",
            }
        years = round(months / 12, 1)
        status = "confirmed" if months >= wanted else "missing"
        detail = f"Your roles with dates add up to about {years} years in total (any field)."
        return {"text": text, "kind": "years", "status": status, "skills": [], "detail": detail}
    if _DEGREE_REQ.search(text):
        has = [e for e in education if e.qualification]
        status = "confirmed" if has else "missing"
        detail = (
            f"Your profile lists: {has[0].qualification} ({has[0].institution})."
            if has
            else "No qualification is listed in your education."
        )
        return {"text": text, "kind": "education", "status": status, "skills": [], "detail": detail}
    return {
        "text": text,
        "kind": "other",
        "status": "undetermined",
        "skills": [],
        "detail": "This requirement cannot be checked automatically.",
    }


def _alignment(db: Session, user_id: UUID, job: Job, now: datetime) -> list[dict[str, Any]]:
    criteria = _criteria(db, user_id)
    if criteria is None:
        return []
    result = evaluate(facts_for_job(job), criteria, now)
    wanted = {"location", "work_mode", "employment_type", "seniority", "salary"}
    return [
        {"key": d.key, "label": d.label, "status": d.status, "message": d.message}
        for d in result.dimensions
        if d.key in wanted and d.status != "not_applicable"
    ]


def _explain(counts: Counter, total: int, experience: list[Any], alignment: list[Any]) -> str:
    parts: list[str] = []
    if total:
        parts.append(
            f"Your profile shows {counts.get('confirmed', 0)} of the {total} skills this job lists"
            + (
                f", and {counts['unconfirmed']} more from your resume that you have not confirmed"
                if counts.get("unconfirmed")
                else ""
            )
            + "."
        )
    else:
        parts.append("This job does not list specific skills.")
    if experience:
        parts.append(f"Your role “{experience[0]['title']}” has a similar title.")
    unmet = [a["label"] for a in alignment if a["status"] == "unmatched"]
    if unmet:
        parts.append("Differs from your preferences on: " + ", ".join(unmet).lower() + ".")
    return " ".join(parts)


def fit_counts(db: Session, user_id: UUID, jobs: list[Job]) -> dict[str, dict[str, int]]:
    state = skill_state(db, user_id)
    out: dict[str, dict[str, int]] = {}
    for job in jobs:
        keys = list(dict.fromkeys(records.skill_key(s) for s in job.skills or []))
        out[str(job.id)] = {
            "total": len(keys),
            "confirmed": sum(k in state.confirmed for k in keys),
            "unconfirmed": sum(k in state.unconfirmed and k not in state.confirmed for k in keys),
            "missing": sum(k not in state.confirmed and k not in state.unconfirmed for k in keys),
        }
    return out


# --- skill gaps across the active catalogue -------------------------------------------


def target_titles(db: Session, user_id: UUID) -> tuple[list[str], str]:
    criteria = _criteria(db, user_id)
    if criteria and (criteria.titles or criteria.alternative_titles):
        return [*criteria.titles, *criteria.alternative_titles][:12], "preferences"
    roles = records.list_records(db, user_id, "experience")
    if roles:
        return [roles[0].title], "latest_role"
    return [], "none"


def skill_gaps(db: Session, user_id: UUID, settings: Settings, now: datetime) -> dict[str, Any]:
    titles, basis = target_titles(db, user_id)
    if not titles:
        return {
            "target_titles": [],
            "basis": basis,
            "jobs_considered": 0,
            "insufficient_market_data": True,
            "skills": [],
            "note": "Add target job titles in your career preferences to see skill demand.",
        }
    conditions = [
        Job.status.in_(("open", "possibly_stale")),
        Job.duplicate_of_job_id.is_(None),
        is_fresh(now),
    ]
    if not settings.fixture_sources_allowed:
        conditions.append(Job.is_synthetic.is_(False))
    rows = db.execute(
        select(Job.title, Job.skills).where(*conditions).order_by(Job.listed_at.desc()).limit(3000)
    ).all()
    similar = [
        row for row in rows if max(title_similarity(t, row.title) for t in titles) >= SIMILAR_TITLE
    ]
    demand: Counter[str] = Counter()
    for row in similar:
        for key in dict.fromkeys(records.skill_key(s) for s in row.skills or []):
            demand[key] += 1
    state = skill_state(db, user_id)
    texts = records.record_texts(db, user_id)
    sample = len(similar)
    skills = []
    for key, count in demand.most_common(40):
        share = count / sample if sample else 0.0
        if share < GAP_MIN_SHARE and len(skills) >= 10:
            break
        entry = _skill_status(key, state, texts)
        entry.update({"jobs": count, "share": round(share, 2)})
        if entry["status"] != "confirmed":
            entry.pop("evidence")
        skills.append(entry)
    insufficient = sample < MIN_MARKET_SAMPLE
    return {
        "target_titles": titles,
        "basis": basis,
        "jobs_considered": sample,
        "insufficient_market_data": insufficient,
        "skills": skills,
        "note": (
            f"Only {sample} open jobs match your target titles; demand figures are not reliable yet. "
            if insufficient
            else ""
        )
        + GAP_NOTE,
    }


# --- completeness ----------------------------------------------------------------------


def completeness(db: Session, user_id: UUID) -> dict[str, Any]:
    profile = records.get_or_create_profile(db, user_id)
    experience = records.list_records(db, user_id, "experience")
    education = records.list_records(db, user_id, "education")
    skills = records.list_skills(db, user_id)
    languages = records.list_records(db, user_id, "languages")
    extras = records.list_records(db, user_id, "certifications") + records.list_records(
        db, user_id, "projects"
    )
    texts = records.record_texts(db, user_id)
    confirmed = [s for s in skills if s.verification == "confirmed"]
    evidenced = [s for s in confirmed if records.evidence_for(s, texts)]
    criteria = _criteria(db, user_id)
    pending = (
        db.scalar(
            select(func.count())
            .select_from(ResumeExtraction)
            .where(ResumeExtraction.user_id == user_id, ResumeExtraction.decision == "pending")
        )
        or 0
    )
    undated = [e for e in experience if e.start_date is None]

    def section(
        key: str, label: str, weight: int, done: bool, detail: str, action: str
    ) -> dict[str, Any]:
        return {
            "key": key,
            "label": label,
            "weight": weight,
            "done": done,
            "detail": detail,
            "action": action,
        }

    sections = [
        section(
            "intro",
            "Headline and summary",
            10,
            bool(profile.headline and profile.summary),
            "Both a headline and a summary are filled in."
            if profile.headline and profile.summary
            else "Add a one-line headline and a short summary.",
            "/profile",
        ),
        section(
            "experience",
            "Work experience",
            20,
            bool(experience) and not undated,
            f"{len(experience)} role(s)"
            + (f"; {len(undated)} without a start date" if undated else "")
            if experience
            else "Add at least one role, with dates.",
            "/profile/experience",
        ),
        section(
            "education",
            "Education or training",
            10,
            bool(education),
            f"{len(education)} entr{'y' if len(education) == 1 else 'ies'}"
            if education
            else "Add your education or training.",
            "/profile/experience#education",
        ),
        section(
            "skills",
            "Confirmed skills",
            15,
            len(confirmed) >= 3,
            f"{len(confirmed)} confirmed"
            + (
                f", {len(skills) - len(confirmed)} not confirmed"
                if len(skills) > len(confirmed)
                else ""
            ),
            "/profile/skills",
        ),
        section(
            "evidence",
            "Skills backed by experience",
            10,
            len(evidenced) >= min(3, max(1, len(confirmed))) and bool(confirmed),
            f"{len(evidenced)} of {len(confirmed)} confirmed skills appear in a role, project, course or certificate.",
            "/profile/skills",
        ),
        section(
            "languages",
            "Languages",
            5,
            bool(languages),
            f"{len(languages)} language(s)" if languages else "Add the languages you speak.",
            "/profile/experience#languages",
        ),
        section(
            "targets",
            "Target roles",
            15,
            bool(criteria and criteria.titles),
            "Target titles are set."
            if criteria and criteria.titles
            else "Add the job titles you are aiming for.",
            "/profile/preferences",
        ),
        section(
            "where",
            "Where and how you want to work",
            5,
            bool(
                criteria
                and (
                    criteria.countries
                    or criteria.remote_areas
                    or criteria.locations
                    or criteria.work_modes
                )
            ),
            "Location or work mode is set."
            if criteria
            and (
                criteria.countries
                or criteria.remote_areas
                or criteria.locations
                or criteria.work_modes
            )
            else "Add countries, cities or remote/hybrid/on-site.",
            "/profile/preferences",
        ),
        section(
            "availability",
            "Availability",
            5,
            bool(profile.availability),
            "Set." if profile.availability else "Say when you could start.",
            "/profile/preferences",
        ),
        section(
            "extras",
            "Certifications or projects",
            5,
            bool(extras),
            f"{len(extras)} item(s)" if extras else "Optional: add certifications or projects.",
            "/profile/experience#projects",
        ),
    ]
    score = sum(s["weight"] for s in sections if s["done"])
    return {
        "score": score,
        "sections": sections,
        "pending_review_items": pending,
        "unconfirmed_skills": len(skills) - len(confirmed),
        "evidenced_skills": len(evidenced),
        "explanation": (
            "The score adds the weight of each completed section (weights total 100). "
            "It measures how complete your profile is, not your suitability for any job."
        ),
        "improvements": [
            {"label": s["label"], "detail": s["detail"], "action": s["action"]}
            for s in sorted(sections, key=lambda s: -s["weight"])
            if not s["done"]
        ][:5],
    }

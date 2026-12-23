"""Role-specific interview questions from deterministic, inspectable rules.

There is no AI provider in SCREED, so questions come from :class:`RulesProvider`:
templates filled only with text that exists in the job listing or in the
user's own profile. Each question carries the competency it tests, a plain
rationale and the evidence it was built from. Rules never state facts about the
company, never claim experience the profile does not show and never introduce a
technical requirement the listing does not name.

:class:`QuestionProvider` is the extension point: a future provider (for
example a self-hosted model) must return the same :class:`QuestionDraft`
shape, and its output must be labelled with its own ``source``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

RULES_VERSION = "prep-rules-1"
MAX_PER_CATEGORY = 6
MAX_TEXT = 600


@dataclass
class PrepContext:
    """Everything a provider may use. Built from the plan snapshot and profile."""

    job_title: str
    company_name: str | None
    responsibilities: list[str]
    required: list[str]
    preferred: list[str]
    #: [{skill, status: confirmed|unconfirmed|missing, evidence: [{kind,id,label}]}]
    skills: list[dict[str, Any]]
    #: [{id, title, company, achievements: [str]}] newest first
    experience: list[dict[str, Any]]
    related_experience_ids: list[str]
    projects: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class QuestionDraft:
    category: str
    text: str
    competency: str
    rationale: str
    evidence: list[dict[str, Any]]
    rule: str


class QuestionProvider(Protocol):
    name: str

    def generate(self, ctx: PrepContext) -> list[QuestionDraft]: ...


def _clip(value: str, limit: int = 160) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _lower_first(value: str) -> str:
    value = _clip(value.rstrip(". "))
    return value[:1].lower() + value[1:] if value[:2] != value[:2].upper() else value


_KEYWORD_RULES: list[tuple[str, re.Pattern[str], str, str, str]] = [
    (
        "collaboration",
        re.compile(r"\b(mentor|coach|lead|manag|supervis)\w*", re.I),
        "Leadership",
        "Tell me about a time you helped someone else improve their work. What did you do,"
        " and what changed?",
        "The listing mentions leading or mentoring",
    ),
    (
        "collaboration",
        re.compile(r"\b(stakeholder|cross-functional|partner|liaise)\w*", re.I),
        "Stakeholder communication",
        "Describe a time you had to align people with different priorities. How did you"
        " reach agreement?",
        "The listing mentions working with stakeholders or other teams",
    ),
    (
        "behavioural",
        re.compile(r"\b(customer|client|user)s?\b", re.I),
        "Customer focus",
        "Tell me about a time you changed your approach because of feedback from a customer"
        " or user.",
        "The listing mentions customers, clients or users",
    ),
    (
        "situational",
        re.compile(r"\b(incident|on-call|outage|production support)\b", re.I),
        "Working under pressure",
        "A critical system fails outside working hours. Walk me through your first hour.",
        "The listing mentions incidents or on-call work",
    ),
    (
        "behavioural",
        re.compile(r"\b(deadline|fast-paced|priorit)\w*", re.I),
        "Prioritisation",
        "Tell me about a time you had more work than time. How did you decide what to do first?",
        "The listing mentions deadlines, pace or prioritisation",
    ),
]

_CORE: list[tuple[str, str, str]] = [
    (
        "behavioural",
        "Learning from mistakes",
        "Tell me about a mistake you made at work. What did you learn, and what do you do"
        " differently now?",
    ),
    (
        "collaboration",
        "Resolving disagreement",
        "Describe a disagreement with a colleague. How did you handle it, and what was the"
        " outcome?",
    ),
    (
        "situational",
        "Handling ambiguity",
        "You are given a task with unclear requirements and a near deadline. What do you do?",
    ),
]


class RulesProvider:
    """Deterministic templates. Output is labelled ``rules`` (not AI)."""

    name = "rules"

    def generate(self, ctx: PrepContext) -> list[QuestionDraft]:
        out: list[QuestionDraft] = []
        out += self._skills(ctx)
        out += self._responsibilities(ctx)
        out += self._keywords(ctx)
        out += self._experience(ctx)
        out += self._core()
        out.append(
            QuestionDraft(
                "experience",
                f"Why are you interested in this {_clip(ctx.job_title, 120)} role, and how does"
                " it fit your career so far?",
                "Motivation",
                "Asked in almost every interview. Answer from your own reasons; do not rely on"
                " assumptions about the company.",
                [{"kind": "job", "label": _clip(ctx.job_title, 200)}],
                "experience:motivation",
            )
        )
        return _cap(out)

    def _skills(self, ctx: PrepContext) -> list[QuestionDraft]:
        out = []
        for entry in ctx.skills[:8]:
            skill = _clip(str(entry.get("skill", "")), 80)
            if not skill:
                continue
            listed = {"kind": "job_skill", "label": skill}
            status = entry.get("status")
            evidence = [e for e in entry.get("evidence") or [] if e.get("kind") != "certification"]
            if status == "confirmed" and evidence:
                where = evidence[0]
                out.append(
                    QuestionDraft(
                        "technical",
                        f"Walk me through a piece of work where you used {skill}. What was your"
                        " part, and what would you do differently?",
                        skill,
                        f"The listing asks for {skill}, and your profile connects it to"
                        f" “{_clip(str(where.get('label', '')), 120)}”.",
                        [listed, _ev(where)],
                        "technical:confirmed_skill",
                    )
                )
            elif status == "confirmed":
                out.append(
                    QuestionDraft(
                        "technical",
                        f"How have you used {skill}, and how would you apply it in this role?",
                        skill,
                        f"The listing asks for {skill}, and you confirmed it in your profile."
                        " No role or project in your profile mentions it yet; link one if it"
                        " applies.",
                        [listed, {"kind": "skill", "label": skill}],
                        "technical:confirmed_no_evidence",
                    )
                )
            elif status == "unconfirmed":
                out.append(
                    QuestionDraft(
                        "technical",
                        f"The role uses {skill}. Tell me about your experience with it.",
                        skill,
                        f"The listing asks for {skill}. It came from your resume but you have"
                        " not confirmed it, so prepare to describe your real level honestly.",
                        [listed],
                        "technical:unconfirmed_skill",
                    )
                )
            else:
                out.append(
                    QuestionDraft(
                        "technical",
                        f"This role uses {skill}. How would you get up to speed with it?",
                        skill,
                        f"The listing asks for {skill}, which your profile does not show. This"
                        " is not a judgement of your suitability; an honest plan to learn is a"
                        " strong answer.",
                        [listed],
                        "technical:missing_skill",
                    )
                )
        return out

    def _responsibilities(self, ctx: PrepContext) -> list[QuestionDraft]:
        out = []
        for line in ctx.responsibilities[:4]:
            if len(line.split()) < 3:
                continue
            out.append(
                QuestionDraft(
                    "situational",
                    f"In this role you would {_lower_first(line)}. How would you approach that"
                    " in your first months?",
                    "Problem solving",
                    "Taken from the responsibilities in the listing.",
                    [{"kind": "responsibility", "label": _clip(line, 200)}],
                    "situational:responsibility",
                )
            )
        return out

    def _keywords(self, ctx: PrepContext) -> list[QuestionDraft]:
        text = " ".join(ctx.responsibilities + ctx.required + ctx.preferred)
        out = []
        for category, pattern, competency, question, why in _KEYWORD_RULES:
            match = pattern.search(text)
            if match:
                out.append(
                    QuestionDraft(
                        category,
                        question,
                        competency,
                        f"{why} (“{_clip(match.group(0), 40)}”).",
                        [{"kind": "listing_text", "label": _clip(match.group(0), 80)}],
                        f"keyword:{competency.lower().replace(' ', '_')}",
                    )
                )
        return out

    def _experience(self, ctx: PrepContext) -> list[QuestionDraft]:
        related = set(ctx.related_experience_ids)
        ordered = sorted(ctx.experience, key=lambda e: e["id"] not in related)
        out = []
        for row in ordered[:3]:
            label = row["title"] + (f" at {row['company']}" if row.get("company") else "")
            ev = {"kind": "experience", "id": row["id"], "label": _clip(label, 200)}
            achievements = [a for a in row.get("achievements") or [] if a.strip()]
            if achievements:
                quote = _clip(achievements[0], 140)
                out.append(
                    QuestionDraft(
                        "experience",
                        f"Your profile says: “{quote}”. Walk me through it: what was your part,"
                        " and how do you know it worked?",
                        "Impact and ownership",
                        f"Uses an achievement you recorded for {_clip(label, 100)}.",
                        [ev],
                        "experience:achievement",
                    )
                )
            else:
                out.append(
                    QuestionDraft(
                        "experience",
                        f"What did you achieve as {_clip(label, 120)}, and what are you most"
                        " proud of?",
                        "Impact and ownership",
                        "This role is in your profile"
                        + (" and is related to the job title." if row["id"] in related else ".")
                        + " Your profile records no achievements for it yet.",
                        [ev],
                        "experience:role",
                    )
                )
        return out

    def _core(self) -> list[QuestionDraft]:
        return [
            QuestionDraft(
                category,
                question,
                competency,
                "A common interview question for most roles; not specific to this listing.",
                [],
                f"core:{competency.lower().replace(' ', '_')}",
            )
            for category, competency, question in _CORE
        ]


def _ev(entry: dict[str, Any]) -> dict[str, Any]:
    out = {"kind": str(entry.get("kind", "")), "label": _clip(str(entry.get("label", "")), 200)}
    if entry.get("id"):
        out["id"] = str(entry["id"])
    return out


def _cap(drafts: list[QuestionDraft]) -> list[QuestionDraft]:
    seen: set[str] = set()
    per: dict[str, int] = {}
    out = []
    for d in drafts:
        key = d.text.casefold()
        if key in seen or per.get(d.category, 0) >= MAX_PER_CATEGORY:
            continue
        seen.add(key)
        per[d.category] = per.get(d.category, 0) + 1
        d.text = d.text[:MAX_TEXT]
        d.rationale = d.rationale[:MAX_TEXT]
        out.append(d)
    return out


PROVIDERS: dict[str, QuestionProvider] = {"rules": RulesProvider()}


def provider() -> QuestionProvider:
    return PROVIDERS["rules"]


def suggested_tasks(ctx: PrepContext, has_interview: bool) -> list[tuple[str, str]]:
    """(task, priority). What an interview would stumble over first comes first."""
    known = bool(ctx.responsibilities or ctx.required or ctx.preferred or ctx.skills)
    tasks = (
        [("Re-read the listing and note the three requirements you match best", "high")]
        if known
        else [("Add the job description, so the plan fits this role", "high")]
    )
    gaps = [str(s["skill"]) for s in ctx.skills if s.get("status") != "confirmed"][:3]
    tasks += [(f"Prepare an honest answer about {_clip(skill, 80)}", "high") for skill in gaps]
    tasks += [
        ("Draft STAR answers for at least three questions", "high"),
        ("Complete a practice session", "normal"),
        ("Note what you find out about the company, with its source", "normal"),
        ("Prepare two or three questions to ask the interviewer", "normal"),
    ]
    if has_interview:
        tasks.append(("Confirm the interview time, format and location or link", "high"))
    return tasks


def talking_points(ctx: PrepContext) -> list[dict[str, Any]]:
    """Points to make, each resting on something the user recorded themselves."""
    out: list[dict[str, Any]] = []
    for entry in ctx.skills:
        evidence = [e for e in entry.get("evidence") or [] if e.get("kind") != "certification"]
        if entry.get("status") != "confirmed" or not evidence:
            continue
        skill = _clip(str(entry["skill"]), 80)
        out.append(
            {
                "text": f"They ask for {skill}. Show it with “{_clip(str(evidence[0]['label']))}”.",
                "evidence": [{"kind": "job_skill", "label": skill}, _ev(evidence[0])],
            }
        )
    related = set(ctx.related_experience_ids)
    for row in ctx.experience:
        label = row["title"] + (f" at {row['company']}" if row.get("company") else "")
        for achievement in [a for a in row.get("achievements") or [] if a.strip()][:1]:
            if row["id"] in related:
                out.append(
                    {
                        "text": f"From {_clip(label, 120)}: “{_clip(achievement)}”.",
                        "evidence": [
                            {"kind": "experience", "id": row["id"], "label": _clip(label, 200)}
                        ],
                    }
                )
    return out[:6]


def employer_questions(ctx: PrepContext) -> list[dict[str, Any]]:
    """Questions to ask the employer. Those from the listing quote it; the rest are
    general and say so by having no evidence."""
    out = [
        {
            "text": f"The listing mentions “{_clip(line)}”. What does doing that well look like in"
            " the first six months?",
            "evidence": [{"kind": "responsibility", "label": _clip(line, 200)}],
        }
        for line in ctx.responsibilities[:2]
    ]
    out += [
        {
            "text": f"“{_clip(line)}” is listed as a plus. How would I use it in this role?",
            "evidence": [{"kind": "listing_text", "label": _clip(line, 200)}],
        }
        for line in ctx.preferred[:1]
    ]
    general = (
        "Who would I work with most, and how is the team organised?",
        "How do you measure whether someone does well in this role?",
        "What are the next steps, and when can I expect to hear from you?",
    )
    return out + [{"text": text, "evidence": []} for text in general]

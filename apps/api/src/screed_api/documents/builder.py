"""Deterministic resume and cover-letter building from the candidate's own records.

Nothing here is AI and nothing here invents content. Every generated line
carries a ``source`` naming the record and field it came from, plus the
``original`` wording; template wording (the cover letter's fixed phrases) is
marked ``{"kind": "template"}``; lines the user writes have no source and are
shown as "supplied by you". The server keeps sources and originals itself:
a client cannot attach a source to a line it wrote (see ``merge_content``).
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api.candidate import insights, records
from screed_api.intelligence import taxonomy
from screed_api.matching.engine import title_similarity
from screed_api.models import UserIdentity
from screed_api.prep.coach import _OUTCOME

BUILDER_VERSION = "documents-rules-1"
GENERATOR_NOTE = (
    "Built by fixed rules from your own profile and this job listing, not by AI. "
    "Every line shows where it came from; nothing is added that your profile does not say."
)

RESUME_SECTIONS = (
    ("summary", "Summary"),
    ("skills", "Skills"),
    ("experience", "Experience"),
    ("projects", "Projects"),
    ("education", "Education"),
    ("certifications", "Certifications"),
    ("languages", "Languages"),
)
LETTER_SECTIONS = (
    ("opening", "Opening"),
    ("relevance", "Why I am a fit"),
    ("examples", "Examples"),
    ("closing", "Closing"),
)

MAX_SECTIONS = 12
MAX_ENTRIES = 60
MAX_LINES = 40
MAX_LINE_CHARS = 600
MAX_HEADING_CHARS = 300

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_FIGURE = re.compile(r"[$€£]?\d[\d,.]*\s*(%|percent|k\b|m\b|x\b)?", re.I)
PLACEHOLDER = re.compile(r"\[[^\]]{3,}\]")


def _id() -> str:
    return secrets.token_hex(6)


def line(text: str, source: dict[str, Any] | None, *, placeholder: bool = False) -> dict[str, Any]:
    text = text.strip()[:MAX_LINE_CHARS]
    return {
        "id": _id(),
        "text": text,
        "source": source,
        "original": text if source else None,
        "included": True,
        "placeholder": placeholder,
    }


def entry(
    heading: str | None,
    meta: str | None,
    lines: list[dict[str, Any]],
    source: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "id": _id(),
        "heading": (heading or "")[:MAX_HEADING_CHARS] or None,
        "meta": (meta or "")[:MAX_HEADING_CHARS] or None,
        "source": source,
        "included": True,
        "lines": lines,
    }


def _src(kind: str, record_id: UUID | str | None, field_name: str) -> dict[str, Any]:
    return {"kind": kind, "id": str(record_id) if record_id else None, "field": field_name}


def _month(value: date | None) -> str | None:
    return value.strftime("%b %Y") if value else None


def _dates(start: date | None, end: date | None, current: bool = False) -> str | None:
    a, b = _month(start), ("Present" if current else _month(end))
    if a and b:
        return f"{a} – {b}"
    return a or b


# --- job relevance ----------------------------------------------------------------


@dataclass
class Target:
    """What the document is for (a job snapshot), or nothing for a general version."""

    job_title: str | None = None
    company_name: str | None = None
    skills: list[str] = field(default_factory=list)
    required: list[str] = field(default_factory=list)
    preferred: list[str] = field(default_factory=list)
    responsibilities: list[str] = field(default_factory=list)

    @classmethod
    def from_snapshot(
        cls, job_title: str | None, company: str | None, req: dict[str, Any]
    ) -> Target:
        return cls(
            job_title=job_title,
            company_name=company,
            skills=list(req.get("skills") or []),
            required=list(req.get("required") or []),
            preferred=list(req.get("preferred") or []),
            responsibilities=list(req.get("responsibilities") or []),
        )

    def skill_keys(self) -> list[str]:
        keys = [records.skill_key(s) for s in self.skills]
        for text in self.required + self.preferred + self.responsibilities:
            keys += [k for k, p in taxonomy.SKILL_PATTERNS if p.search(text)]
        return list(dict.fromkeys(keys))


def mentions(text: str, keys: list[str]) -> list[str]:
    """Canonical skill keys (from ``keys``) that the text names."""
    found = []
    for key in keys:
        aliases = list(taxonomy.SKILLS.get(key, ())) + [key]
        if any(taxonomy.skill_pattern(a).search(text) for a in aliases if a):
            found.append(key)
    return found


def _score(text: str, keys: list[str]) -> int:
    return len(mentions(text, keys)) if keys else 0


# --- generation ---------------------------------------------------------------------


@dataclass
class Profile:
    header: dict[str, Any]
    summary: str | None
    version: int
    skills: list[Any]
    experience: list[Any]
    projects: list[Any]
    education: list[Any]
    certifications: list[Any]
    languages: list[Any]
    known_skill_keys: set[str]


def load_profile(db: Session, user_id: UUID) -> Profile:
    profile = records.get_or_create_profile(db, user_id)
    state = insights.skill_state(db, user_id)
    skills = records.list_skills(db, user_id)
    email = db.scalar(
        select(UserIdentity.provider_subject).where(
            UserIdentity.user_id == user_id, UserIdentity.provider == "email"
        )
    )
    return Profile(
        header={
            "name": profile.display_name or None,
            "headline": profile.headline or None,
            # Employers need a way to reply: the account's own email, when it has one.
            "links": [*filter(None, [email]), *(profile.profile_urls or [])][:4],
        },
        summary=profile.summary,
        version=profile.version,
        skills=[s for s in skills if s.verification == "confirmed"],
        experience=records.list_records(db, user_id, "experience"),
        projects=records.list_records(db, user_id, "projects"),
        education=records.list_records(db, user_id, "education"),
        certifications=records.list_records(db, user_id, "certifications"),
        languages=records.list_records(db, user_id, "languages"),
        known_skill_keys=set(state.confirmed) | set(state.unconfirmed),
    )


def _experience_lines(row: Any, keys: list[str]) -> list[dict[str, Any]]:
    out = [
        line(text, _src("experience", row.id, f"achievement:{i}"))
        for i, text in enumerate(row.achievements or [])
        if text and text.strip()
    ]
    if row.description:
        for i, sentence in enumerate(_SENTENCE.split(row.description.strip())):
            if sentence.strip():
                out.append(line(sentence, _src("experience", row.id, f"description:{i}")))
    # Most job-relevant first; stable, so the user's own order breaks ties.
    out.sort(key=lambda item: -_score(item["text"], keys))
    return out[:MAX_LINES]


def build_resume(profile: Profile, target: Target) -> dict[str, Any]:
    keys = target.skill_keys()
    sections: dict[str, list[dict[str, Any]]] = {k: [] for k, _ in RESUME_SECTIONS}
    if profile.summary and profile.summary.strip():
        sections["summary"].append(
            entry(None, None, [line(profile.summary, _src("profile", None, "summary"))], None)
        )
    skills = sorted(profile.skills, key=lambda s: (s.skill_key not in keys, s.name.casefold()))
    if skills:
        sections["skills"].append(
            entry(
                None,
                None,
                [line(s.name, _src("skill", s.id, "name")) for s in skills[:MAX_LINES]],
                None,
            )
        )
    for row in profile.experience[:MAX_ENTRIES]:
        heading = row.title + (f" — {row.company}" if row.company else "")
        meta = " · ".join(
            filter(None, [_dates(row.start_date, row.end_date, row.is_current), row.location])
        )
        sections["experience"].append(
            entry(
                heading,
                meta or None,
                _experience_lines(row, keys),
                _src("experience", row.id, "role"),
            )
        )
    for row in sorted(profile.projects, key=lambda r: -_score(_project_text(r), keys))[
        :MAX_ENTRIES
    ]:
        lines = [
            line(s, _src("project", row.id, f"description:{i}"))
            for i, s in enumerate(_SENTENCE.split((row.description or "").strip()))
            if s.strip()
        ]
        if row.skills:
            lines.append(
                line("Skills: " + ", ".join(row.skills), _src("project", row.id, "skills"))
            )
        sections["projects"].append(
            entry(row.name, row.url, lines[:MAX_LINES], _src("project", row.id, "project"))
        )
    for row in profile.education[:MAX_ENTRIES]:
        qual = ", ".join(filter(None, [row.qualification, row.field_of_study]))
        heading = (qual + " — " if qual else "") + row.institution
        meta = " · ".join(filter(None, [_dates(row.start_date, row.end_date), row.grade]))
        sections["education"].append(
            entry(heading, meta or None, [], _src("education", row.id, "education"))
        )
    for row in profile.certifications[:MAX_ENTRIES]:
        heading = row.name + (f" — {row.issuer}" if row.issuer else "")
        sections["certifications"].append(
            entry(
                heading, _month(row.issued_on), [], _src("certification", row.id, "certification")
            )
        )
    if profile.languages:
        sections["languages"].append(
            entry(
                None,
                None,
                [
                    line(
                        r.language + (f" ({r.proficiency})" if r.proficiency else ""),
                        _src("language", r.id, "language"),
                    )
                    for r in profile.languages[:MAX_LINES]
                ],
                None,
            )
        )
    return {
        "kind": "resume",
        "header": dict(profile.header),
        "sections": [
            {"key": key, "title": title, "included": bool(sections[key]), "entries": sections[key]}
            for key, title in RESUME_SECTIONS
        ],
    }


def _project_text(row: Any) -> str:
    return " ".join([row.name, row.description or "", *(row.skills or [])])


def build_cover_letter(profile: Profile, target: Target) -> dict[str, Any]:
    """Fixed template phrases plus the candidate's own most relevant evidence.

    Employer facts are limited to the listing's job title and company name.
    Where the profile cannot supply something, a bracketed placeholder asks the
    user to write it; placeholders are flagged until replaced.
    """
    keys = target.skill_keys()
    tpl = {"kind": "template", "id": None, "field": "wording"}
    role = target.job_title or "this role"
    at = f" at {target.company_name}" if target.company_name else ""
    team = f"{target.company_name} hiring team" if target.company_name else "hiring team"
    salutation = line(f"Dear {team},", tpl)
    opening = [line(f"I am writing to apply for the {role} position{at}.", tpl)]
    if profile.header.get("headline"):
        headline = profile.header["headline"].strip().rstrip(".")
        opening.append(line(f"My background: {headline}.", _src("profile", None, "headline")))

    matched = [s for s in profile.skills if s.skill_key in keys]
    relevance: list[dict[str, Any]] = []
    if matched:
        names = ", ".join(s.name for s in matched[:6])
        relevance.append(
            line(
                f"Your listing asks for skills I already have: {names}.",
                {"kind": "skill", "id": None, "field": "matched_skills"},
            )
        )
    related = (
        [r for r in profile.experience if title_similarity(r.title, target.job_title or "") >= 0.5]
        if target.job_title
        else []
    )
    if related:
        r = related[0]
        relevance.append(
            line(
                f"My experience as {r.title}"
                + (f" at {r.company}" if r.company else "")
                + " is closely related to this role.",
                _src("experience", r.id, "role"),
            )
        )
    relevance.append(
        line(
            "[Explain in your own words why this role and employer interest you.]",
            None,
            placeholder=True,
        )
    )

    candidates: list[tuple[int, dict[str, Any]]] = []
    for row in profile.experience:
        for i, text in enumerate(row.achievements or []):
            if text and text.strip():
                item = line(text, _src("experience", row.id, f"achievement:{i}"))
                candidates.append((_score(text, keys), item))
    for row in profile.projects:
        if row.description and row.description.strip():
            first = _SENTENCE.split(row.description.strip())[0]
            item = line(f"{row.name}: {first}", _src("project", row.id, "description:0"))
            candidates.append((_score(_project_text(row), keys), item))
    candidates.sort(key=lambda c: -c[0])
    examples = [item for _, item in candidates[:3]]
    if examples:
        relevance.append(line("Some examples from my work:", tpl))
    if not examples:
        examples = [
            line(
                "[Add an example from your experience. Add achievements to your profile to have them suggested here.]",
                None,
                placeholder=True,
            )
        ]

    closing = [
        line(
            "Thank you for considering my application. I would welcome the chance to discuss how I could contribute.",
            tpl,
        )
    ]
    content = {"opening": opening, "relevance": relevance, "examples": examples, "closing": closing}
    return {
        "kind": "cover_letter",
        "header": dict(profile.header),
        "recipient": {"company": target.company_name, "role": target.job_title},
        "sections": [
            {
                "key": key,
                "title": title,
                "included": True,
                "entries": [
                    *([entry(None, None, [salutation], None)] if key == "opening" else []),
                    entry(None, None, content[key], None),
                ],
            }
            for key, title in LETTER_SECTIONS
        ],
    }


# --- saving edits ---------------------------------------------------------------------


def _index(content: dict[str, Any]) -> tuple[dict[str, dict], dict[str, dict]]:
    entries: dict[str, dict] = {}
    lines: dict[str, dict] = {}
    for section in content.get("sections", []):
        for e in section.get("entries", []):
            entries[e["id"]] = e
            for item in e.get("lines", []):
                lines[item["id"]] = item
    return entries, lines


def merge_content(previous: dict[str, Any], submitted: dict[str, Any]) -> dict[str, Any]:
    """The submitted content, with sources and originals taken from the previous
    version by id. Unknown ids become the user's own lines (no source); the
    header and recipient keep only known keys. The client cannot claim a source."""
    prev_entries, prev_lines = _index(previous)
    sections = []
    for s in submitted.get("sections", [])[:MAX_SECTIONS]:
        entries = []
        for e in s.get("entries", [])[:MAX_ENTRIES]:
            old = prev_entries.get(str(e.get("id")))
            lines = []
            for item in e.get("lines", [])[:MAX_LINES]:
                text = str(item.get("text") or "").strip()[:MAX_LINE_CHARS]
                if not text:
                    continue
                known = prev_lines.get(str(item.get("id")))
                lines.append(
                    {
                        "id": known["id"] if known else _id(),
                        "text": text,
                        "source": known["source"] if known else None,
                        "original": known["original"] if known else None,
                        "included": bool(item.get("included", True)),
                        "placeholder": bool(known and known.get("placeholder"))
                        and bool(PLACEHOLDER.search(text)),
                    }
                )
            entries.append(
                {
                    "id": old["id"] if old else _id(),
                    "heading": (str(e.get("heading") or "").strip()[:MAX_HEADING_CHARS] or None),
                    "meta": (str(e.get("meta") or "").strip()[:MAX_HEADING_CHARS] or None),
                    "source": old["source"] if old else None,
                    "original_heading": (
                        old.get("original_heading", old.get("heading")) if old else None
                    ),
                    "included": bool(e.get("included", True)),
                    "lines": lines,
                }
            )
        sections.append(
            {
                "key": str(s.get("key") or "custom")[:40],
                "title": str(s.get("title") or "Section").strip()[:80] or "Section",
                "included": bool(s.get("included", True)),
                "entries": entries,
            }
        )
    header = submitted.get("header") or {}
    out = {
        "kind": previous.get("kind"),
        "header": {
            "name": (str(header.get("name") or "").strip()[:120] or None),
            "headline": (str(header.get("headline") or "").strip()[:200] or None),
            "links": [str(x).strip()[:300] for x in (header.get("links") or []) if str(x).strip()][
                :4
            ],
        },
        "sections": sections,
    }
    if previous.get("kind") == "cover_letter":
        out["recipient"] = previous.get("recipient") or {}
    return out


# --- checks, suggestions, comparison ---------------------------------------------------


def _included_lines(content: dict[str, Any]):
    for section in content.get("sections", []):
        if not section.get("included", True):
            continue
        for e in section.get("entries", []):
            if not e.get("included", True):
                continue
            for item in e.get("lines", []):
                if item.get("included", True):
                    yield section, e, item


def included_text(content: dict[str, Any]) -> str:
    parts = []
    for section in content.get("sections", []):
        if not section.get("included", True):
            continue
        for e in section.get("entries", []):
            if e.get("included", True):
                parts += [e.get("heading") or "", e.get("meta") or ""]
                parts += [i["text"] for i in e.get("lines", []) if i.get("included", True)]
    return " ".join(parts)


def claims(content: dict[str, Any], known_skill_keys: set[str]) -> list[dict[str, Any]]:
    """Wording that the profile does not support: figures or skills in text the
    user wrote or changed that are not in the original record text. These are
    not blocked (the user may supply facts) but are shown as theirs to verify."""
    out: list[dict[str, Any]] = []
    all_keys = [k for k, _ in taxonomy.SKILL_PATTERNS]
    for section, _e, item in _included_lines(content):
        text, original = item["text"], item.get("original")
        if item.get("source") and item["source"].get("kind") == "template":
            original = original or ""
        if original is not None and text == original:
            continue
        if item.get("placeholder"):
            out.append(
                {
                    "line_id": item["id"],
                    "section": section["key"],
                    "kind": "placeholder",
                    "message": "Placeholder still to be written in your own words.",
                }
            )
            continue
        base = original or ""
        figures = [m.group(0).strip() for m in _FIGURE.finditer(text) if m.group(0).strip()]
        new_figures = [f for f in figures if f not in base]
        if new_figures:
            out.append(
                {
                    "line_id": item["id"],
                    "section": section["key"],
                    "kind": "figure",
                    "message": "Figures not in your profile: "
                    + ", ".join(dict.fromkeys(new_figures))
                    + ". Keep them only if they are accurate.",
                }
            )
        unknown = [
            k
            for k in mentions(text, all_keys)
            if k not in known_skill_keys and k not in mentions(base, [k])
        ]
        if unknown:
            out.append(
                {
                    "line_id": item["id"],
                    "section": section["key"],
                    "kind": "skill",
                    "message": "Skills not in your profile: "
                    + ", ".join(unknown)
                    + ". Add them to your profile if you have them.",
                }
            )
    return out


def suggestions(content: dict[str, Any], profile: Profile, target: Target) -> list[dict[str, Any]]:
    """Rule-based suggestions. They point at changes; they never write facts."""
    out: list[dict[str, Any]] = []
    keys = target.skill_keys()
    text = included_text(content)

    def add(code: str, message: str, section: str | None = None, ref: str | None = None) -> None:
        out.append(
            {"code": code, "message": message, "section": section, "ref": ref, "source": "rules"}
        )

    links = (content.get("header") or {}).get("links") or []
    if not any("@" in text or len(re.sub(r"\D", "", text)) >= 7 for text in links):
        add(
            "contact_missing",
            "Add your email address or phone number under Links, so employers can reply.",
        )
    by_key = {s["key"]: s for s in content.get("sections", [])}
    if content.get("kind") == "resume":
        if not profile.summary:
            add(
                "summary_missing",
                "Add a short summary to your profile to open the resume.",
                "summary",
            )
        confirmed = {s.skill_key: s.name for s in profile.skills}
        for key in keys:
            if key in confirmed and not mentions(text, [key]):
                add(
                    "skill_not_shown",
                    f"The listing asks for {confirmed[key]}, which you confirmed, but this version does not show it.",
                    "skills",
                    key,
                )
        exp = by_key.get("experience")
        if exp and exp.get("included", True):
            weak = 0
            for e in exp.get("entries", []):
                if e.get("included", True) and not [
                    i for i in e["lines"] if i.get("included", True)
                ]:
                    add(
                        "role_without_detail",
                        f"“{e.get('heading')}” has no achievements. Add them in your profile.",
                        "experience",
                        e["id"],
                    )
                for item in e.get("lines", []):
                    if not item.get("included", True):
                        continue
                    if len(item["text"]) > 220:
                        add(
                            "line_long",
                            "This line is long. Consider splitting it.",
                            "experience",
                            item["id"],
                        )
                    elif not _OUTCOME.search(item["text"]) and weak < 5:
                        weak += 1
                        add(
                            "line_outcome",
                            "Say what changed as a result, if you know it.",
                            "experience",
                            item["id"],
                        )
        for skey in ("experience", "skills"):
            s = by_key.get(skey)
            if s is not None and s.get("entries") and not s.get("included", True):
                add("section_hidden", f"The {s['title']} section is hidden.", skey)
    else:
        if target.company_name is None:
            add(
                "no_company",
                "The listing does not name the employer; the letter does not guess one.",
                "opening",
            )
    return out


def comparison(first: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """What changed since the generated version: edits, additions, exclusions."""
    _, first_lines = _index(first)
    _, cur_lines = _index(current)
    edited, added, excluded = [], [], []
    for item in cur_lines.values():
        if item.get("source") is None:
            added.append({"line_id": item["id"], "text": item["text"]})
        elif item.get("original") is not None and item["text"] != item["original"]:
            edited.append(
                {"line_id": item["id"], "original": item["original"], "text": item["text"]}
            )
        if not item.get("included", True):
            excluded.append({"line_id": item["id"], "text": item["text"]})
    removed = [
        {"line_id": lid, "text": item["text"]}
        for lid, item in first_lines.items()
        if lid not in cur_lines
    ]
    shown_first = {s["key"] for s in first.get("sections", []) if s.get("included", True)}
    hidden_sections = [
        s["title"]
        for s in current.get("sections", [])
        if not s.get("included", True) and s["key"] in shown_first
    ]
    return {
        "edited": edited,
        "added": added,
        "excluded": excluded,
        "removed": removed,
        "hidden_sections": hidden_sections,
        "order": [s["key"] for s in current.get("sections", [])],
        "first_order": [s["key"] for s in first.get("sections", [])],
    }

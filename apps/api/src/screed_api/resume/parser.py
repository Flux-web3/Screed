"""Rule-based resume field detection.

Deterministic and local: section headings split the text, then per-section
rules pick out entries. The rules only copy what the document says. A field
the document does not state stays ``None``; nothing is inferred (no seniority,
no proficiency, no years per skill, no dates from context). Every item carries
a confidence, the rule that produced it and the line it came from, and goes to
the user for review before anything enters the profile.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from screed_api.intelligence import taxonomy
from screed_api.preferences import canonical_skill

PARSER_VERSION = "resume-rules-1"
EXCERPT_CHARS = 300

SECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "experience",
        re.compile(
            r"^(work |professional |employment |relevant )?(experience|history|employment"
            r"|work history|career history)$",
            re.I,
        ),
    ),
    (
        "education",
        re.compile(r"^(education|academic background|qualifications|education & training)$", re.I),
    ),
    (
        "skill",
        re.compile(
            r"^(skills|technical skills|core skills|key skills|competencies|core competencies|tools)$",
            re.I,
        ),
    ),
    (
        "certification",
        re.compile(
            r"^(certifications?|licen[cs]es?( (and|&) certifications?)?|training|courses)$", re.I
        ),
    ),
    ("project", re.compile(r"^(projects|personal projects|selected projects|portfolio)$", re.I)),
    ("language", re.compile(r"^(languages|language skills)$", re.I)),
    (
        "summary",
        re.compile(r"^(summary|profile|professional summary|about( me)?|objective)$", re.I),
    ),
)

MONTHS = {
    m: i + 1
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ]
    )
    for m in names
}
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_POINT = rf"(?:{_MONTH}\s+\d{{4}}|\d{{1,2}}/\d{{4}}|\d{{4}})"
DATE_RANGE = re.compile(
    rf"(?P<start>{_POINT})\s*(?:-|–|—|to|until)\s*(?P<end>{_POINT}|present|current|now|today)",
    re.I,
)
YEAR = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+?\d[\d ()-]{7,}\d")
URL = re.compile(
    r"(?:https?://|www\.)[^\s,;|<>]+|(?:linkedin\.com|github\.com|gitlab\.com)/[^\s,;|<>]+", re.I
)
BULLET = re.compile(r"^(?:[•●▪◦‣\-*–]|\d+[.)])\s+")
SPLITTERS = re.compile(r"\s+(?:—|–|-|\||@|at)\s+|,\s+")

DEGREE = re.compile(
    r"\b(ph\.?d|doctorate|doctor of|master(?:'s)?|m\.?sc|m\.?s\.|m\.?a\.|mba|m\.?eng|bachelor(?:'s)?|"
    r"b\.?sc|b\.?s\.|b\.?a\.|b\.?eng|associate(?:'s)? degree|diploma|certificate|high school|a-levels?|gcse)\b",
    re.I,
)
INSTITUTION = re.compile(
    r"\b(university|college|institute|school|academy|polytechnic|universidad|universit[eé])\b", re.I
)

LANGUAGES = {
    "english", "spanish", "french", "german", "italian", "portuguese", "dutch", "swedish",
    "norwegian", "danish", "finnish", "polish", "czech", "slovak", "hungarian", "romanian",
    "bulgarian", "greek", "turkish", "russian", "ukrainian", "arabic", "hebrew", "persian",
    "farsi", "urdu", "hindi", "bengali", "punjabi", "tamil", "telugu", "marathi", "gujarati",
    "chinese", "mandarin", "cantonese", "japanese", "korean", "vietnamese", "thai",
    "indonesian", "malay", "filipino", "tagalog", "swahili", "amharic", "yoruba", "hausa",
    "igbo", "zulu", "afrikaans", "serbian", "croatian", "bosnian", "slovenian", "lithuanian",
    "latvian", "estonian", "catalan", "basque", "irish", "welsh",
}  # fmt: skip
LANGUAGE_LEVELS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(native|mother tongue|bilingual|first language)\b", re.I), "native"),
    (
        re.compile(r"\b(fluent|full professional|professional|advanced|proficient|c1|c2)\b", re.I),
        "professional",
    ),
    (
        re.compile(r"\b(conversational|intermediate|working knowledge|b1|b2)\b", re.I),
        "conversational",
    ),
    (re.compile(r"\b(basic|beginner|elementary|limited|a1|a2)\b", re.I), "basic"),
)


@dataclass
class Item:
    section: str
    payload: dict[str, Any]
    confidence: float
    rule: str
    excerpt: str | None


@dataclass
class ParseResult:
    items: list[Item] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _excerpt(*lines: str) -> str:
    return " / ".join(line for line in lines if line)[:EXCERPT_CHARS]


def _point(raw: str) -> tuple[date | None, str | None]:
    """A date the document states, and how precisely (``month``/``year``)."""
    raw = raw.strip().casefold().rstrip(".")
    if raw in ("present", "current", "now", "today"):
        return None, "present"
    if m := re.fullmatch(r"(\d{1,2})/(\d{4})", raw):
        month, year = int(m.group(1)), int(m.group(2))
        return (date(year, month, 1), "month") if 1 <= month <= 12 else (None, None)
    if m := re.fullmatch(r"([a-z]+)\.?\s+(\d{4})", raw):
        month = MONTHS.get(m.group(1))
        return (date(int(m.group(2)), month, 1), "month") if month else (None, None)
    if re.fullmatch(r"\d{4}", raw):
        return date(int(raw), 1, 1), "year"
    return None, None


def _dates(match: re.Match[str]) -> dict[str, Any]:
    start, start_precision = _point(match.group("start"))
    end, end_precision = _point(match.group("end"))
    current = end_precision == "present"
    if start and end and end < start:
        return {
            "start_date": None,
            "end_date": None,
            "is_current": False,
            "date_text": match.group(0),
        }
    return {
        "start_date": start.isoformat() if start else None,
        "start_precision": start_precision,
        "end_date": end.isoformat() if end else None,
        "end_precision": None if current else end_precision,
        "is_current": current,
        "date_text": match.group(0),
    }


def _heading(line: str) -> str | None:
    clean = line.strip().strip(":").strip()
    if not clean or len(clean) > 40:
        return None
    for section, pattern in SECTION_PATTERNS:
        if pattern.match(clean):
            return section
    return None


def split_sections(text: str) -> tuple[list[str], dict[str, list[str]]]:
    """The lines before the first heading, and each section's lines."""
    preamble: list[str] = []
    sections: dict[str, list[str]] = {}
    current: list[str] = preamble
    for line in text.split("\n"):
        section = _heading(line)
        if section:
            current = sections.setdefault(section, [])
            continue
        current.append(line)
    return preamble, sections


def _blocks(lines: list[str]) -> list[list[str]]:
    blocks: list[list[str]] = []
    block: list[str] = []
    for line in lines:
        if not line.strip():
            if block:
                blocks.append(block)
                block = []
            continue
        block.append(line.strip())
    if block:
        blocks.append(block)
    return blocks


def _mentioned_skills(text: str) -> list[str]:
    found: list[str] = []
    for canonical, pattern in taxonomy.SKILL_PATTERNS:
        if canonical not in found and pattern.search(text):
            found.append(canonical)
    return found


# --- per-section rules -------------------------------------------------------


def _contact(preamble: list[str], text: str) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for match in URL.finditer(text):
        url = match.group(0).rstrip(".)")
        if not url.lower().startswith("http"):
            url = "https://" + url
        if url.lower() in seen or len(url) > 300:
            continue
        seen.add(url.lower())
        items.append(Item("contact", {"kind": "url", "value": url}, 0.9, "contact:url", url))
    # Email and phone are detected only to report them: they are never kept
    # (the account already has an email; the profile has no phone field).
    return items


def _headline_and_summary(preamble: list[str], sections: dict[str, list[str]]) -> list[Item]:
    items: list[Item] = []
    candidates = [
        line
        for line in preamble[1:4]
        if line and not EMAIL.search(line) and not PHONE.search(line) and not URL.search(line)
    ]
    if candidates and 3 <= len(candidates[0]) <= 160 and not DATE_RANGE.search(candidates[0]):
        items.append(
            Item("headline", {"headline": candidates[0]}, 0.45, "headline:preamble", candidates[0])
        )
    summary_lines = [line for line in sections.get("summary", []) if line.strip()]
    if summary_lines:
        summary = " ".join(summary_lines)[:2000]
        items.append(
            Item("summary", {"summary": summary}, 0.75, "summary:section", _excerpt(summary))
        )
    return items


def _split_header(header: str) -> tuple[str | None, str | None]:
    parts = [p.strip(" ,|") for p in SPLITTERS.split(header, maxsplit=1) if p and p.strip(" ,|")]
    if not parts:
        return None, None
    title = parts[0][:200]
    company = parts[1][:200] if len(parts) > 1 else None
    return title, company


def _experience(lines: list[str]) -> tuple[list[Item], bool]:
    items: list[Item] = []
    entry: dict[str, Any] | None = None
    entry_lines: list[str] = []
    previous: str | None = None

    def close() -> None:
        if entry is None:
            return
        achievements = entry.pop("_bullets")
        notes = entry.pop("_notes")
        entry["achievements"] = achievements[:20]
        entry["description"] = " ".join(notes)[:4000] or None
        entry["skills_mentioned"] = _mentioned_skills(" ".join([*achievements, *notes]))
        confidence = 0.8 if entry["title"] and entry["company"] and entry["start_date"] else 0.55
        items.append(
            Item(
                "experience", entry, confidence, "experience:date_range", _excerpt(*entry_lines[:2])
            )
        )

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        match = DATE_RANGE.search(line)
        if match and not BULLET.match(line):
            header = (line[: match.start()] + " " + line[match.end() :]).strip(" ,|–—-()")
            if not header and previous:
                # The line before the dates is this entry's header: take it
                # back from the entry it was attached to.
                header = previous
                if entry is not None:
                    if entry["_notes"] and entry["_notes"][-1] == previous:
                        entry["_notes"].pop()
                    elif entry["company"] == previous:
                        entry["company"] = None
            close()
            title, company = _split_header(header) if header else (None, None)
            entry = {
                "title": title,
                "company": company,
                "location": None,
                **_dates(match),
                "_bullets": [],
                "_notes": [],
            }
            entry_lines = [header or "", match.group(0)]
        elif entry is not None:
            if BULLET.match(line):
                entry["_bullets"].append(BULLET.sub("", line)[:500])
            elif (
                entry["company"] is None
                and not entry["_bullets"]
                and not entry["_notes"]
                and len(line) <= 120
            ):
                entry["company"] = line[:200]
                entry_lines.append(line)
            else:
                entry["_notes"].append(line)
        previous = line
    close()
    return items, bool([line for line in lines if line.strip()])


def _education(lines: list[str]) -> list[Item]:
    items: list[Item] = []
    for block in _blocks(lines):
        text = " ".join(block)
        degree = DEGREE.search(text)
        institution = next((line for line in block if INSTITUTION.search(line)), None)
        if not degree and not institution:
            continue
        qualification = None
        field_of_study = None
        if degree:
            source = next(line for line in block if DEGREE.search(line))
            clause = DATE_RANGE.sub("", source)
            clause = YEAR.sub("", clause).strip(" ,|–—-()")
            if institution and institution in clause and clause != institution:
                clause = clause.replace(institution, "").strip(" ,|–—-")
            qualification = clause[:200] or None
            if m := re.search(r"\b(?:in|of)\s+([A-Z][\w&/ ,.-]{2,80})", source):
                field_of_study = m.group(1).strip(" ,.")
        if institution:
            institution = YEAR.sub("", DATE_RANGE.sub("", institution)).strip(" ,|–—-()")[:200]
        range_match = DATE_RANGE.search(text)
        years = YEAR.findall(text)
        start = end = None
        if range_match:
            dates = _dates(range_match)
            start, end = dates["start_date"], dates["end_date"]
        elif len(years) == 1:
            end = date(int(years[0]), 1, 1).isoformat()
        confidence = 0.8 if institution and qualification else 0.5
        items.append(
            Item(
                "education",
                {
                    "institution": institution or None,
                    "qualification": qualification,
                    "field_of_study": field_of_study,
                    "start_date": start,
                    "end_date": end,
                },
                confidence,
                "education:keywords",
                _excerpt(*block[:3]),
            )
        )
    return items


def _skill_tokens(lines: list[str]) -> list[str]:
    tokens: list[str] = []
    for line in lines:
        line = BULLET.sub("", line.strip())
        if ":" in line and len(line.split(":", 1)[0]) <= 30:
            line = line.split(":", 1)[1]
        for token in re.split(r"[,;|•·/]|\s{2,}", line):
            token = token.strip(" .()-")
            if 1 <= len(token) <= 40 and len(token.split()) <= 4 and not YEAR.fullmatch(token):
                tokens.append(token)
    return tokens


def _skills(section_lines: list[str], other_text: str) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for token in _skill_tokens(section_lines):
        key = canonical_skill(token)
        if key in seen:
            continue
        seen.add(key)
        known = key in taxonomy.SKILLS
        items.append(
            Item(
                "skill",
                {"name": key if known else token, "listed_in": "skills"},
                0.85 if known else 0.6,
                "skill:section" if known else "skill:section_unrecognized",
                token,
            )
        )
    for canonical in _mentioned_skills(other_text):
        if canonical in seen:
            continue
        seen.add(canonical)
        items.append(
            Item(
                "skill",
                {"name": canonical, "listed_in": "mentioned"},
                0.4,
                "skill:mention",
                canonical,
            )
        )
    return items


def _certifications(lines: list[str]) -> list[Item]:
    items: list[Item] = []
    for raw in lines:
        line = BULLET.sub("", raw.strip())
        if not line or len(line) > 200:
            continue
        years = YEAR.findall(line)
        name = YEAR.sub("", line).strip(" ,|–—-()")
        issuer = None
        parts = [p for p in SPLITTERS.split(name, maxsplit=1) if p.strip()]
        if len(parts) == 2:
            name, issuer = parts[0].strip(), parts[1].strip(" ,()")
        if len(name) < 2:
            continue
        items.append(
            Item(
                "certification",
                {
                    "name": name[:200],
                    "issuer": issuer[:200] if issuer else None,
                    "issued_on": date(int(years[0]), 1, 1).isoformat() if years else None,
                },
                0.7 if issuer else 0.55,
                "certification:line",
                _excerpt(line),
            )
        )
    return items


def _projects(lines: list[str]) -> list[Item]:
    items: list[Item] = []
    for block in _blocks(lines):
        first = BULLET.sub("", block[0])
        url_match = URL.search(" ".join(block))
        name = URL.sub("", first).strip(" ,|–—-:()")
        if " - " in name or " — " in name or ":" in name:
            name = re.split(r"\s+[-—]\s+|:", name, maxsplit=1)[0].strip()
        if len(name) < 2:
            continue
        rest = [BULLET.sub("", line) for line in block[1:]]
        tail = first[len(name) :].strip(" -—:")
        description = " ".join(x for x in [URL.sub("", tail).strip(), *rest] if x)[:4000] or None
        url = url_match.group(0).rstrip(".)") if url_match else None
        if url and not url.lower().startswith("http"):
            url = "https://" + url
        items.append(
            Item(
                "project",
                {
                    "name": name[:200],
                    "description": description,
                    "url": url,
                    "skills": _mentioned_skills(" ".join(block)),
                },
                0.6,
                "project:block",
                _excerpt(*block[:2]),
            )
        )
    return items


def _languages(lines: list[str]) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for line in lines:
        for chunk in re.split(r"[,;|•]", BULLET.sub("", line)):
            words = re.findall(r"[A-Za-z]+", chunk)
            name = next((w for w in words if w.casefold() in LANGUAGES), None)
            if not name or name.casefold() in seen:
                continue
            seen.add(name.casefold())
            level = next((lvl for pattern, lvl in LANGUAGE_LEVELS if pattern.search(chunk)), None)
            items.append(
                Item(
                    "language",
                    {"language": name.capitalize(), "proficiency": level},
                    0.8 if level else 0.65,
                    "language:list",
                    chunk.strip()[:EXCERPT_CHARS],
                )
            )
    return items


def parse(text: str) -> ParseResult:
    result = ParseResult()
    preamble, sections = split_sections(text)
    if not sections:
        result.warnings.append("no_sections_found")
    result.items.extend(_contact(preamble, text))
    result.items.extend(_headline_and_summary(preamble, sections))

    experience_items, had_experience = _experience(sections.get("experience", []))
    if had_experience and not experience_items:
        result.warnings.append("no_experience_entries")
    if "experience" not in sections:
        result.warnings.append("no_experience_section")
    result.items.extend(experience_items)

    education_items = _education(sections.get("education", []))
    if sections.get("education") and not education_items:
        result.warnings.append("no_education_entries")
    result.items.extend(education_items)

    other = "\n".join(
        line
        for name, lines in sections.items()
        if name in ("experience", "project", "summary")
        for line in lines
    )
    result.items.extend(_skills(sections.get("skill", []), other))
    result.items.extend(_certifications(sections.get("certification", [])))
    result.items.extend(_projects(sections.get("project", [])))
    result.items.extend(_languages(sections.get("language", [])))
    if EMAIL.search(text) or PHONE.search(text):
        result.warnings.append("contact_details_not_kept")
    if not result.items:
        result.warnings.append("nothing_recognized")
    return result

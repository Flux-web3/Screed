"""The education an advert asks for, beside what the user's profile lists (D-180).

Shown on the job's page and nowhere else: it changes no score and hides no job. An advert
that says "or equivalent experience" or names a degree only as a plus asks for none.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: Lowest first. The names are those of ``user_profiles.education_level``.
LEVELS = ("secondary", "vocational", "associate", "bachelor", "master", "doctorate")
LABELS = {
    "secondary": "secondary school",
    "vocational": "an OND, NCE or vocational diploma",
    "associate": "an HND or similar",
    "bachelor": "a bachelor's degree",
    "master": "a master's degree",
    "doctorate": "a doctorate",
}

#: Abbreviations count only in capitals or with dots: "ond" and "ma" are also other words.
_RULES = (
    ("doctorate", r"(?i:\bdoctora(?:te|l)\b|\bph\.?\s?d\b)"),
    ("master", r"(?i:\bmaster['’]?s\b|\bmasters? (?:degree|of)\b|\bpost-?graduate degree\b)"),
    ("master", r"\b(?:M\.?Sc|MBA|M\.?Eng|MPH|LL\.?M|M\.A)\b"),
    ("bachelor", r"(?i:\bbachelor(?:['’]?s)?\b|\b(?:first|under-?graduate|university) degree\b)"),
    ("bachelor", r"\b(?:B\.?Sc|B\.?Eng|B\.?Tech|LL\.?B|B\.?Ed|BA|B\.A)\b"),
    ("associate", r"\bHND\b|(?i:\bhigher national diploma\b|\bassociate['’]?s? degree\b)"),
    ("vocational", r"\b(?:OND|NCE|ND)\b|(?i:(?<!higher )\bnational diploma\b|\b(?:ordinary|vocational) diploma\b|\btrade test\b)"),
    ("secondary", r"\b(?:SSCE|WAEC|WASSCE|NECO|GCE)\b|(?i:\bo['’]?\s?-?levels?\b|\b(?:secondary|high) school\b)"),
)  # fmt: skip
_COMPILED = tuple((level, re.compile(pattern)) for level, pattern in _RULES)
#: A degree of no named level is a first degree.
_ANY_DEGREE = re.compile(r"\bdegree (?:in|or|level)\b|\bgraduate of\b", re.IGNORECASE)
#: The advert takes something else instead, or only likes to see it.
_OPEN = re.compile(
    r"\b(?:or (?:an? )?(?:\w+ )?(?:equivalent|relevant|related|comparable|similar) (?:\w+ )?experience"
    r"|or experience|or a compelling|not (?:strictly )?(?:required|necessary|a must)|no degree"
    r"|preferred|preferabl[ey]|desirable|desired|an? (?:\w+ )?(?:plus|advantage|asset|bonus)"
    r"|nice to have|ideally|will be considered)\b",
    re.IGNORECASE,
)


def levels_in(text: str) -> list[str]:
    """Every level a text names, lowest first."""
    found = {level for level, pattern in _COMPILED if pattern.search(text)}
    if not found & {"associate", "bachelor", "master", "doctorate"} and _ANY_DEGREE.search(text):
        found.add("bachelor")
    return [level for level in LEVELS if level in found]


def asked(qualifications: Iterable[str]) -> tuple[str, str] | None:
    """The lowest level the advert accepts and its own words, or None when it asks for none
    or does not say. Several lines that each ask for one: the highest of them."""
    best: tuple[str, str] | None = None
    for line in qualifications:
        for clause in re.split(r"[;.](?=\s)|,(?= (?:with|and) an? )", line):
            levels = [] if _OPEN.search(clause) else levels_in(clause)
            if levels and (best is None or LEVELS.index(levels[0]) > LEVELS.index(best[0])):
                best = levels[0], line
    return best


def held(profile_level: str | None, qualifications: Iterable[str | None]) -> str | None:
    """The highest level the profile gives."""
    levels = [profile_level] if profile_level in LEVELS else []
    for text in qualifications:
        levels += levels_in(text or "")
    return max(levels, key=LEVELS.index) if levels else None


def compare(asks: tuple[str, str] | None, has: str | None) -> dict[str, str | None] | None:
    if asks is None:
        return None
    level, quote = asks
    if has is None:
        status, message = "unknown", "Your profile lists no education to compare with"
    elif LEVELS.index(has) >= LEVELS.index(level):
        status, message = "met", f"Your profile lists {LABELS[has]}"
    else:
        status = "not_met"
        message = f"Your profile lists {LABELS[has]}. Employers differ in how strict they are"
    return {
        "level": level,
        "status": status,
        "asks": f"The advert asks for {LABELS[level]}",
        "message": message,
        "quote": quote,
    }

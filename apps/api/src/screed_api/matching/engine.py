"""Deterministic, explainable job matching (Batch 3).

``evaluate(job, criteria, config, now)`` is a pure function: identical job
facts, criteria, configuration and ``now`` always give the identical result.
There is no model inference and no randomness.

Scoring
-------
Each *dimension* yields a status and a score in [0, 1]:

* ``not_applicable`` — the user expressed no preference: excluded from the
  total entirely;
* ``unknown`` — the user has a preference but the job does not provide the
  data: counts as **0** (missing data never helps a job) and is reported under
  *missing information*;
* ``matched`` / ``partial`` / ``unmatched`` — scored.

``score = round(100 × Σ weightᵢ·scoreᵢ / Σ weightᵢ)`` over applicable
dimensions. *Hard constraints* (closed job, excluded skill or keyword,
employment-type conflict, location or work-mode conflicts the user's remote
and relocation preferences do not allow, strict salary floor) are evaluated
separately: any failure makes the job ``ineligible`` with score 0, whatever
its weighted score.

Categories: ``strong`` (≥ ``strong_threshold``), ``partial``
(≥ ``partial_threshold``), ``weak``; ``insufficient_information`` when the user
gave nothing to judge relevance by, or when unknown data carries at least
``insufficient_unknown_share`` of the applicable preference weight;
``ineligible`` on any hard-constraint failure. A title match alone cannot make
a strong match: without a function or skills signal the score is capped at
``title_only_cap``. A *partial* title (some of the words, or related work such as Python
Developer for Software Engineer) without a skill in common is capped lower, at
``partial_title_cap``, and a job that only shares the function lower still, at
``function_only_cap``: the exact title always comes first (D-176). With no title, function or skill overlap at all (where
the user stated any) the score is capped at ``no_relevance_cap`` (weak).

Remote eligibility (``screed_api.geo``): a remote job the source limits to
countries or regions outside the user's countries is ``ineligible``. So is one that
names only its own country, outside the user's, and does not say that it takes others
(D-126). If the user would relocate, it stays listed with a reason but is capped at
``location_conflict_cap``. When the source gives no place at all, the location is
*unknown*: no points and reported as missing.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from typing import Any

from screed_api import geo
from screed_api.intelligence import taxonomy, titles
from screed_api.preferences import Criteria

#: Bump when scoring *logic* changes. Weight/threshold changes are captured by
#: the configuration digest appended in ``ScoringConfig.version``.
MODEL_BASE_VERSION = "match-2026.12.10"

RELEVANCE_DIMENSIONS = ("title", "job_function", "skills")
CONTEXT_DIMENSIONS = ("freshness", "quality")


@dataclass(frozen=True)
class ScoringConfig:
    weights: tuple[tuple[str, int], ...] = (
        ("title", 20),
        ("job_function", 10),
        ("skills", 20),
        ("seniority", 10),
        ("employment_type", 5),
        ("work_mode", 10),
        ("location", 10),
        ("salary", 7),
        ("freshness", 5),
        ("quality", 3),
    )
    strong_threshold: int = 75
    partial_threshold: int = 50
    title_only_cap: int = 74
    partial_title_cap: int = 64
    function_only_cap: int = 59
    no_relevance_cap: int = 49
    #: A remote job whose country evidence is against the user, but does not rule
    #: them out, is never a strong match.
    location_conflict_cap: int = 74
    insufficient_unknown_share: float = 0.4
    alternative_title_factor: float = 0.8
    related_title_score: float = 0.5
    secondary_function_score: float = 0.5
    required_skill_weight: float = 2.0
    preferred_skill_weight: float = 1.0
    freshness_full_days: int = 3
    freshness_zero_days: int = 30
    possibly_stale_freshness_cap: float = 0.3
    salary_near_ratio: float = 0.9
    employment_type_is_hard: bool = True

    def weight(self, dimension: str) -> int:
        return dict(self.weights)[dimension]

    @property
    def version(self) -> str:
        digest = hashlib.sha256(
            json.dumps(asdict(self), sort_keys=True, default=str).encode()
        ).hexdigest()[:10]
        return f"{MODEL_BASE_VERSION}+{digest}"


DEFAULT_CONFIG = ScoringConfig()


@dataclass(frozen=True)
class JobFacts:
    """The job attributes matching reads (a projection of ``jobs``)."""

    title: str
    status: str
    #: The original publication date; when SCREED found the job if ``dated`` is false.
    listed_at: datetime
    dated: bool = True
    job_function: str | None = None
    #: Further functions the title names just as plainly.
    also_functions: tuple[str, ...] = ()
    #: The title says what the work is, and it is none of our functions.
    function_outside: bool = False
    skills: tuple[str, ...] = ()
    seniority: str | None = None
    #: The other end of a stated range ("Senior/Principal").
    also_seniorities: tuple[str, ...] = ()
    #: The level is a job board's label; the advert's title states none.
    seniority_from_source: bool = False
    employment_type: str | None = None
    work_mode: str | None = None
    country_code: str | None = None
    city: str | None = None
    location_text: str | None = None
    remote_scope: str | None = None
    eligible_countries: tuple[str, ...] = ()
    eligible_regions: tuple[str, ...] = ()
    salary_currency: str | None = None
    salary_annual_min: Decimal | None = None
    salary_annual_max: Decimal | None = None
    quality_score: int | None = None
    #: Plain-text description; only needed when the user excludes keywords.
    description_text: str = ""


@dataclass
class Dimension:
    key: str
    label: str
    weight: int
    status: str  # matched | partial | unmatched | unknown | not_applicable
    score: float | None
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HardFailure:
    code: str
    message: str


@dataclass
class MatchResult:
    score: int
    category: str
    model_version: str
    dimensions: list[Dimension]
    hard_failures: list[HardFailure]
    notes: list[str]

    def explanation(self) -> dict[str, Any]:
        applicable = [d for d in self.dimensions if d.status != "not_applicable"]
        total_weight = sum(d.weight for d in applicable) or 1
        return {
            "model_version": self.model_version,
            "score": self.score,
            "category": self.category,
            "summary": SUMMARIES[self.category],
            "matched": [d.message for d in applicable if d.status == "matched"],
            "partially_matched": [d.message for d in applicable if d.status == "partial"],
            "unmatched": [d.message for d in applicable if d.status == "unmatched"],
            "missing_information": [d.message for d in applicable if d.status == "unknown"],
            "hard_constraints_failed": [asdict(f) for f in self.hard_failures],
            "notes": list(self.notes),
            "breakdown": [
                {
                    "dimension": d.key,
                    "label": d.label,
                    "status": d.status,
                    "weight": d.weight,
                    "score": None if d.score is None else round(d.score * 100),
                    "points": round(100 * d.weight * (d.score or 0) / total_weight, 1)
                    if d.status != "not_applicable"
                    else 0.0,
                    "message": d.message,
                    **({"details": d.details} if d.details else {}),
                }
                for d in self.dimensions
            ],
        }


SUMMARIES = {
    "strong": "Strong match",
    "partial": "Partial match",
    "weak": "Weak match",
    "insufficient_information": "Not enough information to judge this match",
    "ineligible": "Does not meet your requirements",
}

# --- helpers ----------------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9+#]+")
_TITLE_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "the",
        "of",
        "for",
        "to",
        "in",
        "with",
        "at",
        "on",
        "or",
        "remote",
        "senior",
        "sr",
        "junior",
        "jr",
        "lead",
        "principal",
        "staff",
        "head",
        "intern",
        "mid",
        "level",
        "i",
        "ii",
        "iii",
        "iv",
        "hybrid",
        "onsite",
        "site",
        "m",
        "f",
        "d",
        "x",
    }
)


#: Words that say what kind of post it is, not what work it is. Sharing only these
#: ("Software Engineer" and "Mechanical Engineer") is no likeness.
_GENERIC_WORDS = frozenset(
    """administrator advisor agent analyst assistant associate consultant coordinator developer
    director engineer executive expert manager member officer operator professional
    representative specialist supervisor team technician trainee worker""".split()
)
#: Spellings of the same thing.
_SAME_WORDS = (
    (re.compile(r"(?<![/\d])(?<!\d[- ])\bhr\b"), "human resources"),
    (re.compile(r"\badmin\b"), "administrative"),
    (re.compile(r"\bdata cent(?:er|re)\b"), "datacentre"),
    (re.compile(r"\b(full|front|back)[- ]?(stack|end)\b"), r"\1\2"),
)


@lru_cache(maxsize=4096)
def title_tokens(value: str) -> frozenset[str]:
    tokens = set()
    text = value.casefold()
    for pattern, spelling in _SAME_WORDS:
        text = pattern.sub(spelling, text)
    for word in _WORD.findall(text):
        if word in _TITLE_STOPWORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        tokens.add(word)
    return frozenset(tokens)


def title_similarity(preferred: str, job_title: str) -> float:
    """Coverage of the preferred title's words, discounted when the job title
    has many other words (``engineer`` vs ``Frontend Engineer`` < 1)."""
    wanted = title_tokens(preferred)
    have = title_tokens(job_title)
    if not wanted or not have:
        return 0.0
    common = wanted & have
    if common <= _GENERIC_WORDS and not wanted <= _GENERIC_WORDS:
        return 0.0
    if (
        common != wanted
        and "software" in titles.role_fields(preferred)
        and "software" not in titles.role_fields(job_title)
    ):
        return 0.0  # "Software Engineering Trainer", "Software Sales Executive"
    coverage = len(common) / len(wanted)
    precision = len(common) / len(have)
    return coverage * (0.7 + 0.3 * precision)


def related_titles(preferred: str, job_title: str) -> bool:
    """Different titles for work in the same field: "Software Engineer", "Python Developer"."""
    return bool(titles.role_fields(preferred) & titles.role_fields(job_title))


def _other_engineering(job_title: str, c: Criteria) -> bool:
    """Software for someone in civil engineering, or the other way round.

    Only when every title the user gave names its field and the job's title does too:
    "Engineer" or "Systems Engineer" could be either.
    """
    here = titles.role_fields(job_title)
    wanted = [titles.role_fields(t) for t in (*c.titles, *c.alternative_titles)]
    if not here or not wanted or not all(wanted):
        return False
    everything = frozenset[str]().union(*wanted)
    physical = titles.PHYSICAL_FIELDS
    return (here <= physical and everything == {"software"}) or (
        here == {"software"} and everything <= physical
    )


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(phrase.casefold())}(?![\w])", text) is not None


def _status(score: float, matched: float = 0.8) -> str:
    if score >= matched:
        return "matched"
    if score > 0:
        return "partial"
    return "unmatched"


def _days(delta_seconds: float) -> float:
    return max(0.0, delta_seconds / 86400)


# --- dimensions ------------------------------------------------------------------


def _title(job: JobFacts, c: Criteria, cfg: ScoringConfig) -> Dimension:
    w = cfg.weight("title")
    if not (c.titles or c.alternative_titles):
        return Dimension("title", "Job title", w, "not_applicable", None, "No title preference")
    best, best_title, alternative, related = 0.0, None, False, False
    for group, factor in ((c.titles, 1.0), (c.alternative_titles, cfg.alternative_title_factor)):
        for preferred in group:
            s, is_related = title_similarity(preferred, job.title), False
            if s < cfg.related_title_score and related_titles(preferred, job.title):
                s, is_related = cfg.related_title_score, True
            if s * factor > best:
                best, best_title = s * factor, preferred
                alternative, related = factor != 1.0, is_related
    score = round(best, 4)
    if score >= 0.8:
        message = f"Strong title match with “{best_title}”"
    elif related:
        message = f"Related to “{best_title}”, though not the same role"
    elif score >= 0.4:
        kind = "alternative title" if alternative else "title"
        message = f"Partial match with your {kind} “{best_title}”"
    else:
        message = "Title does not match your target roles"
    status = "matched" if score >= 0.8 else "partial" if score >= 0.4 else "unmatched"
    if status == "unmatched":
        score = 0.0
    return Dimension(
        "title", "Job title", w, status, score, message, {"related": True} if related else {}
    )


def _function(job: JobFacts, c: Criteria, cfg: ScoringConfig) -> Dimension:
    w = cfg.weight("job_function")
    if not c.job_functions:
        return Dimension(
            "job_function", "Job function", w, "not_applicable", None, "No function preference"
        )
    if not job.job_function:
        if job.function_outside:
            message = "This kind of work is outside your functions"
            return Dimension("job_function", "Job function", w, "unmatched", 0.0, message)
        return Dimension(
            "job_function", "Job function", w, "unknown", None, "Job function not identified"
        )
    label = job.job_function.replace("_", " ")
    if job.job_function == "engineering" and _other_engineering(job.title, c):
        message = "A different kind of engineering from your target roles"
        return Dimension("job_function", "Job function", w, "unmatched", 0.0, message)
    second = next((f for f in job.also_functions if f in c.job_functions), None)
    if second and job.job_function not in c.job_functions:
        message = f"Partly a {second.replace('_', ' ')} role, as preferred"
        score = cfg.secondary_function_score
        return Dimension("job_function", "Job function", w, "partial", score, message)
    if job.job_function in c.job_functions:
        return Dimension(
            "job_function",
            "Job function",
            w,
            "matched",
            1.0,
            f"{label.capitalize()} role, as preferred",
        )
    return Dimension(
        "job_function",
        "Job function",
        w,
        "unmatched",
        0.0,
        f"{label.capitalize()} role is outside your functions",
    )


def _skills(job: JobFacts, c: Criteria, cfg: ScoringConfig) -> Dimension:
    w = cfg.weight("skills")
    required, preferred = c.required_skills, c.preferred_skills
    if not (required or preferred):
        return Dimension("skills", "Skills", w, "not_applicable", None, "No skill preference")
    have = {s.casefold() for s in job.skills}
    if not have:
        return Dimension("skills", "Skills", w, "unknown", None, "Job lists no recognisable skills")
    matched_req = [s for s in required if s in have]
    matched_pref = [s for s in preferred if s in have]
    total = cfg.required_skill_weight * len(required) + cfg.preferred_skill_weight * len(preferred)
    got = cfg.required_skill_weight * len(matched_req) + cfg.preferred_skill_weight * len(
        matched_pref
    )
    score = round(got / total, 4)
    parts = []
    if required:
        parts.append(f"{len(matched_req)} of {len(required)} required skills")
    if preferred:
        parts.append(f"{len(matched_pref)} of {len(preferred)} preferred skills")
    message = " and ".join(parts) + " matched"
    details = {
        "required_matched": matched_req,
        "required_missing": [s for s in required if s not in have],
        "preferred_matched": matched_pref,
        "preferred_missing": [s for s in preferred if s not in have],
    }
    return Dimension("skills", "Skills", w, _status(score), score, message, details)


def _seniority(job: JobFacts, c: Criteria, cfg: ScoringConfig) -> Dimension:
    w = cfg.weight("seniority")
    if not c.seniorities:
        return Dimension(
            "seniority", "Seniority", w, "not_applicable", None, "No seniority preference"
        )
    if not job.seniority or job.seniority not in taxonomy.SENIORITY_LEVELS:
        return Dimension("seniority", "Seniority", w, "unknown", None, "Seniority not stated")
    levels = taxonomy.SENIORITY_LEVELS
    stated = [job.seniority, *(s for s in job.also_seniorities if s in levels)]
    distance, level = min(
        (abs(levels.index(here) - levels.index(s)), levels.index(here))
        for s in c.seniorities
        for here in stated
    )
    name = levels[level].capitalize()
    # Whose word it is: the employer's, or a label the job board added.
    by = " (the job board's label)" if job.seniority_from_source else ""
    if distance == 0:
        return Dimension(
            "seniority",
            "Seniority",
            w,
            "matched",
            1.0,
            f"{name} level{by} is compatible",
        )
    if distance == 1:
        return Dimension(
            "seniority",
            "Seniority",
            w,
            "partial",
            0.5,
            f"{name} level{by} is adjacent to your preference",
        )
    return Dimension(
        "seniority",
        "Seniority",
        w,
        "unmatched",
        0.0,
        f"{name} level{by} does not fit your preference",
    )


def _employment(
    job: JobFacts, c: Criteria, cfg: ScoringConfig, hard: list[HardFailure]
) -> Dimension:
    w = cfg.weight("employment_type")
    label = "Employment type"
    if not c.employment_types:
        return Dimension(
            "employment_type", label, w, "not_applicable", None, "No employment-type preference"
        )
    if not job.employment_type:
        return Dimension("employment_type", label, w, "unknown", None, "Employment type not stated")
    pretty = job.employment_type.replace("_", "-")
    if job.employment_type in c.employment_types:
        return Dimension(
            "employment_type", label, w, "matched", 1.0, f"{pretty.capitalize()} role, as preferred"
        )
    if cfg.employment_type_is_hard:
        hard.append(
            HardFailure(
                "employment_type",
                f"{pretty.capitalize()} role; you only want other employment types",
            )
        )
    return Dimension(
        "employment_type",
        label,
        w,
        "unmatched",
        0.0,
        f"{pretty.capitalize()} role is not an employment type you chose",
    )


def _work_mode(
    job: JobFacts, c: Criteria, cfg: ScoringConfig, hard: list[HardFailure]
) -> Dimension:
    w = cfg.weight("work_mode")
    label = "Work arrangement"
    if not c.work_modes:
        return Dimension(
            "work_mode", label, w, "not_applicable", None, "No work-arrangement preference"
        )
    mode = job.work_mode if job.work_mode in taxonomy.WORK_MODES else None
    if mode is None:
        return Dimension("work_mode", label, w, "unknown", None, "Work arrangement not stated")
    pretty = {"remote": "Remote", "hybrid": "Hybrid", "on_site": "On-site"}[mode]
    if mode in c.work_modes:
        return Dimension(
            "work_mode", label, w, "matched", 1.0, f"{pretty} arrangement is compatible"
        )
    if mode == "remote":
        return Dimension(
            "work_mode",
            label,
            w,
            "partial",
            0.5,
            "Remote role; you prefer working on-site or hybrid",
        )
    if c.work_modes == ["remote"]:
        hard.append(HardFailure("work_mode", f"{pretty} role; you only want remote work"))
        return Dimension(
            "work_mode", label, w, "unmatched", 0.0, f"{pretty} role; you want remote only"
        )
    return Dimension(
        "work_mode", label, w, "partial", 0.5, f"{pretty} role; you prefer a different arrangement"
    )


def _location(job: JobFacts, c: Criteria, cfg: ScoringConfig, hard: list[HardFailure]) -> Dimension:
    w = cfg.weight("location")
    label = "Location"
    limited = bool(c.countries or c.remote_areas)
    if not (limited or c.locations):
        return Dimension("location", label, w, "not_applicable", None, "No location preference")
    country = (job.country_code or "").upper() or None
    place_text = " ".join(filter(None, [job.city, job.location_text])).casefold()
    in_country = country is not None and country in c.countries

    if job.work_mode == "remote":
        if limited and job.remote_scope in (geo.WORLDWIDE, geo.COUNTRIES, geo.REGIONS):
            return _remote_eligibility(job, c, w, label, hard)
        if limited and country is None:
            return Dimension(
                "location",
                label,
                w,
                "unknown",
                None,
                "Remote role; the countries it hires in are not stated",
            )
        if limited and not in_country:
            where = geo.places([country], ())
            if c.willing_to_relocate:
                message = f"Remote role based in {where}; you may need to live there"
                return Dimension("location", label, w, "partial", 0.5, message, {"conflict": True})
            message = (
                f"Remote role based in {where}, which is not one of your {'countries' if c.countries else 'locations'}; "
                "it does not say that it takes candidates from elsewhere"
            )
            hard.append(HardFailure("remote_eligibility", message))
            return Dimension("location", label, w, "unmatched", 0.0, message)
        return Dimension(
            "location", label, w, "matched", 1.0, "Remote role; location preference satisfied"
        )

    if not (c.countries or c.locations):
        return Dimension("location", label, w, "not_applicable", None, "No location preference")
    if country is None and not place_text:
        return Dimension("location", label, w, "unknown", None, "Job location not stated")

    city_match = next(
        (loc for loc in c.locations if place_text and _contains_phrase(place_text, loc)), None
    )
    if city_match:
        return Dimension(
            "location", label, w, "matched", 1.0, f"Located in {city_match}, as preferred"
        )
    if c.countries and country is not None and not in_country:
        if job.work_mode is None:
            return Dimension(
                "location",
                label,
                w,
                "partial",
                0.3,
                f"Located in {country}, outside your countries; work arrangement unknown",
            )
        if c.willing_to_relocate:
            return Dimension(
                "location", label, w, "partial", 0.5, f"Would require relocating to {country}"
            )
        hard.append(
            HardFailure(
                "location",
                f"Located in {country}, outside your target countries, and you are not open to relocation",
            )
        )
        return Dimension(
            "location",
            label,
            w,
            "unmatched",
            0.0,
            f"Located in {country}, outside your target countries",
        )
    if in_country:
        if c.locations:
            return Dimension(
                "location",
                label,
                w,
                "partial",
                0.7,
                f"In {country}, but not in your preferred cities",
            )
        return Dimension(
            "location", label, w, "matched", 1.0, f"Located in {country}, as preferred"
        )
    if c.countries and country is None:
        return Dimension("location", label, w, "unknown", None, "Job country not stated")
    # Only cities were specified and none matched.
    if c.willing_to_relocate:
        return Dimension(
            "location",
            label,
            w,
            "partial",
            0.5,
            "Not in your preferred cities; would require relocation",
        )
    return Dimension("location", label, w, "unmatched", 0.0, "Not in your preferred cities")


def _remote_eligibility(
    job: JobFacts, c: Criteria, w: int, label: str, hard: list[HardFailure]
) -> Dimension:
    if job.remote_scope == geo.WORLDWIDE:
        return Dimension(
            "location", label, w, "matched", 1.0, "Remote role open to candidates worldwide"
        )
    named = [code for code in c.countries if code in job.eligible_countries]
    if named:
        return Dimension(
            "location",
            label,
            w,
            "matched",
            1.0,
            f"Remote role open to candidates in {geo.places(named, ())}",
        )
    for region in job.eligible_regions:
        members = geo.REGION_COUNTRIES.get(region, ("", frozenset()))[1]
        inside = [code for code in c.countries if code in members]
        if inside:
            return Dimension(
                "location",
                label,
                w,
                "matched",
                1.0,
                f"Remote role open to {geo.places((), [region])}, "
                f"which includes {geo.places(inside, ())}",
            )
    chosen = [r for r in geo.regions_covering(c.remote_areas) if r in job.eligible_regions]
    if chosen:
        return Dimension(
            "location",
            label,
            w,
            "matched",
            1.0,
            f"Remote role open to {geo.places((), chosen)}, which your profile includes",
        )
    where = geo.places(job.eligible_countries, job.eligible_regions)
    if c.willing_to_relocate:
        return Dimension(
            "location",
            label,
            w,
            "partial",
            0.5,
            f"Remote, but only for candidates in {where}; you would need to relocate",
            {"conflict": True},
        )
    message = f"Remote, but only for candidates in {where}, not your {'countries' if c.countries else 'locations'}"
    hard.append(HardFailure("remote_eligibility", message))
    return Dimension("location", label, w, "unmatched", 0.0, message)


def _salary(job: JobFacts, c: Criteria, cfg: ScoringConfig, hard: list[HardFailure]) -> Dimension:
    w = cfg.weight("salary")
    label = "Salary"
    pref = c.salary
    if pref is None:
        return Dimension("salary", label, w, "not_applicable", None, "No salary preference")
    if not job.salary_currency or (job.salary_annual_min is None and job.salary_annual_max is None):
        return Dimension("salary", label, w, "unknown", None, "Salary information unavailable")
    if job.salary_currency.upper() != pref.currency:
        return Dimension(
            "salary",
            label,
            w,
            "unknown",
            None,
            f"Salary is in {job.salary_currency.upper()} and cannot be compared with your {pref.currency} preference",
        )
    top = job.salary_annual_max if job.salary_annual_max is not None else job.salary_annual_min
    bottom = job.salary_annual_min if job.salary_annual_min is not None else job.salary_annual_max
    minimum = pref.annual(pref.minimum)
    maximum = pref.annual(pref.maximum)
    details = {
        "currency": pref.currency,
        "job_annual_max": str(top),
        "wanted_annual_min": str(minimum) if minimum is not None else None,
    }
    if minimum is not None:
        if top >= minimum:
            return Dimension(
                "salary", label, w, "matched", 1.0, "Salary meets your minimum", details
            )
        if pref.strict:
            hard.append(HardFailure("salary", "Published salary is below your required minimum"))
        if top >= minimum * Decimal(str(cfg.salary_near_ratio)):
            return Dimension(
                "salary", label, w, "partial", 0.5, "Salary is slightly below your minimum", details
            )
        return Dimension(
            "salary", label, w, "unmatched", 0.0, "Salary is below your minimum", details
        )
    assert maximum is not None
    if bottom <= maximum:
        return Dimension("salary", label, w, "matched", 1.0, "Salary is within your range", details)
    return Dimension(
        "salary", label, w, "unmatched", 0.0, "Salary is above your stated range", details
    )


def _freshness(job: JobFacts, cfg: ScoringConfig, now: datetime) -> Dimension:
    w = cfg.weight("freshness")
    if not job.dated:  # when SCREED found it, or a new round, says nothing about its age
        message = "The advert states no publication date"
        if job.status == "possibly_stale":
            message += "; it may no longer be open"
        return Dimension("freshness", "Freshness", w, "unknown", None, message)
    age = _days((now - job.listed_at).total_seconds())
    if age <= cfg.freshness_full_days:
        score = 1.0
    elif age >= cfg.freshness_zero_days:
        score = 0.0
    else:
        span = cfg.freshness_zero_days - cfg.freshness_full_days
        score = round(1 - (age - cfg.freshness_full_days) / span, 4)
    whole = int(age)
    when = "today" if whole == 0 else "1 day ago" if whole == 1 else f"{whole} days ago"
    message = f"Published {when}"
    if job.status == "possibly_stale":
        score = min(score, cfg.possibly_stale_freshness_cap)
        message += "; it may no longer be open"
    return Dimension("freshness", "Freshness", w, _status(score), score, message)


def _quality(job: JobFacts, cfg: ScoringConfig) -> Dimension:
    w = cfg.weight("quality")
    if job.quality_score is None:
        return Dimension(
            "quality", "Listing quality", w, "unknown", None, "Listing quality not assessed"
        )
    score = max(0, min(100, job.quality_score)) / 100
    return Dimension(
        "quality",
        "Listing quality",
        w,
        _status(score, 0.7),
        score,
        f"Listing quality {job.quality_score}/100",
    )


# --- evaluation ------------------------------------------------------------------


def evaluate(
    job: JobFacts, criteria: Criteria, now: datetime, config: ScoringConfig = DEFAULT_CONFIG
) -> MatchResult:
    hard: list[HardFailure] = []
    notes: list[str] = []
    if job.status == "closed":
        hard.append(HardFailure("job_closed", "This job is closed"))

    job_skills = {s.casefold() for s in job.skills}
    excluded = [s for s in criteria.excluded_skills if s in job_skills]
    if excluded:
        hard.append(
            HardFailure("excluded_skill", f"Requires a skill you excluded: {', '.join(excluded)}")
        )
    if criteria.excluded_keywords:
        haystack = f"{job.title}\n{job.description_text}".casefold()
        hits = [k for k in criteria.excluded_keywords if _contains_phrase(haystack, k)]
        if hits:
            hard.append(
                HardFailure("excluded_keyword", f"Mentions an excluded keyword: {', '.join(hits)}")
            )

    dimensions = [
        _title(job, criteria, config),
        _function(job, criteria, config),
        _skills(job, criteria, config),
        _seniority(job, criteria, config),
        _employment(job, criteria, config, hard),
        _work_mode(job, criteria, config, hard),
        _location(job, criteria, config, hard),
        _salary(job, criteria, config, hard),
        _freshness(job, config, now),
        _quality(job, config),
    ]
    applicable = [d for d in dimensions if d.status != "not_applicable"]
    total_weight = sum(d.weight for d in applicable)
    weighted = sum(d.weight * (d.score or 0.0) for d in applicable)
    raw = 100 * weighted / total_weight if total_weight else 0.0
    score = int(raw + 0.5)  # round half up, deterministic

    by_key = {d.key: d for d in dimensions}
    title_only = (
        by_key["title"].status == "matched"
        and by_key["job_function"].status not in ("matched",)
        and by_key["skills"].status not in ("matched", "partial")
    )
    if title_only and score > config.title_only_cap:
        score = config.title_only_cap
        notes.append("Only the title matches; add functions or skills for a stronger signal")
    no_skill = by_key["skills"].status not in ("matched", "partial")
    if no_skill and by_key["title"].status == "partial" and score > config.partial_title_cap:
        score = config.partial_title_cap
        notes.append("Not the exact role you named, and no skill of yours is mentioned")
    elif no_skill and by_key["title"].status == "unmatched" and score > config.function_only_cap:
        score = config.function_only_cap
        notes.append("Only the job function matches, not the role you named")
    relevance = [
        by_key[key] for key in RELEVANCE_DIMENSIONS if by_key[key].status != "not_applicable"
    ]
    if relevance and not any(d.status in ("matched", "partial") for d in relevance):
        # Location, salary and the like cannot make an unrelated role relevant.
        if score > config.no_relevance_cap:
            score = config.no_relevance_cap
            notes.append("Neither the title, function nor skills match your preferences")

    if by_key["location"].details.get("conflict") and score > config.location_conflict_cap:
        score = config.location_conflict_cap
        notes.append(
            "Not rated a strong match because you may not be able to work from your country"
        )
    if not (criteria.countries or criteria.remote_areas) and geo.is_restricted(job):
        where = geo.places(job.eligible_countries, job.eligible_regions)
        notes.append(
            f"Only for candidates in {where}; add your country to your preferences to filter by it"
        )

    preference_dims = [d for d in applicable if d.key not in CONTEXT_DIMENSIONS]
    preference_weight = sum(d.weight for d in preference_dims)
    unknown_weight = sum(d.weight for d in preference_dims if d.status == "unknown")

    if hard:
        category, score = "ineligible", 0
    elif not criteria.has_relevance_criteria():
        category = "insufficient_information"
        notes.append("Add target titles, job functions or skills to get recommendations")
    elif (
        preference_weight
        and unknown_weight / preference_weight >= config.insufficient_unknown_share
    ):
        category = "insufficient_information"
    elif score >= config.strong_threshold:
        category = "strong"
    elif score >= config.partial_threshold:
        category = "partial"
    else:
        category = "weak"
    return MatchResult(score, category, config.version, dimensions, hard, notes)

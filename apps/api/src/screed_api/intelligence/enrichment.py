"""Job normalization, structured extraction, classification and quality scoring.

Precedence for every field:

1. **source** — a value the source supplied explicitly (normalized to the
   controlled vocabulary) wins. One exception (D-176): a job board's seniority
   label gives way to a level the advert's own title states, and stays in the
   provenance as ``source_value``;
2. **inferred / extracted** — the highest-confidence proposal from the
   registered extractors, if at or above ``MIN_CONFIDENCE``;
3. otherwise the field stays unknown (``None`` / empty).

Extractors are pluggable (:class:`Extractor`) so a model-backed extractor can
be added later without making the platform depend on one provider. Guards are
enforced here, not trusted to extractors:

* extractors may only propose fields in ``INFERABLE_FIELDS`` — never salary,
  dates, URLs, company or location;
* every extracted text item (responsibility, qualification) must occur
  verbatim in the source text, and every skill must be found in the text or
  supplied by the source.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from typing import Any, Protocol

from screed_api.intelligence import advert, taxonomy, titles

CLASSIFIER_VERSION = "rules-2026.12.12"
MIN_CONFIDENCE = 0.5
#: A source's seniority label that the title neither confirms nor contradicts.
SOURCE_LABEL_CONFIDENCE = 0.7
MAX_LIST_ITEMS = 30
MAX_ITEM_LENGTH = 500
#: Of an advert that may only be kept as an extract, fewer and shorter lines are kept.
MAX_EXTRACT_ITEMS = 8
MAX_EXTRACT_ITEM_LENGTH = 160

INFERABLE_FIELDS = frozenset(
    {
        "seniority",
        "employment_type",
        "work_mode",
        "job_function",
        "skills",
        "responsibilities",
        "required_qualifications",
        "preferred_qualifications",
    }
)
_TEXT_LIST_FIELDS = ("responsibilities", "required_qualifications", "preferred_qualifications")
_VOCABULARIES: dict[str, tuple[str, ...]] = {
    "seniority": taxonomy.SENIORITY_LEVELS,
    "employment_type": taxonomy.EMPLOYMENT_TYPES,
    "work_mode": taxonomy.WORK_MODES,
    "job_function": taxonomy.JOB_FUNCTIONS,
}


@dataclass(frozen=True)
class EnrichmentInput:
    """Everything enrichment may look at. ``source_*`` values are explicit."""

    title: str
    description: str | None = None
    location_text: str | None = None
    source_seniority: str | None = None
    source_employment_type: str | None = None
    source_work_mode: str | None = None
    source_skills: Sequence[str] = ()
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    has_company: bool = False
    has_location: bool = False
    published_at: datetime | None = None
    #: ``description`` is the whole text of an advert of which only an extract is kept.
    transient: bool = False


@dataclass(frozen=True)
class Proposal:
    field: str
    value: Any
    confidence: float
    rule: str
    origin: str = "inferred"  # or "extracted"
    #: Further values that hold just as well (job function, seniority range).
    also: tuple[str, ...] = ()


class Extractor(Protocol):
    name: str
    version: str

    def propose(self, data: EnrichmentInput, text: str) -> list[Proposal]: ...


@dataclass
class Enrichment:
    seniority: str | None = None
    employment_type: str | None = None
    work_mode: str | None = None
    job_function: str | None = None
    salary_period: str | None = None
    skills: list[str] = field(default_factory=list)
    responsibilities: list[str] = field(default_factory=list)
    required_qualifications: list[str] = field(default_factory=list)
    preferred_qualifications: list[str] = field(default_factory=list)
    visa_sponsorship: str | None = None
    relocation_support: str | None = None
    described_roles: list[str] = field(default_factory=list)
    salary_annual_min: Decimal | None = None
    salary_annual_max: Decimal | None = None
    quality_score: int = 0
    quality_flags: list[str] = field(default_factory=list)
    field_provenance: dict[str, dict[str, Any]] = field(default_factory=dict)
    classifier_version: str = CLASSIFIER_VERSION

    def as_columns(self) -> dict[str, Any]:
        return {
            "seniority": self.seniority,
            "employment_type": self.employment_type,
            "work_mode": self.work_mode,
            "job_function": self.job_function,
            "salary_period": self.salary_period,
            "skills": self.skills,
            "responsibilities": self.responsibilities,
            "required_qualifications": self.required_qualifications,
            "preferred_qualifications": self.preferred_qualifications,
            "visa_sponsorship": self.visa_sponsorship,
            "relocation_support": self.relocation_support,
            "described_roles": self.described_roles,
            "salary_annual_min": self.salary_annual_min,
            "salary_annual_max": self.salary_annual_max,
            "quality_score": self.quality_score,
            "quality_flags": self.quality_flags,
            "field_provenance": self.field_provenance,
            "classifier_version": self.classifier_version,
        }


# --- text helpers ---------------------------------------------------------------


class _TextExtractor(HTMLParser):
    _BLOCK = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self._BLOCK:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def description_to_text(description: str | None) -> str:
    """Plain text from a description that may contain simple HTML."""
    if not description:
        return ""
    if "<" not in description:
        return html.unescape(description)
    parser = _TextExtractor()
    parser.feed(description)
    parser.close()
    text = "".join(parser.parts)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


_BULLET = re.compile(r"^\s*(?:[-*•·]|\d{1,2}[.)])\s+")


def _clean_item(line: str) -> str:
    return re.sub(r"\s+", " ", _BULLET.sub("", line)).strip()


# --- rule-based extractor ----------------------------------------------------


def _first_rule(
    rules: Sequence[tuple[re.Pattern[str], str, float, str]], text: str, field_name: str
) -> list[Proposal]:
    for pattern, value, confidence, rule in rules:
        if pattern.search(text):
            return [Proposal(field_name, value, confidence, rule)]
    return []


class RuleBasedExtractor:
    """Deterministic, versioned rules. The default and only extractor today."""

    name = "rules"
    version = CLASSIFIER_VERSION

    def propose(self, data: EnrichmentInput, text: str) -> list[Proposal]:
        title = data.title
        proposals: list[Proposal] = []
        for name, reading in (
            ("seniority", titles.read_seniority(title)),
            ("job_function", titles.read_function(title)),
        ):
            if reading.value is not None:
                proposals.append(
                    Proposal(
                        name, reading.value, reading.confidence, reading.rule, also=reading.also
                    )
                )
        proposals += _first_rule(taxonomy.EMPLOYMENT_RULES, title, "employment_type")
        location_and_title = f"{title}\n{data.location_text or ''}"
        proposals += _first_rule(taxonomy.WORK_MODE_RULES, location_and_title, "work_mode")

        haystack = f"{title}\n{text}"
        found: list[str] = []
        for canonical, pattern in taxonomy.SKILL_PATTERNS:
            if canonical not in found and pattern.search(haystack):
                found.append(canonical)
        if found:
            proposals.append(Proposal("skills", found, 0.7, "text:skill_dictionary", "extracted"))

        for section, items in _sections(text).items():
            if items:
                proposals.append(
                    Proposal(section, items, 0.6, f"text:section:{section}", "extracted")
                )
        return proposals


def _sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {name: [] for name in _TEXT_LIST_FIELDS}
    current: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        header = line.lstrip("#").strip().rstrip(":").strip()
        matched = None
        if len(header) <= 60:
            for name, pattern in taxonomy.SECTION_HEADERS:
                if pattern.match(header):
                    matched = name
                    break
        if matched is not None:
            current = matched
            continue
        if current is not None and _BULLET.match(raw_line):
            item = _clean_item(raw_line)
            if item and len(sections[current]) < MAX_LIST_ITEMS:
                sections[current].append(item[:MAX_ITEM_LENGTH])
        elif current is not None and not _BULLET.match(raw_line):
            # prose after a list ends the section
            if sections[current]:
                current = None
    return sections


# --- merge with guards ---------------------------------------------------------


def _normalized_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).casefold()


def _accept(proposal: Proposal, text_norm: str, source_skills_norm: set[str]) -> Any:
    """Return the guarded value, or ``None`` if the proposal must be dropped."""
    if proposal.field not in INFERABLE_FIELDS or proposal.confidence < MIN_CONFIDENCE:
        return None
    if proposal.field in _VOCABULARIES:
        return proposal.value if proposal.value in _VOCABULARIES[proposal.field] else None
    if not isinstance(proposal.value, list):
        return None
    if proposal.field == "skills":
        kept = []
        for skill in proposal.value:
            skill_norm = str(skill).casefold()
            in_text = taxonomy.skill_pattern(skill_norm).search(text_norm) is not None or any(
                pattern.search(text_norm)
                for canonical, pattern in taxonomy.SKILL_PATTERNS
                if canonical == skill_norm
            )
            if in_text or skill_norm in source_skills_norm:
                kept.append(str(skill))
        return kept or None
    kept_items = [
        str(item)[:MAX_ITEM_LENGTH]
        for item in proposal.value
        if _normalized_text(str(item)) and _normalized_text(str(item)) in text_norm
    ]
    return kept_items[:MAX_LIST_ITEMS] or None


def _shortened(items: list[str]) -> list[str]:
    short = []
    for item in items[:MAX_EXTRACT_ITEMS]:
        if len(item) > MAX_EXTRACT_ITEM_LENGTH:
            item = item[:MAX_EXTRACT_ITEM_LENGTH].rpartition(" ")[0].rstrip(" ,;:-–") + "…"
        short.append(item)
    return short


def _annual(amount: Decimal | None, period: str | None) -> Decimal | None:
    if amount is None or period is None:
        return None
    return (amount * taxonomy.ANNUALIZATION[period]).quantize(Decimal("0.01"), ROUND_HALF_UP)


def enrich(data: EnrichmentInput, extractors: Sequence[Extractor] | None = None) -> Enrichment:
    extractors = list(extractors) if extractors is not None else [RuleBasedExtractor()]
    text = description_to_text(data.description)
    text_norm = _normalized_text(f"{data.title}\n{text}")
    result = Enrichment(classifier_version=CLASSIFIER_VERSION)
    provenance: dict[str, dict[str, Any]] = {}

    # 1. explicit source values
    explicit = {
        "seniority": taxonomy.normalize_alias(data.source_seniority, taxonomy.SENIORITY_ALIASES),
        "employment_type": taxonomy.normalize_alias(
            data.source_employment_type, taxonomy.EMPLOYMENT_TYPE_ALIASES
        ),
        "work_mode": data.source_work_mode
        if data.source_work_mode in taxonomy.WORK_MODES
        else None,
    }
    raw_explicit = {
        "seniority": data.source_seniority,
        "employment_type": data.source_employment_type,
        "work_mode": data.source_work_mode,
    }
    for name, value in explicit.items():
        if value is not None:
            setattr(result, name, value)
            provenance[name] = {"origin": "source", "confidence": 1.0}
        elif raw_explicit[name] and raw_explicit[name] != "unknown":
            provenance[name] = {"origin": "source_unrecognized", "raw": raw_explicit[name][:80]}

    source_skills: list[str] = []
    for skill in data.source_skills:
        canonical = taxonomy.SKILL_ALIAS_INDEX.get(skill.casefold(), skill.casefold())
        if canonical not in source_skills:
            source_skills.append(canonical)
    source_skills_norm = {s.casefold() for s in source_skills}

    # 2. extractor proposals (highest confidence per field)
    best: dict[str, tuple[Proposal, Any, str]] = {}
    for extractor in extractors:
        for proposal in extractor.propose(data, text):
            value = _accept(proposal, text_norm, source_skills_norm)
            if value is None:
                continue
            current = best.get(proposal.field)
            if current is None or proposal.confidence > current[0].confidence:
                best[proposal.field] = (proposal, value, f"{extractor.name}@{extractor.version}")

    _settle_seniority(data, result, provenance, best)
    for name in ("seniority", "employment_type", "work_mode", "job_function"):
        if getattr(result, name) is None and name in best:
            proposal, value, by = best[name]
            setattr(result, name, value)
            kept = provenance.get(name, {})
            provenance[name] = {
                "origin": proposal.origin,
                "confidence": proposal.confidence,
                "rule": proposal.rule,
                "by": by,
            }
            if also := [v for v in proposal.also if v in _VOCABULARIES[name] and v != value]:
                provenance[name]["also"] = also
            if source_value := kept.get("source_value") or kept.get("raw"):
                provenance[name]["source_value"] = source_value
    if result.job_function is None:
        provenance["job_function"] = {
            "origin": "unknown",
            "reason": titles.read_function(data.title).reason,
        }
    if result.seniority is None:
        provenance.setdefault("seniority", {"origin": "unknown", "reason": titles.NOT_STATED})

    skills = list(source_skills)
    if source_skills:
        provenance["skills"] = {"origin": "source", "confidence": 1.0}
    if "skills" in best:
        proposal, value, by = best["skills"]
        added = [s for s in value if s not in skills]
        if added:
            skills.extend(added)
            provenance["skills"] = {
                "origin": "source+extracted" if source_skills else proposal.origin,
                "confidence": 1.0 if source_skills else proposal.confidence,
                "rule": proposal.rule,
                "by": by,
                "extracted": added,
            }
    result.skills = skills[:50]

    for name in _TEXT_LIST_FIELDS:
        if name in best:
            proposal, value, by = best[name]
            setattr(result, name, _shortened(value) if data.transient else value)
            provenance[name] = {
                "origin": proposal.origin,
                "confidence": proposal.confidence,
                "rule": proposal.rule,
                "by": by,
            }
    for name, read in (
        ("visa_sponsorship", advert.visa_sponsorship),
        ("relocation_support", advert.relocation_support),
    ):
        if stated := read(text):
            setattr(result, name, stated[0])
            provenance[name] = {
                "origin": "extracted",
                "text": stated[1],
                "by": f"{RuleBasedExtractor.name}@{CLASSIFIER_VERSION}",
            }
    result.described_roles = advert.described_roles(text)

    # 3. salary: explicit only; annualization is a documented derivation
    period = taxonomy.normalize_alias(data.salary_period, taxonomy.SALARY_PERIOD_ALIASES)
    result.salary_period = period
    if data.salary_min is not None or data.salary_max is not None:
        provenance["salary"] = {"origin": "source", "confidence": 1.0}
        if period is not None:
            result.salary_annual_min = _annual(data.salary_min, period)
            result.salary_annual_max = _annual(data.salary_max, period)
            provenance["salary_annual"] = {
                "origin": "derived",
                "rule": f"annualize:{period}x{taxonomy.ANNUALIZATION[period]}",
            }

    result.field_provenance = provenance
    result.quality_score, result.quality_flags = _quality(data, result, text)
    return result


def _settle_seniority(
    data: EnrichmentInput,
    result: Enrichment,
    provenance: dict[str, dict[str, Any]],
    best: dict[str, tuple[Proposal, Any, str]],
) -> None:
    """Weigh a source's seniority label against the advert's own title.

    Job boards add such labels themselves. A level the title states is the employer's
    word and wins; without one the label stays, marked as less certain.
    """
    label = result.seniority
    if label is None:
        return
    proposal = best["seniority"][0] if "seniority" in best else None
    stated = proposal is not None and proposal.rule.startswith("title:")
    if proposal is not None and stated:
        if label == proposal.value:
            return
        result.seniority = None  # The title's level is filled in by the caller.
        provenance["seniority"] = {"source_value": label}
    elif titles.contradicts_source(data.title, label):
        result.seniority = None
        provenance["seniority"] = {
            "origin": "unknown",
            "reason": titles.SOURCE_NOT_SUPPORTED,
            "source_value": label,
        }
    else:
        provenance["seniority"]["confidence"] = SOURCE_LABEL_CONFIDENCE


def _quality(data: EnrichmentInput, result: Enrichment, text: str) -> tuple[int, list[str]]:
    """Completeness score 0-100. Explicit values earn full weight, inferred half."""
    provenance = result.field_provenance
    score = 0.0
    flags: list[str] = []

    def weigh(present: bool, weight: int, flag: str, field_name: str | None = None) -> None:
        nonlocal score
        if not present:
            flags.append(flag)
            return
        origin = provenance.get(field_name, {}).get("origin") if field_name else "source"
        score += weight if origin in ("source", "source+extracted", None) else weight / 2
        if origin in ("inferred", "extracted"):
            flags.append(f"inferred_{field_name}")

    weigh(data.has_company, 15, "missing_company")
    weigh(len(text) >= 200, 15, "short_description" if text else "missing_description")
    weigh(data.has_location, 15, "missing_location")
    weigh(result.work_mode is not None, 10, "missing_work_mode", "work_mode")
    weigh(result.employment_type is not None, 10, "missing_employment_type", "employment_type")
    weigh(data.published_at is not None, 10, "missing_published_at")
    weigh(data.salary_min is not None or data.salary_max is not None, 10, "missing_salary")
    weigh(result.seniority is not None, 5, "missing_seniority", "seniority")
    weigh(bool(result.skills), 10, "missing_skills", "skills")
    return int(round(score)), flags

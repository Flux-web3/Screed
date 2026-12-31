"""Job-preference criteria and notification settings (Batch 3).

Criteria are stored as a JSON document (``preference_profiles.criteria``) with
an explicit ``schema_version`` so the shape can evolve with migrations of the
document rather than of columns. Vocabularies are the Batch 2 taxonomy
(``screed_api.intelligence.taxonomy``) — the same values jobs are classified
with — and common aliases ("entry level", "full time", "director") are
normalized to them. Skills use the same canonicalization as job enrichment.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from screed_api import geo
from screed_api.intelligence import taxonomy

CRITERIA_SCHEMA_VERSION = 1

Seniority = Literal["intern", "junior", "mid", "senior", "lead", "principal", "executive"]
EmploymentType = Literal[
    "full_time", "part_time", "contract", "temporary", "internship", "freelance"
]
WorkMode = Literal["remote", "hybrid", "on_site"]
JobFunction = Literal[
    "engineering",
    "data",
    "design",
    "product",
    "marketing",
    "sales",
    "customer_success",
    "operations",
    "finance",
    "people",
    "legal",
    "writing",
    "healthcare",
    "education",
    "administration",
    "hospitality",
    "transport",
    "trades",
    "facilities",
]
#: Where remote jobs the user can take may hire from ("emea": all of EMEA).
RemoteArea = Literal[
    "worldwide",
    "emea",
    "africa",
    "europe",
    "middle_east",
    "apac",
    "asia",
    "oceania",
    "north_america",
    "latam",
]
SalaryPeriod = Literal["year", "month", "week", "day", "hour"]

assert set(Seniority.__args__) == set(taxonomy.SENIORITY_LEVELS)  # type: ignore[attr-defined]
assert set(EmploymentType.__args__) == set(taxonomy.EMPLOYMENT_TYPES)  # type: ignore[attr-defined]
assert set(WorkMode.__args__) == set(taxonomy.WORK_MODES)  # type: ignore[attr-defined]
assert set(JobFunction.__args__) == set(taxonomy.JOB_FUNCTIONS)  # type: ignore[attr-defined]
assert RemoteArea.__args__ == geo.AREAS  # type: ignore[attr-defined]
assert set(SalaryPeriod.__args__) == set(taxonomy.SALARY_PERIODS)  # type: ignore[attr-defined]

_SPACE = re.compile(r"\s+")
_COUNTRY = re.compile(r"[A-Z]{2}")
_HHMM = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")

ShortText = Annotated[str, Field(min_length=1, max_length=120)]


def clean_text(value: str) -> str:
    return _SPACE.sub(" ", value).strip()


def canonical_skill(value: str) -> str:
    """Same canonicalization as job enrichment (alias → canonical, else casefold)."""
    key = clean_text(value).casefold()
    return taxonomy.SKILL_ALIAS_INDEX.get(key, key)


def dedupe_text(values: list[str], *, casefold: bool = False) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in values:
        value = clean_text(raw)
        if casefold:
            value = value.casefold()
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _alias_list(values: Any, aliases: dict[str, str]) -> Any:
    if not isinstance(values, list):
        return values
    out: list[Any] = []
    for value in values:
        if isinstance(value, str):
            value = taxonomy.normalize_alias(value, aliases) or value.strip().casefold()
        if value not in out:
            out.append(value)
    return out


class SalaryPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minimum: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    maximum: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    period: SalaryPeriod = "year"
    #: When true, jobs whose published salary is below ``minimum`` are ineligible.
    #: Jobs with no comparable salary are never treated as meeting it.
    strict: bool = False

    @field_validator("currency")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def _range(self) -> SalaryPreference:
        if self.minimum is None and self.maximum is None:
            raise ValueError("salary needs a minimum or a maximum")
        if self.minimum is not None and self.maximum is not None and self.maximum < self.minimum:
            raise ValueError("salary maximum must not be below the minimum")
        return self

    def annual(self, amount: Decimal | None) -> Decimal | None:
        if amount is None:
            return None
        return amount * taxonomy.ANNUALIZATION[self.period]


class Criteria(BaseModel):
    """What the user is looking for. Empty lists mean "no preference"."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = CRITERIA_SCHEMA_VERSION
    titles: list[ShortText] = Field(default_factory=list, max_length=10)
    alternative_titles: list[ShortText] = Field(default_factory=list, max_length=20)
    job_functions: list[JobFunction] = Field(default_factory=list, max_length=12)
    industries: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=20
    )
    excluded_keywords: list[Annotated[str, Field(min_length=2, max_length=60)]] = Field(
        default_factory=list, max_length=20
    )
    countries: list[str] = Field(default_factory=list, max_length=30)
    #: Beside ``countries``: remote jobs limited to one of these areas are fine too.
    #: Remote jobs limited to other places are not. Jobs open worldwide always are.
    remote_areas: list[RemoteArea] = Field(default_factory=list, max_length=10)
    locations: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=20
    )
    work_modes: list[WorkMode] = Field(default_factory=list, max_length=3)
    willing_to_relocate: bool = False
    employment_types: list[EmploymentType] = Field(default_factory=list, max_length=6)
    seniorities: list[Seniority] = Field(default_factory=list, max_length=7)
    required_skills: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=30
    )
    preferred_skills: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=30
    )
    excluded_skills: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=30
    )
    salary: SalaryPreference | None = None

    @field_validator("seniorities", mode="before")
    @classmethod
    def _seniority_aliases(cls, value: Any) -> Any:
        return _alias_list(value, taxonomy.SENIORITY_ALIASES)

    @field_validator("employment_types", mode="before")
    @classmethod
    def _employment_aliases(cls, value: Any) -> Any:
        return _alias_list(value, taxonomy.EMPLOYMENT_TYPE_ALIASES)

    @field_validator("work_modes", "job_functions", "remote_areas", mode="before")
    @classmethod
    def _lower_values(cls, value: Any) -> Any:
        if isinstance(value, list):
            out: list[Any] = []
            for item in value:
                item = (
                    item.strip().casefold().replace("-", "_").replace(" ", "_")
                    if isinstance(item, str)
                    else item
                )
                if item not in out:
                    out.append(item)
            return out
        return value

    @field_validator("titles", "alternative_titles", "locations", "excluded_keywords")
    @classmethod
    def _clean(cls, value: list[str]) -> list[str]:
        return dedupe_text(value)

    @field_validator("industries")
    @classmethod
    def _clean_lower(cls, value: list[str]) -> list[str]:
        return dedupe_text(value, casefold=True)

    @field_validator("countries")
    @classmethod
    def _countries(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for code in value:
            code = code.strip().upper()
            if not _COUNTRY.fullmatch(code):
                raise ValueError("countries must be ISO 3166-1 alpha-2 codes")
            if code not in out:
                out.append(code)
        return out

    @field_validator("required_skills", "preferred_skills", "excluded_skills")
    @classmethod
    def _skills(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for skill in value:
            canonical = canonical_skill(skill)
            if canonical and canonical not in out:
                out.append(canonical)
        return out

    @model_validator(mode="after")
    def _consistent(self) -> Criteria:
        excluded = set(self.excluded_skills)
        conflict = excluded & (set(self.required_skills) | set(self.preferred_skills))
        if conflict:
            raise ValueError(f"skills cannot be both wanted and excluded: {sorted(conflict)}")
        required = set(self.required_skills)
        self.preferred_skills = [s for s in self.preferred_skills if s not in required]
        alternative = [
            t
            for t in self.alternative_titles
            if t.casefold() not in {x.casefold() for x in self.titles}
        ]
        self.alternative_titles = alternative
        return self

    def has_relevance_criteria(self) -> bool:
        """Whether there is anything to judge relevance by (titles, functions, skills)."""
        return bool(
            self.titles
            or self.alternative_titles
            or self.job_functions
            or self.required_skills
            or self.preferred_skills
        )


def valid_hhmm(value: str | None) -> str | None:
    if value is not None and not _HHMM.fullmatch(value):
        raise ValueError("times must be HH:MM (24-hour)")
    return value


def valid_timezone(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("timezone must be an IANA time zone such as Africa/Lagos") from None
    return value


class NotificationSettings(BaseModel):
    """How one preference profile takes part in alerts (Batch 4 shape).

    Delivery controls (on/off, frequency, quiet hours, timezone, caps) are
    account-level: ``UserNotificationSettings``. A profile only says whether
    its matches may be alerted and can raise or lower the score threshold and
    narrow the job functions alerted.
    """

    model_config = ConfigDict(extra="forbid")

    include_in_alerts: bool = True
    #: Overrides the account's minimum alert score for this profile.
    min_score: int | None = Field(default=None, ge=0, le=100)
    #: When set, only jobs in these functions are alerted for this profile.
    job_functions: list[JobFunction] = Field(default_factory=list, max_length=12)


class AlertSettingsUpdate(BaseModel):
    """Account-level alert controls, as sent by the API or the bot (PATCH:
    omitted fields stay unchanged; ``null`` restores the configured default)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    frequency: Literal["immediate", "daily", "weekly"] | None = None
    min_score: int | None = Field(default=None, ge=0, le=100)
    quiet_hours_start: str | None = None
    quiet_hours_end: str | None = None
    timezone: str | None = Field(default=None, max_length=64)
    #: Telegram reminders for application follow-ups and interviews (null = on).
    reminders_enabled: bool | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_daily_cap(cls, data: Any) -> Any:
        # The daily cap was removed (D-074). Pages loaded before that still send it.
        if isinstance(data, dict) and "max_per_day" in data:
            return {k: v for k, v in data.items() if k != "max_per_day"}
        return data

    @field_validator("quiet_hours_start", "quiet_hours_end")
    @classmethod
    def _hhmm(cls, value: str | None) -> str | None:
        return valid_hhmm(value)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value: str | None) -> str | None:
        return valid_timezone(value)

    @model_validator(mode="after")
    def _consistent(self) -> AlertSettingsUpdate:
        fields = self.model_fields_set
        if ("quiet_hours_start" in fields) != ("quiet_hours_end" in fields) or (
            (self.quiet_hours_start is None) != (self.quiet_hours_end is None)
        ):
            raise ValueError("set both quiet_hours_start and quiet_hours_end, or neither")
        if self.quiet_hours_start is not None and self.quiet_hours_start == self.quiet_hours_end:
            raise ValueError("quiet hours must not start and end at the same time")
        if "enabled" in fields and self.enabled is None:
            raise ValueError("enabled must be true or false")
        return self


def criteria_document(criteria: Criteria) -> dict[str, Any]:
    document = criteria.model_dump(mode="json")
    if not criteria.remote_areas:
        # Profiles without it keep the document and fingerprint they always had.
        del document["remote_areas"]
    return document


def store_criteria(profile: Any, criteria: Criteria) -> None:
    document = criteria_document(criteria)
    profile.remote_areas = document.pop("remote_areas", [])
    profile.criteria = document
    profile.fingerprint = fingerprint(criteria)


def profile_document(profile: Any) -> dict[str, Any]:
    """The criteria of a stored profile as one document."""
    areas = {"remote_areas": profile.remote_areas} if profile.remote_areas else {}
    return {**profile.criteria, **areas}


def profile_criteria(profile: Any) -> Criteria:
    return load_criteria(profile_document(profile))


def fingerprint(criteria: Criteria) -> str:
    """Stable digest of everything matching depends on."""
    canonical = json.dumps(criteria_document(criteria), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_criteria(document: dict[str, Any]) -> Criteria:
    return Criteria.model_validate(document)

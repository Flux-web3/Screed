"""Public API response models (v1)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class CompanyRef(BaseModel):
    id: UUID
    name: str


class Salary(BaseModel):
    """Exactly what the source published. ``annual_*`` are derived by fixed
    multipliers (month x12, week x52, day x260, hour x2080) for filtering."""

    min: Decimal | None
    max: Decimal | None
    currency: str | None
    period: str | None
    annual_min: Decimal | None
    annual_max: Decimal | None


class SourceCredit(BaseModel):
    """Who supplied a job, for providers whose terms require a visible credit."""

    name: str
    url: str | None = None


class RemoteEligibility(BaseModel):
    """Who may apply to a remote job, as its source states it."""

    scope: Literal["worldwide", "countries", "regions", "unspecified"]
    countries: list[str] = Field(description="ISO 3166-1 alpha-2 codes named by the source")
    regions: list[str]
    summary: str


class JobSummary(BaseModel):
    id: UUID
    title: str
    company: CompanyRef | None
    location_text: str | None
    country_code: str | None
    city: str | None
    work_mode: str | None
    #: ``None`` when the job is not remote or its source gives nothing structured.
    remote_eligibility: RemoteEligibility | None = None
    employment_type: str | None
    seniority: str | None
    job_function: str | None
    skills: list[str]
    salary: Salary | None
    published_at: datetime | None = Field(
        description="When the vacancy was first published. Refreshing the advert or posting it "
        "again unchanged does not change it."
    )
    listed_at: datetime = Field(
        description="For order only. Without `published_at` it is when SCREED found the job, "
        "so never show it as a publication date."
    )
    recruiting_since: datetime | None = Field(
        default=None, description="Start of a later recruitment round the employer confirmed"
    )
    open_confirmed_at: datetime | None = Field(
        default=None, description="When the employer last confirmed that applications are open"
    )
    availability: Literal["active", "closed", "aged_out", "undated"] = Field(
        description="Only an active job is in search, matches and alerts. aged_out: first "
        "published more than 30 days ago. undated: the source gives no publication date."
    )
    closes_at: datetime | None
    visa_sponsorship: Literal["offered", "not_offered"] | None = Field(
        default=None, description="What the advert says. Null: it does not say."
    )
    relocation_support: Literal["offered", "not_offered"] | None = Field(
        default=None, description="Help with moving, as the advert says. Null: it does not say."
    )
    status: str
    quality_score: int | None
    is_synthetic: bool = Field(
        description="True for synthetic fixture data used in development. Never a real job."
    )
    #: Credit for the primary source when its terms require attribution.
    source_credit: SourceCredit | None = None
    viewed: bool | None = Field(
        default=None,
        description="In lists: whether the signed-in user has opened the job. "
        "Null for a visitor and on the public job page.",
    )
    not_interested: bool | None = Field(
        default=None,
        description="In lists: whether the signed-in user marked the job, or a copy of it, "
        '"Not interested". Null for a visitor and on the public job page.',
    )


class JobPage(BaseModel):
    items: list[JobSummary]
    next_cursor: str | None
    sort: str
    limit: int


class Listing(BaseModel):
    source_key: str
    source_name: str
    original_url: str
    external_job_id: str | None
    source_published_at: datetime | None
    first_seen_at: datetime
    last_seen_at: datetime
    missing_since: datetime | None
    attribution: str | None
    #: Where the attribution must link, when the provider requires a link.
    attribution_url: str | None = None
    #: The provider requires links to it to be followed (no ``rel="nofollow"``).
    follow_links: bool = False
    #: Whether the provider's terms allow schema.org JobPosting structured data.
    structured_data_allowed: bool = False


class JobDetail(JobSummary):
    description: str | None
    #: The text is an extract: the whole advert is on the source's page.
    description_is_extract: bool
    responsibilities: list[str]
    required_qualifications: list[str]
    preferred_qualifications: list[str]
    first_seen_at: datetime
    last_verified_at: datetime | None
    closed_at: datetime | None
    closed_reason: str | None
    #: The same listing was gone and came back on this day.
    reopened_at: datetime | None
    #: When an earlier vacancy with the same company, title and place closed: this may be
    #: the same one posted again.
    earlier_posting_closed_at: datetime | None
    apply_url: str | None
    quality_flags: list[str]
    field_provenance: dict[str, Any]
    classifier_version: str | None
    listings: list[Listing]


class CompanySummary(BaseModel):
    id: UUID
    name: str
    website_url: str | None
    open_jobs: int


class CompanyPage(BaseModel):
    items: list[CompanySummary]
    next_cursor: str | None


class PublicSource(BaseModel):
    source_key: str
    display_name: str
    kind: str
    attribution: str | None

"""Canonical vacancies and their original source listings."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from screed_api.db.base import Base
from screed_api.db.types import JSONDocument


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'unverified', 'possibly_stale', 'closed')",
            name="valid_status",
        ),
        CheckConstraint(
            "work_mode IS NULL OR work_mode IN ('remote', 'hybrid', 'on_site', 'unknown')",
            name="valid_work_mode",
        ),
        CheckConstraint("salary_min IS NULL OR salary_min >= 0", name="nonnegative_salary_min"),
        CheckConstraint("salary_max IS NULL OR salary_max >= 0", name="nonnegative_salary_max"),
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_max >= salary_min",
            name="salary_range_ordered",
        ),
        Index("ix_jobs_status_published_at", "status", "published_at"),
        Index(
            "ix_jobs_country_work_mode_type",
            "country_code",
            "work_mode",
            "employment_type",
        ),
        Index("ix_jobs_company_id", "company_id"),
        Index("ix_jobs_content_changed_at", "content_changed_at"),
        Index("ix_jobs_canonical_url", "canonical_url"),
        # Build 3 (Batch 2): search, lifecycle and intelligence.
        CheckConstraint(
            "closed_reason IS NULL OR closed_reason IN "
            "('expired', 'delisted', 'unverified', 'duplicate')",
            name="valid_closed_reason",
        ),
        CheckConstraint(
            "quality_score IS NULL OR (quality_score >= 0 AND quality_score <= 100)",
            name="valid_quality_score",
        ),
        CheckConstraint(
            "salary_annual_min IS NULL OR salary_annual_max IS NULL "
            "OR salary_annual_max >= salary_annual_min",
            name="salary_annual_range_ordered",
        ),
        CheckConstraint(
            "remote_scope IS NULL OR remote_scope IN "
            "('worldwide', 'countries', 'regions', 'unspecified')",
            name="valid_remote_scope",
        ),
        Index("ix_jobs_status_listed_at", "status", "listed_at", "id"),
        Index("ix_jobs_job_function", "job_function"),
        Index("ix_jobs_seniority", "seniority"),
        Index("ix_jobs_salary_annual_max", "salary_currency", "salary_annual_max"),
        Index("ix_jobs_closes_at", "closes_at"),
        Index("ix_jobs_classifier_version", "classifier_version"),
        Index(
            "ix_jobs_skills",
            "skills",
            postgresql_using="gin",
        ),
        *(
            CheckConstraint(
                f"{name} IS NULL OR {name} IN ('offered', 'not_offered')", name=f"valid_{name}"
            )
            for name in ("visa_sponsorship", "relocation_support")
        ),
        Index(
            "ix_jobs_described_roles",
            "described_roles",
            postgresql_using="gin",
            postgresql_where=text("described_roles <> '[]'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    company_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    location_text: Mapped[str | None] = mapped_column(String(500))
    country_code: Mapped[str | None] = mapped_column(String(2))
    city: Mapped[str | None] = mapped_column(String(160))
    work_mode: Mapped[str | None] = mapped_column(String(20))
    #: Who may apply to a remote job, as the source states it (``screed_api.geo``).
    #: NULL: not assessed (not remote, or the source states nothing structured).
    remote_scope: Mapped[str | None] = mapped_column(String(16))
    eligible_countries: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    eligible_regions: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    employment_type: Mapped[str | None] = mapped_column(String(40))
    seniority: Mapped[str | None] = mapped_column(String(40))
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    salary_currency: Mapped[str | None] = mapped_column(String(3))
    salary_period: Mapped[str | None] = mapped_column(String(20))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Publication date of an earlier advert that this one repeats unchanged
    #: (``catalogue.freshness``). ``published_at`` keeps what this advert's source stated.
    original_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: From ``job_recruitment_evidence``, never from an import: start of the latest
    #: recruitment round, and when the employer last confirmed that applications are open.
    recruited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    open_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        String(24),
        default="unverified",
        server_default=text("'unverified'"),
        nullable=False,
    )
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    # Build 2: the source whose listing created the job and owns its content fields.
    primary_source_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sources.id", ondelete="SET NULL")
    )
    # Batch 2: lifecycle and ordering. ``catalogue.freshness.listed_at``: the original
    # publication date (never a later round, D-174), else first_seen_at. Maintained by ingestion so browse ordering is a plain indexed column.
    listed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    closes_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str | None] = mapped_column(String(32))
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: True when the job came from a synthetic fixture source. Never shown as
    #: real: excluded from search where fixtures are not allowed and always
    #: labelled in API responses.
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # Batch 2: intelligence.
    job_function: Mapped[str | None] = mapped_column(String(40))
    skills: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    responsibilities: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    required_qualifications: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    preferred_qualifications: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    #: What the whole advert says (D-177): 'offered', 'not_offered', or not stated.
    visa_sponsorship: Mapped[str | None] = mapped_column(String(16))
    relocation_support: Mapped[str | None] = mapped_column(String(16))
    #: Roles whose work the advert describes, whatever its title (``intelligence.roles``).
    described_roles: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    salary_annual_min: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    salary_annual_max: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    quality_score: Mapped[int | None] = mapped_column(SmallInteger)
    quality_flags: Mapped[list[str]] = mapped_column(
        JSONDocument, default=list, server_default=text("'[]'"), nullable=False
    )
    field_provenance: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, default=dict, server_default=text("'{}'"), nullable=False
    )
    classifier_version: Mapped[str | None] = mapped_column(String(40))
    #: Last material change to content, enrichment or status (Batch 3). Unlike
    #: ``updated_at`` it is not bumped when a run merely re-sees an unchanged
    #: job, so it can version derived data such as job matches.
    content_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    #: A new alert episode: when a source listed the closed job again (Batch 4), or when the
    #: latest recruitment round that was not withdrawn was recorded (``catalogue.evidence``).
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Set when an operator confirmed this vacancy duplicates another; the job is
    #: then closed with ``closed_reason='duplicate'`` and its listings moved.
    duplicate_of_job_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class JobSource(Base):
    __tablename__ = "job_sources"
    __table_args__ = (
        UniqueConstraint("source_id", "canonical_url", name="uq_job_sources_source_canonical"),
        Index(
            "uq_job_sources_source_external_id",
            "source_id",
            "external_job_id",
            unique=True,
            postgresql_where=text("external_job_id IS NOT NULL"),
            sqlite_where=text("external_job_id IS NOT NULL"),
        ),
        Index("ix_job_sources_job_id", "job_id"),
        Index("ix_job_sources_canonical_url", "canonical_url"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sources.id", ondelete="RESTRICT"), nullable=False
    )
    external_job_id: Mapped[str | None] = mapped_column(String(300))
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    original_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    source_fingerprint: Mapped[str | None] = mapped_column(String(128))
    # Build 2 provenance.
    url_is_job_specific: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    last_source_run_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("source_runs.id", ondelete="SET NULL")
    )
    source_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONDocument, default=dict, server_default=text("'{}'"), nullable=False
    )
    # Stored only when the source policy permits raw payload retention.
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONDocument)
    #: Set when a successful full-snapshot run of this source no longer returned
    #: the listing; cleared when it is seen again.
    missing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class JobDuplicateCandidate(Base):
    """A suspected cross-provider duplicate awaiting (or after) operator review.

    A pair is merged by an operator, or by the detector when it is near certain
    (``catalogue.duplicates.is_certain``; ``decided_by`` starts with ``system:``).
    Who decided, when and why is recorded here.
    ``job_a_id`` is always the smaller UUID, so a pair is stored once.
    """

    __tablename__ = "job_duplicate_candidates"
    __table_args__ = (
        UniqueConstraint("job_a_id", "job_b_id", name="uq_job_duplicate_candidates_pair"),
        CheckConstraint("job_a_id < job_b_id", name="ordered_pair"),
        CheckConstraint(
            "status IN ('pending', 'merged', 'distinct', 'superseded')", name="valid_status"
        ),
        CheckConstraint("confidence >= 0 AND confidence <= 100", name="valid_confidence"),
        Index("ix_job_duplicate_candidates_status", "status", "confidence"),
        Index("ix_job_duplicate_candidates_job_b", "job_b_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    job_a_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    job_b_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    confidence: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONDocument, nullable=False)
    detector_version: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    canonical_job_id: Mapped[UUID | None] = mapped_column(Uuid)
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(500))
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class JobRecruitmentEvidence(Base):
    """What an employer said that keeps an older vacancy on offer (``catalogue.evidence``).

    Rows are withdrawn, never deleted, and protect their job from being deleted.
    """

    __tablename__ = "job_recruitment_evidence"
    __table_args__ = (
        CheckConstraint("kind IN ('applications_open', 'new_round')", name="valid_kind"),
        CheckConstraint(
            "basis IN ('employer_statement', 'employer_careers_page', 'employer_announcement')",
            name="valid_basis",
        ),
        CheckConstraint(
            "(kind = 'new_round') = (round_started_at IS NOT NULL)"
            " AND (kind = 'new_round') = (round_label IS NOT NULL)",
            name="round_described",
        ),
        Index("ix_job_recruitment_evidence_job_id", "job_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    job_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    basis: Mapped[str] = mapped_column(String(32), nullable=False)
    #: Who or what at the employer said it.
    source: Mapped[str] = mapped_column(String(200), nullable=False)
    #: The address of the page, or where the written statement is kept.
    reference: Mapped[str] = mapped_column(String(2048), nullable=False)
    statement: Mapped[str] = mapped_column(String(2000), nullable=False)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    round_label: Mapped[str | None] = mapped_column(String(120))
    round_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: The job's original publication date at that moment, for the record.
    original_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recorded_by: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_by: Mapped[str | None] = mapped_column(String(200))
    withdrawn_reason: Mapped[str | None] = mapped_column(String(500))


class RemovedListing(Base):
    """A listing whose job was removed by retention (``catalogue.retention``).

    Hashes instead of texts keep a row small; nothing here describes a person. Without this
    row, a listing its source still returns would be imported as a new job.
    """

    __tablename__ = "removed_listings"
    __table_args__ = (
        Index(
            "ix_removed_listings_url_key", "url_key", postgresql_where=text("url_key IS NOT NULL")
        ),
        Index(
            "ix_removed_listings_content_key",
            "content_key",
            postgresql_where=text("content_key IS NOT NULL"),
        ),
    )

    #: Source and its number for the listing, or the address where it has none.
    listing_key: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    #: The advert's address, where addresses stand for one job each.
    url_key: Mapped[UUID | None] = mapped_column(Uuid)
    #: Employer, title, place and text: recognises the same advert posted again.
    content_key: Mapped[UUID | None] = mapped_column(Uuid)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    removed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

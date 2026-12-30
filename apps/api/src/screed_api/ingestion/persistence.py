"""Batched, idempotent catalogue writes for one page of candidates.

Deduplication is deliberately conservative:

1. Within a source, a listing is identified by its stable external ID, or by
   its canonical URL when the source provides no ID.
2. Across sources, a new listing joins an existing job only when *both*
   listings carry a job-specific canonical URL (declared by the connector) and
   resolve to the same company. Title similarity is never used.

Everything here runs inside one short transaction opened by the caller after
all network I/O for the page has finished. The number of statements per page
is constant (it does not grow with the number of candidates).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import and_, bindparam, case, exists, func, insert, not_, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased

from screed_api.catalogue import freshness, retention
from screed_api.catalogue.reclassify import READ_IN_FULL, what_matching_reads
from screed_api.catalogue.takedown import TAKEN_DOWN
from screed_api.ingestion.contracts import JobCandidate, RejectionReason
from screed_api.ingestion.normalization import content_fingerprint, normalize_company_name
from screed_api.intelligence import CLASSIFIER_VERSION, EnrichmentInput, enrich
from screed_api.models import Company, Job, JobSource


@dataclass(frozen=True)
class PreparedCandidate:
    candidate: JobCandidate
    raw_payload: dict[str, Any] | None = None
    #: The whole text of an advert of which ``candidate`` holds an extract. Facts are read
    #: from it (D-177); it is never stored.
    full_text: str | None = None

    @property
    def fingerprint(self) -> str:
        return candidate_fingerprint(self.candidate)


@dataclass(frozen=True)
class SourceContext:
    source_id: UUID
    urls_identify_jobs: bool
    store_raw_payload: bool
    is_synthetic: bool = False
    #: Set while retention is on: a new job published before this would be removed at once,
    #: so it is not stored.
    oldest: datetime | None = None


@dataclass(frozen=True)
class Rejection:
    external_id: str | None
    reason: RejectionReason
    detail: str | None = None


@dataclass
class BatchResult:
    inserted: int = 0
    merged: int = 0
    updated: int = 0
    unchanged: int = 0
    #: Repeats inside a page, or of an unchanged listing that this run already stored.
    duplicates: int = 0
    #: Not stored: removed by retention before, or published too long ago to be kept.
    past_retention: int = 0
    rejections: list[Rejection] = field(default_factory=list)

    @property
    def accepted(self) -> int:
        return self.inserted + self.merged + self.updated + self.unchanged


#: Adverts of stored jobs read again per page (about 8 ms each). After a release with new
#: rules the rest follows with the next imports, well inside the worker's time limit.
READ_PER_PAGE = 250

_CONTENT_FIELDS = (
    "title",
    "company_name",
    "description",
    "location_text",
    "country_code",
    "city",
    "work_mode",
    "employment_type",
    "seniority",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "published_at",
    "canonical_url",
)


# Fields added after Batch 1 are fingerprinted only when present, so existing
# listings do not all register as "changed" after an upgrade.
_OPTIONAL_CONTENT_FIELDS = (
    "closes_at",
    "skills",
    "remote_scope",
    "eligible_countries",
    "eligible_regions",
    "published_at_unverified",
)


def publication_date(candidate: JobCandidate, observed_at: datetime) -> datetime | None:
    """The date the source states as publication, never later than when it was seen."""
    if candidate.published_at is None or candidate.published_at_unverified:
        return None
    return min(candidate.published_at, observed_at)


def candidate_fingerprint(candidate: JobCandidate) -> str:
    fields = {name: getattr(candidate, name) for name in _CONTENT_FIELDS}
    for name in _OPTIONAL_CONTENT_FIELDS:
        value = getattr(candidate, name)
        if value:
            fields[name] = list(value) if isinstance(value, tuple) else value
    return content_fingerprint(fields)


def advert_digest(text: str) -> str:
    return hashlib.blake2b(text.encode(), digest_size=8).hexdigest()


def enrichment_input(
    candidate: JobCandidate, has_company: bool, full_text: str | None = None
) -> EnrichmentInput:
    return EnrichmentInput(
        title=candidate.title,
        description=full_text or candidate.description,
        transient=full_text is not None,
        location_text=candidate.location_text,
        source_seniority=candidate.seniority,
        source_employment_type=candidate.employment_type,
        source_work_mode=candidate.work_mode.value if candidate.work_mode else None,
        source_skills=candidate.skills,
        salary_min=candidate.salary_min,
        salary_max=candidate.salary_max,
        salary_currency=candidate.salary_currency,
        salary_period=candidate.salary_period,
        has_company=has_company,
        has_location=bool(candidate.country_code or candidate.city or candidate.location_text),
        published_at=candidate.published_at,
    )


def first_published(stored: datetime | None, stated: datetime | None) -> datetime | None:
    """The publication date of a job is the first one a source stated.

    Many sources move the date of a listing whenever they refresh it. Following them would
    show an old job as new and keep it for ever. The date a source states today is kept on
    its listing (``job_sources.source_published_at``)."""
    return min((date for date in (stored, stated) if date is not None), default=None)


def _facts(item: PreparedCandidate, company_id: UUID | None) -> dict[str, Any]:
    columns = enrich(
        enrichment_input(item.candidate, company_id is not None, item.full_text)
    ).as_columns()
    if item.full_text is not None:
        columns["field_provenance"][READ_IN_FULL] = {
            "digest": advert_digest(item.full_text),
            "by": CLASSIFIER_VERSION,
        }
    return columns


def _job_content(
    item: PreparedCandidate, company_id: UUID | None, observed_at: datetime
) -> dict[str, Any]:
    """Canonical job columns: source values plus deterministic enrichment."""
    candidate = item.candidate
    return {
        "company_id": company_id,
        "title": candidate.title,
        "description": candidate.description,
        "location_text": candidate.location_text,
        "country_code": candidate.country_code,
        "city": candidate.city,
        "remote_scope": candidate.remote_scope,
        "eligible_countries": list(candidate.eligible_countries),
        "eligible_regions": list(candidate.eligible_regions),
        "salary_min": candidate.salary_min,
        "salary_max": candidate.salary_max,
        "salary_currency": candidate.salary_currency,
        "published_at": publication_date(candidate, observed_at),
        "closes_at": candidate.closes_at,
        # seniority, employment_type, work_mode, salary_period come back
        # normalized to controlled vocabularies, with field provenance.
        **_facts(item, company_id),
    }


def dedupe_within_page(
    prepared: Sequence[PreparedCandidate],
) -> tuple[list[PreparedCandidate], int, list[Rejection]]:
    """Drop exact repeats inside one page; reject conflicting identities."""
    unique: list[PreparedCandidate] = []
    duplicates = 0
    rejections: list[Rejection] = []
    seen_ids: set[str] = set()
    url_owner: dict[str, str | None] = {}
    for item in prepared:
        candidate = item.candidate
        ext, url = candidate.external_id, candidate.canonical_url
        if ext is not None and ext in seen_ids:
            duplicates += 1
            continue
        if url in url_owner:
            owner = url_owner[url]
            if ext is None or owner is None or owner == ext:
                duplicates += 1
            else:
                rejections.append(
                    Rejection(
                        ext,
                        RejectionReason.CANONICAL_URL_CONFLICT,
                        f"canonical URL already used by listing {owner!r} in this page",
                    )
                )
            continue
        if ext is not None:
            seen_ids.add(ext)
        url_owner[url] = ext
        unique.append(item)
    return unique, duplicates, rejections


def resolve_companies(session: Session, candidates: Iterable[JobCandidate]) -> dict[str, UUID]:
    """Return normalized-name → company ID, inserting unknown companies once."""
    wanted: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        if not candidate.company_name:
            continue
        key = normalize_company_name(candidate.company_name)
        if key and key not in wanted:
            wanted[key] = {
                "name": candidate.company_name,
                "normalized_name": key,
                "website_url": candidate.company_website_url,
            }
    if not wanted:
        return {}
    rows = [wanted[key] for key in sorted(wanted)]  # stable lock order
    session.execute(
        pg_insert(Company).values(rows).on_conflict_do_nothing(index_elements=["normalized_name"])
    )
    websites = [
        {"key": row["normalized_name"], "website": row["website_url"]}
        for row in rows
        if row["website_url"]
    ]
    if websites:
        # Fill a missing website for companies first seen without one.
        session.execute(
            update(Company.__table__)
            .where(
                and_(
                    Company.__table__.c.normalized_name == bindparam("key"),
                    Company.__table__.c.website_url.is_(None),
                )
            )
            .values(website_url=bindparam("website"), updated_at=func.now()),
            websites,
        )
    found = session.execute(
        select(Company.normalized_name, Company.id).where(Company.normalized_name.in_(list(wanted)))
    )
    return {name: company_id for name, company_id in found}


@dataclass
class _ExistingListing:
    id: UUID
    job_id: UUID
    external_job_id: str | None
    canonical_url: str
    fingerprint: str | None
    job_primary_source_id: UUID | None
    #: The source whose content the job shows no longer lists it.
    primary_gone: bool
    job_published_at: datetime | None
    original_url: str
    source_published_at: datetime | None
    source_metadata: dict[str, Any] | None
    url_is_job_specific: bool
    missing_since: datetime | None
    last_source_run_id: UUID | None
    #: Which text the job's facts were read from, by which rules.
    read_in_full: dict[str, Any] | None

    def unread(self, item: PreparedCandidate) -> bool:
        """Whether the whole advert says something these rules have not read yet."""
        return item.full_text is not None and self.read_in_full != {
            "digest": advert_digest(item.full_text),
            "by": CLASSIFIER_VERSION,
        }

    def says_the_same(self, candidate: JobCandidate, source: SourceContext) -> bool:
        """Whether a listing with an unchanged fingerprint has nothing else to store."""
        return (
            not source.store_raw_payload
            and self.canonical_url == candidate.canonical_url
            and self.original_url == candidate.original_url
            and self.source_published_at == candidate.published_at
            and self.source_metadata == candidate.source_metadata
            and self.url_is_job_specific == source.urls_identify_jobs
            # A listing stored without a number takes the one its source now gives.
            and (self.external_job_id is not None or candidate.external_id is None)
        )


def _load_existing(
    session: Session, source_id: UUID, items: Sequence[PreparedCandidate]
) -> tuple[dict[str, _ExistingListing], dict[str, _ExistingListing]]:
    ext_ids = [i.candidate.external_id for i in items if i.candidate.external_id is not None]
    urls = [i.candidate.canonical_url for i in items]
    shown = aliased(JobSource)
    columns = (
        JobSource.id,
        JobSource.job_id,
        JobSource.external_job_id,
        JobSource.canonical_url,
        JobSource.source_fingerprint,
        Job.primary_source_id,
        ~exists().where(
            shown.job_id == Job.id,
            shown.source_id == Job.primary_source_id,
            shown.missing_since.is_(None),
        ),
        Job.published_at,
        JobSource.original_url,
        JobSource.source_published_at,
        JobSource.source_metadata,
        JobSource.url_is_job_specific,
        JobSource.missing_since,
        JobSource.last_source_run_id,
        Job.field_provenance[READ_IN_FULL],
    )
    by_ext: dict[str, _ExistingListing] = {}
    by_url: dict[str, _ExistingListing] = {}
    base = select(*columns).join(Job, Job.id == JobSource.job_id)
    conditions = []
    if ext_ids:
        conditions.append(JobSource.external_job_id.in_(ext_ids))
    if urls:
        conditions.append(JobSource.canonical_url.in_(urls))
    if not conditions:
        return by_ext, by_url
    rows = session.execute(base.where(JobSource.source_id == source_id, or_(*conditions)))
    for row in rows:
        listing = _ExistingListing(*row)
        if listing.external_job_id is not None:
            by_ext[listing.external_job_id] = listing
        by_url[listing.canonical_url] = listing
    return by_ext, by_url


#: One lock per advert URL, always in the same order, held until the page is committed.
LOCK_ADVERTS = text(
    """
    SELECT pg_advisory_xact_lock(key)
      FROM (SELECT DISTINCT hashtextextended('screed:advert:' || url, 0) AS key
              FROM unnest(CAST(:urls AS text[])) AS url
             ORDER BY key) AS adverts
    """
)


def _cross_source_matches(
    session: Session,
    source_id: UUID,
    pending: Sequence[tuple[PreparedCandidate, UUID | None]],
) -> dict[str, UUID]:
    """canonical_url → existing job ID for safe cross-source merges."""
    pairs = {(p.candidate.canonical_url, company) for p, company in pending if company is not None}
    if not pairs:
        return {}
    urls = sorted({url for url, _ in pairs})
    # Two sources may bring the same advert at the same moment. The second waits here
    # until the first has committed, and then finds its job instead of adding a copy.
    session.execute(LOCK_ADVERTS, {"urls": urls})
    rows = session.execute(
        select(JobSource.canonical_url, Job.company_id, Job.id, Job.first_seen_at)
        .join(Job, Job.id == JobSource.job_id)
        .where(
            JobSource.canonical_url.in_(urls),
            JobSource.url_is_job_specific.is_(True),
            JobSource.source_id != source_id,
            Job.company_id.is_not(None),
        )
        .order_by(Job.first_seen_at, Job.id)
    )
    matches: dict[str, UUID] = {}
    for url, company_id, job_id, _ in rows:
        if (url, company_id) in pairs and url not in matches:
            matches[url] = job_id  # earliest canonical job wins, deterministically
    return matches


def write_batch(
    session: Session,
    *,
    source: SourceContext,
    run_id: UUID,
    observed_at: datetime,
    prepared: Sequence[PreparedCandidate],
) -> BatchResult:
    result = BatchResult()
    unique, result.duplicates, conflict_rejections = dedupe_within_page(prepared)
    result.rejections.extend(conflict_rejections)
    if not unique:
        return result

    companies = resolve_companies(session, (item.candidate for item in unique))

    def company_for(candidate: JobCandidate) -> UUID | None:
        if not candidate.company_name:
            return None
        key = normalize_company_name(candidate.company_name)
        return companies.get(key) if key else None

    by_ext, by_url = _load_existing(session, source.source_id, unique)

    listing_updates: list[dict[str, Any]] = []
    #: Listings that only need their last sighting noted -> their job.
    seen_only: dict[UUID, UUID] = {}
    #: Changed listings -> their job.
    listing_jobs: dict[UUID, UUID] = {}
    job_content_updates: list[dict[str, Any]] = []
    #: Unchanged listings whose whole text has to be read (again), by job.
    to_read: dict[UUID, tuple[PreparedCandidate, UUID | None]] = {}
    touched_jobs: set[UUID] = set()
    new_items: list[tuple[PreparedCandidate, UUID | None]] = []
    #: The earliest date this page states for jobs that exist, whichever source owns them.
    stated: dict[UUID, datetime] = {}

    def state_date(job_id: UUID, candidate: JobCandidate) -> None:
        if date := publication_date(candidate, observed_at):
            stated[job_id] = min(date, stated.get(job_id, date))

    for item in unique:
        candidate = item.candidate
        ext = candidate.external_id
        existing: _ExistingListing | None = None
        if ext is not None:
            existing = by_ext.get(ext)
            if existing is None:
                url_match = by_url.get(candidate.canonical_url)
                if url_match is not None:
                    if url_match.external_job_id is None:
                        existing = url_match  # adopt: the source started supplying IDs
                    else:
                        result.rejections.append(
                            Rejection(
                                ext,
                                RejectionReason.CANONICAL_URL_CONFLICT,
                                f"canonical URL already belongs to listing "
                                f"{url_match.external_job_id!r}",
                            )
                        )
                        continue
        else:
            existing = by_url.get(candidate.canonical_url)

        if existing is None:
            new_items.append((item, company_for(candidate)))
            continue

        if existing.fingerprint == TAKEN_DOWN:
            result.unchanged += 1
            continue

        url_changed = candidate.canonical_url != existing.canonical_url
        if url_changed:
            holder = by_url.get(candidate.canonical_url)
            if holder is not None and holder.id != existing.id:
                result.rejections.append(
                    Rejection(
                        ext,
                        RejectionReason.CANONICAL_URL_CONFLICT,
                        "new canonical URL already belongs to another listing of this source",
                    )
                )
                continue

        fingerprint = item.fingerprint
        changed = fingerprint != existing.fingerprint
        same = not changed and existing.says_the_same(candidate, source)
        if same and existing.last_source_run_id == run_id and existing.missing_since is None:
            # Searches of one source overlap: this run already stored it, moments ago.
            result.duplicates += 1
            continue
        if same:
            seen_only[existing.id] = existing.job_id
        else:
            listing_jobs[existing.id] = existing.job_id
            listing_updates.append(
                {
                    "id": existing.id,
                    "canonical_url": candidate.canonical_url,
                    "external_job_id": existing.external_job_id or ext,
                    "original_url": candidate.original_url,
                    "source_published_at": candidate.published_at,
                    "source_fingerprint": fingerprint,
                    "source_metadata": candidate.source_metadata,
                    "raw_payload": item.raw_payload if source.store_raw_payload else None,
                    "url_is_job_specific": source.urls_identify_jobs,
                    "last_source_run_id": run_id,
                    "last_seen_at": observed_at,
                    "missing_since": None,
                    "updated_at": observed_at,
                }
            )
        touched_jobs.add(existing.job_id)
        state_date(existing.job_id, candidate)
        owns_content = existing.job_primary_source_id in (None, source.source_id)
        # A job shows one source's text, credit and Apply link together. When that
        # source drops the job, one that still lists it takes over all three.
        takes_over = not owns_content and existing.primary_gone
        if takes_over or (changed and owns_content):
            job_content_updates.append(
                {
                    "id": existing.job_id,
                    "canonical_url": candidate.canonical_url,
                    "primary_source_id": source.source_id,
                    **_job_content(item, company_for(candidate), observed_at),
                    "published_at": first_published(
                        existing.job_published_at, publication_date(candidate, observed_at)
                    ),
                }
            )
        elif owns_content and len(to_read) < READ_PER_PAGE and existing.unread(item):
            to_read[existing.job_id] = (item, company_for(candidate))
        if changed:
            result.updated += 1
        else:
            result.unchanged += 1

    new_listings: list[dict[str, Any]] = []
    created_ids: list[UUID] = []
    if new_items:
        merges = (
            _cross_source_matches(session, source.source_id, new_items)
            if source.urls_identify_jobs
            else {}
        )
        to_create: list[tuple[PreparedCandidate, UUID | None]] = []
        for item, company_id in new_items:
            job_id = merges.get(item.candidate.canonical_url)
            if job_id is not None:
                result.merged += 1
                touched_jobs.add(job_id)
                state_date(job_id, item.candidate)
                new_listings.append(_listing_row(item, job_id, source, run_id, observed_at))
            else:
                to_create.append((item, company_id))
        to_create = _without_removed(session, source, observed_at, to_create, result)

        if to_create:
            # IDs are generated here so the insert is one batched statement
            # with no RETURNING round-trips and an unambiguous ID mapping.
            created_ids = [uuid4() for _ in to_create]
            job_rows = [
                {
                    "id": job_id,
                    **_job_content(item, company_id, observed_at),
                    "canonical_url": item.candidate.canonical_url,
                    "primary_source_id": source.source_id,
                    "is_synthetic": source.is_synthetic,
                    "listed_at": publication_date(item.candidate, observed_at) or observed_at,
                    "status": _initial_status(item.candidate, observed_at),
                    "closed_at": _expired_at(item.candidate, observed_at),
                    "closed_reason": "expired"
                    if _expired_at(item.candidate, observed_at)
                    else None,
                    "status_changed_at": observed_at,
                    "content_changed_at": observed_at,
                    "first_seen_at": observed_at,
                    "last_seen_at": observed_at,
                    "last_verified_at": observed_at,
                }
                for (item, company_id), job_id in zip(to_create, created_ids, strict=True)
            ]
            # Empty fields are written out: left out, SQLAlchemy sends one statement per
            # combination of filled fields (115 round trips for a page of 216 jobs).
            session.execute(insert(Job).execution_options(render_nulls=True), job_rows)
            for (item, _), job_id in zip(to_create, created_ids, strict=True):
                new_listings.append(_listing_row(item, job_id, source, run_id, observed_at))
            result.inserted += len(created_ids)

    if touched_jobs:
        # Several sources can list one job: lock in one order, so that imports running
        # side by side wait for each other instead of deadlocking.
        locked = set(
            session.scalars(
                select(Job.id)
                .where(Job.id.in_(touched_jobs))
                .order_by(Job.id)
                .with_for_update(key_share=True)
            )
        )
        if gone := touched_jobs - locked:
            # Retention removed them, with their listings, since this page was looked up.
            touched_jobs = locked
            seen_only = {row: job for row, job in seen_only.items() if job not in gone}
            listing_updates = [r for r in listing_updates if listing_jobs[r["id"]] not in gone]
            job_content_updates = [r for r in job_content_updates if r["id"] not in gone]
            new_listings = [r for r in new_listings if r["job_id"] not in gone]
            stated = {job: date for job, date in stated.items() if job not in gone}
            to_read = {job: item for job, item in to_read.items() if job not in gone}
    if new_listings:
        session.execute(insert(JobSource).execution_options(render_nulls=True), new_listings)
    if listing_updates:
        session.execute(update(JobSource), listing_updates)
    if seen_only:
        session.execute(
            update(JobSource)
            .where(JobSource.id.in_(sorted(seen_only)))
            .values(
                last_source_run_id=run_id,
                last_seen_at=observed_at,
                missing_since=None,
                updated_at=observed_at,
            )
            .execution_options(synchronize_session=False)
        )
    if job_content_updates:
        for row in job_content_updates:
            row["updated_at"] = observed_at
            row["content_changed_at"] = observed_at
        session.execute(update(Job), job_content_updates)
    if to_read:
        _read_adverts(session, to_read, observed_at)
    if stated:
        session.execute(
            text(
                """
                UPDATE jobs SET published_at = page.date
                FROM unnest(CAST(:ids AS uuid[]), CAST(:dates AS timestamptz[])) AS page(id, date)
                WHERE jobs.id = page.id
                  AND (jobs.published_at IS NULL OR jobs.published_at > page.date)
                """
            ),
            {"ids": list(stated), "dates": list(stated.values())},
        )
    freshness.discard_unverified_dates(session, observed_at, touched_jobs)
    if touched_jobs:
        # Seen again from a source that lists it now: verifiably open, unless
        # the source-stated closing date has passed.
        expired = and_(Job.closes_at.is_not(None), Job.closes_at < observed_at)
        new_status = case((expired, "closed"), else_="open")
        session.execute(
            update(Job)
            .where(Job.id.in_(sorted(touched_jobs)))
            .values(
                status=new_status,
                status_changed_at=case(
                    (Job.status != new_status, observed_at), else_=Job.status_changed_at
                ),
                content_changed_at=case(
                    (Job.status != new_status, observed_at), else_=Job.content_changed_at
                ),
                # A closed job listed again starts a new alert episode (Batch 4).
                reopened_at=case(
                    (and_(Job.status == "closed", not_(expired)), observed_at),
                    else_=Job.reopened_at,
                ),
                closed_at=case((expired, func.coalesce(Job.closed_at, observed_at)), else_=None),
                closed_reason=case((expired, "expired"), else_=None),
                listed_at=freshness.listed_at(),
                last_seen_at=func.greatest(Job.last_seen_at, observed_at),
                last_verified_at=observed_at,
                updated_at=observed_at,
            )
            .execution_options(synchronize_session=False)
        )
    freshness.inherit_original_dates(session, observed_at, created_ids)
    retention.inherit_removed_dates(session, observed_at, created_ids)
    return result


def _read_adverts(
    session: Session,
    items: dict[UUID, tuple[PreparedCandidate, UUID | None]],
    observed_at: datetime,
) -> None:
    """Facts for jobs stored before, from the text their source still sends. As in
    ``catalogue.reclassify``, matches are worked out again only where they could differ."""
    rows = []
    for job in session.scalars(select(Job).where(Job.id.in_(items))):
        item, _ = items[job.id]
        columns = _facts(item, job.company_id)
        before = {name: getattr(job, name) for name in columns}
        if _less_digest(before) == _less_digest(columns):
            continue  # The same facts from other words, such as "posted 3 days ago".
        same = what_matching_reads(job, {}) == what_matching_reads(job, columns)
        columns["content_changed_at"] = job.content_changed_at if same else observed_at
        rows.append({"id": job.id, **columns})
    if rows:
        session.execute(update(Job), rows)


def _less_digest(columns: dict[str, Any]) -> dict[str, Any]:
    provenance = dict(columns["field_provenance"] or {})
    provenance[READ_IN_FULL] = (provenance.get(READ_IN_FULL) or {}).get("by")
    return {**columns, "field_provenance": provenance}


def _without_removed(
    session: Session,
    source: SourceContext,
    observed_at: datetime,
    items: list[tuple[PreparedCandidate, UUID | None]],
    result: BatchResult,
) -> list[tuple[PreparedCandidate, UUID | None]]:
    """New listings, less those of jobs that retention removed or would remove at once.

    Asked after the existing listings were looked up: a job removed in between is then
    found here, because its listing and this record change in one transaction."""
    if not items:
        return items

    def keys(candidate: JobCandidate) -> set[UUID]:
        url = candidate.canonical_url
        return {
            retention.listing_key(source.source_id, candidate.external_id, url),
            retention.listing_key(source.source_id, None, url),
        }

    def url_keys(candidate: JobCandidate) -> set[UUID]:
        return {retention.url_key(candidate.canonical_url)} if source.urls_identify_jobs else set()

    listings, urls = retention.seen_again(
        session,
        observed_at,
        set().union(*(keys(item.candidate) for item, _ in items)),
        set().union(*(url_keys(item.candidate) for item, _ in items)),
    )

    def too_old(candidate: JobCandidate) -> bool:
        date = publication_date(candidate, observed_at)
        return (
            source.oldest is not None
            and date is not None
            and date < source.oldest
            and retention.believable(date, observed_at)
        )

    kept = [
        (item, company)
        for item, company in items
        if not (
            keys(item.candidate) & listings
            or url_keys(item.candidate) & urls
            or too_old(item.candidate)
        )
    ]
    result.past_retention += len(items) - len(kept)
    return kept


def _expired_at(candidate: JobCandidate, observed_at: datetime) -> datetime | None:
    if candidate.closes_at is not None and candidate.closes_at < observed_at:
        return observed_at
    return None


def _initial_status(candidate: JobCandidate, observed_at: datetime) -> str:
    return "closed" if _expired_at(candidate, observed_at) else "open"


def _listing_row(
    item: PreparedCandidate,
    job_id: UUID,
    source: SourceContext,
    run_id: UUID,
    observed_at: datetime,
) -> dict[str, Any]:
    candidate = item.candidate
    return {
        "job_id": job_id,
        "source_id": source.source_id,
        "external_job_id": candidate.external_id,
        "canonical_url": candidate.canonical_url,
        "original_url": candidate.original_url,
        "source_published_at": candidate.published_at,
        "first_seen_at": observed_at,
        "last_seen_at": observed_at,
        "source_fingerprint": item.fingerprint,
        "url_is_job_specific": source.urls_identify_jobs,
        "last_source_run_id": run_id,
        "source_metadata": candidate.source_metadata,
        "raw_payload": item.raw_payload if source.store_raw_payload else None,
        "updated_at": observed_at,
    }


__all__ = [
    "BatchResult",
    "PreparedCandidate",
    "Rejection",
    "SourceContext",
    "candidate_fingerprint",
    "dedupe_within_page",
    "resolve_companies",
    "write_batch",
]

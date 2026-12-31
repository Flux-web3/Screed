"""Cross-provider duplicate detection, review and merging.

Exact matches (the same job-specific URL from two providers for the same
company) are merged automatically at ingestion (``ingestion.persistence``).
Otherwise this module scores pairs of open vacancies from **different** sources
of the **same** company. A pair is merged automatically only when it is near
certain (:func:`is_certain`): the same title, practically the same full text,
published within two weeks, open to the same places, and exactly one candidate
on each side. Of some sources only a short extract is kept (``OWNER_DECISIONS``),
and two extracts of one advert read differently: there the text says nothing, and
the same title, employer and country within two days count. Other plausible pairs are queued for an operator, who merges them
or marks them distinct.

Rules that keep distinct vacancies apart:

* the same company and a similar title are never enough on their own: the
  normalized titles must be identical, and no hard field may conflict
  (country, city, work mode, employment type, seniority, disclosed salary, the
  countries a remote job is open to);
* two jobs that share a source are never candidates: one provider listing two
  postings means two vacancies;
* a pair below ``MIN_CONFIDENCE`` is not recorded at all.

Merging moves the duplicate's listings onto the canonical job, closes the
duplicate (``closed_reason='duplicate'``) and links it. Saved jobs, applications,
preparation plans and documents follow. Alert generation skips a job a
user was already notified about under a merged duplicate, so a merge never
sends a second alert for the same vacancy.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased, sessionmaker

from screed_api.catalogue import evidence
from screed_api.ingestion.approvals import OWNER_DECISIONS
from screed_api.models import (
    Application,
    CareerDocument,
    Job,
    JobDuplicateCandidate,
    JobRecruitmentEvidence,
    JobSource,
    PrepPlan,
    SavedJob,
    Source,
)

DETECTOR_VERSION = "dup-v2"
AUTO_ACTOR = f"system:{DETECTOR_VERSION}"
MIN_CONFIDENCE = 60
#: Automatic merges need at least this share of common words in the full texts.
CERTAIN_SIMILARITY = 0.9
CERTAIN_GAP = timedelta(days=14)
#: The same, when one side is only an extract and the texts cannot be compared.
EXTRACT_GAP = timedelta(days=2)
#: Companies with more open jobs than this are scanned in this many newest jobs:
#: bounded work per run on Neon Free.
MAX_JOBS_PER_COMPANY = 300
_WORD = re.compile(r"[a-z0-9]+")
_NOISE = frozenset({"remote", "hybrid", "onsite", "f", "m", "d", "x", "w", "h"})


def title_key(title: str) -> str:
    """Case-, accent- and punctuation-insensitive title; drops gender markers
    like ``(m/f/d)`` and work-mode suffixes such as ``- Remote``."""
    folded = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().casefold()
    words = [w for w in _WORD.findall(folded) if w not in _NOISE]
    return " ".join(words)


#: An earlier posting older than this says little about the present one.
REPOST_WINDOW = timedelta(days=180)


def earlier_posting(session: Session, job: Job) -> Job | None:
    """The latest closed vacancy of the same company with the same title in the same
    place, gone before this one appeared. Perhaps the same vacancy posted again, perhaps
    another opening: it is only ever mentioned, and never merged."""
    if job.company_id is None:
        return None
    closed = session.scalars(
        select(Job)
        .where(
            Job.company_id == job.company_id,
            Job.id != job.id,
            Job.status == "closed",
            Job.closed_reason.is_distinct_from("duplicate"),
            Job.closed_at <= job.first_seen_at,
            Job.closed_at >= job.first_seen_at - REPOST_WINDOW,
            Job.country_code.is_not_distinct_from(job.country_code),
        )
        .order_by(Job.closed_at.desc(), Job.id)
        .limit(MAX_JOBS_PER_COMPANY)
    )
    title = title_key(job.title)
    return next(
        (
            old
            for old in closed
            if title and title_key(old.title) == title and not _conflict(old.city, job.city)
        ),
        None,
    )


def _tokens(text: str | None, limit: int = 4000) -> set[str]:
    return set(_WORD.findall((text or "")[:limit].casefold()))


def _jaccard(a: set[str], b: set[str]) -> float | None:
    if len(a) < 20 or len(b) < 20:
        return None  # too little text to be evidence either way
    return len(a & b) / len(a | b)


@dataclass(frozen=True)
class JobFacts:
    id: UUID
    company_id: UUID
    title: str
    country_code: str | None
    city: str | None
    work_mode: str | None
    employment_type: str | None
    seniority: str | None
    salary_min: Any
    salary_max: Any
    salary_currency: str | None
    published_at: datetime | None
    first_seen_at: datetime
    quality_score: int | None
    description: str | None
    is_synthetic: bool
    remote_scope: str | None = None
    eligible_countries: tuple[str, ...] = ()
    eligible_regions: tuple[str, ...] = ()
    location_text: str | None = None
    sources: frozenset[UUID] = frozenset()
    #: Only the start of the advert is kept, or none of it.
    extract_only: bool = False

    @property
    def reach(self) -> tuple[str, frozenset[str], frozenset[str]] | None:
        """Who may apply, or ``None`` when the source did not say."""
        if self.remote_scope in (None, "unspecified"):
            return None
        return (
            self.remote_scope,
            frozenset(self.eligible_countries),
            frozenset(self.eligible_regions),
        )


def _conflict(a: str | None, b: str | None, *, ignore: frozenset[str] = frozenset()) -> bool:
    if a is None or b is None or a in ignore or b in ignore:
        return False
    return a.casefold() != b.casefold()


def score_pair(a: JobFacts, b: JobFacts) -> tuple[int, dict[str, Any]] | None:
    """Confidence 0–100 and the evidence behind it, or ``None`` when the pair
    must not be considered (different company, shared source, conflicts)."""
    if a.id == b.id or a.company_id != b.company_id or a.is_synthetic != b.is_synthetic:
        return None
    if a.sources & b.sources:
        return None
    key = title_key(a.title)
    if not key or key != title_key(b.title):
        return None
    conflicts = [
        name
        for name, x, y, ignore in (
            ("country", a.country_code, b.country_code, frozenset()),
            ("city", a.city, b.city, frozenset()),
            ("work_mode", a.work_mode, b.work_mode, frozenset({"unknown"})),
            ("employment_type", a.employment_type, b.employment_type, frozenset()),
            ("seniority", a.seniority, b.seniority, frozenset()),
            ("salary_currency", a.salary_currency, b.salary_currency, frozenset()),
        )
        if _conflict(x, y, ignore=ignore)
    ]
    if a.salary_currency and a.salary_currency == b.salary_currency:
        for name, x, y in (
            ("salary_min", a.salary_min, b.salary_min),
            ("salary_max", a.salary_max, b.salary_max),
        ):
            if x is not None and y is not None and x != y:
                conflicts.append(name)
    if (
        a.remote_scope == b.remote_scope == "countries"
        and a.eligible_countries
        and b.eligible_countries
        and not set(a.eligible_countries) & set(b.eligible_countries)
    ):
        conflicts.append("eligible_countries")  # the same role hired per country
    if conflicts:
        return None

    evidence: dict[str, Any] = {"title_key": key, "same_company": True, "signals": []}
    score = 45  # identical normalized title at the same company, from different providers
    for name, x, y, points in (
        ("country", a.country_code, b.country_code, 10),
        ("city", a.city, b.city, 10),
        ("work_mode", a.work_mode, b.work_mode, 5),
        ("employment_type", a.employment_type, b.employment_type, 5),
        ("seniority", a.seniority, b.seniority, 5),
    ):
        if x is not None and y is not None and x.casefold() == y.casefold():
            score += points
            evidence["signals"].append(f"same_{name}")
    if (
        a.salary_currency
        and a.salary_currency == b.salary_currency
        and (a.salary_min is not None or a.salary_max is not None)
    ):
        score += 10
        evidence["signals"].append("same_salary")
    if a.published_at and b.published_at:
        gap = abs(a.published_at - b.published_at)
        evidence["published_gap_days"] = round(gap / timedelta(days=1), 1)
        if gap <= timedelta(days=7):
            score += 10
            evidence["signals"].append("published_within_7_days")
        elif gap > timedelta(days=60):
            score -= 25  # likely a re-posted, separate vacancy
            evidence["signals"].append("published_far_apart")
    similarity = _jaccard(_tokens(a.description), _tokens(b.description))
    if a.extract_only or b.extract_only:
        evidence["extract_only"] = True
    elif similarity is not None:
        evidence["description_similarity"] = round(similarity, 2)
        if similarity >= 0.8:
            score += 20
            evidence["signals"].append("description_near_identical")
        elif similarity >= 0.5:
            score += 8
            evidence["signals"].append("description_similar")
        elif similarity < 0.2:
            score -= 30
            evidence["signals"].append("description_different")
    return max(0, min(100, score)), evidence


def is_certain(a: JobFacts, b: JobFacts, evidence: dict[str, Any]) -> bool:
    """Whether a scored pair may be merged without a person looking at it."""
    if a.published_at is None or b.published_at is None:
        return False
    gap = abs(a.published_at - b.published_at)
    if a.extract_only or b.extract_only:
        if gap > EXTRACT_GAP or a.country_code is None or a.country_code != b.country_code:
            return False
    elif gap > CERTAIN_GAP or evidence.get("description_similarity", 0) < CERTAIN_SIMILARITY:
        return False
    # Two different statements about who may apply are for an operator to settle.
    return a.reach is None or b.reach is None or a.reach == b.reach


def suggested_canonical(a: JobFacts, b: JobFacts) -> UUID:
    """The job that says who may apply, then, of two extracts, the one that names a town
    ("Ikeja, Lagos, Nigeria" before "Nigeria"), then higher quality, then the earlier
    sighting, then the smaller ID."""
    extract = a.extract_only or b.extract_only
    return min(
        (a, b),
        key=lambda f: (
            f.reach is None,
            extract and "," not in (f.location_text or ""),
            -(f.quality_score or 0),
            f.first_seen_at,
            str(f.id),
        ),
    ).id


def _load_facts(session: Session, company_ids: Sequence[UUID]) -> dict[UUID, list[JobFacts]]:
    rows = session.execute(
        select(
            Job.id,
            Job.company_id,
            Job.title,
            Job.country_code,
            Job.city,
            Job.work_mode,
            Job.employment_type,
            Job.seniority,
            Job.salary_min,
            Job.salary_max,
            Job.salary_currency,
            Job.published_at,
            Job.first_seen_at,
            Job.quality_score,
            Job.description,
            Job.is_synthetic,
            Job.remote_scope,
            Job.eligible_countries,
            Job.eligible_regions,
            Job.location_text,
        )
        .where(Job.company_id.in_(company_ids), Job.status != "closed")
        .order_by(Job.company_id, Job.first_seen_at.desc())
    ).all()
    ids = [r.id for r in rows]
    sources: dict[UUID, set[UUID]] = {}
    in_full: set[UUID] = set()
    if ids:
        for job_id, source_id, source_key in session.execute(
            select(JobSource.job_id, JobSource.source_id, Source.source_key)
            .join(Source, Source.id == JobSource.source_id)
            .where(JobSource.job_id.in_(ids))
        ):
            sources.setdefault(job_id, set()).add(source_id)
            if source_key not in OWNER_DECISIONS:
                in_full.add(job_id)
    by_company: dict[UUID, list[JobFacts]] = {}
    for r in rows:
        bucket = by_company.setdefault(r.company_id, [])
        if len(bucket) < MAX_JOBS_PER_COMPANY:
            listed_by = frozenset(sources.get(r.id, ()))
            extract_only = bool(listed_by) and r.id not in in_full
            bucket.append(JobFacts(*r, sources=listed_by, extract_only=extract_only))
    return by_company


@dataclass
class DetectionResult:
    companies: int = 0
    pairs_scored: int = 0
    candidates_recorded: int = 0
    merged: int = 0

    #: Where the next batch continues; ``None`` when no company was left.
    last_company: UUID | None = None

    def as_dict(self) -> dict[str, int]:
        return {k: v for k, v in self.__dict__.items() if k != "last_company"}


def detect(
    session: Session,
    *,
    now: datetime,
    changed_since: datetime | None,
    company_limit: int = 200,
    after_company: UUID | None = None,
) -> DetectionResult:
    """Score open jobs of companies with jobs changed since ``changed_since``.

    Idempotent: a pair is inserted once (``ON CONFLICT DO NOTHING``); decided
    pairs are never reopened by detection. Handles one batch of companies; use
    :func:`sweep` to cover all of them.
    """
    result = DetectionResult()
    query = select(Job.company_id).where(Job.company_id.is_not(None), Job.status != "closed")
    if changed_since is not None:
        query = query.where(Job.content_changed_at >= changed_since)
    if after_company is not None:
        query = query.where(Job.company_id > after_company)
    company_ids = list(
        session.scalars(
            query.group_by(Job.company_id).order_by(Job.company_id).limit(company_limit)
        )
    )
    if not company_ids:
        return result
    result.companies = len(company_ids)
    result.last_company = company_ids[-1]
    for facts in _load_facts(session, company_ids).values():
        groups: dict[str, list[JobFacts]] = {}
        for f in facts:
            groups.setdefault(title_key(f.title), []).append(f)
        for group in groups.values():
            # A source listing this title twice has two vacancies: which one a
            # copy elsewhere belongs to is not certain.
            per_source = Counter(source for f in group for source in f.sources)
            ambiguous = any(count > 1 for count in per_source.values())
            merged: set[UUID] = set()
            for i, a in enumerate(group):
                for b in group[i + 1 :]:
                    if a.id in merged or b.id in merged:
                        continue
                    result.pairs_scored += 1
                    scored = score_pair(a, b)
                    if scored is None or scored[0] < MIN_CONFIDENCE:
                        continue
                    confidence, evidence = scored
                    low, high = sorted((a.id, b.id), key=str)
                    evidence["suggested_canonical_job_id"] = str(suggested_canonical(a, b))
                    inserted = session.execute(
                        pg_insert(JobDuplicateCandidate)
                        .values(
                            job_a_id=low,
                            job_b_id=high,
                            confidence=confidence,
                            evidence=evidence,
                            detector_version=DETECTOR_VERSION,
                            status="pending",
                            detected_at=now,
                        )
                        .on_conflict_do_nothing(constraint="uq_job_duplicate_candidates_pair")
                        .returning(JobDuplicateCandidate.id)
                    ).first()
                    if inserted is None:
                        continue
                    result.candidates_recorded += 1
                    if ambiguous or not is_certain(a, b, evidence):
                        continue
                    canonical = suggested_canonical(a, b)
                    try:
                        with session.begin_nested():
                            decide(
                                session,
                                inserted.id,
                                decision="merge",
                                actor=AUTO_ACTOR,
                                now=now,
                                note="near-identical posting on another source",
                                supersede=False,  # once, at the end of the sweep
                            )
                    except ReviewError:
                        continue  # changed meanwhile: left for an operator
                    result.merged += 1
                    merged.add(b.id if canonical == a.id else a.id)
    return result


def sweep(
    session_factory: sessionmaker[Session], *, now: datetime, changed_since: datetime | None
) -> dict[str, int]:
    """Run :func:`detect` over every changed company, one short transaction each batch."""
    total = DetectionResult()
    superseded = 0
    after: UUID | None = None
    while True:
        with session_factory() as session, session.begin():
            batch = detect(session, now=now, changed_since=changed_since, after_company=after)
            if batch.last_company is None:
                superseded = supersede_stale(session, now)
        total.companies += batch.companies
        total.pairs_scored += batch.pairs_scored
        total.candidates_recorded += batch.candidates_recorded
        total.merged += batch.merged
        if batch.last_company is None:
            return total.as_dict() | {"superseded": superseded}
        after = batch.last_company


class ReviewError(Exception):
    """A decision that cannot be applied (409 for the API)."""


def supersede_stale(session: Session, now: datetime) -> int:
    """Pending pairs whose job was closed or merged meanwhile need no decision."""
    closed = select(Job.id).where(Job.status == "closed")
    return session.execute(
        update(JobDuplicateCandidate)
        .where(
            JobDuplicateCandidate.status == "pending",
            or_(
                JobDuplicateCandidate.job_a_id.in_(closed),
                JobDuplicateCandidate.job_b_id.in_(closed),
            ),
        )
        .values(status="superseded", decided_at=now, decided_by="system")
    ).rowcount


def decide(
    session: Session,
    candidate_id: UUID,
    *,
    decision: str,
    actor: str,
    now: datetime,
    canonical_job_id: UUID | None = None,
    note: str | None = None,
    supersede: bool = True,
) -> JobDuplicateCandidate:
    """Apply an operator decision: ``merge`` or ``distinct``."""
    candidate = session.scalar(
        select(JobDuplicateCandidate)
        .where(JobDuplicateCandidate.id == candidate_id)
        .with_for_update()
    )
    if candidate is None:
        raise LookupError("candidate not found")
    if candidate.status != "pending":
        raise ReviewError(f"candidate already {candidate.status}")
    if decision == "distinct":
        candidate.status = "distinct"
    elif decision == "merge":
        pair = {candidate.job_a_id, candidate.job_b_id}
        canonical = canonical_job_id or UUID(
            candidate.evidence.get("suggested_canonical_job_id", str(candidate.job_a_id))
        )
        if canonical not in pair:
            raise ReviewError("canonical_job_id must be one of the pair")
        (duplicate,) = pair - {canonical}
        merge_jobs(session, canonical_id=canonical, duplicate_id=duplicate, now=now)
        candidate.status = "merged"
        candidate.canonical_job_id = canonical
    else:
        raise ValueError(f"unknown decision {decision!r}")
    candidate.decided_by = actor
    candidate.decided_at = now
    candidate.decision_note = note
    session.flush()
    if supersede:
        supersede_stale(session, now)
    return candidate


def _move_user_records(
    session: Session, canonical_id: UUID, duplicate_id: UUID, now: datetime
) -> None:
    """What users have on the copy goes to the job that stays."""
    already_saved = select(SavedJob.user_id).where(SavedJob.job_id == canonical_id)
    session.execute(
        update(SavedJob)
        .where(SavedJob.job_id == duplicate_id, SavedJob.user_id.not_in(already_saved))
        .values(job_id=canonical_id)
    )
    # Who had both keeps one entry, on the job that stays. A save of the copy counts, also
    # when the user had removed the other one.
    copy, kept = aliased(SavedJob), aliased(SavedJob)
    both = (
        select(copy.user_id, copy.saved_at)
        .join(kept, and_(kept.user_id == copy.user_id, kept.job_id == canonical_id))
        .where(copy.job_id == duplicate_id, copy.unsaved_at.is_(None))
    )
    saved_twice = both.where(kept.unsaved_at.is_not(None)).subquery()
    session.execute(
        update(SavedJob)
        .where(SavedJob.job_id == canonical_id, SavedJob.user_id == saved_twice.c.user_id)
        .values(unsaved_at=None, saved_at=saved_twice.c.saved_at)
        .execution_options(synchronize_session=False)
    )
    session.execute(
        update(SavedJob)
        .where(SavedJob.job_id == duplicate_id, SavedJob.unsaved_at.is_(None))
        .values(unsaved_at=now)
        .execution_options(synchronize_session=False)
    )
    # Applications follow the vacancy too, unless the user already tracks the
    # canonical job (then the application stays linked to the closed duplicate).
    already_applied = select(Application.user_id).where(Application.job_id == canonical_id)
    session.execute(
        update(Application)
        .where(Application.job_id == duplicate_id, Application.user_id.not_in(already_applied))
        .values(job_id=canonical_id)
    )
    # Preparation and documents go with their application, or with the vacancy.
    left = select(Application.id).where(Application.job_id == duplicate_id)
    for made in (PrepPlan, CareerDocument):
        session.execute(
            update(made)
            .where(
                made.job_id == duplicate_id,
                or_(made.application_id.is_(None), made.application_id.not_in(left)),
            )
            .values(job_id=canonical_id)
            .execution_options(synchronize_session=False)
        )


def merge_jobs(session: Session, *, canonical_id: UUID, duplicate_id: UUID, now: datetime) -> None:
    jobs = {
        j.id: j
        for j in session.scalars(
            select(Job).where(Job.id.in_((canonical_id, duplicate_id))).with_for_update()
        )
    }
    canonical, duplicate = jobs.get(canonical_id), jobs.get(duplicate_id)
    if canonical is None or duplicate is None:
        raise ReviewError("job not found")
    if canonical.status == "closed" or duplicate.status == "closed":
        raise ReviewError("both jobs must still be open to merge")
    shared = session.scalar(
        select(JobSource.id)
        .where(
            JobSource.job_id == duplicate_id,
            JobSource.source_id.in_(
                select(JobSource.source_id).where(JobSource.job_id == canonical_id)
            ),
        )
        .limit(1)
    )
    if shared is not None:
        raise ReviewError("the jobs share a source: they are distinct postings")

    session.execute(
        update(JobSource)
        .where(JobSource.job_id == duplicate_id)
        .values(job_id=canonical_id, updated_at=now)
    )
    # Most copies belong to nobody. One question then saves seven updates, each a round trip
    # from the worker. The lock on the job keeps anyone from adding something meanwhile.
    held = (SavedJob, Application, PrepPlan, CareerDocument)
    if session.scalar(
        select(or_(*(exists().where(table.job_id == duplicate_id) for table in held)))
    ):
        _move_user_records(session, canonical_id, duplicate_id, now)
    if canonical.first_seen_at > duplicate.first_seen_at:
        canonical.first_seen_at = duplicate.first_seen_at
    canonical.last_seen_at = max(canonical.last_seen_at, duplicate.last_seen_at)
    # One vacancy: it is as old as its first advert, and what was confirmed holds for both.
    for name in ("published_at", "original_published_at"):
        dates = [d for d in (getattr(canonical, name), getattr(duplicate, name)) if d]
        setattr(canonical, name, min(dates, default=None))
    session.execute(
        update(JobRecruitmentEvidence)
        .where(JobRecruitmentEvidence.job_id == duplicate_id)
        .values(job_id=canonical_id)
    )
    session.flush()
    evidence.apply(session, canonical, now)
    canonical.updated_at = now
    duplicate.status = "closed"
    duplicate.closed_reason = "duplicate"
    duplicate.closed_at = now
    duplicate.status_changed_at = now
    duplicate.content_changed_at = now
    duplicate.duplicate_of_job_id = canonical_id
    duplicate.updated_at = now
    # Repoint earlier merges into the duplicate, so chains collapse to one canonical.
    session.execute(
        update(Job)
        .where(Job.duplicate_of_job_id == duplicate_id)
        .values(duplicate_of_job_id=canonical_id)
    )


def pending_for(session: Session, job_ids: Iterable[UUID]) -> list[JobDuplicateCandidate]:
    ids = list(job_ids)
    return list(
        session.scalars(
            select(JobDuplicateCandidate).where(
                JobDuplicateCandidate.status == "pending",
                or_(
                    JobDuplicateCandidate.job_a_id.in_(ids),
                    JobDuplicateCandidate.job_b_id.in_(ids),
                ),
            )
        )
    )


__all__ = [
    "DETECTOR_VERSION",
    "DetectionResult",
    "JobFacts",
    "ReviewError",
    "decide",
    "detect",
    "is_certain",
    "merge_jobs",
    "pending_for",
    "score_pair",
    "suggested_canonical",
    "supersede_stale",
    "sweep",
    "title_key",
]

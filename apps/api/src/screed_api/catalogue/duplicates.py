"""Cross-provider duplicate detection, review and merging.

Exact matches (the same job-specific URL from two providers for the same
company) are merged automatically at ingestion (``ingestion.persistence``).
Everything else is *evidence*, never a decision: this module scores pairs of
open vacancies from **different** sources of the **same** company and queues the
plausible ones for an operator, who merges them or marks them distinct.

Rules that keep distinct vacancies apart:

* the same company and a similar title are never enough on their own: the
  normalized titles must be identical, and no hard field may conflict
  (country, city, work mode, employment type, seniority, disclosed salary);
* two jobs that share a source are never candidates: one provider listing two
  postings means two vacancies;
* a pair below ``MIN_CONFIDENCE`` is not recorded at all.

Merging moves the duplicate's listings onto the canonical job, closes the
duplicate (``closed_reason='duplicate'``) and links it. Saved jobs follow when
the user has not saved the canonical job too. Alert generation skips a job a
user was already notified about under a merged duplicate, so a merge never
sends a second alert for the same vacancy.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, not_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased

from screed_api.models import (
    Application,
    ApplicationLinkVisit,
    CareerDocument,
    Job,
    JobDuplicateCandidate,
    JobSource,
    PrepPlan,
    SavedJob,
)
from screed_api.models.application import CLOSED_STATUSES

DETECTOR_VERSION = "dup-v1"
MIN_CONFIDENCE = 60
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
    sources: frozenset[UUID]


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
    if similarity is not None:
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


def suggested_canonical(a: JobFacts, b: JobFacts) -> UUID:
    """Higher quality first, then the earlier sighting, then the smaller ID."""
    return min((a, b), key=lambda f: (-(f.quality_score or 0), f.first_seen_at, str(f.id))).id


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
        )
        .where(Job.company_id.in_(company_ids), Job.status != "closed")
        .order_by(Job.company_id, Job.first_seen_at.desc())
    ).all()
    ids = [r.id for r in rows]
    sources: dict[UUID, set[UUID]] = {}
    if ids:
        for job_id, source_id in session.execute(
            select(JobSource.job_id, JobSource.source_id).where(JobSource.job_id.in_(ids))
        ):
            sources.setdefault(job_id, set()).add(source_id)
    by_company: dict[UUID, list[JobFacts]] = {}
    for r in rows:
        bucket = by_company.setdefault(r.company_id, [])
        if len(bucket) < MAX_JOBS_PER_COMPANY:
            bucket.append(JobFacts(*r, sources=frozenset(sources.get(r.id, ()))))
    return by_company


@dataclass
class DetectionResult:
    companies: int = 0
    pairs_scored: int = 0
    candidates_recorded: int = 0

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


def detect(
    session: Session,
    *,
    now: datetime,
    changed_since: datetime | None,
    company_limit: int = 200,
) -> DetectionResult:
    """Score open jobs of companies with jobs changed since ``changed_since``.

    Idempotent: a pair is inserted once (``ON CONFLICT DO NOTHING``); decided
    pairs are never reopened by detection.
    """
    result = DetectionResult()
    query = select(Job.company_id).where(Job.company_id.is_not(None), Job.status != "closed")
    if changed_since is not None:
        query = query.where(Job.content_changed_at >= changed_since)
    company_ids = list(
        session.scalars(
            query.group_by(Job.company_id).order_by(Job.company_id).limit(company_limit)
        )
    )
    if not company_ids:
        return result
    result.companies = len(company_ids)
    for facts in _load_facts(session, company_ids).values():
        groups: dict[str, list[JobFacts]] = {}
        for f in facts:
            groups.setdefault(title_key(f.title), []).append(f)
        for group in groups.values():
            for i, a in enumerate(group):
                for b in group[i + 1 :]:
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
                    if inserted is not None:
                        result.candidates_recorded += 1
    return result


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
    supersede_stale(session, now)
    return candidate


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
    already_saved = select(SavedJob.user_id).where(SavedJob.job_id == canonical_id)
    session.execute(
        update(SavedJob)
        .where(SavedJob.job_id == duplicate_id, SavedJob.user_id.not_in(already_saved))
        .values(job_id=canonical_id)
    )
    already_opened = select(ApplicationLinkVisit.user_id).where(
        ApplicationLinkVisit.job_id == canonical_id
    )
    session.execute(
        update(ApplicationLinkVisit)
        .where(
            ApplicationLinkVisit.job_id == duplicate_id,
            ApplicationLinkVisit.user_id.not_in(already_opened),
        )
        .values(job_id=canonical_id)
    )
    # Someone who once unsaved the canonical job but still saves this one keeps the save.
    still_saved = aliased(SavedJob)
    session.execute(
        update(SavedJob)
        .where(
            SavedJob.job_id == canonical_id,
            SavedJob.unsaved_at.is_not(None),
            still_saved.user_id == SavedJob.user_id,
            still_saved.job_id == duplicate_id,
            still_saved.unsaved_at.is_(None),
        )
        .values(saved_at=still_saved.saved_at, unsaved_at=None)
        .execution_options(synchronize_session=False)
    )
    # Applications follow the vacancy too. Only one attempt per user can be open on a
    # job, so when both are, this one stays linked to the closed duplicate.
    is_open = and_(Application.archived_at.is_(None), Application.status.not_in(CLOSED_STATUSES))
    open_there = select(Application.user_id).where(Application.job_id == canonical_id, is_open)
    session.execute(
        update(Application)
        .where(
            Application.job_id == duplicate_id,
            or_(not_(is_open), Application.user_id.not_in(open_there)),
        )
        .values(job_id=canonical_id)
        .execution_options(synchronize_session=False)
    )
    # Preparation and documents were made for this vacancy, wherever it is listed.
    for model in (PrepPlan, CareerDocument):
        session.execute(
            update(model).where(model.job_id == duplicate_id).values(job_id=canonical_id)
        )
    if canonical.first_seen_at > duplicate.first_seen_at:
        canonical.first_seen_at = duplicate.first_seen_at
    canonical.last_seen_at = max(canonical.last_seen_at, duplicate.last_seen_at)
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
    "merge_jobs",
    "pending_for",
    "score_pair",
    "suggested_canonical",
    "supersede_stale",
    "title_key",
]

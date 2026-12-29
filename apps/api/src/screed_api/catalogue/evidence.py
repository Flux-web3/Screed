"""Evidence that keeps an older vacancy in discovery, or brings it back (D-165).

After 30 days a job leaves discovery (``catalogue.freshness``). It stays or returns only
when an operator records what the **employer** said, where, and when that was checked:

* ``applications_open``: the vacancy is still open and applications are being taken;
* ``new_round``: recruitment was restarted, or the vacancy was published again as a new
  round, with the round's name and start.

An import can never write here. That a source still lists the job, a changed "updated"
date, a crawl, or the same advert posted again is not evidence; neither is a link to the
job's own advert. The original publication date is copied into the record and never
changed on the job. A record is withdrawn, not deleted.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from screed_api.catalogue.freshness import MAX_AGE, listed_at, oldest, original_date_of
from screed_api.ingestion.normalization import canonicalize_url
from screed_api.models import Job, JobRecruitmentEvidence, JobSource

Kind = Literal["applications_open", "new_round"]
#: Who said it, always the employer: in writing to SCREED, on its own careers page, or in
#: a public announcement of its own.
Basis = Literal["employer_statement", "employer_careers_page", "employer_announcement"]


class EvidenceRefused(ValueError):
    """The evidence does not meet the rule."""


def _is_own_advert(session: Session, job: Job, url: str) -> bool:
    adverts = {job.canonical_url}
    for row in session.execute(
        select(JobSource.canonical_url, JobSource.original_url).where(JobSource.job_id == job.id)
    ):
        adverts |= {row.canonical_url, row.original_url}
    return bool({url, canonicalize_url(url)} & adverts)


def record(
    session: Session,
    job_id: UUID,
    *,
    kind: Kind,
    basis: Basis,
    source: str,
    reference: str,
    statement: str,
    verified_at: datetime,
    recorded_by: str,
    now: datetime,
    round_label: str | None = None,
    round_started_at: datetime | None = None,
) -> JobRecruitmentEvidence:
    job = session.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise LookupError("job not found")
    if job.closed_reason == "duplicate":
        raise EvidenceRefused("this job was merged into another: record it there")
    if verified_at > now:
        raise EvidenceRefused("verified_at is in the future")
    if verified_at < now - MAX_AGE:
        raise EvidenceRefused("the confirmation is more than 30 days old")
    is_link = reference.startswith("https://")
    if basis != "employer_statement" and not is_link:
        raise EvidenceRefused("reference must be the https address of the employer's page")
    if is_link and _is_own_advert(session, job, reference):
        raise EvidenceRefused("the advert itself does not show that it is still open")
    original = original_date_of(job)
    if kind == "new_round":
        if not round_label or round_started_at is None:
            raise EvidenceRefused("a new round needs round_label and round_started_at")
        if round_started_at > verified_at:
            raise EvidenceRefused("the round starts after it was verified")
        if round_started_at < now - MAX_AGE:
            raise EvidenceRefused("the round started more than 30 days ago")
        if original is not None and round_started_at <= original:
            raise EvidenceRefused("the round does not start after the original publication")
    elif round_label or round_started_at:
        raise EvidenceRefused("only a new round has a label and a start")

    entry = JobRecruitmentEvidence(
        job_id=job_id,
        kind=kind,
        basis=basis,
        source=source,
        reference=reference,
        statement=statement,
        verified_at=verified_at,
        recorded_by=recorded_by,
        round_label=round_label,
        round_started_at=round_started_at,
        original_published_at=original,
        created_at=now,
    )
    session.add(entry)
    session.flush()
    apply(session, job, now)
    if kind == "new_round":
        job.reopened_at = now  # A new alert episode; "still open" is not news.
    return entry


def withdraw(
    session: Session, evidence_id: UUID, *, by: str, reason: str, now: datetime
) -> JobRecruitmentEvidence:
    entry = session.get(JobRecruitmentEvidence, evidence_id, with_for_update=True)
    if entry is None:
        raise LookupError("evidence not found")
    if entry.withdrawn_at is not None:
        raise EvidenceRefused("already withdrawn")
    entry.withdrawn_at, entry.withdrawn_by, entry.withdrawn_reason = now, by, reason
    session.flush()
    job = session.scalar(select(Job).where(Job.id == entry.job_id).with_for_update())
    if job is not None:
        apply(session, job, now)
    return entry


def apply(session: Session, job: Job, now: datetime) -> None:
    """Set the job's dates to what its evidence says that was not withdrawn."""
    stands = JobRecruitmentEvidence
    dates = select(
        func.max(stands.round_started_at),
        func.max(stands.verified_at).filter(stands.kind == "applications_open"),
    ).where(stands.job_id == job.id, stands.withdrawn_at.is_(None))
    job.recruited_at, job.open_confirmed_at = session.execute(dates).one()
    job.content_changed_at = job.updated_at = now  # Matches are calculated again.
    session.flush()
    job.listed_at = select(listed_at()).where(Job.id == job.id).scalar_subquery()
    session.flush()


def kept_jobs(now: datetime) -> Select[tuple[UUID]]:
    """The jobs an employer's word keeps on offer now: by a record that was not withdrawn and
    is at most ``MAX_AGE`` old. The dates on the job alone are not enough."""
    said = JobRecruitmentEvidence
    since = func.coalesce(said.round_started_at, said.verified_at)
    return select(said.job_id).where(
        said.withdrawn_at.is_(None), since >= oldest(now), since <= now
    )


def of_job(session: Session, job_id: UUID) -> list[JobRecruitmentEvidence]:
    return list(
        session.scalars(
            select(JobRecruitmentEvidence)
            .where(JobRecruitmentEvidence.job_id == job_id)
            .order_by(JobRecruitmentEvidence.created_at.desc(), JobRecruitmentEvidence.id)
        )
    )

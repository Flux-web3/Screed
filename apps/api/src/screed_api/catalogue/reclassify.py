"""Re-run enrichment for jobs classified by an older classifier version.

Inputs are the job's stored columns. A column counts as *source-supplied* only
when its field provenance says so, so a value previously inferred by an older
rule set is re-inferred rather than treated as explicit. A seniority label the source
gave is kept across runs, also when the title or the vocabulary overruled it.

``content_changed_at`` makes every user's match with the job be worked out again, so it
moves only when something matching reads has changed (D-176).
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from screed_api.intelligence import CLASSIFIER_VERSION, EnrichmentInput, enrich
from screed_api.matching.service import facts_from_row
from screed_api.models import Job


def _explicit(job: Job, field_name: str) -> Any:
    provenance = (job.field_provenance or {}).get(field_name, {})
    if job.classifier_version is None:
        # Rows written before enrichment existed hold source values only.
        return getattr(job, field_name)
    if provenance.get("origin") == "source":
        return getattr(job, field_name)
    # Overruled by the title, or not in our vocabulary: still what the source said.
    return provenance.get("source_value") or provenance.get("raw")


def _what_matching_reads(job: Job, columns: dict[str, Any]) -> tuple[Any, ...]:
    """The job as matching and update alerts would see it with ``columns`` in place."""
    row = SimpleNamespace(**{c.key: getattr(job, c.key) for c in Job.__table__.columns} | columns)
    return facts_from_row(row), row.required_qualifications, row.preferred_qualifications


def _explicit_skills(job: Job) -> list[str]:
    provenance = (job.field_provenance or {}).get("skills", {})
    origin = provenance.get("origin")
    if origin == "source":
        return list(job.skills or [])
    if origin == "source+extracted":
        extracted = set(provenance.get("extracted") or [])
        return [s for s in job.skills or [] if s not in extracted]
    return []


def reclassify_batch(session: Session, *, limit: int = 500) -> int:
    """Reclassify up to ``limit`` outdated jobs; returns how many were updated."""
    jobs = session.scalars(
        select(Job)
        .where(or_(Job.classifier_version.is_(None), Job.classifier_version != CLASSIFIER_VERSION))
        .order_by(Job.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    updates = []
    changed_at = datetime.now(UTC)
    for job in jobs:
        data = EnrichmentInput(
            title=job.title,
            description=job.description,
            location_text=job.location_text,
            source_seniority=_explicit(job, "seniority"),
            source_employment_type=_explicit(job, "employment_type"),
            source_work_mode=_explicit(job, "work_mode"),
            source_skills=_explicit_skills(job),
            salary_min=job.salary_min,
            salary_max=job.salary_max,
            salary_currency=job.salary_currency,
            salary_period=job.salary_period,
            has_company=job.company_id is not None,
            has_location=bool(job.country_code or job.city or job.location_text),
            published_at=job.published_at,
        )
        columns = enrich(data).as_columns()
        same = _what_matching_reads(job, {}) == _what_matching_reads(job, columns)
        # Always sent, so that the batch stays one statement.
        columns["content_changed_at"] = job.content_changed_at if same else changed_at
        updates.append({"id": job.id, **columns})
    if updates:
        session.execute(update(Job), updates)
    return len(updates)

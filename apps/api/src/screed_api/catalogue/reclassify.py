"""Re-run enrichment for jobs classified by an older classifier version.

Inputs are the job's stored columns. A column counts as *source-supplied* only
when its field provenance says so, so a value previously inferred by an older
rule set is re-inferred rather than treated as explicit.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from screed_api.intelligence import CLASSIFIER_VERSION, EnrichmentInput, enrich
from screed_api.models import Job


def _explicit(job: Job, field_name: str) -> Any:
    provenance = (job.field_provenance or {}).get(field_name, {})
    if job.classifier_version is None:
        # Rows written before enrichment existed hold source values only.
        return getattr(job, field_name)
    return getattr(job, field_name) if provenance.get("origin") == "source" else None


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
        updates.append(
            {"id": job.id, **enrich(data).as_columns(), "content_changed_at": changed_at}
        )
    if updates:
        session.execute(update(Job), updates)
    return len(updates)

"""Counting presses on links to the original adverts.

The website reports a press when a person makes it. Following the link does not
depend on the report, and opening a page, a preview or a crawler reports nothing.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api.catalogue.takedown import not_taken_down
from screed_api.models import ApplyClick, Company, Job, JobSource, Source

#: The same visitor pressing the same link again this soon is one press.
REPEAT = timedelta(seconds=10)


def visitor_day_key(secret: bytes, visitor: str, now: datetime) -> str:
    """Tells visitors apart for one day (UTC). The next day the same visitor gets another
    key, and without the secret a key cannot be traced to an account or an address."""
    day = now.astimezone(UTC).date().isoformat()
    message = f"apply-click|{day}|{visitor}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()[:32]


def record(
    session: Session,
    *,
    job_id: UUID,
    source_key: str,
    visitor_key: str,
    now: datetime,
    synthetic_allowed: bool,
) -> bool | None:
    """Count one press. False: a repeat, not counted. None: no such link on that job."""
    row = session.execute(
        select(Job.title, Company.name, Source.source_key, Source.display_name, Job.is_synthetic)
        .join(JobSource, JobSource.job_id == Job.id)
        .join(Source, Source.id == JobSource.source_id)
        .outerjoin(Company, Company.id == Job.company_id)
        .where(Job.id == job_id, Source.source_key == source_key, not_taken_down())
        .limit(1)
    ).one_or_none()
    if row is None or (row.is_synthetic and not synthetic_allowed):
        return None
    if session.scalar(
        select(ApplyClick.id)
        .where(
            ApplyClick.visitor_day_key == visitor_key,
            ApplyClick.job_id == job_id,
            ApplyClick.source_key == source_key,
            ApplyClick.clicked_at > now - REPEAT,
        )
        .limit(1)
    ):
        return False
    session.add(
        ApplyClick(
            clicked_at=now,
            visitor_day_key=visitor_key,
            job_id=job_id,
            job_title=row.title,
            company_name=row.name,
            source_key=row.source_key,
            source_name=row.display_name,
        )
    )
    return True

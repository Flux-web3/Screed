"""Level 3 of the role rule (``roles``) as SQL, one rule for searching and for matching."""

from __future__ import annotations

from typing import Any

from sqlalchemy import cast
from sqlalchemy.dialects.postgresql import JSONB

from screed_api.models import Job


def describes(role: str) -> Any:
    """SQL condition on ``Job``: its advert describes this role's work. That was read from
    the whole advert (``intelligence.advert``), of which only an extract may be stored."""
    return cast(Job.described_roles, JSONB).contains([role])

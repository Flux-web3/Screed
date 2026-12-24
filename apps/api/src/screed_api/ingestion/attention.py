"""Enabled sources whose first failure already needs a person (D-096).

A failure streak suits problems that end by themselves. These do not, or end so late
that the streak never grows: an import refused because of a wait is not a failure."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from screed_api.ingestion.runs import NOT_BEFORE, answer_unknown
from screed_api.models import Source, SourceRun

#: Errors that usually end by themselves, so only a streak of them is reported. Any
#: other code, a new one included, is reported the first time.
PASSING_ERRORS = frozenset(
    {
        "abandoned",
        "interrupted",
        "network_error",
        "rate_limited",
        "run_reclaimed",
        "timeout",
        "upstream_error",
        "upstream_unavailable",
    }
)
#: A longer wait than this costs at least one import of the two-hour schedule.
LONG_WAIT = timedelta(hours=2)


@dataclass(frozen=True)
class SourceAttention:
    #: An answer was lost or a backup restored: no import until an operator settles it.
    blocked: list[str] = field(default_factory=list)
    #: The provider asked for a long wait that is not over.
    waiting: list[str] = field(default_factory=list)
    #: The last import ended with an error that will not end by itself.
    import_failed: list[str] = field(default_factory=list)


def sources_needing_attention(session: Session, now: datetime) -> SourceAttention:
    found = SourceAttention()
    for source in session.scalars(
        select(Source)
        .where(Source.is_enabled.is_(True), Source.source_kind == "live")
        .order_by(Source.source_key)
    ):
        if answer_unknown(session, source):
            found.blocked.append(source.source_key)
        last = session.scalars(
            select(SourceRun)
            .where(SourceRun.source_id == source.id, SourceRun.status != "running")
            .order_by(SourceRun.started_at.desc())
            .limit(1)
        ).first()
        saved = (source.sync_state or {}).get(NOT_BEFORE)
        if saved is not None:
            until = datetime.fromisoformat(saved)
            asked = last.finished_at if last is not None and last.finished_at else now
            if until > now and until - asked > LONG_WAIT:
                found.waiting.append(source.source_key)
        if (
            last is not None
            and last.status in ("failed", "partial")
            and last.error_code not in PASSING_ERRORS
        ):
            found.import_failed.append(source.source_key)
    return found

"""Jobs a user chose not to see again.

A hidden job leaves the user's search results, matches, counts, bot answers and alerts.
Copies of the vacancy leave with it. A copy is a job that

* the hidden job was merged into, or
* has the same employer and title, nothing that contradicts it (country, city, work mode,
  employment type), and comes from another source. This is the rule that queues possible
  duplicates (``catalogue.duplicates``). An operator's "distinct" decision wins.

One source listing the same title twice means two vacancies, so those stay apart, unless
the hidden one is gone and the other appeared after it was hidden: that is the same
vacancy imported or posted again.

Saved jobs, applications and the job's own page are never filtered.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, TextClause, Uuid, column, delete, or_, select, text
from sqlalchemy.orm import Session

from screed_api.models import HiddenJob, Job


def _title_key(title: str) -> str:
    """SQL twin of ``duplicates.title_key``; a title without Latin letters is its own key."""
    ascii_only = f"lower(regexp_replace(normalize({title}, NFKD), '[^ -~]', '', 'g'))"
    words = f"regexp_replace({ascii_only}, '[^a-z0-9]+', ' ', 'g')"
    kept = rf"regexp_replace({words}, '\m(remote|hybrid|onsite|f|m|d|x|w|h)\M', '', 'g')"
    return f"coalesce(nullif(btrim(regexp_replace({kept}, ' +', ' ', 'g')), ''), lower({title}))"


def _no_conflict(name: str) -> str:
    return (
        f"(h.{name} IS NULL OR j.{name} IS NULL OR 'unknown' IN (h.{name}, j.{name})"
        f" OR lower(h.{name}) = lower(j.{name}))"
    )


def put_aside(table: str, at: str) -> str:
    """``(hidden_id, user_id, job_id)``: the jobs in ``table`` and their copies.

    For the users ``:user_ids``; ``at`` is the column with the time the row was written.
    ``OFFSET 0`` makes PostgreSQL look up the index ``ix_jobs_company_title_key`` for each
    row. It thinks working out a title costs nothing, and would rather do so for every job.
    """
    return f"""
    SELECT h.id AS hidden_id, h.user_id, h.job_id
    FROM {table} h WHERE h.user_id = ANY(:user_ids)
    UNION ALL
    SELECT h.id, h.user_id, merged.duplicate_of_job_id
    FROM {table} h JOIN jobs merged ON merged.id = h.job_id
    WHERE h.user_id = ANY(:user_ids) AND merged.duplicate_of_job_id IS NOT NULL
    UNION ALL
    SELECT h.id, h.user_id, j.id
    FROM {table} h
    JOIN companies c ON c.normalized_name = h.company_key
    CROSS JOIN LATERAL (
        SELECT id, country_code, city, work_mode, employment_type, first_seen_at FROM jobs
        WHERE jobs.company_id = c.id AND {_title_key("jobs.title")} = h.title_key
        OFFSET 0
    ) j
    WHERE h.user_id = ANY(:user_ids)
      AND j.id <> h.job_id
      AND {_no_conflict("country_code")}
      AND {_no_conflict("city")}
      AND {_no_conflict("work_mode")}
      AND {_no_conflict("employment_type")}
      AND (
          NOT EXISTS (
              SELECT 1 FROM job_sources js
              WHERE js.job_id = j.id AND jsonb_exists(h.source_ids, CAST(js.source_id AS text))
          )
          OR (
              j.first_seen_at > h.{at}
              AND NOT EXISTS (
                  SELECT 1 FROM jobs original
                  WHERE original.id = h.job_id AND original.status = 'open'
              )
          )
      )
      AND NOT EXISTS (
          SELECT 1 FROM job_duplicate_candidates d
          WHERE d.status = 'distinct'
            AND d.job_a_id IN (h.job_id, j.id) AND d.job_b_id IN (h.job_id, j.id)
      )
"""


#: Every job the users ``:user_ids`` do not want to see.
HIDDEN_JOBS = put_aside("hidden_jobs", "hidden_at")


def remember(table: str, at: str, *, again: str) -> TextClause:
    """Write ``:job_id`` into ``table`` with what describes it; ``again`` when it is there."""
    return text(
        f"""
    INSERT INTO {table} (
        user_id, job_id, title, title_key, company_name, company_key, location_text,
        country_code, city, work_mode, employment_type, source_ids, {at}
    )
    SELECT :user_id, j.id, j.title, {_title_key("j.title")}, c.name, c.normalized_name,
        j.location_text, j.country_code, j.city, j.work_mode, j.employment_type,
        coalesce(
            (SELECT jsonb_agg(DISTINCT js.source_id) FROM job_sources js WHERE js.job_id = j.id),
            '[]'
        ),
        :now
    FROM jobs j LEFT JOIN companies c ON c.id = j.company_id
    WHERE j.id = :job_id
    ON CONFLICT ON CONSTRAINT uq_{table}_user_job {again}
    """
    )


_HIDE = remember("hidden_jobs", "hidden_at", again="DO NOTHING")


def pairs_of(sql: str, user_ids: Collection[UUID]):  # noqa: ANN201
    return (
        text(sql)
        .bindparams(user_ids=list(user_ids))
        .columns(column("hidden_id", Uuid()), column("user_id", Uuid()), column("job_id", Uuid()))
        .subquery("hidden")
    )


def _pairs(user_ids: Collection[UUID]):  # noqa: ANN202
    return pairs_of(HIDDEN_JOBS, user_ids)


def not_hidden(user_id: UUID) -> ColumnElement[bool]:
    """SQL condition on ``Job``: this user has not hidden it, nor a copy of it."""
    return not_hidden_id(user_id, Job.id)


def not_hidden_id(user_id: UUID, job_id: ColumnElement[UUID]) -> ColumnElement[bool]:
    return job_id.not_in(select(_pairs([user_id]).c.job_id))


def hidden_pairs(session: Session, user_ids: Collection[UUID]) -> set[tuple[UUID, UUID]]:
    """Every ``(user_id, job_id)`` these users do not want to see."""
    pairs = _pairs(user_ids)
    return {(row.user_id, row.job_id) for row in session.execute(select(pairs))}


def is_hidden(session: Session, user_id: UUID, job_id: UUID) -> bool:
    pairs = _pairs([user_id])
    return (
        session.scalar(select(pairs.c.job_id).where(pairs.c.job_id == job_id).limit(1)) is not None
    )


def hide(session: Session, *, user_id: UUID, job_id: UUID, now: datetime) -> None:
    """Idempotent: hiding a job again keeps the first time."""
    session.execute(_HIDE, {"user_id": user_id, "job_id": job_id, "now": now})


def show(session: Session, *, user_id: UUID, job_id: UUID) -> None:
    """Bring a job back, whichever of its copies was the one hidden."""
    pairs = _pairs([user_id])
    session.execute(
        delete(HiddenJob)
        .where(
            HiddenJob.user_id == user_id,
            or_(
                HiddenJob.job_id == job_id,
                HiddenJob.id.in_(select(pairs.c.hidden_id).where(pairs.c.job_id == job_id)),
            ),
        )
        .execution_options(synchronize_session=False)
    )


def show_all(session: Session, *, user_id: UUID) -> None:
    session.execute(delete(HiddenJob).where(HiddenJob.user_id == user_id))

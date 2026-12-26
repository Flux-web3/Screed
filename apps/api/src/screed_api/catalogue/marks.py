"""Marks a user puts on a vacancy, whichever of its adverts they saw.

"Hidden" covers the job itself and its copies. A copy is a job that

* the marked job was merged into, or
* has the same employer and title, nothing that contradicts it (country, city, work mode,
  employment type), and comes from another source. This is the rule that queues possible
  duplicates (``catalogue.duplicates``). An operator's "distinct" decision wins.

One source listing the same title twice means two vacancies, so those stay apart, unless
the marked one is gone and the other appeared after the mark: that is the same vacancy
imported or posted again.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, TextClause, Uuid, column, delete, select, text
from sqlalchemy.orm import Session

from screed_api.models import Job


def title_key_sql(title: str) -> str:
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


def _copy(at: str) -> str:
    """Whether ``j`` is a copy of the vacancy ``h`` describes; employer and title already match."""
    return f"""
          j.id <> h.job_id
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


def _marked_jobs(table: str, at: str) -> str:
    """``(user_id, job_id, mark_id)`` of every job the users ``:user_ids`` marked, starting from the
    marks. ``OFFSET 0`` makes PostgreSQL look up the index ``ix_jobs_company_title_key`` for
    each of them. It thinks working out a title costs nothing, and would rather do so for
    every job."""
    return f"""
    SELECT h.user_id, h.job_id, h.id AS mark_id
    FROM {table} h WHERE h.user_id = ANY(:user_ids)
    UNION ALL
    SELECT h.user_id, merged.duplicate_of_job_id, h.id
    FROM {table} h JOIN jobs merged ON merged.id = h.job_id
    WHERE h.user_id = ANY(:user_ids) AND merged.duplicate_of_job_id IS NOT NULL
    UNION ALL
    SELECT h.user_id, j.id, h.id
    FROM {table} h
    JOIN companies c ON c.normalized_name = h.company_key
    CROSS JOIN LATERAL (
        SELECT id, country_code, city, work_mode, employment_type, first_seen_at FROM jobs
        WHERE jobs.company_id = c.id AND {title_key_sql("jobs.title")} = h.title_key
        OFFSET 0
    ) j
    WHERE h.user_id = ANY(:user_ids) AND {_copy(at)}
"""


def _marks_on(table: str, at: str) -> str:
    """The same rule from the other end: ``(mark_id, job_id)`` for the few jobs ``:job_ids``,
    so a page of a list does not cost more for a user with thousands of marks."""
    return f"""
    WITH shown AS MATERIALIZED (
        SELECT j.id, j.country_code, j.city, j.work_mode, j.employment_type, j.first_seen_at,
            c.normalized_name AS company_key, {title_key_sql("j.title")} AS title_key
        FROM jobs j JOIN companies c ON c.id = j.company_id WHERE j.id = ANY(:job_ids)
    )
    SELECT h.id AS mark_id, h.job_id
    FROM {table} h WHERE h.user_id = :user_id AND h.job_id = ANY(:job_ids)
    UNION ALL
    SELECT h.id, merged.duplicate_of_job_id
    FROM jobs merged JOIN {table} h ON h.job_id = merged.id AND h.user_id = :user_id
    WHERE merged.duplicate_of_job_id = ANY(:job_ids)
    UNION ALL
    SELECT h.id, j.id
    FROM shown j
    JOIN {table} h ON h.user_id = :user_id
        AND h.company_key = j.company_key AND h.title_key = j.title_key
    WHERE {_copy(at)}
"""


def remember(table: str, at: str, *, again: str) -> TextClause:
    """Write ``:job_id`` into ``table`` with what describes it; ``again`` when it is there."""
    return text(
        f"""
    INSERT INTO {table} (
        user_id, job_id, title, title_key, company_name, company_key, location_text,
        country_code, city, work_mode, employment_type, source_ids, {at}
    )
    SELECT :user_id, j.id, j.title, {title_key_sql("j.title")}, c.name, c.normalized_name,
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


class CopyMark:
    """One such mark, kept in a table of its own (``models.personal._JobMark``)."""

    def __init__(self, model: Any, at: str) -> None:
        self.model = model
        table = model.__tablename__
        #: ``(user_id, job_id, mark_id)`` for the users ``:user_ids``, for statements written in SQL.
        self.jobs = _marked_jobs(table, at)
        self._on = text(_marks_on(table, at))
        self._set = remember(table, at, again="DO NOTHING")

    def _pairs(self, user_ids: Collection[UUID]):  # noqa: ANN202
        return (
            text(self.jobs)
            .bindparams(user_ids=list(user_ids))
            .columns(column("user_id", Uuid()), column("job_id", Uuid()), column("mark_id", Uuid()))
            .subquery(self.model.__tablename__ + "_copies")
        )

    def marks_on(self, user_ids: Collection[UUID], *jobs: ColumnElement[bool]) -> Select[Any]:
        """The ids of these users' marks that cover a job for which ``jobs`` holds."""
        pairs = self._pairs(user_ids)
        return select(pairs.c.mark_id).join(Job, Job.id == pairs.c.job_id).where(*jobs)

    def absent(self, user_id: UUID) -> ColumnElement[bool]:
        """SQL condition on ``Job``: this user did not mark it, nor a copy of it."""
        return Job.id.not_in(select(self._pairs([user_id]).c.job_id))

    def pairs(self, session: Session, user_ids: Collection[UUID]) -> set[tuple[UUID, UUID]]:
        """Every ``(user_id, job_id)`` these users marked."""
        rows = session.execute(select(self._pairs(user_ids)))
        return {(row.user_id, row.job_id) for row in rows}

    def _marks(self, session: Session, user_id: UUID, job_ids: Collection[UUID]) -> list[Any]:
        if not job_ids:
            return []
        return list(session.execute(self._on, {"user_id": user_id, "job_ids": list(job_ids)}))

    def among(self, session: Session, user_id: UUID, job_ids: Collection[UUID]) -> set[UUID]:
        """Which of ``job_ids`` this user marked, or marked a copy of."""
        return {row.job_id for row in self._marks(session, user_id, job_ids)}

    def put(self, session: Session, *, user_id: UUID, job_id: UUID, now: datetime) -> None:
        """Idempotent: marking a job again keeps the first time."""
        session.execute(self._set, {"user_id": user_id, "job_id": job_id, "now": now})

    def clear(self, session: Session, *, user_id: UUID, job_id: UUID) -> None:
        """Take the mark off a job, whichever of its copies got it."""
        marks = [row.mark_id for row in self._marks(session, user_id, [job_id])]
        session.execute(
            delete(self.model)
            .where(self.model.user_id == user_id, self.model.id.in_(marks))
            .execution_options(synchronize_session=False)
        )

    def clear_all(self, session: Session, *only: ColumnElement[bool], user_id: UUID) -> None:
        session.execute(delete(self.model).where(self.model.user_id == user_id, *only))

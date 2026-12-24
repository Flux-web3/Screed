"""What the automated backup holds: everything people entered, not the job catalogue.

The catalogue is about 19 KB per job and grows by some 230 jobs a day, so copying it
daily would pass Neon Free's transfer within weeks (D-098). It is imported again after
a restore. ``PARTIAL`` lists the only tables that are not copied whole:

* ``jobs`` and what belongs to them: the rows that user data refers to (saved, applied
  to, prepared for, reported). Without them the user's own rows could not be restored.
* Matches: calculated again from the profile and the jobs.
* The history of sent alerts: it points at almost every job. Nothing is sent again,
  because alerts are off after a restore and later cover new jobs only (D-089).

A table that is not listed is copied whole, so a new one is never forgotten. The rows
are found through the database's own foreign keys, for the same reason.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

#: Copied in part. The value is the condition on the table; ``{jobs}`` stands for the ids
#: of the jobs that are kept.
PARTIAL = {
    "jobs": "id IN ({jobs})",
    "companies": "id IN (SELECT company_id FROM jobs WHERE id IN ({jobs}))",
    "job_sources": "job_id IN ({jobs})",
    "job_duplicate_candidates": "job_a_id IN ({jobs}) AND job_b_id IN ({jobs})",
    "job_matches": "false",
    "notifications": "false",
    "notification_transitions": "false",
}

FOREIGN_KEYS = text(
    """
    SELECT c.conrelid::regclass::text AS tbl, c.confrelid::regclass::text AS ref,
           min(a.attname) AS col, count(*) AS columns
    FROM pg_constraint c
    JOIN pg_namespace n ON n.oid = c.connamespace
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
    WHERE n.nspname = 'public' AND c.contype = 'f'
    GROUP BY c.oid, c.conrelid, c.confrelid ORDER BY 1, 3
    """
)


class ScopeError(RuntimeError):
    """The schema has a reference the partial copy would break."""


def conditions(connection: Connection) -> dict[str, str]:
    """``{table: SQL condition}`` for every partial table that exists in this database."""
    tables = set(
        connection.scalars(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).all()
    )
    partial = {name: rule for name, rule in PARTIAL.items() if name in tables}
    if "jobs" not in partial:
        return {}
    kept = []
    for table, ref, column, columns in connection.execute(FOREIGN_KEYS):
        if table in partial or ref not in partial:
            continue
        if ref != "jobs" or columns != 1:
            raise ScopeError(f"coverage: {table} refers to {ref}, which is not copied whole")
        kept.append(f'SELECT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL')  # noqa: S608
    # A job merged into another needs that one too.
    jobs = (
        "WITH RECURSIVE kept(id) AS ("
        + "("
        + (" UNION ".join(kept) or "SELECT NULL::uuid WHERE false")
        + ")"
        + " UNION SELECT j.duplicate_of_job_id FROM jobs j JOIN kept k ON j.id = k.id"
        " WHERE j.duplicate_of_job_id IS NOT NULL) SELECT id FROM kept"
    )
    return {name: rule.format(jobs=jobs) for name, rule in partial.items()}

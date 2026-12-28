"""Remember jobs that retention removed, and let repeat imports write less.

``removed_listings`` keeps three hashes and three dates per removed listing, so that an
import does not bring the job back as a new one (``catalogue.retention``). It stays empty
while retention is off.

``ix_job_sources_source_last_seen`` goes: it held the very value that changes each time a
listing is seen again, so PostgreSQL wrote every index of ``job_sources`` anew for each of
them. No query filters or sorts by it; lookups by source use the unique index on source and
address.

``fillfactor`` leaves room on each page of the two tables. Every import notes on each job and
listing that it was seen again; with room for the new version of a row on its own page, no
index has to be touched. It counts for pages written from now on.

No row is rewritten and the previous release keeps working against this schema.

Revision ID: 0018_job_retention
Revises: 0017_job_freshness
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_job_retention"
down_revision: str | None = "0017_job_freshness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "removed_listings"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("listing_key", sa.Uuid(), nullable=False),
        sa.Column("url_key", sa.Uuid(), nullable=True),
        sa.Column("content_key", sa.Uuid(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("listing_key", name=op.f("pk_removed_listings")),
    )
    for column in ("url_key", "content_key"):
        op.create_index(
            f"ix_removed_listings_{column}",
            TABLE,
            [column],
            postgresql_where=sa.text(f"{column} IS NOT NULL"),
        )
    op.drop_index("ix_job_sources_source_last_seen", table_name="job_sources")
    op.execute("ALTER TABLE jobs SET (fillfactor = 50)")
    op.execute("ALTER TABLE job_sources SET (fillfactor = 70)")


def downgrade() -> None:
    op.execute("ALTER TABLE job_sources RESET (fillfactor)")
    op.execute("ALTER TABLE jobs RESET (fillfactor)")
    op.create_index("ix_job_sources_source_last_seen", "job_sources", ["source_id", "last_seen_at"])
    # What was removed is no longer known: a source that still lists it brings it back.
    op.drop_table(TABLE)

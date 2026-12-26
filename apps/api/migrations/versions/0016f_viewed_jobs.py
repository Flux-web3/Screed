"""Jobs a user has opened.

Adds one table and touches nothing else, so the previous release keeps working
against this schema.

Revision ID: 0016f_viewed_jobs
Revises: 0016e_remote_areas
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016f_viewed_jobs"
down_revision: str | None = "0016e_remote_areas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "viewed_jobs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("title_key", sa.Text(), nullable=False),
        sa.Column("company_name", sa.Text(), nullable=True),
        sa.Column("company_key", sa.String(length=240), nullable=True),
        sa.Column("location_text", sa.Text(), nullable=True),
        sa.Column("country_code", sa.String(length=2), nullable=True),
        sa.Column("city", sa.Text(), nullable=True),
        sa.Column("work_mode", sa.Text(), nullable=True),
        sa.Column("employment_type", sa.Text(), nullable=True),
        sa.Column("source_ids", postgresql.JSONB(), nullable=False),
        sa.Column("viewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_viewed_jobs_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_viewed_jobs")),
        sa.UniqueConstraint("user_id", "job_id", name="uq_viewed_jobs_user_job"),
    )
    op.create_index("ix_viewed_jobs_user_viewed", "viewed_jobs", ["user_id", "viewed_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_viewed_jobs_user_viewed", table_name="viewed_jobs")
    op.drop_table("viewed_jobs")

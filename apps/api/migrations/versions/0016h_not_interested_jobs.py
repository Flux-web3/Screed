"""Jobs a user is not interested in.

Adds one table and touches nothing else, so the previous release keeps working
against this schema. Hidden jobs are not copied: what their owners got was hiding, whatever
the button was called, and they stay hidden.

Revision ID: 0016h_not_interested_jobs
Revises: 0016g_copy_index
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016h_not_interested_jobs"
down_revision: str | None = "0016g_copy_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "not_interested_jobs",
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
        sa.Column("not_interested_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_not_interested_jobs_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_not_interested_jobs")),
        sa.UniqueConstraint("user_id", "job_id", name="uq_not_interested_jobs_user_job"),
    )
    op.create_index(
        "ix_not_interested_jobs_user_at",
        "not_interested_jobs",
        ["user_id", "not_interested_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_not_interested_jobs_user_at", table_name="not_interested_jobs")
    op.drop_table("not_interested_jobs")

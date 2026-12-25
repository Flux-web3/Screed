"""Jobs a user does not want to see again.

Adds one table and touches nothing else, so the previous release keeps working
against this schema.

Revision ID: 0016a_hidden_jobs
Revises: 0016_remote_eligibility
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016a_hidden_jobs"
down_revision: str | None = "0016_remote_eligibility"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "hidden_jobs",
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
        sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_hidden_jobs_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hidden_jobs")),
        sa.UniqueConstraint("user_id", "job_id", name="uq_hidden_jobs_user_job"),
    )
    op.create_index("ix_hidden_jobs_user_hidden", "hidden_jobs", ["user_id", "hidden_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_hidden_jobs_user_hidden", table_name="hidden_jobs")
    op.drop_table("hidden_jobs")

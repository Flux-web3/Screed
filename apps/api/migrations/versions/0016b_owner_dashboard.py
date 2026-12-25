"""The owner's role, and presses on links to the original adverts.

Adds two tables and touches nothing else, so the previous release keeps working
against this schema.

Revision ID: 0016b_owner_dashboard
Revises: 0016a_hidden_jobs
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016b_owner_dashboard"
down_revision: str | None = "0016a_hidden_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_roles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('owner')", name=op.f("ck_user_roles_valid_role")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_roles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "role", name=op.f("pk_user_roles")),
    )
    op.create_table(
        "apply_clicks",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("clicked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("visitor_day_key", sa.String(length=32), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("job_title", sa.Text(), nullable=False),
        sa.Column("company_name", sa.Text(), nullable=True),
        sa.Column("source_key", sa.String(length=80), nullable=False),
        sa.Column("source_name", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_apply_clicks")),
    )
    op.create_index("ix_apply_clicks_clicked_at", "apply_clicks", ["clicked_at"])
    op.create_index(
        "ix_apply_clicks_visitor_job",
        "apply_clicks",
        ["visitor_day_key", "job_id", "source_key", "clicked_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_apply_clicks_visitor_job", table_name="apply_clicks")
    op.drop_index("ix_apply_clicks_clicked_at", table_name="apply_clicks")
    op.drop_table("apply_clicks")
    op.drop_table("user_roles")

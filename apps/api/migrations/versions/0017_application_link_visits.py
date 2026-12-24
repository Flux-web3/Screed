"""Application links a user opened, kept for a short time.

Additive: the previous release ignores the table.

Revision ID: 0017_application_link_visits
Revises: 0016_remote_eligibility
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_application_link_visits"
down_revision: str | None = "0016_remote_eligibility"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "application_link_visits",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "expires_at > opened_at",
            name=op.f("ck_application_link_visits_expires_after_opening"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_application_link_visits_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_application_link_visits_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "job_id", name=op.f("pk_application_link_visits")),
    )
    op.create_index(
        "ix_application_link_visits_expires_at", "application_link_visits", ["expires_at"]
    )


def downgrade() -> None:
    op.drop_table("application_link_visits")

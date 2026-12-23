"""Remote eligibility: who may apply to a remote job.

Additive and nullable: existing rows mean "not assessed" and the previous
release keeps working against this schema.

Revision ID: 0016_remote_eligibility
Revises: 0015_telegram_login
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016_remote_eligibility"
down_revision: str | None = "0015_telegram_login"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("remote_scope", sa.String(length=16), nullable=True))
    for name in ("eligible_countries", "eligible_regions"):
        op.add_column(
            "jobs",
            sa.Column(
                name,
                postgresql.JSONB(),
                server_default=sa.text("'[]'"),
                nullable=False,
            ),
        )
    op.create_check_constraint(
        op.f("ck_jobs_valid_remote_scope"),
        "jobs",
        "remote_scope IS NULL OR remote_scope IN "
        "('worldwide', 'countries', 'regions', 'unspecified')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_jobs_valid_remote_scope"), "jobs", type_="check")
    for name in ("eligible_regions", "eligible_countries", "remote_scope"):
        op.drop_column("jobs", name)

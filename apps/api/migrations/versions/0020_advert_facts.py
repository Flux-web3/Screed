"""What a job's whole advert says: visa sponsorship, relocation help, the roles it describes.

Three columns with nothing in them. No row is rewritten, and the previous release ignores them.

Revision ID: 0020_advert_facts
Revises: 0019_started_applications
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020_advert_facts"
down_revision: str | None = "0019_started_applications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATED = ("visa_sponsorship", "relocation_support")
INDEX = "ix_jobs_described_roles"


def upgrade() -> None:
    for name in STATED:
        op.add_column("jobs", sa.Column(name, sa.String(length=16), nullable=True))
        op.create_check_constraint(
            op.f(f"ck_jobs_valid_{name}"),
            "jobs",
            f"{name} IS NULL OR {name} IN ('offered', 'not_offered')",
        )
    op.add_column(
        "jobs",
        sa.Column(
            "described_roles", postgresql.JSONB(), server_default=sa.text("'[]'"), nullable=False
        ),
    )
    op.create_index(
        INDEX,
        "jobs",
        ["described_roles"],
        postgresql_using="gin",
        postgresql_where=sa.text("described_roles <> '[]'"),
    )


def downgrade() -> None:
    op.drop_index(INDEX, table_name="jobs")
    op.drop_column("jobs", "described_roles")
    for name in reversed(STATED):
        op.drop_constraint(op.f(f"ck_jobs_valid_{name}"), "jobs", type_="check")
        op.drop_column("jobs", name)

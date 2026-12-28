"""What the 30-day rule needs to know about a job.

Three empty columns on ``jobs`` and one table, so the previous release keeps working against
this schema and no row is rewritten. No data changes here: what the columns hold is
worked out by imports, by the worker's lifecycle task, or recorded by an operator.

Revision ID: 0017_job_freshness
Revises: 0016h_not_interested_jobs
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_job_freshness"
down_revision: str | None = "0016h_not_interested_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "job_recruitment_evidence"
COLUMNS = ("original_published_at", "recruited_at", "open_confirmed_at")


def upgrade() -> None:
    for name in COLUMNS:
        op.add_column("jobs", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("basis", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=200), nullable=False),
        sa.Column("reference", sa.String(length=2048), nullable=False),
        sa.Column("statement", sa.String(length=2000), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("round_label", sa.String(length=120), nullable=True),
        sa.Column("round_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("original_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recorded_by", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_by", sa.String(length=200), nullable=True),
        sa.Column("withdrawn_reason", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "kind IN ('applications_open', 'new_round')", name=op.f(f"ck_{TABLE}_valid_kind")
        ),
        sa.CheckConstraint(
            "basis IN ('employer_statement', 'employer_careers_page', 'employer_announcement')",
            name=op.f(f"ck_{TABLE}_valid_basis"),
        ),
        sa.CheckConstraint(
            "(kind = 'new_round') = (round_started_at IS NOT NULL)"
            " AND (kind = 'new_round') = (round_label IS NOT NULL)",
            name=op.f(f"ck_{TABLE}_round_described"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f(f"fk_{TABLE}_job_id_jobs"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(f"ix_{TABLE}_job_id", TABLE, ["job_id"])


def downgrade() -> None:
    op.drop_index(f"ix_{TABLE}_job_id", table_name=TABLE)
    op.drop_table(TABLE)
    for name in reversed(COLUMNS):
        op.drop_column("jobs", name)

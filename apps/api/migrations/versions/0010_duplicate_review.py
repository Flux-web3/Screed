"""Cross-provider duplicate review.

Additive: table ``job_duplicate_candidates``, column ``jobs.duplicate_of_job_id``
and the closed reason ``duplicate``. The downgrade reopens no jobs: jobs closed
as duplicates are re-labelled ``delisted`` (their listings were moved to the
canonical job), then the column and table are dropped (review history is lost).

Revision ID: 0010_duplicate_review
Revises: 0009_saved_searches_job_reports
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_duplicate_review"
down_revision: str | None = "0009_saved_searches_job_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_REASONS = "closed_reason IS NULL OR closed_reason IN ('expired', 'delisted', 'unverified')"
_NEW_REASONS = (
    "closed_reason IS NULL OR closed_reason IN ('expired', 'delisted', 'unverified', 'duplicate')"
)


def upgrade() -> None:
    op.add_column("jobs", sa.Column("duplicate_of_job_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_jobs_duplicate_of_job_id_jobs"),
        "jobs",
        "jobs",
        ["duplicate_of_job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_jobs_duplicate_of_job_id"), "jobs", ["duplicate_of_job_id"])
    op.drop_constraint(op.f("ck_jobs_valid_closed_reason"), "jobs", type_="check")
    op.create_check_constraint(op.f("ck_jobs_valid_closed_reason"), "jobs", _NEW_REASONS)

    op.create_table(
        "job_duplicate_candidates",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_a_id", sa.Uuid(), nullable=False),
        sa.Column("job_b_id", sa.Uuid(), nullable=False),
        sa.Column("confidence", sa.SmallInteger(), nullable=False),
        sa.Column(
            "evidence",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("detector_version", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("canonical_job_id", sa.Uuid(), nullable=True),
        sa.Column("decided_by", sa.String(length=200), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.String(length=500), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 100",
            name=op.f("ck_job_duplicate_candidates_valid_confidence"),
        ),
        sa.CheckConstraint(
            "job_a_id < job_b_id", name=op.f("ck_job_duplicate_candidates_ordered_pair")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'merged', 'distinct', 'superseded')",
            name=op.f("ck_job_duplicate_candidates_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["job_a_id"],
            ["jobs.id"],
            name=op.f("fk_job_duplicate_candidates_job_a_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_b_id"],
            ["jobs.id"],
            name=op.f("fk_job_duplicate_candidates_job_b_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_duplicate_candidates")),
        sa.UniqueConstraint("job_a_id", "job_b_id", name="uq_job_duplicate_candidates_pair"),
    )
    op.create_index(
        "ix_job_duplicate_candidates_status",
        "job_duplicate_candidates",
        ["status", "confidence"],
    )
    op.create_index("ix_job_duplicate_candidates_job_b", "job_duplicate_candidates", ["job_b_id"])


def downgrade() -> None:
    op.drop_index("ix_job_duplicate_candidates_job_b", table_name="job_duplicate_candidates")
    op.drop_index("ix_job_duplicate_candidates_status", table_name="job_duplicate_candidates")
    op.drop_table("job_duplicate_candidates")
    op.execute("UPDATE jobs SET closed_reason = 'delisted' WHERE closed_reason = 'duplicate'")
    op.drop_constraint(op.f("ck_jobs_valid_closed_reason"), "jobs", type_="check")
    op.create_check_constraint(op.f("ck_jobs_valid_closed_reason"), "jobs", _OLD_REASONS)
    op.drop_index(op.f("ix_jobs_duplicate_of_job_id"), table_name="jobs")
    op.drop_constraint(op.f("fk_jobs_duplicate_of_job_id_jobs"), "jobs", type_="foreignkey")
    op.drop_column("jobs", "duplicate_of_job_id")

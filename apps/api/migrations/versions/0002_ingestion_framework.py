"""Build 2 ingestion framework: source authorization, run telemetry and provenance.

Additive only. Existing sources default to ``live`` + ``pending_review`` so no
previously registered source becomes runnable without an explicit review.

Revision ID: 0002_ingestion_framework
Revises: 0001_initial_schema
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_ingestion_framework"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RUN_COUNTERS = (
    "inserted_count",
    "updated_count",
    "unchanged_count",
    "merged_count",
    "duplicate_count",
    "pages_fetched",
    "retry_count",
    "rate_limit_wait_ms",
)


def upgrade() -> None:
    # --- sources: authorization, policy, sync state and health -------------
    op.add_column(
        "sources",
        sa.Column(
            "source_kind", sa.String(length=16), server_default=sa.text("'live'"), nullable=False
        ),
    )
    op.add_column(
        "sources",
        sa.Column(
            "authorization_status",
            sa.String(length=24),
            server_default=sa.text("'pending_review'"),
            nullable=False,
        ),
    )
    op.add_column(
        "sources",
        sa.Column(
            "policy",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column(
        "sources",
        sa.Column(
            "sync_state",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column(
        "sources",
        sa.Column(
            "health_status",
            sa.String(length=16),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
    )
    op.add_column(
        "sources",
        sa.Column(
            "consecutive_failures", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
    )
    op.add_column(
        "sources", sa.Column("last_run_started_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "sources", sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "sources", sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("sources", sa.Column("last_error_summary", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_sources_valid_source_kind"), "sources", "source_kind IN ('fixture', 'live')"
    )
    op.create_check_constraint(
        op.f("ck_sources_valid_authorization_status"),
        "sources",
        "authorization_status IN ('fixture', 'pending_review', 'approved', 'rejected', 'suspended')",
    )
    op.create_check_constraint(
        op.f("ck_sources_fixture_authorization_consistent"),
        "sources",
        "(source_kind = 'fixture') = (authorization_status = 'fixture')",
    )
    op.create_check_constraint(
        op.f("ck_sources_valid_health_status"),
        "sources",
        "health_status IN ('unknown', 'healthy', 'degraded', 'failing')",
    )
    op.create_check_constraint(
        op.f("ck_sources_nonnegative_consecutive_failures"), "sources", "consecutive_failures >= 0"
    )

    # --- source_runs: lifecycle telemetry ----------------------------------
    op.add_column(
        "source_runs",
        sa.Column(
            "trigger", sa.String(length=32), server_default=sa.text("'manual'"), nullable=False
        ),
    )
    op.add_column(
        "source_runs", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("source_runs", sa.Column("error_code", sa.String(length=64), nullable=True))
    op.add_column("source_runs", sa.Column("last_cursor", sa.Text(), nullable=True))
    for counter in _RUN_COUNTERS:
        op.add_column(
            "source_runs",
            sa.Column(counter, sa.Integer(), server_default=sa.text("0"), nullable=False),
        )
        op.create_check_constraint(
            op.f(f"ck_source_runs_nonnegative_{counter}"), "source_runs", f"{counter} >= 0"
        )
    op.create_index(
        "uq_source_runs_one_running_per_source",
        "source_runs",
        ["source_id"],
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )

    op.create_table(
        "source_run_rejections",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("source_run_id", sa.Uuid(), nullable=False),
        sa.Column("external_job_id", sa.String(length=300), nullable=True),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["source_run_id"],
            ["source_runs.id"],
            ondelete="CASCADE",
            name=op.f("fk_source_run_rejections_source_run_id_source_runs"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_run_rejections")),
    )
    op.create_index("ix_source_run_rejections_run_id", "source_run_rejections", ["source_run_id"])

    # --- jobs: owning source and URL lookup --------------------------------
    op.add_column("jobs", sa.Column("primary_source_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_jobs_primary_source_id_sources"),
        "jobs",
        "sources",
        ["primary_source_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_jobs_canonical_url", "jobs", ["canonical_url"])

    # --- job_sources: provenance -------------------------------------------
    op.add_column(
        "job_sources",
        sa.Column("url_is_job_specific", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("job_sources", sa.Column("last_source_run_id", sa.Uuid(), nullable=True))
    op.add_column(
        "job_sources",
        sa.Column(
            "source_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column(
        "job_sources",
        sa.Column("raw_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "job_sources",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_foreign_key(
        op.f("fk_job_sources_last_source_run_id_source_runs"),
        "job_sources",
        "source_runs",
        ["last_source_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_job_sources_canonical_url", "job_sources", ["canonical_url"])


def downgrade() -> None:
    op.drop_index("ix_job_sources_canonical_url", table_name="job_sources")
    op.drop_constraint(
        op.f("fk_job_sources_last_source_run_id_source_runs"), "job_sources", type_="foreignkey"
    )
    for column in (
        "updated_at",
        "raw_payload",
        "source_metadata",
        "last_source_run_id",
        "url_is_job_specific",
    ):
        op.drop_column("job_sources", column)

    op.drop_index("ix_jobs_canonical_url", table_name="jobs")
    op.drop_constraint(op.f("fk_jobs_primary_source_id_sources"), "jobs", type_="foreignkey")
    op.drop_column("jobs", "primary_source_id")

    op.drop_index("ix_source_run_rejections_run_id", table_name="source_run_rejections")
    op.drop_table("source_run_rejections")

    op.drop_index("uq_source_runs_one_running_per_source", table_name="source_runs")
    for counter in reversed(_RUN_COUNTERS):
        op.drop_constraint(
            op.f(f"ck_source_runs_nonnegative_{counter}"), "source_runs", type_="check"
        )
        op.drop_column("source_runs", counter)
    for column in ("last_cursor", "error_code", "heartbeat_at", "trigger"):
        op.drop_column("source_runs", column)

    for constraint in (
        "ck_sources_nonnegative_consecutive_failures",
        "ck_sources_valid_health_status",
        "ck_sources_fixture_authorization_consistent",
        "ck_sources_valid_authorization_status",
        "ck_sources_valid_source_kind",
    ):
        op.drop_constraint(op.f(constraint), "sources", type_="check")
    for column in (
        "last_error_summary",
        "last_failure_at",
        "last_success_at",
        "last_run_started_at",
        "consecutive_failures",
        "health_status",
        "sync_state",
        "policy",
        "authorization_status",
        "source_kind",
    ):
        op.drop_column("sources", column)

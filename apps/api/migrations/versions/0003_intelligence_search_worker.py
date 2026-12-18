"""Batch 2: job intelligence, lifecycle, search indexes and background worker state.

Additive. Backfills ``listed_at`` and ``is_synthetic`` for existing rows;
existing jobs keep ``classifier_version`` NULL so the worker's reclassify task
enriches them. Creates the ``pg_trgm`` extension if absent (available on Neon
and stock PostgreSQL); the downgrade leaves the extension installed because
other objects may depend on it.

Revision ID: 0003_intelligence_search_worker
Revises: 0002_ingestion_framework
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_intelligence_search_worker"
down_revision: str | None = "0002_ingestion_framework"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_JSON_LIST_COLUMNS = (
    "skills",
    "responsibilities",
    "required_qualifications",
    "preferred_qualifications",
    "quality_flags",
)


def _jsonb() -> postgresql.JSONB:
    return postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    # --- jobs: lifecycle --------------------------------------------------
    op.add_column(
        "jobs",
        sa.Column(
            "listed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
    )
    op.add_column("jobs", sa.Column("closes_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("closed_reason", sa.String(length=32), nullable=True))
    op.add_column("jobs", sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "jobs", sa.Column("is_synthetic", sa.Boolean(), server_default=sa.false(), nullable=False)
    )

    # --- jobs: intelligence -----------------------------------------------
    op.add_column("jobs", sa.Column("job_function", sa.String(length=40), nullable=True))
    for name in _JSON_LIST_COLUMNS:
        op.add_column(
            "jobs", sa.Column(name, _jsonb(), server_default=sa.text("'[]'"), nullable=False)
        )
    op.add_column("jobs", sa.Column("salary_annual_min", sa.Numeric(16, 2), nullable=True))
    op.add_column("jobs", sa.Column("salary_annual_max", sa.Numeric(16, 2), nullable=True))
    op.add_column("jobs", sa.Column("quality_score", sa.SmallInteger(), nullable=True))
    op.add_column(
        "jobs",
        sa.Column("field_provenance", _jsonb(), server_default=sa.text("'{}'"), nullable=False),
    )
    op.add_column("jobs", sa.Column("classifier_version", sa.String(length=40), nullable=True))

    op.create_check_constraint(
        op.f("ck_jobs_valid_closed_reason"),
        "jobs",
        "closed_reason IS NULL OR closed_reason IN ('expired', 'delisted', 'unverified')",
    )
    op.create_check_constraint(
        op.f("ck_jobs_valid_quality_score"),
        "jobs",
        "quality_score IS NULL OR (quality_score >= 0 AND quality_score <= 100)",
    )
    op.create_check_constraint(
        op.f("ck_jobs_salary_annual_range_ordered"),
        "jobs",
        "salary_annual_min IS NULL OR salary_annual_max IS NULL OR salary_annual_max >= salary_annual_min",
    )

    # Backfill for rows created before this revision.
    op.execute("UPDATE jobs SET listed_at = COALESCE(published_at, first_seen_at)")
    op.execute(
        "UPDATE jobs SET is_synthetic = true FROM sources "
        "WHERE sources.id = jobs.primary_source_id AND sources.source_kind = 'fixture'"
    )

    op.create_index("ix_jobs_status_listed_at", "jobs", ["status", "listed_at", "id"])
    op.create_index("ix_jobs_job_function", "jobs", ["job_function"])
    op.create_index("ix_jobs_seniority", "jobs", ["seniority"])
    op.create_index("ix_jobs_salary_annual_max", "jobs", ["salary_currency", "salary_annual_max"])
    op.create_index("ix_jobs_closes_at", "jobs", ["closes_at"])
    op.create_index("ix_jobs_classifier_version", "jobs", ["classifier_version"])
    op.create_index("ix_jobs_skills", "jobs", ["skills"], postgresql_using="gin")

    # --- migration-only search objects (see screed_api.db.search) ----------
    op.execute(
        "ALTER TABLE jobs ADD COLUMN search_vector tsvector GENERATED ALWAYS AS ("
        "setweight(to_tsvector('english'::regconfig, coalesce(title, '')), 'A') || "
        "setweight(to_tsvector('english'::regconfig, coalesce(description, '')), 'B')"
        ") STORED"
    )
    op.execute("CREATE INDEX ix_jobs_search_vector ON jobs USING gin (search_vector)")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        "CREATE INDEX ix_jobs_location_text_trgm ON jobs USING gin (location_text gin_trgm_ops)"
    )

    # --- listings and runs ---------------------------------------------------
    op.add_column(
        "job_sources", sa.Column("missing_since", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "source_runs",
        sa.Column("missing_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_source_runs_nonnegative_missing_count"), "source_runs", "missing_count >= 0"
    )

    # --- worker ----------------------------------------------------------------
    op.create_table(
        "scheduled_tasks",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("task_key", sa.String(length=120), nullable=False),
        sa.Column("task_type", sa.String(length=40), nullable=False),
        sa.Column("params", _jsonb(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "next_run_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("lease_owner", sa.String(length=120), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=16), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "consecutive_failures", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("interval_seconds >= 60", name=op.f("ck_scheduled_tasks_min_interval")),
        sa.CheckConstraint(
            "consecutive_failures >= 0",
            name=op.f("ck_scheduled_tasks_nonnegative_consecutive_failures"),
        ),
        sa.CheckConstraint(
            "last_status IS NULL OR last_status IN ('succeeded', 'failed', 'skipped')",
            name=op.f("ck_scheduled_tasks_valid_last_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scheduled_tasks")),
        sa.UniqueConstraint("task_key", name=op.f("uq_scheduled_tasks_task_key")),
    )
    op.create_index("ix_scheduled_tasks_due", "scheduled_tasks", ["enabled", "next_run_at"])

    op.create_table(
        "task_runs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("task_key", sa.String(length=120), nullable=False),
        sa.Column("task_type", sa.String(length=40), nullable=False),
        sa.Column("worker_id", sa.String(length=120), nullable=False),
        sa.Column("attempt", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("details", _jsonb(), server_default=sa.text("'{}'"), nullable=False),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'skipped')",
            name=op.f("ck_task_runs_valid_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_task_runs")),
    )
    op.create_index("ix_task_runs_task_started", "task_runs", ["task_key", "started_at"])
    op.create_index("ix_task_runs_started_at", "task_runs", ["started_at"])

    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.String(length=120), nullable=False),
        sa.Column("hostname", sa.String(length=255), nullable=True),
        sa.Column("version", sa.String(length=40), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_task", sa.String(length=120), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tasks_succeeded", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("tasks_failed", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("worker_id", name=op.f("pk_worker_heartbeats")),
    )


def downgrade() -> None:
    op.drop_table("worker_heartbeats")
    op.drop_index("ix_task_runs_started_at", table_name="task_runs")
    op.drop_index("ix_task_runs_task_started", table_name="task_runs")
    op.drop_table("task_runs")
    op.drop_index("ix_scheduled_tasks_due", table_name="scheduled_tasks")
    op.drop_table("scheduled_tasks")

    op.drop_constraint(
        op.f("ck_source_runs_nonnegative_missing_count"), "source_runs", type_="check"
    )
    op.drop_column("source_runs", "missing_count")
    op.drop_column("job_sources", "missing_since")

    op.execute("DROP INDEX IF EXISTS ix_jobs_location_text_trgm")
    op.execute("DROP INDEX IF EXISTS ix_jobs_search_vector")
    op.drop_column("jobs", "search_vector")

    for index in (
        "ix_jobs_skills",
        "ix_jobs_classifier_version",
        "ix_jobs_closes_at",
        "ix_jobs_salary_annual_max",
        "ix_jobs_seniority",
        "ix_jobs_job_function",
        "ix_jobs_status_listed_at",
    ):
        op.drop_index(index, table_name="jobs")
    for constraint in (
        "ck_jobs_salary_annual_range_ordered",
        "ck_jobs_valid_quality_score",
        "ck_jobs_valid_closed_reason",
    ):
        op.drop_constraint(op.f(constraint), "jobs", type_="check")
    for column in (
        "classifier_version",
        "field_provenance",
        "quality_score",
        "salary_annual_max",
        "salary_annual_min",
        *_JSON_LIST_COLUMNS,
        "job_function",
        "is_synthetic",
        "status_changed_at",
        "closed_reason",
        "closes_at",
        "listed_at",
    ):
        op.drop_column("jobs", column)

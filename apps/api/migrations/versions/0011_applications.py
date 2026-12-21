"""Application tracking: applications, history, interviews and reminders.

Additive: four new tables (every row owned by a user, cascading on account
deletion) and ``user_notification_settings.reminders_enabled``. The downgrade
drops them, which deletes users' tracked applications.

Revision ID: 0011_applications
Revises: 0010_duplicate_review
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_applications"
down_revision: str | None = "0010_duplicate_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "applications",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("job_title", sa.String(length=300), nullable=False),
        sa.Column("application_url", sa.String(length=2048), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("source", sa.String(length=100), nullable=True),
        sa.Column("applied_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_response_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "reached_interview", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("contact_name", sa.String(length=200), nullable=True),
        sa.Column("contact_email", sa.String(length=320), nullable=True),
        sa.Column("contact_phone", sa.String(length=50), nullable=True),
        sa.Column("recruiter_name", sa.String(length=200), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("next_follow_up_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("follow_up_note", sa.String(length=500), nullable=True),
        sa.Column("dedupe_key", sa.String(length=520), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('applied', 'assessment', 'interview', 'offer', 'rejected', 'withdrawn')",
            name=op.f("ck_applications_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_applications_job_id_jobs"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_applications_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_applications")),
    )
    op.create_index(
        "ix_applications_follow_up",
        "applications",
        ["user_id", "next_follow_up_at"],
        unique=False,
        postgresql_where=sa.text("next_follow_up_at IS NOT NULL"),
    )
    op.create_index("ix_applications_job_id", "applications", ["job_id"], unique=False)
    op.create_index(
        "ix_applications_user_applied", "applications", ["user_id", "applied_on"], unique=False
    )
    op.create_index(
        "ix_applications_user_dedupe", "applications", ["user_id", "dedupe_key"], unique=False
    )
    op.create_index(
        "ix_applications_user_status", "applications", ["user_id", "status"], unique=False
    )
    op.create_index(
        "ix_applications_user_updated",
        "applications",
        ["user_id", "updated_at", "id"],
        unique=False,
    )
    op.create_index(
        "uq_applications_user_job",
        "applications",
        ["user_id", "job_id"],
        unique=True,
        postgresql_where=sa.text("job_id IS NOT NULL"),
    )
    op.create_table(
        "application_events",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("from_status", sa.String(length=16), nullable=True),
        sa.Column("to_status", sa.String(length=16), nullable=True),
        sa.Column(
            "details",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("via", sa.String(length=16), server_default=sa.text("'web'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('created', 'status_changed', 'details_updated', 'note_updated', 'follow_up_set', 'follow_up_cleared', 'interview_scheduled', 'interview_updated', 'interview_completed', 'interview_cancelled', 'reminder_added', 'reminder_cancelled')",
            name=op.f("ck_application_events_valid_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_application_events_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_application_events_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_events")),
    )
    op.create_index(
        "ix_application_events_application",
        "application_events",
        ["application_id", "seq"],
        unique=False,
    )
    op.create_index("ix_application_events_user", "application_events", ["user_id"], unique=False)
    op.create_table(
        "application_interviews",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.SmallInteger(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("location", sa.String(length=500), nullable=True),
        sa.Column("interviewer", sa.String(length=200), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("preparation", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('phone', 'video', 'onsite', 'technical', 'assessment', 'other')",
            name=op.f("ck_application_interviews_valid_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('scheduled', 'completed', 'cancelled')",
            name=op.f("ck_application_interviews_valid_status"),
        ),
        sa.CheckConstraint(
            "duration_minutes IS NULL OR duration_minutes BETWEEN 5 AND 1440",
            name=op.f("ck_application_interviews_valid_duration"),
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_application_interviews_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_application_interviews_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_interviews")),
    )
    op.create_index(
        "ix_application_interviews_application",
        "application_interviews",
        ["application_id", "scheduled_at"],
        unique=False,
    )
    op.create_index(
        "ix_application_interviews_user_upcoming",
        "application_interviews",
        ["user_id", "status", "scheduled_at"],
        unique=False,
    )
    op.create_table(
        "application_reminders",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("interview_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("remind_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deliver_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("status_reason", sa.String(length=64), nullable=True),
        sa.Column("attempt_count", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=48), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(kind = 'interview') = (interview_id IS NOT NULL)",
            name=op.f("ck_application_reminders_interview_link"),
        ),
        sa.CheckConstraint(
            "kind IN ('follow_up', 'interview', 'custom')",
            name=op.f("ck_application_reminders_valid_kind"),
        ),
        sa.CheckConstraint(
            "status <> 'processing' OR lease_expires_at IS NOT NULL",
            name=op.f("ck_application_reminders_processing_has_lease"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'retrying', 'sent', 'failed', 'cancelled', 'expired')",
            name=op.f("ck_application_reminders_valid_status"),
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name=op.f("ck_application_reminders_non_negative_attempts")
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_application_reminders_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["interview_id"],
            ["application_interviews.id"],
            name=op.f("fk_application_reminders_interview_id_application_interviews"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_application_reminders_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_reminders")),
    )
    op.create_index(
        "ix_application_reminders_due",
        "application_reminders",
        ["deliver_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('pending', 'retrying')"),
    )
    op.create_index(
        "ix_application_reminders_lease",
        "application_reminders",
        ["lease_expires_at"],
        unique=False,
        postgresql_where=sa.text("status = 'processing'"),
    )
    op.create_index(
        "ix_application_reminders_user",
        "application_reminders",
        ["user_id", "remind_at"],
        unique=False,
    )
    op.create_index(
        "uq_application_reminders_custom",
        "application_reminders",
        ["application_id", "remind_at"],
        unique=True,
        postgresql_where=sa.text("kind = 'custom'"),
    )
    op.create_index(
        "uq_application_reminders_follow_up",
        "application_reminders",
        ["application_id"],
        unique=True,
        postgresql_where=sa.text(
            "kind = 'follow_up' AND status IN ('pending', 'processing', 'retrying')"
        ),
    )
    op.create_index(
        "uq_application_reminders_interview",
        "application_reminders",
        ["interview_id"],
        unique=True,
        postgresql_where=sa.text(
            "kind = 'interview' AND status IN ('pending', 'processing', 'retrying')"
        ),
    )
    op.add_column(
        "user_notification_settings",
        sa.Column(
            "reminders_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("user_notification_settings", "reminders_enabled")
    op.drop_index(
        "uq_application_reminders_interview",
        table_name="application_reminders",
        postgresql_where=sa.text(
            "kind = 'interview' AND status IN ('pending', 'processing', 'retrying')"
        ),
    )
    op.drop_index(
        "uq_application_reminders_follow_up",
        table_name="application_reminders",
        postgresql_where=sa.text(
            "kind = 'follow_up' AND status IN ('pending', 'processing', 'retrying')"
        ),
    )
    op.drop_index(
        "uq_application_reminders_custom",
        table_name="application_reminders",
        postgresql_where=sa.text("kind = 'custom'"),
    )
    op.drop_index("ix_application_reminders_user", table_name="application_reminders")
    op.drop_index(
        "ix_application_reminders_lease",
        table_name="application_reminders",
        postgresql_where=sa.text("status = 'processing'"),
    )
    op.drop_index(
        "ix_application_reminders_due",
        table_name="application_reminders",
        postgresql_where=sa.text("status IN ('pending', 'retrying')"),
    )
    op.drop_table("application_reminders")
    op.drop_index("ix_application_interviews_user_upcoming", table_name="application_interviews")
    op.drop_index("ix_application_interviews_application", table_name="application_interviews")
    op.drop_table("application_interviews")
    op.drop_index("ix_application_events_user", table_name="application_events")
    op.drop_index("ix_application_events_application", table_name="application_events")
    op.drop_table("application_events")
    op.drop_index(
        "uq_applications_user_job",
        table_name="applications",
        postgresql_where=sa.text("job_id IS NOT NULL"),
    )
    op.drop_index("ix_applications_user_updated", table_name="applications")
    op.drop_index("ix_applications_user_status", table_name="applications")
    op.drop_index("ix_applications_user_dedupe", table_name="applications")
    op.drop_index("ix_applications_user_applied", table_name="applications")
    op.drop_index("ix_applications_job_id", table_name="applications")
    op.drop_index(
        "ix_applications_follow_up",
        table_name="applications",
        postgresql_where=sa.text("next_follow_up_at IS NOT NULL"),
    )
    op.drop_table("applications")
    # ### end Alembic commands ###

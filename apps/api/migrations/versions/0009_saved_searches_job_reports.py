"""Saved searches with alerts, and user job reports.

Additive: new tables ``saved_searches`` and ``job_reports``, and the
notification kind ``saved_search``. The downgrade deletes saved-search
notifications and drops both tables (user-entered searches and reports are
lost; no catalogue data is affected).

Revision ID: 0009_saved_searches_job_reports
Revises: 0008_shared_rate_limits
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_saved_searches_job_reports"
down_revision: str | None = "0008_shared_rate_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "saved_searches",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column(
            "query",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("alerts_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("checked_through", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_saved_searches_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_saved_searches")),
        sa.UniqueConstraint("user_id", "name", name="uq_saved_searches_user_name"),
    )
    op.create_index(
        "ix_saved_searches_alerts",
        "saved_searches",
        ["user_id"],
        unique=False,
        postgresql_where=sa.text("alerts_enabled"),
    )
    op.create_table(
        "job_reports",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=16), server_default=sa.text("'open'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "reason IN ('expired', 'spam', 'inaccurate', 'duplicate', 'other')",
            name=op.f("ck_job_reports_valid_reason"),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'resolved', 'dismissed')", name=op.f("ck_job_reports_valid_status")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_job_reports_job_id_jobs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_job_reports_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_reports")),
        sa.UniqueConstraint("user_id", "job_id", name="uq_job_reports_user_job"),
    )
    op.create_index("ix_job_reports_job_status", "job_reports", ["job_id", "status"], unique=False)
    op.drop_constraint(op.f("ck_notifications_valid_kind"), "notifications", type_="check")
    op.create_check_constraint(
        op.f("ck_notifications_valid_kind"),
        "notifications",
        "kind IN ('new_match', 'job_reopened', 'job_updated', 'saved_search')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'saved_search'")
    op.drop_constraint(op.f("ck_notifications_valid_kind"), "notifications", type_="check")
    op.create_check_constraint(
        op.f("ck_notifications_valid_kind"),
        "notifications",
        "kind IN ('new_match', 'job_reopened', 'job_updated')",
    )
    op.drop_index("ix_job_reports_job_status", table_name="job_reports")
    op.drop_table("job_reports")
    op.drop_index(
        "ix_saved_searches_alerts",
        table_name="saved_searches",
        postgresql_where=sa.text("alerts_enabled"),
    )
    op.drop_table("saved_searches")
    # ### end Alembic commands ###

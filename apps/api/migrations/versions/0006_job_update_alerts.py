"""Batch 4 follow-up: update alerts for materially changed jobs (D-033).

Additive: the notification kind ``job_updated`` is allowed, ``notifications``
gains ``job_facts`` (the material facts the user was shown, captured at
delivery; NULL for existing rows) and a partial unique index allows at most one
queued or processing update alert per user and job. Existing notifications,
their transitions and all user data are untouched.

The downgrade removes ``job_updated`` notifications (with their transitions)
because the Batch 4 kind constraint cannot hold them, then drops the column
and the index. Every other notification is kept.

Revision ID: 0006_job_update_alerts
Revises: 0005_notifications_telegram
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_job_update_alerts"
down_revision: str | None = "0005_notifications_telegram"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "notifications",
        sa.Column(
            "job_facts",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
    )
    op.drop_constraint(op.f("ck_notifications_valid_kind"), "notifications", type_="check")
    op.create_check_constraint(
        op.f("ck_notifications_valid_kind"),
        "notifications",
        "kind IN ('new_match', 'job_reopened', 'job_updated')",
    )
    op.create_index(
        "uq_notifications_one_inflight_update",
        "notifications",
        ["user_id", "job_id"],
        unique=True,
        postgresql_where=sa.text(
            "kind = 'job_updated' AND status IN ('pending', 'scheduled', 'retrying', 'processing')"
        ),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_notifications_one_inflight_update",
        table_name="notifications",
        postgresql_where=sa.text(
            "kind = 'job_updated' AND status IN ('pending', 'scheduled', 'retrying', 'processing')"
        ),
    )
    op.execute("DELETE FROM notifications WHERE kind = 'job_updated'")
    op.drop_constraint(op.f("ck_notifications_valid_kind"), "notifications", type_="check")
    op.create_check_constraint(
        op.f("ck_notifications_valid_kind"),
        "notifications",
        "kind IN ('new_match', 'job_reopened')",
    )
    op.drop_column("notifications", "job_facts")

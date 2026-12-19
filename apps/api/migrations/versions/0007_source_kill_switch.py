"""Batch 6: record why and when an operator enabled or disabled a source.

Additive: ``sources`` gains ``disabled_reason`` (at most 500 characters) and
``enabled_changed_at``. Existing rows keep NULL. The downgrade drops both
columns; no other data is touched.

Revision ID: 0007_source_kill_switch
Revises: 0006_job_update_alerts
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_source_kill_switch"
down_revision: str | None = "0006_job_update_alerts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sources", sa.Column("disabled_reason", sa.Text(), nullable=True))
    op.add_column(
        "sources", sa.Column("enabled_changed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_sources_disabled_reason_length"),
        "sources",
        "disabled_reason IS NULL OR length(disabled_reason) <= 500",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_sources_disabled_reason_length"), "sources", type_="check")
    op.drop_column("sources", "enabled_changed_at")
    op.drop_column("sources", "disabled_reason")

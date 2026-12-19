"""Batch 7: shared (PostgreSQL) rate-limit counters.

Additive: new table ``rate_limit_counters`` keyed by an HMAC of scope and
client (no raw IP addresses). The downgrade drops the table; its rows are
disposable counters, so no user or catalogue data is affected.

Revision ID: 0008_shared_rate_limits
Revises: 0007_source_kill_switch
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_shared_rate_limits"
down_revision: str | None = "0007_source_kill_switch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_counters",
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("period_seconds", sa.Integer(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_count", sa.Integer(), nullable=False),
        sa.Column("previous_count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "current_count >= 0 AND previous_count >= 0",
            name=op.f("ck_rate_limit_counters_nonnegative_counts"),
        ),
        sa.CheckConstraint(
            "period_seconds > 0", name=op.f("ck_rate_limit_counters_positive_period")
        ),
        sa.PrimaryKeyConstraint("key_hash", name=op.f("pk_rate_limit_counters")),
    )
    op.create_index(
        "ix_rate_limit_counters_expires_at", "rate_limit_counters", ["expires_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_rate_limit_counters_expires_at", table_name="rate_limit_counters")
    op.drop_table("rate_limit_counters")

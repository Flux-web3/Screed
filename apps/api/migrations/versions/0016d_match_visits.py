"""When a user last looked at their matches, so new jobs can be shown first.

Adds one table and touches nothing else, so the previous release keeps working
against this schema.

Revision ID: 0016d_match_visits
Revises: 0016c_support_contacts
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016d_match_visits"
down_revision: str | None = "0016c_support_contacts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "match_visits",
        sa.Column("preference_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seen_through", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("new_after", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["preference_id"],
            ["preference_profiles.id"],
            name=op.f("fk_match_visits_preference_id_preference_profiles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_match_visits_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("preference_id", name=op.f("pk_match_visits")),
    )
    op.create_index(op.f("ix_match_visits_user_id"), "match_visits", ["user_id"])


def downgrade() -> None:
    op.drop_table("match_visits")

"""Ways to reach the people behind SCREED, edited by the owner.

Adds one table and touches nothing else, so the previous release keeps working
against this schema.

Revision ID: 0016c_support_contacts
Revises: 0016b_owner_dashboard
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016c_support_contacts"
down_revision: str | None = "0016b_owner_dashboard"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "support_contacts",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("value", sa.String(length=500), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("active", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('email', 'whatsapp', 'phone', 'telegram', 'other')",
            name=op.f("ck_support_contacts_valid_kind"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_support_contacts")),
    )


def downgrade() -> None:
    op.drop_table("support_contacts")

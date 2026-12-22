"""Telegram-first identity: website sign-in approved from the bot.

Revision ID: 0015_telegram_login
Revises: 0014_career_documents
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_telegram_login"
down_revision: str | None = "0014_career_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "telegram_login_requests",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("poll_hash", sa.String(length=64), nullable=False),
        sa.Column("confirm_word", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'consumed', 'refused')",
            name=op.f("ck_telegram_login_requests_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_telegram_login_requests_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_telegram_login_requests")),
        sa.UniqueConstraint("code_hash", name=op.f("uq_telegram_login_requests_code_hash")),
        sa.UniqueConstraint("poll_hash", name=op.f("uq_telegram_login_requests_poll_hash")),
    )
    op.create_index(
        "ix_telegram_login_requests_expires_at", "telegram_login_requests", ["expires_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_telegram_login_requests_expires_at", table_name="telegram_login_requests")
    op.drop_table("telegram_login_requests")

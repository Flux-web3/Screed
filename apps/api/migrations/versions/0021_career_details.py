"""Screening stage, archive, further contacts and the offer of an application (D-179).

Additive: the stage ``screening`` and seven kinds of history entry join the allowed ones,
``applications`` gets the empty column ``archived_at``, and there are two new tables. No row
changes.

Revision ID: 0021_career_details
Revises: 0020_advert_facts
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_career_details"
down_revision: str | None = "0020_advert_facts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUS = "ck_applications_valid_status"
STATUSES = "'started', 'applied', 'assessment', 'interview', 'offer', 'rejected', 'withdrawn'"
KIND = "ck_application_events_valid_kind"
KINDS = (
    "'created', 'status_changed', 'details_updated', 'note_updated', 'follow_up_set', "
    "'follow_up_cleared', 'interview_scheduled', 'interview_updated', 'interview_completed', "
    "'interview_cancelled', 'reminder_added', 'reminder_cancelled', 'materials_updated'"
)
NEW_KINDS = (
    "'archived', 'unarchived', 'contact_added', 'contact_updated', 'contact_removed', "
    "'offer_updated', 'offer_removed'"
)


def _allow(name: str, table: str, condition: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, condition)


def _owned() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
    ]


def _keys(table: str) -> list[sa.schema.SchemaItem]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f(f"fk_{table}_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f(f"fk_{table}_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    _allow(STATUS, "applications", f"status IN ({STATUSES}, 'screening')")
    _allow(KIND, "application_events", f"kind IN ({KINDS}, {NEW_KINDS})")
    op.add_column("applications", sa.Column("archived_at", sa.DateTime(timezone=True)))
    op.create_table(
        "application_contacts",
        *_owned(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("role", sa.String(200)),
        sa.Column("email", sa.String(320)),
        sa.Column("phone", sa.String(50)),
        sa.Column("note", sa.String(1000)),
        *_keys("application_contacts"),
    )
    op.create_index(
        "ix_application_contacts_application",
        "application_contacts",
        ["application_id", "created_at"],
    )
    op.create_index("ix_application_contacts_user", "application_contacts", ["user_id"])
    op.create_table(
        "application_offers",
        *_owned(),
        sa.Column("amount", sa.Numeric(14, 2)),
        sa.Column("currency", sa.String(3)),
        sa.Column("pay_period", sa.String(8)),
        sa.Column("benefits", sa.Text()),
        sa.Column("received_on", sa.Date()),
        sa.Column("respond_by", sa.Date()),
        sa.Column("start_on", sa.Date()),
        sa.Column("decision", sa.String(12), server_default=sa.text("'open'"), nullable=False),
        sa.Column("decided_on", sa.Date()),
        sa.Column("notes", sa.Text()),
        *_keys("application_offers"),
        sa.UniqueConstraint("application_id", name=op.f("uq_application_offers_application_id")),
        sa.CheckConstraint(
            "decision IN ('open', 'negotiating', 'accepted', 'declined', 'lapsed')",
            name=op.f("ck_application_offers_valid_decision"),
        ),
        sa.CheckConstraint(
            "pay_period IS NULL OR pay_period IN ('hour', 'day', 'week', 'month', 'year')",
            name=op.f("ck_application_offers_valid_period"),
        ),
        sa.CheckConstraint(
            "amount IS NULL OR (amount > 0 AND currency IS NOT NULL AND pay_period IS NOT NULL)",
            name=op.f("ck_application_offers_whole_amount"),
        ),
    )
    op.create_index("ix_application_offers_user", "application_offers", ["user_id"])


def downgrade() -> None:
    # Refused by the database while there are applications at "screening" or new history
    # entries: nothing is changed or lost.
    _allow(STATUS, "applications", f"status IN ({STATUSES})")
    _allow(KIND, "application_events", f"kind IN ({KINDS})")
    op.drop_table("application_offers")
    op.drop_table("application_contacts")
    op.drop_column("applications", "archived_at")

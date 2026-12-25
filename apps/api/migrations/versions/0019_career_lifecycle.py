"""Follow-up timing and drafts, interview rounds and reviews, offers, preparation notes.

Additive for the previous release: its queries keep working, and every new column is
empty or has a default. The downgrade refuses while rows exist that 0018 has no place
for.

Revision ID: 0019_career_lifecycle
Revises: 0018_capture_and_activity
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019_career_lifecycle"
down_revision: str | None = "0018_capture_and_activity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = (
    "'created', 'status_changed', 'details_updated', 'note_updated', 'follow_up_set', "
    "'follow_up_cleared', 'interview_scheduled', 'interview_updated', 'interview_completed', "
    "'interview_cancelled', 'reminder_added', 'reminder_cancelled', 'materials_updated', "
    "'archived', 'restored', "
    "'email', 'message', 'call', 'meeting', 'assessment_received', 'assessment_started', "
    "'assessment_completed', 'offer_received', 'offer_negotiated', 'offer_accepted', "
    "'offer_declined', 'note', 'assessment_scheduled', 'assessment_updated', "
    "'assessment_cancelled', 'contact_added', 'contact_updated', 'contact_removed', "
    "'vacancy_updated', 'correction'"
)
NEW_KINDS = "'follow_up_dismissed', 'follow_up_drafted', 'interview_reviewed', 'offer_updated'"
OLD_REMINDERS = "'follow_up', 'interview', 'custom'"
NEW_REMINDERS = "'preparation', 'deadline', 'offer'"
ACTIVE = "status IN ('pending', 'processing', 'retrying')"
JSON = postgresql.JSONB(astext_type=sa.Text())


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False)


def _moment(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _check(table: str, name: str, rule: str) -> None:
    """Replace a CHECK constraint."""
    op.drop_constraint(op.f(f"ck_{table}_{name}"), table, type_="check")
    op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, rule)


def _owned_by(table: str, parent: str, column: str) -> list[sa.ForeignKeyConstraint]:
    return [
        sa.ForeignKeyConstraint(
            [column],
            [f"{parent}.id"],
            name=op.f(f"fk_{table}_{column}_{parent}"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f(f"fk_{table}_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    op.add_column("applications", sa.Column("employer_reply_by", sa.Date(), nullable=True))
    op.add_column("applications", sa.Column("no_follow_up", sa.Boolean(), nullable=True))
    op.add_column("applications", sa.Column("follow_up_draft", JSON, nullable=True))

    op.add_column("application_interviews", sa.Column("round", sa.SmallInteger(), nullable=True))
    op.add_column("application_interviews", sa.Column("label", sa.String(80), nullable=True))
    op.add_column("application_interviews", sa.Column("timezone", sa.String(64), nullable=True))
    op.add_column("application_interviews", sa.Column("contact_id", sa.Uuid(), nullable=True))
    op.add_column("application_interviews", sa.Column("instructions", sa.Text(), nullable=True))
    op.add_column("application_interviews", sa.Column("review", JSON, nullable=True))
    op.create_foreign_key(
        op.f("fk_application_interviews_contact_id_application_contacts"),
        "application_interviews",
        "application_contacts",
        ["contact_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_application_interviews_contact",
        "application_interviews",
        ["contact_id"],
        postgresql_where=sa.text("contact_id IS NOT NULL"),
    )
    op.create_check_constraint(
        op.f("ck_application_interviews_valid_round"),
        "application_interviews",
        "round IS NULL OR round BETWEEN 1 AND 20",
    )

    op.create_table(
        "application_offers",
        _id(),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("received_on", sa.Date(), nullable=True),
        sa.Column("respond_by", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("pay_period", sa.String(8), nullable=True),
        sa.Column("extra_pay", sa.String(500), nullable=True),
        sa.Column("benefits", sa.Text(), nullable=True),
        sa.Column("location", sa.String(200), nullable=True),
        sa.Column("work_mode", sa.String(16), nullable=True),
        sa.Column("employment_type", sa.String(16), nullable=True),
        sa.Column("start_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        _moment("created_at"),
        _moment("updated_at"),
        sa.CheckConstraint(
            "status IN ('open', 'negotiating', 'accepted', 'declined', 'withdrawn')",
            name=op.f("ck_application_offers_valid_status"),
        ),
        sa.CheckConstraint(
            "pay_period IN ('year', 'month', 'week', 'day', 'hour')",
            name=op.f("ck_application_offers_valid_pay_period"),
        ),
        sa.CheckConstraint(
            "work_mode IN ('remote', 'hybrid', 'on_site')",
            name=op.f("ck_application_offers_valid_work_mode"),
        ),
        sa.CheckConstraint(
            "employment_type IN ('full_time', 'part_time', 'contract', 'temporary', "
            "'internship', 'freelance')",
            name=op.f("ck_application_offers_valid_employment_type"),
        ),
        sa.CheckConstraint(
            "amount IS NULL OR amount >= 0", name=op.f("ck_application_offers_non_negative_amount")
        ),
        sa.CheckConstraint(
            "amount IS NULL OR (currency IS NOT NULL AND pay_period IS NOT NULL)",
            name=op.f("ck_application_offers_amount_has_unit"),
        ),
        *_owned_by("application_offers", "applications", "application_id"),
    )
    op.create_index(
        "uq_application_offers_application", "application_offers", ["application_id"], unique=True
    )
    op.create_index("ix_application_offers_user", "application_offers", ["user_id", "respond_by"])

    op.add_column(
        "prep_tasks",
        sa.Column("priority", sa.String(8), server_default=sa.text("'normal'"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_prep_tasks_valid_priority"), "prep_tasks", "priority IN ('high', 'normal', 'low')"
    )
    op.create_table(
        "prep_notes",
        _id(),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("text", sa.String(2000), nullable=False),
        sa.Column("source_name", sa.String(200), nullable=True),
        sa.Column("source_url", sa.String(2048), nullable=True),
        sa.Column("found_on", sa.Date(), nullable=True),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("evidence", JSON, server_default=sa.text("'[]'"), nullable=False),
        _moment("created_at"),
        _moment("updated_at"),
        sa.CheckConstraint(
            "kind IN ('research', 'talking_point', 'ask')", name=op.f("ck_prep_notes_valid_kind")
        ),
        sa.CheckConstraint("source IN ('rules', 'user')", name=op.f("ck_prep_notes_valid_source")),
        sa.CheckConstraint(
            "kind <> 'research' OR (found_on IS NOT NULL AND "
            "(source_url IS NOT NULL OR source_name IS NOT NULL))",
            name=op.f("ck_prep_notes_research_has_source"),
        ),
        *_owned_by("prep_notes", "prep_plans", "plan_id"),
    )
    op.create_index("ix_prep_notes_plan", "prep_notes", ["plan_id", "kind", "created_at"])
    op.create_index("ix_prep_notes_user", "prep_notes", ["user_id"])

    op.add_column("application_reminders", _moment("retried_at", nullable=True))
    _check("application_reminders", "valid_kind", f"kind IN ({OLD_REMINDERS}, {NEW_REMINDERS})")
    _check(
        "application_reminders",
        "interview_link",
        "(kind IN ('interview', 'preparation')) = (interview_id IS NOT NULL)",
    )
    op.create_index(
        "uq_application_reminders_preparation",
        "application_reminders",
        ["interview_id"],
        unique=True,
        postgresql_where=sa.text(f"kind = 'preparation' AND {ACTIVE}"),
    )
    op.create_index(
        "uq_application_reminders_date",
        "application_reminders",
        ["application_id", "kind"],
        unique=True,
        postgresql_where=sa.text(f"kind IN ('deadline', 'offer') AND {ACTIVE}"),
    )
    _check("application_events", "valid_kind", f"kind IN ({OLD_KINDS}, {NEW_KINDS})")


def downgrade() -> None:
    blocked = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT (SELECT count(*) FROM applications WHERE employer_reply_by IS NOT NULL "
                "        OR no_follow_up IS NOT NULL OR follow_up_draft IS NOT NULL) "
                "     + (SELECT count(*) FROM application_interviews WHERE round IS NOT NULL "
                "        OR label IS NOT NULL OR timezone IS NOT NULL OR contact_id IS NOT NULL "
                "        OR instructions IS NOT NULL OR review IS NOT NULL) "
                "     + (SELECT count(*) FROM application_offers) "
                "     + (SELECT count(*) FROM prep_notes) "
                f"    + (SELECT count(*) FROM application_events WHERE kind IN ({NEW_KINDS}))"
            )
        )
        .scalar()
    )
    if blocked:
        raise RuntimeError(
            f"{blocked} record(s) are follow-up details, interview rounds, offers or preparation "
            "notes that 0018 cannot hold. Fix forward, or export them first."
        )
    _check("application_events", "valid_kind", f"kind IN ({OLD_KINDS})")
    op.drop_index("uq_application_reminders_date", table_name="application_reminders")
    op.drop_index("uq_application_reminders_preparation", table_name="application_reminders")
    # SCREED makes these reminders itself from the dates, and would again.
    op.execute(f"DELETE FROM application_reminders WHERE kind IN ({NEW_REMINDERS})")
    _check(
        "application_reminders",
        "interview_link",
        "(kind = 'interview') = (interview_id IS NOT NULL)",
    )
    _check("application_reminders", "valid_kind", f"kind IN ({OLD_REMINDERS})")
    op.drop_column("application_reminders", "retried_at")
    op.drop_table("prep_notes")
    op.drop_constraint(op.f("ck_prep_tasks_valid_priority"), "prep_tasks", type_="check")
    op.drop_column("prep_tasks", "priority")
    op.drop_table("application_offers")
    op.drop_index("ix_application_interviews_contact", table_name="application_interviews")
    op.drop_constraint(
        op.f("ck_application_interviews_valid_round"), "application_interviews", type_="check"
    )
    for name in ("review", "instructions", "contact_id", "timezone", "label", "round"):
        op.drop_column("application_interviews", name)
    for name in ("follow_up_draft", "no_follow_up", "employer_reply_by"):
        op.drop_column("applications", name)

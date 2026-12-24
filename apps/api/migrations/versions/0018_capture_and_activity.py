"""Contacts, logged activity, corrections and vacancies captured outside SCREED.

Additive for the previous release: its queries keep working. The single contact of
an application moves to ``application_contacts``; the old columns are left as they
are, unread, so a rollback of the code still shows them. The downgrade refuses
while rows exist that 0017 has no place for.

Revision ID: 0018_capture_and_activity
Revises: 0017_application_stages
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018_capture_and_activity"
down_revision: str | None = "0017_application_stages"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = (
    "'created', 'status_changed', 'details_updated', 'note_updated', 'follow_up_set', "
    "'follow_up_cleared', 'interview_scheduled', 'interview_updated', 'interview_completed', "
    "'interview_cancelled', 'reminder_added', 'reminder_cancelled', 'materials_updated', "
    "'archived', 'restored'"
)
NEW_KINDS = (
    "'email', 'message', 'call', 'meeting', 'assessment_received', 'assessment_started', "
    "'assessment_completed', 'offer_received', 'offer_negotiated', 'offer_accepted', "
    "'offer_declined', 'note', 'assessment_scheduled', 'assessment_updated', "
    "'assessment_cancelled', 'contact_added', 'contact_updated', 'contact_removed', "
    "'vacancy_updated', 'correction'"
)
JSON = postgresql.JSONB(astext_type=sa.Text())


def _id() -> sa.Column:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False)


def _moment(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.add_column("applications", sa.Column("deadline_on", sa.Date(), nullable=True))
    op.create_index(
        "ix_applications_deadline",
        "applications",
        ["user_id", "deadline_on"],
        postgresql_where=sa.text("deadline_on IS NOT NULL"),
    )

    op.create_table(
        "application_contacts",
        _id(),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("name", sa.String(200), nullable=True),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("phone", sa.String(50), nullable=True),
        sa.Column("note", sa.String(500), nullable=True),
        _moment("created_at"),
        _moment("updated_at"),
        sa.CheckConstraint(
            "role IN ('recruiter', 'hiring_manager', 'interviewer', 'referrer', 'other')",
            name=op.f("ck_application_contacts_valid_role"),
        ),
        sa.CheckConstraint(
            "name IS NOT NULL OR email IS NOT NULL OR phone IS NOT NULL",
            name=op.f("ck_application_contacts_reachable"),
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_application_contacts_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_application_contacts_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_application_contacts")),
    )
    op.create_index(
        "ix_application_contacts_application",
        "application_contacts",
        ["application_id", "created_at"],
    )
    op.create_index("ix_application_contacts_user", "application_contacts", ["user_id"])
    # The marker lets the downgrade tell moved rows from ones a user wrote.
    op.execute(
        "INSERT INTO application_contacts "
        "(application_id, user_id, role, name, email, phone, note, created_at, updated_at) "
        "SELECT id, user_id, 'other', contact_name, contact_email, contact_phone, "
        "'Moved from the application', updated_at, updated_at FROM applications "
        "WHERE contact_name IS NOT NULL OR contact_email IS NOT NULL OR contact_phone IS NOT NULL"
    )
    op.execute(
        "INSERT INTO application_contacts "
        "(application_id, user_id, role, name, note, created_at, updated_at) "
        "SELECT id, user_id, 'recruiter', recruiter_name, 'Moved from the application', "
        "updated_at, updated_at FROM applications WHERE recruiter_name IS NOT NULL"
    )

    op.create_table(
        "captured_vacancies",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=True),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("source_url", sa.String(2048), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("work_mode", sa.String(16), nullable=True),
        sa.Column("employment_type", sa.String(16), nullable=True),
        sa.Column("salary_text", sa.String(200), nullable=True),
        sa.Column("salary_min", sa.Numeric(14, 2), nullable=True),
        sa.Column("salary_max", sa.Numeric(14, 2), nullable=True),
        sa.Column("salary_currency", sa.String(3), nullable=True),
        sa.Column("salary_period", sa.String(8), nullable=True),
        sa.Column("responsibilities", JSON, nullable=False),
        sa.Column("requirements", JSON, nullable=False),
        sa.Column("preferred", JSON, nullable=False),
        sa.Column("skills", JSON, nullable=False),
        sa.Column("proposals", JSON, nullable=False),
        sa.Column("provenance", JSON, nullable=False),
        sa.Column("extractor_version", sa.String(32), nullable=True),
        sa.Column("via", sa.String(16), server_default=sa.text("'web'"), nullable=False),
        _moment("created_at"),
        _moment("confirmed_at", nullable=True),
        _moment("updated_at"),
        sa.CheckConstraint(
            "method IN ('url', 'text', 'file', 'image', 'manual')",
            name=op.f("ck_captured_vacancies_valid_method"),
        ),
        sa.CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name=op.f("ck_captured_vacancies_salary_range"),
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["applications.id"],
            name=op.f("fk_captured_vacancies_application_id_applications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_captured_vacancies_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_captured_vacancies")),
    )
    op.create_index(
        "uq_captured_vacancies_application",
        "captured_vacancies",
        ["application_id"],
        unique=True,
        postgresql_where=sa.text("application_id IS NOT NULL"),
    )
    op.create_index("ix_captured_vacancies_user", "captured_vacancies", ["user_id", "created_at"])
    op.create_index(
        "ix_captured_vacancies_drafts",
        "captured_vacancies",
        ["created_at"],
        postgresql_where=sa.text("application_id IS NULL"),
    )

    op.add_column("application_events", sa.Column("corrects_id", sa.Uuid(), nullable=True))
    op.add_column("application_events", sa.Column("contact_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_application_events_corrects_id_application_events"),
        "application_events",
        "application_events",
        ["corrects_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        op.f("fk_application_events_contact_id_application_contacts"),
        "application_events",
        "application_contacts",
        ["contact_id"],
        ["id"],
        ondelete="SET NULL",
    )
    for column, extra in (("corrects", ["seq"]), ("contact", [])):
        op.create_index(
            f"ix_application_events_{column}",
            "application_events",
            [f"{column}_id", *extra],
            postgresql_where=sa.text(f"{column}_id IS NOT NULL"),
        )
    op.drop_constraint(
        op.f("ck_application_events_valid_kind"), "application_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_application_events_valid_kind"),
        "application_events",
        f"kind IN ({OLD_KINDS}, {NEW_KINDS})",
    )
    op.create_check_constraint(
        op.f("ck_application_events_correction_link"),
        "application_events",
        "(kind = 'correction') = (corrects_id IS NOT NULL)",
    )


def downgrade() -> None:
    blocked = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT (SELECT count(*) FROM applications WHERE deadline_on IS NOT NULL) "
                "     + (SELECT count(*) FROM captured_vacancies WHERE application_id IS NOT NULL) "
                "     + (SELECT count(*) FROM application_contacts "
                "        WHERE note IS DISTINCT FROM 'Moved from the application' "
                "        OR updated_at <> created_at) "
                f"    + (SELECT count(*) FROM application_events WHERE kind IN ({NEW_KINDS}))"
            )
        )
        .scalar()
    )
    if blocked:
        raise RuntimeError(
            f"{blocked} record(s) are contacts, logged activity, corrections, deadlines or "
            "captured vacancies that 0017 cannot hold. Fix forward, or export them first."
        )
    op.drop_constraint(
        op.f("ck_application_events_correction_link"), "application_events", type_="check"
    )
    op.drop_constraint(
        op.f("ck_application_events_valid_kind"), "application_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_application_events_valid_kind"), "application_events", f"kind IN ({OLD_KINDS})"
    )
    for name in ("contact", "corrects"):
        op.drop_index(f"ix_application_events_{name}", table_name="application_events")
    op.drop_column("application_events", "contact_id")
    op.drop_column("application_events", "corrects_id")
    op.drop_table("captured_vacancies")
    op.drop_table("application_contacts")
    op.drop_index("ix_applications_deadline", table_name="applications")
    op.drop_column("applications", "deadline_on")

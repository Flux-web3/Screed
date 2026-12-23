"""Application stages before applying, submission details, archive, repeat attempts.

Additive: every existing row stays valid and the previous release keeps working
against this schema until a user creates a row it does not know (an application
that is not sent yet). The downgrade refuses while such rows exist instead of
deleting or rewriting a user's history.

Revision ID: 0017_application_stages
Revises: 0016_remote_eligibility
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_application_stages"
down_revision: str | None = "0016_remote_eligibility"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = "'applied', 'assessment', 'interview', 'offer', 'rejected', 'withdrawn'"
OLD_KINDS = (
    "'created', 'status_changed', 'details_updated', 'note_updated', 'follow_up_set', "
    "'follow_up_cleared', 'interview_scheduled', 'interview_updated', 'interview_completed', "
    "'interview_cancelled', 'reminder_added', 'reminder_cancelled', 'materials_updated'"
)
CHANNELS = "'company_site', 'job_board', 'email', 'recruiter', 'referral', 'in_person', 'other'"


def _replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, condition)


def upgrade() -> None:
    op.add_column("applications", sa.Column("submission_channel", sa.String(16), nullable=True))
    op.add_column(
        "applications", sa.Column("confirmation_reference", sa.String(200), nullable=True)
    )
    op.add_column(
        "applications", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.alter_column("applications", "applied_on", existing_type=sa.Date(), nullable=True)
    _replace_check(
        "applications",
        "ck_applications_valid_status",
        f"status IN ('interested', 'preparing', {OLD_STATUSES})",
    )
    op.create_check_constraint(
        op.f("ck_applications_sent_has_date"),
        "applications",
        "applied_on IS NOT NULL OR status IN ('interested', 'preparing', 'rejected', 'withdrawn')",
    )
    op.create_check_constraint(
        op.f("ck_applications_valid_channel"),
        "applications",
        f"submission_channel IS NULL OR submission_channel IN ({CHANNELS})",
    )
    op.create_index(
        "uq_applications_user_open_job",
        "applications",
        ["user_id", "job_id"],
        unique=True,
        postgresql_where=sa.text(
            "job_id IS NOT NULL AND archived_at IS NULL AND status NOT IN ('rejected', 'withdrawn')"
        ),
    )
    op.drop_index("uq_applications_user_job", table_name="applications")

    op.add_column(
        "application_events", sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("application_events", sa.Column("note", sa.String(500), nullable=True))
    _replace_check(
        "application_events",
        "ck_application_events_valid_kind",
        f"kind IN ({OLD_KINDS}, 'archived', 'restored')",
    )


def downgrade() -> None:
    blocked = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT (SELECT count(*) FROM applications WHERE applied_on IS NULL "
                "        OR status IN ('interested', 'preparing') OR archived_at IS NOT NULL "
                "        OR submission_channel IS NOT NULL OR confirmation_reference IS NOT NULL) "
                "     + (SELECT count(*) FROM (SELECT 1 FROM applications WHERE job_id IS NOT NULL "
                "        GROUP BY user_id, job_id HAVING count(*) > 1) repeated) "
                "     + (SELECT count(*) FROM application_events WHERE occurred_at IS NOT NULL "
                "        OR note IS NOT NULL OR kind IN ('archived', 'restored'))"
            )
        )
        .scalar()
    )
    if blocked:
        raise RuntimeError(
            f"{blocked} application record(s) use stages, dates, notes or repeat attempts that "
            "0016 cannot hold. Fix forward, or export and convert them first."
        )
    _replace_check(
        "application_events", "ck_application_events_valid_kind", f"kind IN ({OLD_KINDS})"
    )
    op.drop_column("application_events", "note")
    op.drop_column("application_events", "occurred_at")
    op.create_index(
        "uq_applications_user_job",
        "applications",
        ["user_id", "job_id"],
        unique=True,
        postgresql_where=sa.text("job_id IS NOT NULL"),
    )
    op.drop_index("uq_applications_user_open_job", table_name="applications")
    op.drop_constraint(op.f("ck_applications_valid_channel"), "applications", type_="check")
    op.drop_constraint(op.f("ck_applications_sent_has_date"), "applications", type_="check")
    _replace_check("applications", "ck_applications_valid_status", f"status IN ({OLD_STATUSES})")
    op.alter_column("applications", "applied_on", existing_type=sa.Date(), nullable=False)
    for name in ("archived_at", "confirmation_reference", "submission_channel"):
        op.drop_column("applications", name)

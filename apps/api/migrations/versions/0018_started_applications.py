"""An application the user has opened but not confirmed, and when they last looked.

The status ``started`` joins the allowed ones, and ``users`` gets two empty columns for the
morning and evening reminder. No row changes, and the previous release keeps working.

Revision ID: 0018_started_applications
Revises: 0017_job_freshness
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_started_applications"
down_revision: str | None = "0017_job_freshness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAME = "ck_applications_valid_status"
BEFORE = "'applied', 'assessment', 'interview', 'offer', 'rejected', 'withdrawn'"
COLUMNS = ("applications_reviewed_at", "applications_reminded_at")


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), "applications", type_="check")
    op.create_check_constraint(op.f(NAME), "applications", f"status IN ('started', {BEFORE})")
    for name in COLUMNS:
        op.add_column("users", sa.Column(name, sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Refused by the database while such applications exist: nothing is changed or lost.
    op.drop_constraint(op.f(NAME), "applications", type_="check")
    op.create_check_constraint(op.f(NAME), "applications", f"status IN ({BEFORE})")
    for name in reversed(COLUMNS):
        op.drop_column("users", name)

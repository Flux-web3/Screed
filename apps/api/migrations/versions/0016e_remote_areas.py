"""Regions whose remote jobs a user can take, beside the countries of a profile.

Adds one column with a default and touches nothing else, so the previous release
keeps working against this schema. It is a column and not a key inside ``criteria``
because older code refuses keys it does not know.

Revision ID: 0016e_remote_areas
Revises: 0016d_match_visits
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016e_remote_areas"
down_revision: str | None = "0016d_match_visits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "preference_profiles",
        sa.Column(
            "remote_areas", postgresql.JSONB(), server_default=sa.text("'[]'"), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("preference_profiles", "remote_areas")

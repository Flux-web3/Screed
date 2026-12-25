"""Find the copies of hidden and viewed jobs through an index.

Adds one index and touches nothing else, so the previous release keeps working against
this schema. The expression is the one in ``screed_api.catalogue.hidden``; a change there
needs a new index.

Revision ID: 0016g_copy_index
Revises: 0016f_viewed_jobs
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0016g_copy_index"
down_revision: str | None = "0016f_viewed_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ASCII = "lower(regexp_replace(normalize(title, NFKD), '[^ -~]', '', 'g'))"
_WORDS = f"regexp_replace({_ASCII}, '[^a-z0-9]+', ' ', 'g')"
_KEPT = rf"regexp_replace({_WORDS}, '\m(remote|hybrid|onsite|f|m|d|x|w|h)\M', '', 'g')"
TITLE_KEY = f"coalesce(nullif(btrim(regexp_replace({_KEPT}, ' +', ' ', 'g')), ''), lower(title))"


def upgrade() -> None:
    op.execute(f"CREATE INDEX ix_jobs_company_title_key ON jobs (company_id, ({TITLE_KEY}))")


def downgrade() -> None:
    op.drop_index("ix_jobs_company_title_key", table_name="jobs")

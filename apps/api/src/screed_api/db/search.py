"""PostgreSQL-only search objects created by migration 0003.

``jobs.search_vector`` (a generated, weighted ``tsvector``) and the trigram
index on ``jobs.location_text`` cannot be expressed portably, so they are not
mapped on the ORM model (SQLite unit tests build the schema from the models).
Queries reference them through these expressions, and the Alembic environment
excludes them from autogenerate comparison by name. So is the index over the title key
(migration 0016g, used by ``catalogue.hidden``).
"""

from sqlalchemy import literal_column
from sqlalchemy.dialects.postgresql import TSVECTOR

SEARCH_CONFIG = "english"
JOBS_SEARCH_VECTOR = literal_column("jobs.search_vector", TSVECTOR)

MIGRATION_ONLY_COLUMNS = frozenset({("jobs", "search_vector")})
MIGRATION_ONLY_INDEXES = frozenset(
    {"ix_jobs_search_vector", "ix_jobs_location_text_trgm", "ix_jobs_company_title_key"}
)


def include_object(obj, name, type_, reflected, compare_to):  # noqa: ANN001 - Alembic hook
    """Alembic ``include_object`` hook that ignores migration-only search objects."""
    if type_ == "column" and reflected and (obj.table.name, name) in MIGRATION_ONLY_COLUMNS:
        return False
    if type_ == "index" and name in MIGRATION_ONLY_INDEXES:
        return False
    return True

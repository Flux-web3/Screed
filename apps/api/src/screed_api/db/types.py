"""Portable column types.

PostgreSQL is the runtime database, so JSON documents are stored as JSONB.
SQLite (used only by isolated ORM unit tests) falls back to generic JSON.
"""

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB

JSONDocument = JSON().with_variant(JSONB(), "postgresql")
#: The same for an optional document: ``None`` is stored as NULL, not as JSON ``null``.
OptionalJSONDocument = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")

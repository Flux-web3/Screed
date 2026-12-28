"""Level 3 of the role rule (``roles``) as SQL, one rule for searching and for matching."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Integer, and_, cast, func, literal, or_
from sqlalchemy.dialects.postgresql import REGCONFIG

from screed_api.db.search import JOBS_SEARCH_VECTOR, SEARCH_CONFIG
from screed_api.intelligence import roles


def describes(role: str) -> Any:
    """SQL condition on ``Job``: the advert names enough different duties of this role.
    The index finds the adverts with any of them, and only those are counted."""
    found = [
        JOBS_SEARCH_VECTOR.op("@@")(
            func.phraseto_tsquery(cast(literal(SEARCH_CONFIG), REGCONFIG), duty)
        )
        for duty in roles.DUTIES[role]
    ]
    counted: Any = cast(found[0], Integer)
    for each in found[1:]:
        counted = counted + cast(each, Integer)
    return and_(or_(*found), counted >= roles.DUTIES_NEEDED)

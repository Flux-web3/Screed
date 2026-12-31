"""One page of a user's marked jobs, for the three lists of marks.

Each list is served from what was stored with the mark, so it still names jobs the
catalogue no longer has. The marks are independent: a list of one says of every job
which of the others it carries.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from screed_api.api.search import InvalidCursor, decode_cursor, encode_cursor
from screed_api.catalogue.hidden import HIDDEN
from screed_api.catalogue.not_interested import NOT_INTERESTED
from screed_api.catalogue.viewed import viewed_ids
from screed_api.models import Job


def page_of_marks(
    db: Session,
    model: Any,
    at: str,
    user_id: UUID,
    *,
    limit: int,
    cursor: str | None,
) -> dict[str, Any]:
    """The fields of a page of ``model``, newest first by its column ``at``."""
    sort = at.removesuffix("_at")
    when, mine = getattr(model, at), model.user_id == user_id
    statement = (
        select(model, Job.id.is_not(None).label("available"))
        .outerjoin(Job, Job.id == model.job_id)
        .where(mine)
    )
    if cursor:
        try:
            payload = decode_cursor(cursor, sort)  # type: ignore[arg-type]
            after = (datetime.fromisoformat(payload["t"]), UUID(payload["i"]))
        except (InvalidCursor, KeyError, TypeError, ValueError):
            raise HTTPException(422, "Invalid cursor") from None
        statement = statement.where(tuple_(when, model.id) < after)
    rows = list(db.execute(statement.order_by(when.desc(), model.id.desc()).limit(limit + 1)))
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1][0]
        next_cursor = encode_cursor(
            {"s": sort, "t": getattr(last, at).isoformat(), "i": str(last.id)}
        )
    ids = [mark.job_id for mark, _ in rows]
    marks = {
        "viewed": viewed_ids(db, user_id, ids),
        "hidden": HIDDEN.among(db, user_id, ids),
        "not_interested": NOT_INTERESTED.among(db, user_id, ids),
    }
    return {
        "items": [
            {
                "job_id": mark.job_id,
                "title": mark.title,
                "company_name": mark.company_name,
                "location_text": mark.location_text,
                at: getattr(mark, at),
                "available": available,
                **{name: mark.job_id in ids_ for name, ids_ in marks.items()},
            }
            for mark, available in rows
        ],
        "next_cursor": next_cursor,
        "limit": limit,
        "total": db.scalar(select(func.count()).select_from(model).where(mine)) or 0,
    }

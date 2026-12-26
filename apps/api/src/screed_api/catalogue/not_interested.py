"""Jobs a user is not interested in.

Such a job stays in every list, with the label "Not interested", and keeps its match score.
The user only gets no more alerts about it or its copies (``catalogue.marks``). Taking the
mark back makes it eligible again, for what happens from then on.

This module also holds the rule for which marks stop alerts: hidden and not interested do,
viewed does not (owner decision, D-164).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ColumnElement, and_

from screed_api.catalogue.hidden import HIDDEN
from screed_api.catalogue.marks import CopyMark
from screed_api.models import NotInterestedJob

NOT_INTERESTED = CopyMark(NotInterestedJob, "not_interested_at")

#: The marks that stop alerts, with the reason a queued alert is cancelled for.
SILENCING = ((HIDDEN, "job_hidden"), (NOT_INTERESTED, "job_not_interested"))

#: ``(user_id, job_id)`` for every job the users ``:user_ids`` want no alerts about.
SILENCED_JOBS = " UNION ALL ".join(mark.jobs for mark, _ in SILENCING)


def wants_alerts(user_id: UUID) -> ColumnElement[bool]:
    """SQL condition on ``Job``: no mark of this user stops alerts about it."""
    return and_(*(mark.absent(user_id) for mark, _ in SILENCING))

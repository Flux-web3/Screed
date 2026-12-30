"""Jobs a user is not interested in.

The answer to a recommendation: "do not suggest this one". SCREED no longer puts the job or
its copies (``catalogue.marks``) forward: not on Home, not under "New since your last visit",
not in the bot's recommendations, and in no alert. It stays in the search and among the
matches, with the label "Not interested" and its score, because the user did not remove it:
that is what hiding does. Taking the mark back makes it eligible again from then on.

This module also holds the rule for which marks stop alerts: hidden and not interested do,
viewed does not (D-164, D-178).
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


#: SQL condition on ``Job``: this user has not marked it, nor a copy of it.
not_unwanted = NOT_INTERESTED.absent


def wants_alerts(user_id: UUID) -> ColumnElement[bool]:
    """SQL condition on ``Job``: no mark of this user stops alerts about it."""
    return and_(*(mark.absent(user_id) for mark, _ in SILENCING))

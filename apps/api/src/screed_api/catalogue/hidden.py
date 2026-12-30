"""Jobs a user hid.

A hidden job leaves the user's search results, matches, counts, bot answers and alerts,
and its copies leave with it (``catalogue.marks``). Saved jobs, applications and the job's
own page are never filtered.

It is the only way a user removes a job, and it is undone with "Show again". Having opened
a job (``catalogue.viewed``) and "Not interested" (``catalogue.not_interested``) are marks
of their own.

A hidden job stays on the page "Hidden jobs" until its user shows it again (D-166). Nothing
expires: a job that is kept out of someone's lists must always be on a list where they can
find it and bring it back.
"""

from __future__ import annotations

from screed_api.catalogue.marks import CopyMark
from screed_api.models import HiddenJob

HIDDEN = CopyMark(HiddenJob, "hidden_at")

#: ``(user_id, job_id, mark_id)`` for every job the users ``:user_ids`` hid.
HIDDEN_JOBS = HIDDEN.jobs

#: SQL condition on ``Job``: this user has not hidden it, nor a copy of it.
not_hidden = HIDDEN.absent

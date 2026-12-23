"""What delivery does with an outcome, shared by job alerts and reminders.

Telegram offers no idempotency key for sending a message, so exactly-once
delivery is not possible. Every send therefore ends in one of three ways:

* **confirmed success**: Telegram returned a message id;
* **confirmed failure**: the message certainly did not go out (never connected,
  or Telegram refused it), so sending it again is safe;
* **unknown** (``UNKNOWN_OUTCOME``): Telegram may have accepted it, but the answer
  was lost, or the worker stopped before the outcome was saved.

``SENDING`` is committed on a claimed row right before the request leaves. When a
lease runs out, a row that is only ``claimed`` was never sent, and one that is
``SENDING`` has an unknown outcome. Only the handling of an unknown outcome
differs: see ``notifications.delivery`` and ``applications.reminders``.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from typing import Any, TypeVar

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

T = TypeVar("T")

#: ``status_reason`` of a claimed row whose message is being sent.
SENDING = "sending"
#: Seconds between attempts to save an outcome: about half a minute, enough for a
#: database restart, and well inside the default lease (300 s).
PERSIST_DELAYS = (0.5, 1.0, 2.0, 4.0, 8.0, 15.0)
#: After this many unknown outcomes in a row Telegram itself is in trouble. The run
#: stops and hands the rest back, so that an outage costs a few messages, not all.
MAX_UNKNOWN_IN_A_ROW = 3


def persist(
    session_factory: Callable[[], Session],
    work: Callable[[Session], T],
    result: Any,
    sleep: Callable[[float], None],
) -> T:
    """Run ``work`` in its own transaction, and again while the database fails.

    This repeats the *saving* of what happened, never the message. ``result`` holds
    the run's counters; a failed attempt leaves them as they were. ``work`` must be
    safe to repeat, because a commit whose answer was lost may have been stored.
    """
    for delay in (*PERSIST_DELAYS, None):
        before = copy.deepcopy(result.__dict__)
        try:
            with session_factory() as session:
                value = work(session)
                session.commit()
            return value
        except SQLAlchemyError as error:
            result.__dict__.update(before)
            if delay is None:
                raise
            logger.warning(
                "delivery state not saved, trying again", extra={"error": type(error).__name__}
            )
            sleep(delay)
    raise AssertionError("unreachable")

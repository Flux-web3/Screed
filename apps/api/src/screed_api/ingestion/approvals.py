"""Owner approvals for live sources — the code half of the authorization gate.

A live source is runnable only when its key is listed here *and* an operator
has enabled it (``sources.is_enabled``, registered ``false``). Adding a key is
a reviewed change that must cite the owner's written approval and the source
review in ``docs/SOURCES.md``. Keys not listed here stay ``pending_review``;
keys in :data:`REJECTED_SOURCES` are recorded as ``rejected``.

``jobicy`` (all regions): published terms permit commercial use, storage and
redistribution with a linked credit and apply links to Jobicy (reviewed again
2026-12-22, docs/SOURCES.md). The owner's merge of the change adding it is the
approval. Greenhouse, Lever and Adzuna stay unapproved: none has permission.

``himalayas``, ``jobsly``, ``platsbanken``, ``remoteok``: published terms permit
showing the jobs with a linked credit (reviewed 2026-12-24, docs/SOURCES.md).
Merging them starts nothing: each stays off until an operator enables it.

``realworkfromanywhere``, ``remotefirstjobs``, ``usajobs``, ``web3career``: published
terms permit it (reviewed 2026-12-24). The last two also need a free key.
They stay off in the same way. ``myjobmag-*`` and ``hotnigerianjobs`` stay pending:
neither publisher has said that a job board may store and show its jobs.
``weworkremotely`` stays pending: whether its feed page covers job boards is
unconfirmed. An employer's own board (Ashby, Breezy, Greenhouse, Lever, Personio,
Pinpoint, Recruitee, SmartRecruiters, Teamtailor) needs that employer's agreement,
recorded in :data:`EMPLOYER_AUTHORIZATIONS`; none is held.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime

from screed_api.config import EmployerBoard
from screed_api.ingestion.contracts import AuthorizationStatus

#: Source keys approved by the owner, e.g. ``"greenhouse-examplecorp"``.
APPROVED_SOURCES: frozenset[str] = frozenset(
    {
        "himalayas",
        "jobicy",
        "jobsly",
        "platsbanken",
        "realworkfromanywhere",
        "remotefirstjobs",
        "remoteok",
        "usajobs",
        "web3career",
    }
)


@dataclass(frozen=True)
class EmployerAuthorization:
    """One employer's written agreement that SCREED may import its job board.

    It records where the agreement is kept, never the message or a person's name:
    this repository is public.
    """

    #: Recruiting system: a provider family such as ``"pinpoint"`` or ``"greenhouse"``.
    family: str
    board: EmployerBoard
    given_on: date
    #: Where the owner keeps the message, e.g. "Owner's mailbox, 2027-01-05".
    evidence: str
    #: The last day the agreement holds; ``None``: until the employer withdraws it.
    expires_on: date | None = None

    @property
    def source_key(self) -> str:
        return f"{self.family}-{self.board.token}"


#: Employers that agreed. An entry both configures the board and approves it, so
#: an operator can then switch it on. After ``expires_on`` the board no longer runs.
EMPLOYER_AUTHORIZATIONS: tuple[EmployerAuthorization, ...] = ()


def employer_boards(family: str, configured: list[EmployerBoard]) -> list[EmployerBoard]:
    """The family's boards: those with an agreement, then others from the settings."""
    boards = {a.board.token: a.board for a in EMPLOYER_AUTHORIZATIONS if a.family == family}
    for board in configured:
        boards.setdefault(board.token, board)
    return list(boards.values())


#: Source keys the owner has decided must not be ingested.
REJECTED_SOURCES: frozenset[str] = frozenset()


def authorization_for(
    source_key: str,
    *,
    approved: frozenset[str] | None = None,
    rejected: frozenset[str] | None = None,
    today: date | None = None,
) -> AuthorizationStatus:
    approved = APPROVED_SOURCES if approved is None else approved
    rejected = REJECTED_SOURCES if rejected is None else rejected
    if source_key in rejected:
        return AuthorizationStatus.REJECTED
    if source_key in approved:
        return AuthorizationStatus.APPROVED
    today = today or datetime.now(UTC).date()
    for agreement in EMPLOYER_AUTHORIZATIONS:
        if (
            agreement.source_key == source_key
            and agreement.given_on <= today
            and (agreement.expires_on is None or today <= agreement.expires_on)
        ):
            return AuthorizationStatus.APPROVED
    return AuthorizationStatus.PENDING_REVIEW

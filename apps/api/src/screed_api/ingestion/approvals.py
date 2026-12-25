"""Owner approvals for live sources — the code half of the authorization gate.

A live source is runnable only when its key is listed here *and* an operator
has enabled it (``sources.is_enabled``, registered ``false``). Adding a key is
a reviewed change that must cite the owner's written approval and the source
review in ``docs/SOURCES.md``. Keys not listed here stay ``pending_review``;
keys in :data:`REJECTED_SOURCES` are recorded as ``rejected``.

``jobicy`` (all regions): published terms permit commercial use, storage and
redistribution with a linked credit and apply links to Jobicy (reviewed again
2026-12-22, docs/SOURCES.md). The owner's merge of the change adding it is the
approval.

``himalayas``, ``jobsly``, ``platsbanken``, ``realworkfromanywhere``,
``remotefirstjobs``, ``usajobs``, ``web3career``: published terms permit showing
the jobs with a linked credit (reviewed 2026-12-24, docs/SOURCES.md). The last two
also need a free key. ``nycjobs`` and ``teachingvacancies`` are published for anyone to
reuse. So is ``pythonorg``, but it is **not approved** because of its data: 3 of the 20
jobs in its feed led to missing pages (2026-12-24), and it gives no dates. Its connector
stays, and the switch refuses it like every unapproved source. Merging a key starts nothing: each source stays off until an
operator enables it. Greenhouse, Lever, the other employer feeds and Adzuna stay
unapproved: no employer's or licensor's permission is held. ``weworkremotely`` is
built but cannot run: its feed page allows use with credit, its API terms forbid
storing the data, and the publisher has to say which one applies.

:data:`OPEN_PERMISSIONS` holds sources that are built and tested, but whose
publisher has not clearly allowed SCREED's use. They stay ``pending_review``: a
public endpoint is not permission. The owner may still run one: an operator then
enables it with an explicit acknowledgement, and every operator view keeps
showing the question. Never list a source here whose terms forbid the use.

:data:`WITHHELD_SOURCES` names sources the owner has decided not to run for now, with the
reason. No acknowledgement starts one.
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
        "nycjobs",
        "platsbanken",
        "realworkfromanywhere",
        "remotefirstjobs",
        "teachingvacancies",
        "usajobs",
        "web3career",
    }
)

#: Source key -> what the publisher still has to confirm.
OPEN_PERMISSIONS: dict[str, str] = {
    **{
        f"myjobmag-{site}": (
            "The feeds page offers the feed, but the terms only mention passing on job alerts."
        )
        for site in ("gh", "ke", "ng", "za")
    },
    "hotnigerianjobs": "The site publishes an RSS feed and no terms of use.",
    **dict.fromkeys(
        (
            "euraxess",
            "getonboard",
            "golangprojects",
            "jobweb-gh",
            "jobweb-ke",
            "naturecareers",
            "nhsjobs",
            "sciencecareers",
            "ugandanjobline",
            "vacancymail",
            "vuejobs",
            "wordpressjobs",
            "workingnomads",
        ),
        "The feed is public, but nothing found says that a job board may store and show the jobs.",
    ),
    **dict.fromkeys(
        ("devitjobs-ch", "devitjobs-de", "devitjobs-uk", "devitjobs-us", "mycareersfuture"),
        "The feed is public. The terms page has no text that can be read without its scripts, so "
        "a person has to read it.",
    ),
}

#: Source key -> why the owner withholds approval. Built and tested, and refused on every
#: path like any unapproved source, whatever the request states. The way to approve one is
#: a reviewed change: move its key to :data:`APPROVED_SOURCES`, citing the evidence.
WITHHELD_SOURCES: dict[str, str] = {
    "remoteok": (
        "Remote OK has not given permission in writing. Its API notice asks for a followed link "
        "and a mention, and does not say whether a commercial service may store and show the jobs."
    ),
}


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


#: Employers that agreed. An entry configures the board and approves it; an operator
#: still switches it on. After ``expires_on`` the board no longer runs.
EMPLOYER_AUTHORIZATIONS: tuple[EmployerAuthorization, ...] = ()


def employer_boards(family: str, configured: list[EmployerBoard]) -> list[EmployerBoard]:
    """The family's boards: those with an agreement, then others from the settings."""
    boards = {a.board.token: a.board for a in EMPLOYER_AUTHORIZATIONS if a.family == family}
    for board in configured:
        boards.setdefault(board.token, board)
    return list(boards.values())


#: Source keys the owner has decided must not be ingested.
REJECTED_SOURCES: frozenset[str] = frozenset()


def may_run(source_key: str, status: AuthorizationStatus) -> bool:
    """Approved, or pending with a recorded open question (the switch decides)."""
    if status is AuthorizationStatus.APPROVED:
        return True
    return status is AuthorizationStatus.PENDING_REVIEW and source_key in OPEN_PERMISSIONS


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

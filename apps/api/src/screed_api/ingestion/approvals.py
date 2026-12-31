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
reuse. So is ``pythonorg``, approved since its connector reads each job's page: the feed
gives no dates and keeps jobs whose page is gone. Merging a key starts nothing: each source stays off until an
operator enables it. Greenhouse, Lever, the other employer feeds and Adzuna stay
unapproved unless an entry below names the employer: no employer's or licensor's
permission is held.

:data:`OPEN_PERMISSIONS` holds sources that are built and tested, but whose
publisher has not clearly allowed SCREED's use. They stay ``pending_review``: a
public endpoint is not permission. The owner may still run one: an operator then
enables it with an explicit acknowledgement, and every operator view keeps
showing the question. Never list a source here whose terms forbid the use.

:data:`OWNER_DECISIONS` holds sources the owner lists without the publisher's agreement, as
a search result only: facts, a short extract at most, credit and link.

:data:`WITHHELD_SOURCES` names sources the owner has decided not to run for now, with the
reason. No acknowledgement starts one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime

from screed_api.config import EmployerBoard
from screed_api.ingestion.contracts import AuthorizationStatus, JobCandidate


@dataclass(frozen=True)
class OwnerDecision:
    """A source the owner lists although its publisher has not agreed (D-140).

    It is shown like a search result: the facts of the job, at most a short extract, the
    publisher's name, and the link to the publisher's page, where people read the advert
    and apply. The import cuts everything else (:func:`as_search_result`), whatever the
    connector returns. This records a decision, **not** a permission.
    """

    #: What the publisher has or has not said.
    publisher: str
    #: Characters of the advert that may be kept; 0: none.
    extract: int


_EMPLOYER = "The employer publishes the board openly and has not been heard on job boards."

#: Source key -> the owner's decision of 2026-12-25. Each still starts switched off.
OWNER_DECISIONS: dict[str, OwnerDecision] = {
    "hotnigerianjobs": OwnerDecision(
        "Its robots.txt allows search: links and short extracts. It has no terms page.", 200
    ),
    "jobzilla": OwnerDecision(
        "Its robots.txt allows search: links and short extracts. No terms were found.", 200
    ),
    "myjobmag-ng": OwnerDecision(
        "It offers its feeds and a job widget to other websites under 'Sharing'. Its terms "
        "let people pass on the alerts it sends and do not mention the feeds.",
        200,
    ),
    "myjobnigeria": OwnerDecision(
        "Its terms forbid storing or showing its content without written permission, which has "
        "been asked for. Only facts and the link are kept, no sentence of its text.",
        0,
    ),
    "nelex": OwnerDecision(
        "The labour ministry's exchange. It has no terms page; robots.txt allows everything.", 0
    ),
    "remoteok": OwnerDecision(
        "Its API notice asks for a followed link and a mention. It does not say whether a "
        "commercial service may store and show the jobs.",
        200,
    ),
    "weworkremotely": OwnerDecision(
        "Its feed page lets anyone use the feed with credit; its API terms forbid copying or "
        "storing its data. Only facts and the link are kept, no sentence of its text.",
        0,
    ),
    "authenticjobs": OwnerDecision("Its terms do not mention the feed.", 200),
    "cryptojobslist": OwnerDecision(
        "Its public feed is marked all rights reserved, and API access is by application. Only "
        "facts and the link are kept, no sentence of its text.",
        0,
    ),
}

#: Recruiting system -> employers whose board the owner lists, each checked by hand to be
#: that employer's own. Every one is an :data:`OWNER_DECISIONS` entry too.
OWNER_BOARDS: dict[str, tuple[EmployerBoard, ...]] = {
    "greenhouse": (
        EmployerBoard(token="moniepoint", company="Moniepoint"),
        EmployerBoard(token="jumia", company="Jumia"),
        EmployerBoard(token="oneacrefund", company="One Acre Fund"),
        EmployerBoard(token="beaconpowerservices", company="Beacon Power Services"),
        EmployerBoard(token="teachforall", company="Teach For All"),
        EmployerBoard(token="givedirectly", company="GiveDirectly"),
        EmployerBoard(token="luno", company="Luno"),
        EmployerBoard(token="canonical", company="Canonical"),
        EmployerBoard(token="gitlab", company="GitLab"),
        EmployerBoard(token="elastic", company="Elastic"),
        EmployerBoard(token="grafanalabs", company="Grafana Labs"),
        EmployerBoard(token="mozilla", company="Mozilla"),
        EmployerBoard(token="wikimedia", company="Wikimedia Foundation"),
        EmployerBoard(token="binance", company="Binance"),
        EmployerBoard(token="okx", company="OKX"),
        EmployerBoard(token="consensys", company="Consensys"),
        EmployerBoard(token="ripple", company="Ripple"),
        EmployerBoard(token="payoneer", company="Payoneer"),
        EmployerBoard(token="cloudflare", company="Cloudflare"),
        EmployerBoard(token="mongodb", company="MongoDB"),
        EmployerBoard(token="datadog", company="Datadog"),
        EmployerBoard(token="stripe", company="Stripe"),
        EmployerBoard(token="monzo", company="Monzo"),
        EmployerBoard(token="flyzipline", company="Zipline"),
        EmployerBoard(token="educate", company="Educate!"),
        EmployerBoard(token="thunes", company="Thunes"),
    ),
    "ashby": (
        EmployerBoard(token="m-kopa", company="M-KOPA"),
        EmployerBoard(token="lemfi", company="LemFi"),
        EmployerBoard(token="idinsight", company="IDinsight"),
        EmployerBoard(token="taptapsend", company="Taptap Send"),
        EmployerBoard(token="ozow", company="Ozow"),
        EmployerBoard(token="oyster", company="Oyster"),
        EmployerBoard(token="supabase", company="Supabase"),
        EmployerBoard(token="livekit", company="LiveKit"),
    ),
    "pinpoint": (EmployerBoard(token="sunking", company="Sun King"),),
    "smartrecruiters": (EmployerBoard(token="huskpowersystems", company="Husk Power Systems"),),
    "breezy": (
        EmployerBoard(token="busha", company="Busha"),
        EmployerBoard(token="cowrywise", company="Cowrywise"),
    ),
    "bamboohr": (
        EmployerBoard(token="flutterwavego", company="Flutterwave"),
        EmployerBoard(token="chowdeck", company="Chowdeck"),
        EmployerBoard(token="duplo", company="Duplo"),
        EmployerBoard(token="cellulant", company="Cellulant"),
        EmployerBoard(token="busara", company="Busara"),
        EmployerBoard(token="yellowcard", company="Yellow Card"),
        EmployerBoard(token="raenest", company="Raenest"),
        EmployerBoard(token="africapractice", company="africapractice"),
    ),
    "workable": (EmployerBoard(token="kuda", company="Kuda"),),
}
OWNER_DECISIONS |= {
    f"{family}-{board.token}": OwnerDecision(_EMPLOYER, 200)
    for family, listed in OWNER_BOARDS.items()
    for board in listed
}

#: Source key -> why the owner withholds approval. Built and tested, and refused on every
#: path like any unapproved source, whatever the request states. The way to approve one is
#: a reviewed change: take its key out of here, citing the evidence. It counts more than an
#: owner's decision above.
WITHHELD_SOURCES: dict[str, str] = {
    "myjobnigeria": (
        "Its terms forbid showing its jobs without written permission, and none is held. The "
        "owner decided to link to its search instead (D-148)."
    ),
}

#: Source keys approved by the owner, e.g. ``"greenhouse-examplecorp"``.
APPROVED_SOURCES: frozenset[str] = (
    frozenset(OWNER_DECISIONS) - WITHHELD_SOURCES.keys()
) | frozenset(
    {
        "himalayas",
        "jobicy",
        "jobsly",
        "nycjobs",
        "platsbanken",
        "pythonorg",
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
        for site in ("gh", "ke", "za")
    },
    **dict.fromkeys(
        (
            "djangojobs",
            "elixirjobs",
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
    """The family's boards: those with an agreement, those the owner lists, then others
    from the settings."""
    boards = {a.board.token: a.board for a in EMPLOYER_AUTHORIZATIONS if a.family == family}
    for board in (*OWNER_BOARDS.get(family, ()), *configured):
        boards.setdefault(board.token, board)
    return list(boards.values())


#: Source keys the owner has decided must not be ingested.
REJECTED_SOURCES: frozenset[str] = frozenset()


def as_search_result(source_key: str, candidate: JobCandidate) -> JobCandidate:
    """The candidate as it may be kept: unchanged, or facts and a short extract only."""
    decision = OWNER_DECISIONS.get(source_key)
    if decision is None:
        return candidate
    text = " ".join((candidate.description or "").split())
    if len(text) > decision.extract:
        text = text[: decision.extract].rpartition(" ")[0].rstrip(" ,;:-–")
        text = f"{text}…" if text else ""
    return candidate.model_copy(
        update={
            "description": text or None,
            "source_metadata": {**candidate.source_metadata, "summary_only": True},
        }
    )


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

"""Source readiness: what each source requires before activation, and what blocks it (Batch 9).

The requirement records below are the structured form of the source assessments
in ``docs/SOURCES.md``. Each value records what is documented, never what is
assumed:

* ``yes`` / ``no``: the provider's documentation (as reviewed) states it.
* ``unknown``: the documentation is silent or could not be verified.
* ``not_applicable``: the question does not arise, e.g. for synthetic fixtures.

Readiness never approves anything: code-level approval (``APPROVED_SOURCES``) and
the operator's kill switch (``sources.is_enabled``) both apply to every run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from types import SimpleNamespace
from typing import Any

from screed_api.config import Settings
from screed_api.ingestion.approvals import OPEN_PERMISSIONS, OWNER_DECISIONS, WITHHELD_SOURCES
from screed_api.ingestion.connectors.feed_boards import BOARDS, Board
from screed_api.ingestion.contracts import AuthorizationStatus, ConnectorDescriptor, SourceKind
from screed_api.ingestion.registry import not_runnable_reason


class Known(StrEnum):
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class ReadinessState(StrEnum):
    """Where a source stands on the path to ingestion (see docs/SOURCE_COVERAGE.md)."""

    SYNTHETIC_FIXTURE = "synthetic_fixture"  # development data; never real coverage
    NOT_REGISTERED = "not_registered"  # a sources row whose connector is not configured
    REJECTED = "rejected"
    SUSPENDED = "suspended"
    AWAITING_APPROVAL = "awaiting_approval"  # pending_review: no owner approval in code
    APPROVED_BLOCKED = "approved_blocked"  # approved, but something else prevents a run
    APPROVED_DISABLED = "approved_disabled"  # approved and ready; the kill switch is off
    PERMISSION_OPEN = "permission_open"  # built, off; the publisher has not confirmed
    ENABLED_PERMISSION_OPEN = "enabled_permission_open"  # runs by the owner's decision
    ENABLED = "enabled"  # approved, enabled and runnable


@dataclass(frozen=True)
class Requirement:
    """One activation condition. ``required`` uses :class:`Known`."""

    required: Known
    detail: str


@dataclass(frozen=True)
class ProviderReadiness:
    family: str
    classification: str
    review_reference: str
    #: Setting names (never values) the connector needs.
    credential_settings: tuple[str, ...]
    commercial_use: Requirement
    employer_permission: Requirement
    attribution: Requirement
    application_link: Requirement
    #: Whether listings may be republished as JobPosting structured data.
    structured_data_allowed: Known
    #: Documented geography; ``None`` when not documented.
    geography: str | None
    #: How ``jobs.country_code`` is set from this source; ``None``: never set.
    country_basis: str | None
    #: Documented rate limits and polling constraints; ``None`` when not documented.
    rate_limits: str | None
    #: Evidence the owner must hold before approving (docs/SOURCES.md, activation step 1).
    evidence_required: tuple[str, ...]
    #: Product or code work that must exist before the source may be enabled.
    activation_blockers: tuple[str, ...] = field(default_factory=tuple)


_NA = Requirement(Known.NOT_APPLICABLE, "Synthetic development data.")


def _employer_feed(family: str, country_basis: str | None, rate: str) -> ProviderReadiness:
    return ProviderReadiness(
        family=family,
        classification="Conditionally suitable (per-employer permission)",
        review_reference="docs/SOURCES.md, More employer feeds",
        credential_settings=(),
        commercial_use=Requirement(Known.UNKNOWN, "Not addressed for third parties."),
        employer_permission=Requirement(
            Known.YES, "Each employer's permission is required per board (owner decision)."
        ),
        attribution=Requirement(
            Known.UNKNOWN, "Not specified; SCREED shows the employer and links to the posting."
        ),
        application_link=Requirement(Known.YES, "Applicants go to the employer's own posting."),
        structured_data_allowed=Known.UNKNOWN,
        geography="Whatever the employer posts.",
        country_basis=country_basis,
        rate_limits=rate,
        evidence_required=("Written permission from the employer for this board",),
    )


def _feed_board(board: Board) -> ProviderReadiness:
    open_question = board.commercial_use.startswith("Not confirmed")
    return ProviderReadiness(
        family=board.provider_family,
        classification="Publisher must confirm"
        if open_question
        else "Terms permit use; held back because of its data"
        if board.held_back
        else "Terms permit use",
        review_reference="docs/SOURCES.md, Boards read through one connector",
        credential_settings=(),
        commercial_use=Requirement(
            Known.UNKNOWN if open_question else Known.YES, f"{board.commercial_use}."
        ),
        employer_permission=Requirement(
            Known.NOT_APPLICABLE, "The board publishes the jobs itself."
        ),
        attribution=Requirement(
            Known.UNKNOWN if open_question else Known.YES,
            "SCREED names the board and links to it.",
        ),
        application_link=Requirement(Known.YES, "Applicants go to the job page on the board."),
        structured_data_allowed=Known.UNKNOWN,
        geography=f"{board.covers}.",
        country_basis="The feed's own fields, or the one country the board covers",
        rate_limits="Not published; the shared connector's own limits apply.",
        evidence_required=("Written permission from the publisher to store and show the jobs",)
        if open_question
        else (f"{board.held_back}. Approval is a reviewed code change.",)
        if board.held_back
        else ("An operator enables it",),
    )


PROVIDERS: dict[str, ProviderReadiness] = {
    **{board.provider_family: _feed_board(board) for board in BOARDS},
    "fixture": ProviderReadiness(
        family="fixture",
        classification="Synthetic fixture (development and CI only)",
        review_reference="docs/SOURCES.md, Fixture sources",
        credential_settings=(),
        commercial_use=_NA,
        employer_permission=_NA,
        attribution=_NA,
        application_link=_NA,
        structured_data_allowed=Known.NOT_APPLICABLE,
        geography=None,
        country_basis="Synthetic records; never counted as coverage",
        rate_limits=None,
        evidence_required=(),
    ),
    "greenhouse": ProviderReadiness(
        family="greenhouse",
        classification="Conditionally suitable (per-employer permission)",
        review_reference="docs/SOURCES.md, Greenhouse Job Board API",
        credential_settings=(),
        commercial_use=Requirement(
            Known.UNKNOWN,
            "Not addressed for third parties; Greenhouse's agreement binds employers only.",
        ),
        employer_permission=Requirement(
            Known.YES, "Each employer's permission is required per board (owner decision)."
        ),
        attribution=Requirement(
            Known.UNKNOWN, "Not specified; SCREED shows the employer and links to the posting."
        ),
        application_link=Requirement(
            Known.YES, "Applicants go to `absolute_url`, the employer's hosted posting."
        ),
        structured_data_allowed=Known.UNKNOWN,
        geography=None,
        country_basis=None,
        rate_limits=(
            "'Requests may be rate limited' (no numbers published); one request per board per "
            "run; SCREED caps at 30/min."
        ),
        evidence_required=("Written permission from the employer for this board",),
    ),
    "lever": ProviderReadiness(
        family="lever",
        classification="Conditionally suitable / Unclear (per-employer permission)",
        review_reference="docs/SOURCES.md, Lever Postings API",
        credential_settings=(),
        commercial_use=Requirement(
            Known.UNKNOWN,
            "README: 'designed to help you create a job site'; not a licence to third parties.",
        ),
        employer_permission=Requirement(
            Known.YES, "Each employer's permission is required per site (owner decision)."
        ),
        attribution=Requirement(Known.UNKNOWN, "Not specified."),
        application_link=Requirement(
            Known.YES, "Applicants go to `hostedUrl`, the employer's posting page."
        ),
        structured_data_allowed=Known.UNKNOWN,
        geography=None,
        country_basis="Explicit ISO code in the posting's `country` field, when present",
        rate_limits="No read limits documented; SCREED caps at 30 requests/min per site.",
        evidence_required=("Written permission from the employer for this site",),
    ),
    "adzuna": ProviderReadiness(
        family="adzuna",
        classification="Conditionally suitable (licence, credentials and owner approval)",
        review_reference="docs/SOURCES.md, Adzuna API",
        credential_settings=("ADZUNA_APP_ID", "ADZUNA_APP_KEY"),
        commercial_use=Requirement(
            Known.YES,
            "A licence agreement is required for use in a product that generates revenue or "
            "leads (evaluation limited to 14 days).",
        ),
        employer_permission=Requirement(Known.NO, "Aggregator licence, not per employer."),
        attribution=Requirement(
            Known.YES,
            "Each displayed advert needs an 'Adzuna' label (min. 116x23 px) linked to Adzuna.",
        ),
        application_link=Requirement(
            Known.YES, "The Adzuna `redirect_url` must be used as the link."
        ),
        structured_data_allowed=Known.UNKNOWN,
        geography=(
            "Country-specific endpoints; the supported-country list could not be verified. "
            "Nigeria and other African markets are not evidenced."
        ),
        country_basis="The configured search-country endpoint (market of the search)",
        rate_limits="Per-account limits in the Adzuna dashboard (not published); SCREED: hourly.",
        evidence_required=("An executed Adzuna licence agreement covering SCREED's use",),
        activation_blockers=(
            "Search and match cards do not yet carry the per-advert 'Adzuna' label",
        ),
    ),
    "jobicy": ProviderReadiness(
        family="jobicy",
        classification="Terms permit use",
        review_reference="docs/SOURCES.md, Jobicy Remote Jobs API",
        credential_settings=(),
        commercial_use=Requirement(
            Known.NO, "'No separate commercial agreement or approval is required.'"
        ),
        employer_permission=Requirement(Known.NO, "Feed terms cover redistribution with credit."),
        attribution=Requirement(Known.YES, "Credit Jobicy as the source (link to jobicy.com)."),
        application_link=Requirement(
            Known.YES, "Apply links must point to the original job pages on Jobicy."
        ),
        structured_data_allowed=Known.UNKNOWN,
        geography="Remote jobs only; `jobGeo` names the eligible countries or region.",
        country_basis="`jobGeo`, only when it names exactly one country; all names feed remote eligibility",
        rate_limits=(
            "At most one automated pass per hour; 30 requests/s per IP; SCREED: every 2 h."
        ),
        evidence_required=("Owner acceptance of Jobicy's attribution and apply-link terms",),
    ),
    "himalayas": ProviderReadiness(
        family="himalayas",
        classification="Terms permit use",
        review_reference="docs/SOURCES.md, Himalayas Remote Jobs API",
        credential_settings=(),
        commercial_use=Requirement(Known.NO, "API terms: 'You do not need to ask us first.'"),
        employer_permission=Requirement(
            Known.NO, "API terms cover showing the jobs on own sites and apps."
        ),
        attribution=Requirement(Known.YES, "Name Himalayas as the source with a visible link."),
        application_link=Requirement(
            Known.YES, "Every Apply action must use the API applicationLink."
        ),
        structured_data_allowed=Known.NO,
        geography="Remote jobs worldwide; SCREED reads worldwide jobs and the configured countries.",
        country_basis="`locationRestrictions`, only when it names exactly one country",
        rate_limits="Shared allowance without a key (429 honoured); SCREED: about 35 requests every 4 h.",
        evidence_required=(
            "Owner acceptance of the API terms (credit, applicationLink, no redistribution)",
        ),
    ),
    "remoteok": ProviderReadiness(
        family="remoteok",
        classification="Publisher must confirm",
        review_reference="docs/SOURCES.md, Remote OK API",
        credential_settings=(),
        commercial_use=Requirement(
            Known.UNKNOWN,
            "The API notice sets conditions (link, mention) and does not restrict commercial use.",
        ),
        employer_permission=Requirement(Known.NO, "Aggregated feed; no per-employer permission."),
        attribution=Requirement(
            Known.YES, "Followed link to the job on Remote OK and mention of Remote OK; no logo."
        ),
        application_link=Requirement(Known.YES, "Links must go to the job URL on Remote OK."),
        structured_data_allowed=Known.UNKNOWN,
        geography="Remote jobs, mostly for the United States.",
        country_basis="`location`, only when it names exactly one country",
        rate_limits="Not published; one request per run, at most every 2 h.",
        evidence_required=("Written confirmation from Remote OK that covers this use",),
    ),
    "weworkremotely": ProviderReadiness(
        family="weworkremotely",
        classification="Conditionally suitable (confirm use by job boards)",
        review_reference="docs/SOURCES.md, We Work Remotely RSS",
        credential_settings=(),
        commercial_use=Requirement(
            Known.UNKNOWN,
            "The feed page says anyone can use the feed; it does not mention job boards.",
        ),
        employer_permission=Requirement(Known.NO, "Board-published feed."),
        attribution=Requirement(Known.YES, "Links must be attributed to We Work Remotely."),
        application_link=Requirement(
            Known.YES, "Applicants go to the job page on We Work Remotely."
        ),
        structured_data_allowed=Known.UNKNOWN,
        geography="Remote jobs worldwide; the newest 10 per category.",
        country_basis="`country` list, only when it names exactly one country",
        rate_limits="Feed ttl is 60 minutes; one request per run, at most every 2 h.",
        evidence_required=(
            "Confirmation from We Work Remotely that a job board may show the feed",
        ),
    ),
    "jobsly": ProviderReadiness(
        family="jobsly",
        classification="Terms permit use",
        review_reference="docs/SOURCES.md, jobs.ly feeds",
        credential_settings=(),
        commercial_use=Requirement(
            Known.NO, "The XML feed is published for job-board aggregators."
        ),
        employer_permission=Requirement(
            Known.NO, "Employers can opt out; the feed already leaves those jobs out."
        ),
        attribution=Requirement(Known.YES, "Show where the jobs come from ('Jobs from jobs.ly')."),
        application_link=Requirement(Known.YES, "Every job must link to its page on jobs.ly."),
        structured_data_allowed=Known.UNKNOWN,
        geography="Libya.",
        country_basis="`country`",
        rate_limits="120 requests/minute, cached 15 minutes; one request per run, at most every 2 h.",
        evidence_required=("Owner acceptance of the fair-use rules",),
    ),
    "platsbanken": ProviderReadiness(
        family="platsbanken",
        classification="Open data (CC0)",
        review_reference="docs/SOURCES.md, Platsbanken JobSearch API",
        credential_settings=(),
        commercial_use=Requirement(Known.NO, "'Ads are licensed under CC0.'"),
        employer_permission=Requirement(
            Known.NO, "Published by the Swedish public employment service."
        ),
        attribution=Requirement(
            Known.NO, "Not required by CC0; SCREED credits Platsbanken anyway."
        ),
        application_link=Requirement(Known.YES, "Applicants go to the advert on Platsbanken."),
        structured_data_allowed=Known.YES,
        geography="Sweden; adverts are mostly in Swedish.",
        country_basis="`workplace_address.country`",
        rate_limits="Not published; at most 21 requests every 6 h.",
        evidence_required=("None beyond owner approval (CC0)",),
    ),
    "ashby": ProviderReadiness(
        family="ashby",
        classification="Conditionally suitable (per-employer permission)",
        review_reference="docs/SOURCES.md, Ashby and Recruitee",
        credential_settings=(),
        commercial_use=Requirement(Known.UNKNOWN, "Not addressed for third parties."),
        employer_permission=Requirement(
            Known.YES, "Each employer's permission is required per board (owner decision)."
        ),
        attribution=Requirement(
            Known.UNKNOWN, "Not specified; SCREED shows the employer and links to the posting."
        ),
        application_link=Requirement(Known.YES, "Applicants go to the employer's own posting."),
        structured_data_allowed=Known.UNKNOWN,
        geography="Whatever the employer posts.",
        country_basis="The posting's own country field",
        rate_limits="Not published; one request per board per run.",
        evidence_required=("Written permission from the employer for this board",),
    ),
    "recruitee": ProviderReadiness(
        family="recruitee",
        classification="Conditionally suitable (per-employer permission)",
        review_reference="docs/SOURCES.md, Ashby and Recruitee",
        credential_settings=(),
        commercial_use=Requirement(Known.UNKNOWN, "Not addressed for third parties."),
        employer_permission=Requirement(
            Known.YES, "Each employer's permission is required per board (owner decision)."
        ),
        attribution=Requirement(
            Known.UNKNOWN, "Not specified; SCREED shows the employer and links to the posting."
        ),
        application_link=Requirement(Known.YES, "Applicants go to the employer's own posting."),
        structured_data_allowed=Known.UNKNOWN,
        geography="Whatever the employer posts.",
        country_basis="The posting's own country field",
        rate_limits="Not published; one request per board per run.",
        evidence_required=("Written permission from the employer for this board",),
    ),
    "bamboohr": _employer_feed(
        "bamboohr",
        "location.addressCountry",
        "Not published; one list and one request for each posting, every 6 hours.",
    ),
    "workable": _employer_feed(
        "workable",
        "locations.countryCode, when all agree",
        "Not published; one request every 3 hours.",
    ),
    "breezy": _employer_feed(
        "breezy",
        "The posting's own country field",
        "Not published; a run at most every 3 hours.",
    ),
    "personio": _employer_feed(
        "personio",
        None,
        "Not published; a run at most every 3 hours.",
    ),
    "pinpoint": _employer_feed(
        "pinpoint",
        None,
        "Not published; a run at most every 3 hours.",
    ),
    "smartrecruiters": _employer_feed(
        "smartrecruiters",
        "The posting's own country field",
        "Not published; a run at most every 6 hours.",
    ),
    "teamtailor": _employer_feed(
        "teamtailor",
        "The posting's own locations, when all are in one country",
        "Not published; a run at most every 3 hours.",
    ),
    "remotefirstjobs": ProviderReadiness(
        family="remotefirstjobs",
        classification="Terms permit use",
        review_reference="docs/SOURCES.md, Remote First Jobs",
        credential_settings=(),
        commercial_use=Requirement(
            Known.YES, "The API rules are written permission for job boards."
        ),
        employer_permission=Requirement(
            Known.NOT_APPLICABLE, "The board publishes the jobs itself."
        ),
        attribution=Requirement(Known.YES, "Name Remote First Jobs as the source."),
        application_link=Requirement(Known.YES, "Apply goes to the job page on Remote First Jobs."),
        structured_data_allowed=Known.NO,
        geography="Remote jobs; SCREED keeps those that state no country or name an African one.",
        country_basis="Up to three country names for each job",
        rate_limits="Not published; every 6 hours.",
        evidence_required=("An operator enables it",),
    ),
    "realworkfromanywhere": ProviderReadiness(
        family="realworkfromanywhere",
        classification="Terms permit use",
        review_reference="docs/SOURCES.md, Real Work From Anywhere",
        credential_settings=(),
        commercial_use=Requirement(Known.YES, "Showing the jobs on another site needs no request."),
        employer_permission=Requirement(
            Known.NOT_APPLICABLE, "The board publishes the jobs itself."
        ),
        attribution=Requirement(Known.YES, "Link each job to its page; claim no partnership."),
        application_link=Requirement(Known.YES, "Use the link in the feed."),
        structured_data_allowed=Known.UNKNOWN,
        geography="Remote jobs the board lists as open worldwide.",
        country_basis="None",
        rate_limits="Not published; one request every 6 hours.",
        evidence_required=("An operator enables it",),
    ),
    "web3career": ProviderReadiness(
        family="web3career",
        classification="Terms permit use; free token needed",
        review_reference="docs/SOURCES.md, web3.career",
        credential_settings=("WEB3CAREER_API_TOKEN",),
        commercial_use=Requirement(
            Known.YES, "Displaying the jobs is allowed with the required link."
        ),
        employer_permission=Requirement(
            Known.NOT_APPLICABLE, "The board publishes the jobs itself."
        ),
        attribution=Requirement(Known.YES, "A followed link; never nofollow."),
        application_link=Requirement(Known.YES, "Use apply_url unchanged."),
        structured_data_allowed=Known.UNKNOWN,
        geography="Web3 jobs worldwide.",
        country_basis="Last part of the free-text location, when it is a country",
        rate_limits="Limit not published; 2 requests every 3 hours.",
        evidence_required=("An operator enables it",),
    ),
    "usajobs": ProviderReadiness(
        family="usajobs",
        classification="Open licence; free key needed",
        review_reference="docs/SOURCES.md, USAJOBS",
        credential_settings=("USAJOBS_API_KEY", "USAJOBS_EMAIL"),
        commercial_use=Requirement(Known.YES, "Public data under an open licence."),
        employer_permission=Requirement(
            Known.NOT_APPLICABLE, "The board publishes the jobs itself."
        ),
        attribution=Requirement(Known.YES, "Name USAJOBS; no seal and no implied affiliation."),
        application_link=Requirement(Known.YES, "Link to the official announcement."),
        structured_data_allowed=Known.UNKNOWN,
        geography="Remote United States federal jobs, mostly for US citizens.",
        country_basis="United States",
        rate_limits="At most 5 requests every 12 hours.",
        evidence_required=("An operator enables it",),
    ),
    "myjobmag": ProviderReadiness(
        family="myjobmag",
        classification="Publisher must confirm",
        review_reference="docs/SOURCES.md, MyJobMag",
        credential_settings=(),
        commercial_use=Requirement(Known.UNKNOWN, "The terms only mention passing on job alerts."),
        employer_permission=Requirement(
            Known.NOT_APPLICABLE, "The board publishes the jobs itself."
        ),
        attribution=Requirement(Known.UNKNOWN, "Not stated; SCREED credits and links to MyJobMag."),
        application_link=Requirement(
            Known.UNKNOWN, "Not stated; SCREED uses the link in the feed."
        ),
        structured_data_allowed=Known.UNKNOWN,
        geography="Nigeria, Kenya, Ghana and South Africa, one source each.",
        country_basis="The country site the feed belongs to",
        rate_limits="Not published; one request every 3 hours for each site.",
        evidence_required=("Written permission from MyJobMag to store and show the jobs",),
    ),
    "hotnigerianjobs": ProviderReadiness(
        family="hotnigerianjobs",
        classification="Publisher must confirm",
        review_reference="docs/SOURCES.md, Hot Nigerian Jobs",
        credential_settings=(),
        commercial_use=Requirement(Known.UNKNOWN, "No terms page was found."),
        employer_permission=Requirement(
            Known.NOT_APPLICABLE, "The board publishes the jobs itself."
        ),
        attribution=Requirement(
            Known.UNKNOWN, "Not stated; SCREED credits and links to the board."
        ),
        application_link=Requirement(
            Known.UNKNOWN, "Not stated; SCREED uses the link in the feed."
        ),
        structured_data_allowed=Known.UNKNOWN,
        geography="Nigeria.",
        country_basis="The board lists jobs in Nigeria",
        rate_limits="Not published; one request every 3 hours.",
        evidence_required=("Written permission from Hot Nigerian Jobs to store and show the jobs",),
    ),
}

UNKNOWN_PROVIDER = ProviderReadiness(
    family="unknown",
    classification="Not assessed",
    review_reference="docs/SOURCES.md",
    credential_settings=(),
    commercial_use=Requirement(Known.UNKNOWN, "No assessment recorded."),
    employer_permission=Requirement(Known.UNKNOWN, "No assessment recorded."),
    attribution=Requirement(Known.UNKNOWN, "No assessment recorded."),
    application_link=Requirement(Known.UNKNOWN, "No assessment recorded."),
    structured_data_allowed=Known.UNKNOWN,
    geography=None,
    country_basis=None,
    rate_limits=None,
    evidence_required=("A source assessment in docs/SOURCES.md",),
)

#: Human-readable reasons for ``not_runnable_reason`` codes.
RUN_BLOCKERS = {
    "not_registered": "No connector is configured for this source in this deployment",
    "fixture_not_allowed": "Synthetic fixtures are not allowed in this environment",
    "source_not_approved": "No owner approval in code (APPROVED_SOURCES)",
    "credentials_missing": "Required credentials are not configured",
    "permission_open": "The publisher has not confirmed this use",
    "source_disabled": "Disabled by the operator kill switch",
}


def provider_for(descriptor: ConnectorDescriptor | None) -> ProviderReadiness:
    if descriptor is None:
        return UNKNOWN_PROVIDER
    return PROVIDERS.get(descriptor.provider_family, UNKNOWN_PROVIDER)


def readiness_state(
    source_kind: str,
    authorization: str,
    descriptor: ConnectorDescriptor | None,
    run_blocker: str | None,
    provider: ProviderReadiness,
) -> ReadinessState:
    if source_kind == SourceKind.FIXTURE.value:
        return ReadinessState.SYNTHETIC_FIXTURE
    if descriptor is None:
        return ReadinessState.NOT_REGISTERED
    if authorization == AuthorizationStatus.REJECTED.value:
        return ReadinessState.REJECTED
    if authorization == AuthorizationStatus.SUSPENDED.value:
        return ReadinessState.SUSPENDED
    if authorization != AuthorizationStatus.APPROVED.value:
        if descriptor.source_key not in OPEN_PERMISSIONS:
            return ReadinessState.AWAITING_APPROVAL
        if run_blocker is None:
            return ReadinessState.ENABLED_PERMISSION_OPEN
        return ReadinessState.PERMISSION_OPEN
    if run_blocker == "source_disabled" and not provider.activation_blockers:
        return ReadinessState.APPROVED_DISABLED
    if run_blocker is None and not provider.activation_blockers:
        return ReadinessState.ENABLED
    return ReadinessState.APPROVED_BLOCKED


def _requirement(requirement: Requirement) -> dict[str, str]:
    return {"required": requirement.required.value, "detail": requirement.detail}


def source_readiness(
    source: Any, descriptor: ConnectorDescriptor | None, settings: Settings
) -> dict[str, Any]:
    """The readiness record for one ``sources`` row (no secrets, no row data)."""
    provider = provider_for(descriptor)
    run_blocker = not_runnable_reason(source, descriptor, settings)
    # Code-level approval (ingestion/approvals.py) is authoritative; the stored
    # column mirrors it once the source is synced.
    authorization = (
        descriptor.authorization_status.value if descriptor else source.authorization_status
    )
    state = readiness_state(source.source_kind, authorization, descriptor, run_blocker, provider)
    blockers: list[dict[str, str]] = []
    if run_blocker is not None:
        blockers.append({"code": run_blocker, "detail": RUN_BLOCKERS.get(run_blocker, run_blocker)})
    if descriptor is not None and run_blocker != "credentials_missing":
        if not descriptor.credentials_configured:
            blockers.append(
                {"code": "credentials_missing", "detail": RUN_BLOCKERS["credentials_missing"]}
            )
    if source.source_kind != SourceKind.FIXTURE.value:
        blockers.extend(
            {"code": "activation_requirement", "detail": text}
            for text in provider.activation_blockers
        )
        question = OPEN_PERMISSIONS.get(source.source_key)
        if question and authorization != AuthorizationStatus.APPROVED.value:
            blockers.append({"code": "permission_open", "detail": question})
        withheld = WITHHELD_SOURCES.get(source.source_key)
        if withheld and authorization != AuthorizationStatus.APPROVED.value:
            blockers.append({"code": "approval_withheld", "detail": withheld})
        if authorization != AuthorizationStatus.APPROVED.value:
            blockers.extend(
                {"code": "evidence_required", "detail": text} for text in provider.evidence_required
            )
    credentials_configured = descriptor.credentials_configured if descriptor else None
    return {
        "source_key": source.source_key,
        "display_name": source.display_name,
        "provider_family": provider.family,
        "source_kind": source.source_kind,
        "classification": (
            "Search result only, on the owner's decision; the publisher has not agreed"
            if source.source_key in OWNER_DECISIONS
            else provider.classification
        ),
        "review_reference": provider.review_reference,
        "authorization_status": authorization,
        "is_enabled": source.is_enabled,
        "disabled_reason": source.disabled_reason,
        "registered": descriptor is not None,
        "runnable": run_blocker is None,
        "readiness_state": state.value,
        "blockers": blockers,
        "credentials": {
            "required": list(provider.credential_settings),
            "configured": credentials_configured if provider.credential_settings else None,
        },
        "requirements": {
            "commercial_use": _requirement(provider.commercial_use),
            "employer_permission": _requirement(provider.employer_permission),
            "attribution": _requirement(provider.attribution),
            "application_link": _requirement(provider.application_link),
        },
        "structured_data_allowed": provider.structured_data_allowed.value,
        "geography": provider.geography,
        "country_basis": provider.country_basis,
        "rate_limits": provider.rate_limits,
        "min_run_interval_seconds": descriptor.min_run_interval_seconds if descriptor else None,
        "evidence_required": list(provider.evidence_required),
        "last_success_at": source.last_success_at,
        "last_failure_at": source.last_failure_at,
        "latest_failure": source.last_error_summary,
        "health_status": source.health_status,
    }


def unsynced_source(descriptor: ConnectorDescriptor | None) -> Any:
    """Stand-in for a registered connector whose ``sources`` row does not exist yet
    (it is created on the next registry sync or run). Never enabled."""
    assert descriptor is not None
    return SimpleNamespace(
        source_key=descriptor.source_key,
        display_name=descriptor.display_name,
        source_kind=descriptor.kind.value,
        authorization_status=descriptor.authorization_status.value,
        is_enabled=False,
        disabled_reason=None,
        last_success_at=None,
        last_failure_at=None,
        last_error_summary=None,
        health_status=None,
    )

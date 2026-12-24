"""Owner approvals for live sources — the code half of the authorization gate.

A live source is runnable only when its key is listed here *and* it is enabled
(``sources.is_enabled``). The production worker enables a listed source the
first time it sees it (``readiness.may_enable``), so **merging a key starts its
imports**; an operator can switch it off for good. Adding a key is
a reviewed change that must cite the owner's written approval and the source
review in ``docs/SOURCES.md``. Keys not listed here stay ``pending_review``;
keys in :data:`REJECTED_SOURCES` are recorded as ``rejected``.

``jobicy`` (all regions): published terms permit commercial use, storage and
redistribution with a linked credit and apply links to Jobicy (reviewed again
2026-12-22, docs/SOURCES.md). The owner's merge of the change adding it is the
approval.

``himalayas``, ``jobsly``, ``platsbanken``, ``remoteok``: published terms permit
showing the jobs with a linked credit (reviewed 2026-12-23, docs/SOURCES.md).

``realworkfromanywhere``, ``remotefirstjobs``, ``usajobs``, ``web3career``: published
terms permit it (reviewed 2026-12-24). The last two also need a free key and do
nothing until it is configured. ``myjobmag-*`` and ``hotnigerianjobs`` stay pending:
neither publisher has said that a job board may store and show its jobs.

``weworkremotely`` stays pending: its feed page allows use with credit, but
whether that covers job boards is unconfirmed. Greenhouse, Ashby, Recruitee, Lever
and Adzuna stay unapproved: no employer or licence permission is held.
"""

from __future__ import annotations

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

#: Source keys the owner has decided must not be ingested.
REJECTED_SOURCES: frozenset[str] = frozenset()


def authorization_for(
    source_key: str,
    *,
    approved: frozenset[str] | None = None,
    rejected: frozenset[str] | None = None,
) -> AuthorizationStatus:
    approved = APPROVED_SOURCES if approved is None else approved
    rejected = REJECTED_SOURCES if rejected is None else rejected
    if source_key in rejected:
        return AuthorizationStatus.REJECTED
    if source_key in approved:
        return AuthorizationStatus.APPROVED
    return AuthorizationStatus.PENDING_REVIEW

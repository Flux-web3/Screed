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

``himalayas``, ``jobsly``, ``platsbanken``: published terms permit showing the
jobs with a linked credit (reviewed 2026-12-24, docs/SOURCES.md). Merging them
starts nothing: each stays off until an operator enables it.

:data:`OPEN_PERMISSIONS` holds sources that are built and tested, but whose
publisher has not clearly allowed SCREED's use. They stay ``pending_review``: a
public endpoint is not permission. The owner may still run one: an operator then
enables it with an explicit acknowledgement, and every operator view keeps
showing the question. Never list a source here whose terms forbid the use.

:data:`WITHHELD_SOURCES` names sources the owner has decided not to run for now, with the
reason. No acknowledgement starts one.
"""

from __future__ import annotations

from screed_api.ingestion.contracts import AuthorizationStatus

#: Source keys approved by the owner, e.g. ``"greenhouse-examplecorp"``.
APPROVED_SOURCES: frozenset[str] = frozenset({"himalayas", "jobicy", "jobsly", "platsbanken"})

#: Source key -> what the publisher still has to confirm.
OPEN_PERMISSIONS: dict[str, str] = {}

#: Source key -> why the owner withholds approval. Built and tested, and refused on every
#: path like any unapproved source, whatever the request states. The way to approve one is
#: a reviewed change: move its key to :data:`APPROVED_SOURCES`, citing the evidence.
WITHHELD_SOURCES: dict[str, str] = {
    "remoteok": (
        "Remote OK has not given permission in writing. Its API notice asks for a followed link "
        "and a mention, and does not say whether a commercial service may store and show the jobs."
    ),
}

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
) -> AuthorizationStatus:
    approved = APPROVED_SOURCES if approved is None else approved
    rejected = REJECTED_SOURCES if rejected is None else rejected
    if source_key in rejected:
        return AuthorizationStatus.REJECTED
    if source_key in approved:
        return AuthorizationStatus.APPROVED
    return AuthorizationStatus.PENDING_REVIEW

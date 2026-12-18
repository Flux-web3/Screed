# SCREED Job Source Integration Policy

## Strategy
Use modular connectors. Each connector owns retrieval from one source and maps the result into SCREED's canonical job format. Everything else — rate limiting, retries, run lifecycle, company resolution, deduplication and persistence — is shared pipeline code in `apps/api/src/screed_api/ingestion/`.

## Current status (Build 2)
- **No live source is approved or implemented.** Only synthetic fixture connectors exist.
- Fixture sources: `fixture_board_a`, `fixture_board_b` (see [Fixture sources](#fixture-sources)).
- The candidate providers below are recorded for review. Nothing in this document is an approval.

## Rules
- Prefer official APIs, feeds and partner agreements.
- Do not bypass authentication, paywalls, CAPTCHAs, rate limits, access controls or anti-bot protections.
- Respect terms of service, robots directives, source rate limits and attribution.
- Preserve original application URLs and source identity.
- Do not infer publication date, salary or vacancy state without source evidence.
- Provide per-source enable/disable controls.
- Track fetch status, response errors, counts and last successful run.

## Connector contract (implemented)
A connector subclasses `SourceConnector` (`ingestion/contracts.py`) and provides:

| Member | Purpose |
|---|---|
| `descriptor: ConnectorDescriptor` | Stable `source_key`, display name, `kind` (`fixture`/`live`), `authorization_status`, `SourcePolicy`, base URL, `rate_limit_per_minute`, `urls_identify_jobs`, `full_snapshot` (each successful run returns the complete current listing set, so absent listings may be marked missing — set only when the source guarantees it). |
| `fetch_page(cursor, context) -> SourcePage` | Fetch one bounded page of `RawListing`s and return the opaque `next_cursor` (`None` when done). Raise `ConnectorError(code, message, retryable=..., retry_after_seconds=...)` on failure. |
| `normalize(listing) -> JobCandidate` | Map one raw record to a validated `JobCandidate`, or raise `CandidateRejected(reason)`. |
| `next_sync_state(previous, completed_at)` | Optional incremental watermark, persisted only after a fully successful run. |

Connectors never receive a database session, so network I/O cannot run inside a database transaction. Live connectors should use `HttpJsonClient` (`ingestion/http.py`), which applies timeouts, a response-size cap, a host allowlist (also enforced on redirects), status-code → error-code mapping and query-string redaction in error messages.

### `JobCandidate` fields
External ID, title, company name and website, description, location text, ISO country code, city, work mode (`remote`/`hybrid`/`on_site`/`unknown`), employment type, seniority, salary min/max/currency/period, publication time and closing date (timezone-aware, stored in UTC), source-provided skills (≤ 50), original URL, derived canonical URL and source metadata. Fields the source does not provide may be filled by deterministic enrichment, which never overrides a source value and records provenance (`docs/ARCHITECTURE.md`, D-014). Missing values stay `null`; salary amounts require a currency; ranges must be ordered.

### Rejection reason codes
`invalid_record`, `missing_title`, `invalid_url`, `invalid_external_id`, `invalid_location`, `invalid_salary`, `invalid_date`, `published_in_future`, `duplicate_in_page` (counted, not stored), `canonical_url_conflict`. Each run stores up to `INGESTION_MAX_REJECTIONS_RECORDED` rejections in `source_run_rejections`; `source_runs.rejected_count` is the authoritative total.

## Authorization gate (implemented)
Authorization status is declared in connector code, so an approval is a reviewed change, and mirrored to `sources.authorization_status`. A source runs only if:

1. **Live** sources: `authorization_status = approved`. Fixture sources: `fixture`, and fixtures are allowed in the environment (allowed by default except when `ENVIRONMENT=production`; override with `INGESTION_ALLOW_FIXTURE_SOURCES`).
2. `sources.is_enabled` is true. This is the operator kill switch. Live sources are registered **disabled**, so approval alone never starts ingestion. Re-registration does not overwrite an operator's `is_enabled` or a tightened `rate_limit_per_minute`.

Statuses: `pending_review` (default), `approved`, `rejected`, `suspended`, `fixture`.

### Steps to approve a live source
1. Complete its row in the review register below with verified evidence (links to terms, written permission where required).
2. Owner approves in writing (issue or PR comment).
3. Implement the connector with `authorization_status=APPROVED`, `review_reference` pointing at the approval, and `allowed_hosts` set on its HTTP client.
4. Deploy, then enable the source explicitly (`sources.is_enabled = true`).

## Deduplication (implemented)
1. **Within a source**: stable external ID; canonical URL when the source supplies no ID. A listing first seen without an ID adopts the ID when the source starts supplying it. Two different IDs sharing one canonical URL in the same source are rejected (`canonical_url_conflict`), never merged.
2. **Across sources**: a new listing joins an existing job only when both listings come from sources declaring `urls_identify_jobs=True`, their canonical URLs are equal, and both resolve to the same company. Title similarity is never used.
3. Every listing is kept in `job_sources`; one canonical job can have many listings.
4. The source that created a job (`jobs.primary_source_id`) owns its content fields. Other sources update only their own listing rows.

URL canonicalization lower-cases scheme/host, removes default ports, credentials, fragments and tracking parameters (`utm_*`, `gclid`, `fbclid`, `msclkid`, `dclid`, `mc_cid`, `mc_eid`, `_hsenc`, `_hsmi`, `yclid`), sorts remaining parameters and strips non-root trailing slashes. Company identity normalizes case, Unicode form, punctuation and whitespace but keeps legal suffixes (`Acme Ltd` ≠ `Acme Inc`).

## Fixture sources
`fixture_board_a` and `fixture_board_b` load bundled JSON (`ingestion/fixtures/`). Their records are **synthetic**: employer names end in "(synthetic)" and every URL uses the reserved `.example` TLD (RFC 2606). They deliberately include invalid records, an in-page duplicate, a record without an external ID, and cross-source overlaps (two that must merge, two that must not). They exist for development and CI and must never be presented as real listings.

## Source review register
Status of every candidate is **not reviewed / not approved**. Fields marked "to verify" have not been checked against the provider's current terms; do not rely on prior knowledge.

| Field | Greenhouse Job Board API | Lever Postings API | Adzuna API |
|---|---|---|---|
| Source type | Employer ATS job boards | Employer ATS job boards | Aggregator |
| Access method | Public job-board API per employer board token (to verify) | Public postings API per employer site (to verify) | Keyed REST API (app ID + key) (to verify) |
| Terms of use | To verify | To verify | To verify |
| Authorization required | To verify (employer consent vs. public API terms) | To verify | Account + key; commercial terms to verify |
| Attribution | To verify | To verify | To verify |
| Rate limits | To verify | To verify | To verify |
| Data retention | To verify | To verify | To verify |
| Geographic coverage | Depends on which employer boards are selected | Depends on which employer sites are selected | Country-specific endpoints; launch-market coverage to verify |
| Commercial-use restrictions | To verify | To verify | To verify |
| Expected cost | To verify | To verify | To verify |
| `urls_identify_jobs` | Expected yes (per-posting URLs) — confirm | Expected yes — confirm | To verify (aggregator redirect URLs may not be stable) |
| Decision | Pending owner review | Pending owner review | Pending owner review |

Source selection also depends on unresolved product decisions (launch countries and job categories — see `docs/DECISIONS.md`).

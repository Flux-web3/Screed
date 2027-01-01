# Source coverage and readiness (Batch 9)

This document explains how SCREED measures what its job sources actually cover, how it reports what blocks each source, and how an owner should read those figures before approving a source.

**Current state:**
- 35 sources import in production (1 January 2027): [SOURCES.md](SOURCES.md#current-status-1-january-2027). `GET /v1/admin/sources` has the current state, `/v1/admin/coverage` measures them.
- Every coverage figure in a development or test database is "not yet measurable", because only synthetic fixtures exist.
- Figures from such a database are no evidence about any market.

Everything here is read-only. Nothing in readiness or coverage approves, enables or runs a source.

## Where to see it
| Surface | What it shows | Protection |
|---|---|---|
| `GET /v1/admin/sources/readiness` | The readiness matrix (below). Filters: `state`, `family`, `kind`, `enabled`, `limit`, `offset`. | Admin bearer token (`ADMIN_API_TOKEN`) |
| `GET /v1/admin/sources/catalogue` | Every researched source: permission, status, and for its imports the last success, last error and the fetched, inserted, updated, rejected and expired counts of the runs still kept. Filters: `category`, `permission`, `stage`. | Admin bearer token |
| `GET /v1/admin/coverage` | Coverage of real stored listings. Filters: `source_key`, `include_closed`. | Admin bearer token |
| `GET /v1/admin/coverage/quality` | Run outcomes, rejections and duplicates per source. Filters: `days` (1–365, default 30), `source_key`, `include_synthetic`. | Admin bearer token |
| `GET /v1/admin/runs` | Recent runs. Filters: `status`, `source_key`, `limit`; `offset` added in Batch 9. | Admin bearer token |
| Web operator console at `/admin` (sources, source catalogue, coverage, runs) | The same data, with filters and pagination. | See below |

**The operator console:**
- It is off unless `SCREED_ADMIN_UI_ENABLED=true`; otherwise every `/admin` URL is a 404.
- The operator signs in with the API's admin token. The web server checks the token against the API, then keeps it only in an `HttpOnly`, `SameSite=Strict` cookie scoped to `/admin`, for at most 8 hours.
- The web server holds no admin secret.
- The public BFF proxy (`/api/proxy/*`) still refuses every admin path.
- `/admin` is `noindex`, disallowed in `robots.txt` and sent with `Cache-Control: private, no-store`.
- It is not linked from the website or the Mini App, and it is read-only: the kill switch stays an API call.

See D-060 for the reasoning and the open question about per-operator identities.

## Readiness matrix
`ingestion/readiness.py` holds, per provider family, only what `docs/SOURCES.md` documents. Each source row reports:

| Field | Meaning |
|---|---|
| `authorization_status` | From the code-level approval list (`ingestion/approvals.py`), which is authoritative. |
| `is_enabled`, `disabled_reason` | The operator kill switch. |
| `registered`, `synced` | Whether a connector is configured in this deployment, and whether its `sources` row exists yet. A registered but unsynced source is listed as disabled. |
| `runnable` | Whether the worker would run it now. |
| `credentials` | The setting names it needs and whether they are configured. Values are never shown. |
| `requirements` | Commercial use, employer permission, attribution and application link. Each is `yes`, `no`, `unknown` or `not_applicable`, with the documented detail. |
| `structured_data_allowed` | Whether SCREED may publish JobPosting structured data. It is `unknown` for every live provider until permission is in writing. |
| `geography` | Only what the provider documents; `null` means undocumented. |
| `country_basis` | Where `country_code` comes from, if anywhere. |
| `rate_limits`, `min_run_interval_seconds` | Polling constraints. |
| `blockers` | Explicit codes with text (see below). |
| `evidence_required` | What the owner must obtain before approval. |
| `last_success_at`, `last_failure_at`, `latest_failure` | From the `sources` row. The error summary is sanitized at the source. |

**Blocker codes:**
- `source_not_approved`, `credentials_missing`, `source_disabled`, `fixture_not_allowed` and `not_registered` are the run gate itself (`ensure_runnable`).
- `activation_requirement` is something that must exist in the product before enabling. Example: Adzuna's per-advert label on search and match cards.
- `evidence_required` is listed while the source is not approved.

**Readiness states** (one per source):

| State | Meaning |
|---|---|
| `synthetic_fixture` | Development data. Never coverage. |
| `not_registered` | A stored source that is no longer configured. |
| `rejected` / `suspended` | Code-level decision against the source. |
| `awaiting_approval` | Not in `APPROVED_SOURCES`. The state of a source nobody has approved. |
| `awaiting_approval`, reason `approval_withheld` | Built, and withheld by the owner (`WITHHELD_SOURCES`). Nothing can switch it on. |
| `permission_open` | Built and off. The publisher has not clearly allowed the use (`OPEN_PERMISSIONS`). |
| `enabled_permission_open` | The same, running by the owner's stated decision. |
| `approved_blocked` | Approved, but an activation requirement or missing credentials remain. |
| `approved_disabled` | Approved and complete, but the kill switch is off. Approval never enables a source; `sync_source` registers live sources disabled. |
| `enabled` | Approved, complete, enabled and runnable. |

**Unknowns stay unknown.** A requirement nobody has verified is `unknown`, never `no`. A `no` would read as "not required", which would turn an assumption into an approval.

## Coverage: counting rules
All figures are SQL aggregates over persisted rows (`catalogue/coverage.py`). No table is read into application memory.

1. **Eligible listing.** The `job_sources` row's source has `source_kind = 'live'` and its job has `is_synthetic = false`. Both conditions are required. A fixture job wrongly stored as non-synthetic is still excluded by its source, and a synthetic job on a live source is excluded by its flag. The report states how many listings each rule excluded (`scope.excluded_listings`).
2. **Active scope (default).** The listing has no `missing_since` and the job is not `closed`. `include_closed=true` counts every eligible listing.
3. **Listing level vs job level.** Listing counts count eligible `job_sources` rows. Job counts count distinct jobs with at least one eligible listing. A job merged across two sources is **one job and two listings**, and appears once in job-level distributions. `jobs_with_multiple_listings` shows how often that happens.
4. **Country.** Only `jobs.country_code` values of exactly two upper-case letters count as known. The ingestion contract validates these as ISO 3166-1 alpha-2 and sets them only from a structured source field: Lever's `country` and Adzuna's search country.
   - Country is never inferred from a company name, an office label such as "Lagos, Nigeria", or a region label such as "EMEA". Those stay `location_text`.
   - Everything else is reported as **unknown**, never as a country, and `known_country_jobs_share` shows the share.
5. **Distributions.** Work mode, job function and employment type are counted at job level and split by where the value came from, using `field_provenance.<field>.origin`:
   - `source_declared` means the source stated it;
   - `rule_derived` means it was inferred or extracted by SCREED's rules;
   - `no_provenance` covers anything else.

   `null` and `unknown` values are reported as `unknown_jobs`.
6. **Freshness.**
   - `published_at` buckets at job level: missing, in future, 0–7, 8–30, 31–90 and over 90 days.
   - `last_seen_at` buckets at listing level: under 1 day, 1–7, 7–30 and over 30 days, plus listings marked missing.
7. **Completeness.** Per source, listing level: counts and shares of listings whose job lacks a valid country, any location (country, city and text all empty), salary (no min and no max), publication date, work mode, employment type or job function.
8. **Not measurable.** With no eligible listing in scope, the report has `measurable: false`, a reason, and `null` metrics, never zeros. Zero would read as "no market coverage". In fact it only means that no real data has been collected yet.
9. **Run health.** `has_successful_run` and the `warnings` list flag sources whose stored listings come only from partial or failed runs. Partial-run listings are real and are counted, but they are flagged. A failed run that stored nothing adds nothing.
10. **No composite score.** There is no "source quality" number. Owners see the underlying counts and judge them.

## Ingestion quality report
Per source, over a window of `days`:
- runs by status (succeeded, partial, failed, running);
- sums of fetched, accepted, rejected, in-run duplicates and cross-source merges;
- last success, last failure and last problem run;
- recorded rejections by reason code.

Fixture sources are excluded unless `include_synthetic=true`, and are then marked `synthetic`.

**Rejections are a sample.** Each run records at most `INGESTION_MAX_REJECTIONS_RECORDED` rejection rows; `rejected_count` is the true total. `rejection_reasons_complete` is false when the recorded reasons are fewer than the total. The reason breakdown is then a sample, not a distribution.

## Performance
Coverage reads every eligible listing in scope, so whole-catalogue reports are a scan plus hash or group aggregate. That is the correct plan for "count everything".

On 20,000 generated listings, locally on PostgreSQL 16, each coverage statement took about 50–70 ms with no per-row subplans. The windowed per-source run query uses `ix_source_runs_source_started`.

No new index was added (D-059), because no plan showed one was needed. Tests assert the bounded result sizes and the plan properties.

Revisit when real volumes exist: the report runs about ten statements, so at several hundred thousand listings it may approach the API statement timeout. The fix would be a scheduled snapshot table, not more indexes.

## Limitations
- **No real data yet.** Every figure today is "not yet measurable". The first meaningful report needs an owner-approved source, an enabled supervised run and this report reviewed afterwards.
- **Country coverage is structurally partial.** Greenhouse and Jobicy never provide a country code, so their jobs are always "unknown". That is honest, not a defect. Geography for those sources must be judged from `location_text` by a person, not by the metric.
- **Adzuna country is the search endpoint's country**, which is how Adzuna scopes results. It is not a claim about each advert.
- **Coverage is not demand.** It counts what sources supplied, not what candidates need.

## How an owner should read coverage before approving a source
1. **Read the readiness row first.** Every `evidence_required` item must be satisfied in writing; `unknown` requirements need an answer, not an assumption.
2. **Approval and enabling are separate steps** (`docs/SOURCES.md`, activation procedure). After approval, the source is `approved_disabled` until an operator enables it for a supervised first run.
3. **After the first successful run:**
   - Compare `jobs` (distinct) with `listings`, and check `jobs_with_multiple_listings` to see overlap with other sources.
   - Look at known-country counts **and** the unknown share. A source with 90% unknown geography cannot support a country-specific claim.
   - Check completeness for the fields the product promises (salary, work mode, publication date).
   - Read rejections by reason; if `rejection_reasons_complete` is false, treat them as a sample.
4. **Never treat "not yet measurable" or a small count as proof** that a market has no jobs.

## Unresolved questions (owner)
- Which provider facts marked `unknown` will be pursued: commercial use for Greenhouse/Lever, structured-data permission, Jobicy's per-request limits.
- Whether operator access should move from the shared admin token to per-operator accounts (D-060).
- Whether coverage should be snapshotted on a schedule for trend reporting (not built; no retention policy exists for such snapshots).

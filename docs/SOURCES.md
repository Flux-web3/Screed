# SCREED Job Source Integration Policy

## Strategy
Use modular connectors. Each connector owns retrieval from one source and maps the result into SCREED's canonical job format. Everything else — rate limiting, retries, run lifecycle, company resolution, deduplication and persistence — is shared pipeline code in `apps/api/src/screed_api/ingestion/`.

## Current status (Build 2, 2026-12-22)
- **`jobicy` is the only live source in production** (`APPROVED_SOURCES` in `ingestion/approvals.py`; merging that change is the owner's approval, D-068). It was enabled in production on 2026-12-23; the first import stored 1,563 jobs with none rejected.
- The next stage, prices and the full source matrix are in [GLOBAL_DISCOVERY.md](GLOBAL_DISCOVERY.md).
- Four live connectors are **implemented and tested against recorded, sanitized fixtures only** (never against the live APIs in CI): Greenhouse Job Board API, Lever Postings API, Adzuna API, Jobicy Remote Jobs API. Jobicy was also replayed offline from one real pass (1,590 jobs: 0 rejected, 0 duplicates on a second run). The other three are registered `pending_review` and cannot run until the owner approves them (see [Activation procedure](#activation-procedure)).
- Fixture sources: `fixture_board_a`, `fixture_board_b` (synthetic, see [Fixture sources](#fixture-sources)).
- The assessments below are a research record from the providers' public documentation, retrieved **2026-12-19**. They are not legal advice, and nothing in this document is an approval or a representation on the owner's behalf.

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

A third gate applies to connectors that need credentials: `credentials_configured` must be true (Adzuna needs `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`), otherwise the run is refused with `credentials_missing` before any request is made.

Operators can switch a source off (and back on) with `POST /v1/admin/sources/{source_key}/status` (admin token). Disabling requires a reason, which is stored in `sources.disabled_reason` with `sources.enabled_changed_at`. Enabling a live source that is not approved is refused with 409: the kill switch can only narrow what code review allowed, never widen it.

## Deduplication (implemented)
1. **Within a source**: stable external ID; canonical URL when the source supplies no ID. A listing first seen without an ID adopts the ID when the source starts supplying it. Two different IDs sharing one canonical URL in the same source are rejected (`canonical_url_conflict`), never merged.
2. **Across sources**: a new listing joins an existing job only when both listings come from sources declaring `urls_identify_jobs=True`, their canonical URLs are equal, and both resolve to the same company. Title similarity is never used.
3. Every listing is kept in `job_sources`; one canonical job can have many listings.
4. The source that created a job (`jobs.primary_source_id`) owns its content fields. Other sources update only their own listing rows.

URL canonicalization lower-cases scheme/host, removes default ports, credentials, fragments and tracking parameters (`utm_*`, `gclid`, `fbclid`, `msclkid`, `dclid`, `mc_cid`, `mc_eid`, `_hsenc`, `_hsmi`, `yclid`), sorts remaining parameters and strips non-root trailing slashes. Company identity normalizes case, Unicode form, punctuation and whitespace but keeps legal suffixes (`Acme Ltd` ≠ `Acme Inc`).

## Fixture sources
`fixture_board_a` and `fixture_board_b` load bundled JSON (`ingestion/fixtures/`). Their records are **synthetic**: employer names end in "(synthetic)" and every URL uses the reserved `.example` TLD (RFC 2606). They deliberately include invalid records, an in-page duplicate, a record without an external ID, and cross-source overlaps (two that must merge, two that must not). They exist for development and CI and must never be presented as real listings.


## Source assessments (retrieved 2026-12-19)
Classification key: **Approved for implementation** (terms permit SCREED's use without further agreement), **Conditionally suitable** (owner approval, credentials, a licence or employer permission required), **Not suitable**, **Unclear** (terms silent or ambiguous on a material point). Implementation is never activation: every implemented connector stays disabled until the owner approves it.

### Greenhouse Job Board API — Conditionally suitable (per-employer permission) · implemented, disabled
| # | Item | Finding |
|---|---|---|
| 1 | Documentation | https://developers.greenhouse.io/job-board.html (served from https://docs.greenhouse.io/job-board.html). Endpoint used: `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true`. |
| 2 | Auth and credential cost | GET endpoints need no authentication; "Only the application submission endpoint … requires Basic Auth". No cost to read. |
| 3 | Commercial use | Not addressed for third parties. The Master Subscription Agreement (https://www.greenhouse.com/master-subscription-agreement, updated 2026-02-01) binds Greenhouse customers (employers) and limits use to their internal use; it grants nothing to aggregators. Public reachability is **not** permission. |
| 4 | Storage and normalization | Not addressed. SCREED stores normalized fields and source metadata only; raw payloads are not stored (`store_raw_payload=False`). |
| 5 | Redistribution and display | Not addressed for third parties. Treat as requiring the employer's permission. |
| 6 | Attribution | Not specified. SCREED shows the employer and links to the employer's posting. |
| 7 | Application links | `absolute_url` is the employer's hosted posting; SCREED sends applicants there and never submits applications. |
| 8 | Rate limits and pagination | "Requests may be rate limited"; no numbers published. The list endpoint returns the whole board (no pagination). The connector is limited to 30 requests/min and waits for `Retry-After` up to 30 seconds. |
| 9 | Geography | Whatever the configured employers post; no platform-level coverage. |
| 10 | Fields | `id`, `title`, `absolute_url`, `location.name`, `updated_at`, `content` (HTML-escaped HTML), `departments`, `offices`, `metadata`, `requisition_id`, `internal_job_id`, `first_published`, `language`. Pay ranges (`pay_input_ranges`) and `company_name` appear only on the single-job endpoint and are not fetched. |
| 11 | Retention, deletion, updates | Not specified. The board list is the employer's full current set, so the connector is `full_snapshot=True`: listings absent from a **successful** complete run are marked missing; failed or partial runs never mark anything. |
| 12 | Caching, indexing, derived data, alerts | Not specified. `structured_data_allowed=False` until the employer confirms. |
| 13 | Unresolved | Whether Greenhouse or each employer permits third-party aggregation; behaviour for unknown board tokens (undocumented; the connector maps 404 to `not_found`); rate-limit values. |

### Lever Postings API — Conditionally suitable / Unclear (per-employer permission) · implemented, disabled
| # | Item | Finding |
|---|---|---|
| 1 | Documentation | https://github.com/lever/postings-api (README). Endpoint used: `GET https://api.lever.co/v0/postings/{site}?mode=json&skip=N&limit=100` (EU accounts: `api.eu.lever.co`). |
| 2 | Auth and credential cost | Public GET, no key. Free. |
| 3 | Commercial use | README: "This API is designed to help you create a job site"; it also states postings "may be scraped by third parties". Neither is a licence to a third party. Lever Terms of Service (https://www.lever.co/terms-of-service/, 2023-08-25) govern customers. |
| 4 | Storage and normalization | Not addressed; normalized fields only, no raw payloads. |
| 5 | Redistribution and display | Not addressed for third parties; treat as requiring employer permission. |
| 6 | Attribution | Not specified. |
| 7 | Application links | `hostedUrl` (posting page) is the original URL; `applyUrl` is kept in metadata. Applicants are sent to the employer. |
| 8 | Rate limits and pagination | `skip`/`limit` pagination; no read rate limits documented. Connector: 100 per page, bounded by `INGESTION_MAX_PAGES_PER_RUN`, 30 requests/min, waits for `Retry-After` up to 30 seconds. |
| 9 | Geography | Per employer. `country` (ISO code) is used when present. |
| 10 | Fields | `id`, `text`, `categories` (location, commitment, team, department, allLocations), `country`, `workplaceType`, `salaryRange`, `hostedUrl`, `applyUrl`, `descriptionPlain`, `lists`, `additionalPlain`. `createdAt` is undocumented, so it is kept in metadata and **not** used as the publication date. |
| 11 | Retention, deletion, updates | Not specified. The site list is complete, so `full_snapshot=True`, with the same partial-run protection as Greenhouse. |
| 12 | Caching, indexing, derived data, alerts | Not specified; `structured_data_allowed=False`. |
| 13 | Unresolved | Third-party permission; whether `createdAt` reflects first publication; rate limits. |

### Adzuna API — Conditionally suitable (licence, credentials and owner approval required) · implemented, disabled
| # | Item | Finding |
|---|---|---|
| 1 | Documentation | https://developer.adzuna.com/overview, https://developer.adzuna.com/docs/search, terms https://developer.adzuna.com/docs/terms_of_service. Endpoint: `GET https://api.adzuna.com/v1/api/jobs/{country}/search/{page}`. |
| 2 | Auth and credential cost | `app_id` + `app_key` query parameters from a developer account; free evaluation keys. |
| 3 | Commercial use | Terms re-read on 2026-12-23: showing listings on a public job site or app, with attribution and Adzuna's links and without charging users, needs no commercial licence. A licence **is** required to show listings behind a login, use full descriptions or publish figures such as vacancy counts. SCREED's matches, alerts and saved jobs are behind a login, so **it stays unauthorized** until those uses are excluded or licensed. |
| 4 | Storage and normalization | Governed by the licence; on termination all Adzuna data must be removed. |
| 5 | Redistribution and display | Only as permitted by the terms/licence. Descriptions are snippets (`description_truncated=true` in metadata). |
| 6 | Attribution | Each displayed advert must carry an "Adzuna" label (minimum 116×23 px) hyperlinked to Adzuna. The job page shows "Adzuna" linked to https://www.adzuna.com; **search and match cards do not yet carry a per-advert label — an activation blocker**. |
| 7 | Application links | `redirect_url` (an Adzuna redirect) is the original URL and must be used as the link. Redirect URLs do not identify the employer's job, so `urls_identify_jobs=False` (never merged across sources). |
| 8 | Rate limits and pagination | Per-account limits shown in the developer dashboard (not public). Page-number pagination; connector: up to `ADZUNA_RESULTS_PER_PAGE` (≤ 50) × `ADZUNA_MAX_PAGES`, `sort_by=date`, at most one run per hour. |
| 9 | Geography | Country-specific endpoints. The supported-country list could not be retrieved (interactive docs require JavaScript; adzuna.com returned 403 to automated fetches). **No country coverage was verified; Nigeria and other African markets are not evidenced.** Countries are configured explicitly (`ADZUNA_COUNTRIES`) and an unsupported country fails with `not_found`. |
| 10 | Fields | `id`, `title`, `description` (snippet), `redirect_url`, `company.display_name`, `location.display_name`/`area`, `salary_min`/`salary_max`, `salary_is_predicted`, `contract_time`, `contract_type`, `created`, `category`. |
| 11 | Retention, deletion, updates | Delete on termination. Incremental: `max_days_old` derived from the last successful run (+1 day overlap), so `full_snapshot=False` — absence never closes a job. |
| 12 | Caching, indexing, derived data, alerts | Per licence; `structured_data_allowed=False`. Salaries are **not** promoted to job salary fields: Adzuna does not state a currency or period, and `salary_is_predicted` marks estimates. They are kept in metadata as `salary_reported`. `created` is kept as `adzuna_created`, not as the employer's publication date. |
| 13 | Unresolved | Licence terms and cost; supported countries; whether alerts/notifications are permitted; card-level attribution UI. |

### Jobicy Remote Jobs API — Terms permit use · approved (D-068), disabled until an operator enables it
| # | Item | Finding |
|---|---|---|
| 1 | Documentation | https://jobicy.com/jobs-rss-feed (API and feed terms). Endpoint: `GET https://jobicy.com/api/jobs?count=100[&geo=…][&cursor=…]`; a live `count=1` request on 2026-12-19 confirmed the documented response shape (no data stored). The legacy `/api/v2/remote-jobs` carries a migration notice and is not used. |
| 2 | Auth and credential cost | No key; free. |
| 3 | Commercial use | "Our free Jobs API can be used in commercial projects … No separate commercial agreement or approval is required." |
| 4 | Storage and normalization | "You can store, cache, process, and redistribute job data as needed, keeping Jobicy credited as the source." |
| 5 | Redistribution and display | Permitted with credit. |
| 6 | Attribution | Credit Jobicy as the source. SCREED shows "Jobicy" linked to https://jobicy.com on every job card, the job page, the notification history and in Telegram messages (`source_credit`). |
| 7 | Application links | "keep apply links from the free API pointing to the original job pages on Jobicy" — the connector uses the Jobicy `url` and never the employer's direct link. |
| 8 | Rate limits and pagination | "Start a new automated pass no more than once per hour"; 30 requests/s per IP; cursor pagination (`hasMore`/`nextCursor`, valid 24 h). SCREED schedules a pass every 2 h and refuses any import start within 61 minutes of the last one, whatever starts it: schedule, retry, command line or operator (D-093). Jobicy's docs: "On HTTP 429, follow Retry-After when provided and wait before retrying", and the same for 503. SCREED keeps every `Retry-After` in full and saves it: up to 30 seconds is waited for inside the pass (at most 4 tries per request), a longer one ends the pass and nothing starts another before it is over. A 429 without a readable `Retry-After` ends the pass and is given 61 minutes, because Jobicy names no wait for that case. If an answer cannot be saved, no import starts until an operator settles it ([OPERATIONS.md](OPERATIONS.md#jobicys-answer-was-not-recorded)). |
| 9 | Geography | Remote jobs only, with a `geo` region filter (e.g. `emea`, `anywhere`). `country_code` is set only when `jobGeo` names exactly one country; every name feeds remote eligibility (D-069). Measured on one full pass, 2026-12-22: 1,590 jobs in 7 days; 826 list the USA; 49 (3%) carry a label that can include Nigeria (`Anywhere`, `EMEA`). |
| 10 | Fields | `id`, `url`, `jobTitle`, `companyName`, `companyLogo`, `jobIndustry`, `jobType`, `jobGeo`, `jobLevel`, `jobExcerpt`, `jobDescription`, `pubDate`, `expiryDate`, `salaryMin`/`salaryMax`/`salaryCurrency`/`salaryPeriod`. |
| 11 | Retention, deletion, updates | The feed covers a "seven-day publication window and a three-hour publication delay", and "its absence from the feed does not mean it has closed" — so `full_snapshot=False`: absence never marks a job missing or stale while `expiryDate` (stored as `closes_at`) is ahead (D-071). |
| 12 | Caching, indexing, derived data, alerts | Storage and processing permitted with credit. Structured-data submission to search engines is not explicitly addressed, so `structured_data_allowed=False` (conservative). |
| 13 | Unresolved | Whether JobPosting structured data is acceptable; whether to enable retention of closed jobs (22.5 KB per job; at ~227 new jobs a day, Neon Free's 1 GB lasts about 200 days without it; D-070, D-072). |

## Global source expansion (assessed 2026-12-23)
Each source below has a working connector tested with fixtures and replayed offline against a real response from the provider (We Work Remotely, Himalayas, Remote OK, jobs.ly, Platsbanken, Ashby and Recruitee: 512 records, none rejected). None has run in production. All cost nothing and need no key.

### Himalayas Remote Jobs API
| Item | Finding |
|---|---|
| Access | `GET https://himalayas.app/jobs/api/search`, 20 jobs a page. Docs: https://himalayas.app/docs/remote-jobs-api; terms: https://himalayas.app/terms#api |
| Permission | Free, including commercial use and showing jobs on one's own job board, without asking first. |
| Conditions | Visible credit link to Himalayas; every Apply action uses `applicationLink`; remove a job once it expires; respect limits. |
| Must not | Pass listings to other job boards, aggregators, Google Jobs or LinkedIn Jobs, including through feeds or JobPosting structured data (`structured_data_allowed=False`). |
| Coverage | About 125,000 remote jobs. SCREED reads jobs open worldwide and those naming the countries in `HIMALAYAS_COUNTRIES` (default Nigeria, Ghana, Kenya, South Africa). Seen on 2026-12-23: worldwide 1,118; Nigeria 1,535; Kenya 1,124; South Africa 2,911. |
| Limits | Requests without a key share a public allowance. A run reads the newest page of each slice, then 30 older pages, continuing where the last run stopped; at most every 4 h. A free key (60/min, 10,000/day) exists and is not used. |

### Remote OK API
| Item | Finding |
|---|---|
| Access | `GET https://remoteok.com/api`, about 100 newest jobs. Terms are the first element of the response; see also https://remoteok.com/legal |
| Conditions | Link to the job on Remote OK with a followed link (no `nofollow`) and mention Remote OK as the source; no use of the logo. `attribution_follow=True` makes the job page omit `nofollow`. |
| Data notes | Descriptions carry an anti-spam note that encodes the reader's IP address; the connector removes it. Salaries have no currency or period, so they are kept as metadata and never shown as pay. |
| Coverage | Mostly jobs for the United States. |

### We Work Remotely RSS
| Item | Finding |
|---|---|
| Access | `https://weworkremotely.com/remote-jobs.rss`, the newest 100 jobs. |
| Permission | The feed page says anyone can use the feed if links are attributed to We Work Remotely. The page refuses automated requests, so this wording comes from search results, and other sites say job boards may not republish it. **Stays `pending_review`** until the owner reads https://weworkremotely.com/remote-job-rss-feed or We Work Remotely confirms. |
| Data notes | A listed set of countries overrides "Anywhere in the World" when both are present. |

### jobs.ly feeds
| Item | Finding |
|---|---|
| Access | `aggregators.xml`, published for job aggregators; the full list each time. Terms: https://jobs.ly/en/developers/terms |
| Conditions | Link each job to its jobs.ly page, credit jobs.ly, never present the jobs as one's own, never charge applicants. 120 requests a minute. |
| Coverage | Libya; 58 jobs on 2026-12-23. The feed is capped at 5,000 jobs; at the cap a run fails instead of closing jobs that were cut off. |

### Platsbanken JobSearch API
| Item | Finding |
|---|---|
| Access | `https://jobsearch.api.jobtechdev.se/search` (Swedish public employment service). |
| Permission | "Ads are licensed under CC0." Credit is not required; SCREED gives it anyway. |
| Coverage | Sweden: 45,540 adverts, of which SCREED reads the 712 matched by the service's remote filter. Mostly in Swedish. That filter is a search aid, not a statement by the employer, so these jobs are not marked remote. |
| Data notes | Named contacts and e-mail addresses are never read or stored. |

### Ashby and Recruitee
Public job-board endpoints per employer (`INGESTION_ASHBY_BOARDS`, `INGESTION_RECRUITEE_BOARDS`), the same position as Greenhouse and Lever: technically open, no licence for third parties stated. Each board stays `pending_review` until that employer gives permission. No board is configured.

### Assessed, not implemented
| Source | Docs reviewed | Classification | Reason |
|---|---|---|---|
| Remotive | https://github.com/remotive-com/remote-jobs-api | Not suitable | At most 4 calls/day, 24 h delay, must not submit jobs to third-party sites including Google Jobs; link-back required. |
| Arbeitnow | https://www.arbeitnow.com/api | Unclear | Commercial use requires a paid arrangement. |
| SmartRecruiters | Posting API docs | Unclear | Requires an API key or OAuth; third-party terms not stated. |
| Workable | Public job-board endpoints | Unclear | Per-employer boards; third-party terms not stated — same employer-permission question as Greenhouse/Lever. |
| Jobberman, BrighterMonday | Websites | Not suitable (no API) | No public API found; scraping is out of policy. |
| MyJobMag | RSS/XML feeds | Unclear | Feeds exist, but the site's terms (read 2026-12-23) do not say who may use them. Needs written permission. |

## Coverage assessment
Only Jobicy has run. On its first import (2026-12-23) it stored 1,563 jobs from 453 companies; none names Nigeria, and 45 are open to candidates there through wider regions. No coverage is claimed for any other source.

Since Batch 9, measured coverage and per-source readiness are reported by `GET /v1/admin/coverage`, `/v1/admin/coverage/quality` and `/v1/admin/sources/readiness`, and shown in the operator console. The counting rules, readiness states and how to read them are in `docs/SOURCE_COVERAGE.md`. With only fixture data stored, the report says "not yet measurable".

What the documentation supports:

| Dimension | Greenhouse | Lever | Adzuna | Jobicy |
|---|---|---|---|---|
| Countries | Configured employers only | Configured employers only | Country endpoints; Nigeria not evidenced | Remote, region labels |
| Categories | Employer-specific | Employer-specific | Broad aggregator categories | Remote roles; industry from `jobIndustry` |
| Remote | From location label only | `workplaceType` | Not stated (unknown) | All remote |
| Salary | Not on list endpoint | `salaryRange` when the employer publishes it | Estimates/unstated currency (not used) | When `salaryCurrency` + `salaryPeriod` given |
| Employment type | Not on list endpoint | `commitment` (mapped only when unambiguous) | `contract_time`/`contract_type` | `jobType` (only when one type) |
| Freshness | Full board each run | Full site each run | Incremental by days | 7-day window, 3 h delay |
| Cost | Free | Free | Licence required (cost unknown) | Free |

**Nigeria and other African markets:** none of the implemented sources is shown to cover Nigeria at useful volume. Greenhouse/Lever coverage depends entirely on which employers the owner selects (and obtains permission from); Jobicy covers remote roles whose region includes the candidate; Adzuna's African coverage could not be verified. African job boards reviewed (Jobberman, BrighterMonday, MyJobMag) offer no reviewed third-party API terms. Measuring real coverage requires an approved, enabled source and a supervised trial run.

## Activation procedure
For any live source, in order — each step is the owner's or an operator's, not an automated one:

1. **Owner decision** recorded in writing (issue or PR comment) with the evidence the assessment requires: for Greenhouse/Lever, each employer's permission; for Adzuna, an executed licence; for Jobicy, acceptance of its attribution and link terms.
2. **Code review**: add the source key (e.g. `greenhouse-examplecorp`, `lever-acme`, `adzuna-za`, `jobicy-emea`) to `APPROVED_SOURCES` in `apps/api/src/screed_api/ingestion/approvals.py` and update this document's status. Merging this change is the approval.
3. **Configuration** (environment, never committed):
   - Greenhouse: `INGESTION_GREENHOUSE_BOARDS=[{"token":"<board_token>","company":"<Employer name>"}]`
   - Lever: `INGESTION_LEVER_SITES=[{"token":"<site>","company":"<Employer name>","region":"global"}]`
   - Adzuna: `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` (secret store only), `ADZUNA_COUNTRIES=["za"]`
   - Jobicy: optional `JOBICY_GEO=["emea"]` (empty = all regions, source key `jobicy`)
4. **Adzuna only**: add the per-advert "Adzuna" label to search and match cards before enabling.
5. **Deploy**, confirm in `GET /v1/admin/sources/readiness` that the source is `approved_disabled` with no remaining `activation_requirement` or `credentials_missing` blockers, and in `GET /v1/admin/sources` that the source shows `authorization_status=approved`, `credentials_configured=true` and `not_runnable_reason=source_disabled`.
6. **Enable** with `POST /v1/admin/sources/{source_key}/status {"enabled": true}`, watch the first run in `/v1/admin/runs` and its rejections, and disable with a reason if anything is wrong. After the first successful run, review `GET /v1/admin/coverage?source_key=<key>` as described in `docs/SOURCE_COVERAGE.md`.

To withdraw a source: disable it with a reason (immediate), then remove it from `APPROVED_SOURCES`. Listings already ingested are kept with provenance; deleting them (e.g. Adzuna on licence termination) is a destructive database operation that needs owner approval.

## Source review register
| Source | Classification | Implemented | Authorization in code | Enabled | Blocker |
|---|---|---|---|---|---|
| Greenhouse Job Board API | Conditionally suitable | Yes (fixtures only) | `pending_review` | No | Employer permission; owner approval |
| Lever Postings API | Conditionally suitable / Unclear | Yes (fixtures only) | `pending_review` | No | Employer permission; owner approval |
| Adzuna API | Conditionally suitable | Yes (fixtures only) | `pending_review` | No | Licence (paid, not authorized), credentials, card attribution, owner approval |
| Jobicy API | Terms permit use | Yes (runs in production) | `approved` | **Yes**, since 2026-12-23 | None |
| Himalayas, Remote OK, jobs.ly, Platsbanken | Terms permit use | Yes (fixtures; real responses replayed offline) | `approved` | No | Released, then enabled by an operator |
| We Work Remotely | Conditionally suitable | Yes (same) | `pending_review` | No | Confirm the feed may be shown on a job board |
| Ashby, Recruitee boards | Conditionally suitable | Yes (same) | `pending_review` | No | Employer permission per board |
| Others above | Not suitable / Unclear | No | — | — | See table |

Source selection also depends on unresolved product decisions (launch countries and job categories — see `docs/DECISIONS.md`).

# SCREED Job Source Integration Policy

## Strategy
Use modular connectors. Each connector owns retrieval from one source and maps the result into SCREED's canonical job format. Everything else — rate limiting, retries, run lifecycle, company resolution, deduplication and persistence — is shared pipeline code in `apps/api/src/screed_api/ingestion/`.

## Current status (1 January 2027)
Read in production at 01:28 UTC. **35 sources are on and import; all 35 are healthy.** 55 more are registered and off.

| Why it may run | Sources that are on |
|---|---|
| Published terms were read and allow it (8) | `himalayas`, `jobicy`, `jobsly`, `nycjobs`, `platsbanken`, `realworkfromanywhere`, `remotefirstjobs`, `teachingvacancies` |
| The owner's decision alone, shown as search results (D-140) (7). The publishers have **not** agreed | `bamboohr-flutterwavego`, `greenhouse-moniepoint`, `hotnigerianjobs`, `jobzilla`, `myjobmag-ng`, `nelex`, `workable-kuda` |
| Permission open; switched on with the acknowledgement that the publisher has **not** confirmed the use (20) | `devitjobs-ch`, `-de`, `-uk`, `-us`, `euraxess`, `getonboard`, `golangprojects`, `jobweb-gh`, `-ke`, `mycareersfuture`, `myjobmag-gh`, `-ke`, `-za`, `naturecareers`, `nhsjobs`, `sciencecareers`, `ugandanjobline`, `vuejobs`, `wordpressjobs`, `workingnomads` |

- **Off:** the sources of D-157 (`remoteok`, `weworkremotely`, `authenticjobs`, `cryptojobslist`, `pythonorg` and 37 employer boards), `myjobnigeria`, `djangojobs`, `elixirjobs`, `usajobs` and `web3career` (need a free key), and others.
- **Linked, never imported:** Jobberman, and MyJobNigeria (D-148). The candidate #95 also makes it impossible to switch MyJobNigeria on (D-183).
- **Nigeria:** 1,862 of 29,590 open jobs. More Nigerian sources are the main gap of workstream 1 (D-02, D-03 in [COMPLETION.md](COMPLETION.md)).
- A release starts no source. An operator switches each one on or off, with the owner's approval: [GLOBAL_DISCOVERY.md](GLOBAL_DISCOVERY.md).
- Every source researched, with its permission and status: [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md). Permission classes: [SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md). (Its text still says that only Jobicy is on; it is generated from code.) Adding a source: [SOURCE_INTEGRATION.md](SOURCE_INTEGRATION.md).
- CI never calls a provider: connectors are tested against sanitized fixtures. Adzuna and every employer board (Greenhouse, Lever, Ashby and the others) are `pending_review` and cannot run until the owner approves them (see [Activation procedure](#activation-procedure)).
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
2. `sources.is_enabled` is true. This is the operator kill switch. Live sources are registered **disabled**. Only an operator switches one on (D-107). Re-registration never overwrites an operator's or a restore's `is_enabled`, or a tightened `rate_limit_per_minute`.

Statuses: `pending_review` (default), `approved`, `rejected`, `suspended`, `fixture`.

A third gate applies to connectors that need credentials: `credentials_configured` must be true (Adzuna needs `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`), otherwise the run is refused with `credentials_missing` before any request is made.

Operators can switch a source off (and back on) with `POST /v1/admin/sources/{source_key}/status` (admin token). Disabling requires a reason, which is stored in `sources.disabled_reason` with `sources.enabled_changed_at`. Enabling a live source that is not approved is refused with 409: the kill switch can only narrow what code review allowed, never widen it.

## Deduplication (implemented)
1. **Within a source**: stable external ID; canonical URL when the source supplies no ID. A listing first seen without an ID adopts the ID when the source starts supplying it. Two different IDs sharing one canonical URL in the same source are rejected (`canonical_url_conflict`), never merged.
2. **Across sources**: a new listing joins an existing job only when both listings come from sources declaring `urls_identify_jobs=True`, their canonical URLs are equal, and both resolve to the same company. Title similarity is never used.
3. Every listing is kept in `job_sources`; one canonical job can have many listings.
4. One source owns a job's content fields (`jobs.primary_source_id`): the one that created it, until it stops listing the job while another source still does; that one then takes over. The text, credit and Apply link shown always come from the same source (`catalogue/links.py`). Other sources update only their own listing rows and stay listed on the job page with their own credit and link.
5. **Near-certain copies** are merged by the worker before alerts are generated; less certain ones wait for an operator (`catalogue/duplicates.py`, D-107).

URL canonicalization lower-cases scheme/host, removes default ports, credentials, fragments and tracking parameters (`utm_*`, `gclid`, `fbclid`, `msclkid`, `dclid`, `mc_cid`, `mc_eid`, `_hsenc`, `_hsmi`, `yclid`), sorts remaining parameters and strips non-root trailing slashes. Company identity normalizes case, Unicode form, punctuation and whitespace but keeps legal suffixes (`Acme Ltd` ≠ `Acme Inc`).

## Fixture sources
`fixture_board_a` and `fixture_board_b` load bundled JSON (`ingestion/fixtures/`). Their records are **synthetic**: employer names end in "(synthetic)" and every URL uses the reserved `.example` TLD (RFC 2606). They deliberately include invalid records, an in-page duplicate, a record without an external ID, and cross-source overlaps (two that must merge, two that must not). They exist for development and CI and must never be presented as real listings.


## Source assessments (retrieved 2026-12-19)
Classification key: **Approved for implementation** (terms permit SCREED's use without further agreement), **Conditionally suitable** (owner approval, credentials, a licence or employer permission required), **Not suitable**, **Unclear** (terms silent or ambiguous on a material point). Implementation is never activation: a connector runs only once its source is approved in code.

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

### Himalayas Remote Jobs API — Terms permit use · approved in code, off
| Item | Finding (terms read 2026-12-24, https://himalayas.app/terms, clause 113) |
|---|---|
| Access | `GET https://himalayas.app/jobs/api/search`, 20 jobs a page, no key. Documentation: https://himalayas.app/docs/remote-jobs-api |
| Permission | "You may use the API in personal and commercial integrations, including showing Himalayas jobs on your own job board, website or app. You do not need to ask us first." |
| Conditions | Every Apply action uses the API's `applicationLink`; a visible link credits Himalayas; jobs are removed once they expire; request limits are respected. |
| Must not | Pass jobs on to other boards, aggregators, Google Jobs or LinkedIn Jobs, including through feeds or JobPosting data (`structured_data_allowed=False`). |
| Coverage | SCREED reads jobs open worldwide and those naming the countries in `HIMALAYAS_COUNTRIES` (default Nigeria, Ghana, Kenya, South Africa), not the whole feed of over 100,000. |
| Publication date | Not known. The documentation calls `pubDate` the time "when the job was last updated", so it is not used as a publication date (D-165). Without a verified date these jobs are not offered. To accept it, remove `published_at_unverified=True` from the connector. |
| How it reads | 35 requests a run, at most every 4 hours: the newest page of each group, then 30 older pages, continuing where the last run stopped. The first complete pass takes about 12 runs. The allowance without a key is shared with every other caller, so a refusal (429) is possible; the run then stops and continues next time. |
| Completeness | **Partial**: each run sees a part. A job keeps the status open until its stated expiry, at most 35 days after it was last seen, and is never closed for being absent. Whether it is in search is decided by the line above. |

### Remote OK API — owner's decision, publisher has not agreed · built, off
| Item | Finding (notice inside the API response, read 2026-12-24) |
|---|---|
| Access | `GET https://remoteok.com/api`, the newest 100 or so jobs, no key. One request, at most every 2 hours. |
| Conditions | "Please link back (with follow, and without nofollow!) to the URL on Remote OK and mention Remote OK as a source." The logo may not be used. `attribution_follow=True` makes the job page leave out `nofollow`. |
| Not stated | Commercial use and storage. The notice does not restrict them, but it does not grant them either, and the page https://remoteok.com/legal could not be read (it redirects in a loop). A public API is not a permission: the source is listed on the owner's decision, as a search result only (`OWNER_DECISIONS`, D-157). The request to Remote OK is [below](#permission-request-remote-ok). |
| Data notes | Descriptions carry a note that encodes the reader's IP address; it is removed. About 1 in 4 adverts contain e-mail addresses; see "Contact details" below. Salaries have no currency or period, so they are never shown as pay. |
| Completeness | **Partial**: the newest 100 only, and no closing dates. A job not seen for 72 hours leaves the search as possibly stale; it is not closed for being absent. |
| Coverage | Mostly for the United States. |

### jobs.ly feeds — Terms permit use · approved in code, off
| Item | Finding (terms read 2026-12-24, https://jobs.ly/en/developers/terms) |
|---|---|
| Access | `GET https://jobs.ly/feeds/aggregators.xml?lang=en`, published for job aggregators; the complete list each time. One request, at most every 2 hours (limit: 120 a minute). |
| Conditions | Link every job to its jobs.ly page, say where the jobs come from, never present them as one's own, never ask job seekers for money. |
| Data notes | The salary has no period, so none is claimed. |
| Completeness | **Complete** below 5,000 jobs ("Up to 5,000 open jobs"); on 2026-12-24 it held the same 53 jobs as the board's own API. Jobs of employers who opted out, or without a known posting date, are left out. Absence therefore means the job is gone: it leaves the search at once and closes after 21 days. A feed that is empty or reaches 5,000 fails the run and changes nothing. |
| Coverage | Libya; about 50 jobs. |

### Platsbanken JobSearch API — Open data · approved in code, off
| Item | Finding (https://jobsearch.api.jobtechdev.se/) |
|---|---|
| Access | `GET /search?remote=true`, Swedish public employment service, no key. About 8 requests, at most every 6 hours. |
| Permission | Confirmed on 2026-12-24: the official API description (https://jobsearch.api.jobtechdev.se/swagger.json, field `license`) states "Ads are licensed under CC0" and links the CC0 1.0 deed. Credit is not required; SCREED gives it. |
| Personal data | CC0 covers copyright, not data protection. The contact fields are never read. Employers also write contacts into the advert itself (e-mail in about 4 of 10 adverts, a phone number in about 1 of 4), so personal ones are removed from the text before anything is stored; applicants find them on the original. Names an employer wrote into the text can remain. |
| Coverage | Sweden, about 750 adverts, mostly in Swedish. The remote filter is the service's own phrase matching ("likely to allow remote work"), not the employer's statement, so these jobs are **not** marked remote. |
| Completeness | **Partial**: an advert can leave the search while it still runs. It is closed only at its stated deadline. |

### We Work Remotely RSS
| Item | Finding |
|---|---|
| Access | `https://weworkremotely.com/remote-jobs.rss`, the newest 100 jobs. |
| Permission | The feed page says anyone can use the feed if links are attributed to We Work Remotely. The page refuses automated requests, so this wording comes from search results, and other sites say job boards may not republish it. Its API terms forbid storing its data. Listed on the owner's decision (D-157): facts and the link only, no text. |
| Data notes | A listed set of countries overrides "Anywhere in the World" when both are present. |

### Remote First Jobs
| Item | Finding |
|---|---|
| Access | `GET https://remotefirstjobs.com/api/search-jobs`, no key, 100 jobs a page, five pages for each search, jobs appear 24 hours late. Rules: https://remotefirstjobs.com/jobs-api |
| Permission | The API rules are written permission to show the jobs on a job board. |
| Conditions | Name Remote First Jobs and link to its job page. No onward feeds, no Google Jobs markup (`structured_data_allowed=False`). |
| Coverage | About 800 new jobs a day. A run reads the newest 500, then searches for each country in `HIMALAYAS_COUNTRIES`. Only jobs that state no country, or name an African or configured one, are kept; the rest are skipped to save storage and are not counted as rejected. Kept on 2026-12-24: 10 of the 100 newest, 69 of 81 for "nigeria", 63 of 68 for "kenya". |
| Data notes | A job lists at most three countries. When three are listed there may be more, so eligibility is "not stated". Salaries have no currency and are kept as metadata only. |

### Real Work From Anywhere
| Item | Finding |
|---|---|
| Access | `https://www.realworkfromanywhere.com/rss.xml`: the last 30 days, 140 jobs and 1.2 MB on 2026-12-24. |
| Permission | "Can I show the jobs on my own site or app? Yes, you don't need to ask first." (https://www.realworkfromanywhere.com/rss-feeds) |
| Conditions | Use the link in the feed; do not claim a partnership. |
| Data notes | The board says all its jobs are open worldwide. The text of 9 of the 140 names a place of residence or work permit, so those are shown as "not stated". The check looks for common wordings and can miss others. |

### web3.career
| Item | Finding |
|---|---|
| Access | `GET https://web3.career/api/v1`, free personal token (`WEB3CAREER_API_TOKEN`), up to 100 jobs for each search, no further pages. Docs: https://docs.bondex.app/api-reference/web3-career-jobs-api/api-overview |
| Conditions | Link with `apply_url` unchanged and followed (no `nofollow`); keep the token private. |
| Status | Written and tested against the documented format only. **No real response has been read**, because that needs the token. |
| Data notes | "Remote" alone does not mean worldwide. Salary is free text and is kept as metadata. |

### USAJOBS
| Item | Finding |
|---|---|
| Access | `GET https://data.usajobs.gov/api/Search`, free key (`USAJOBS_API_KEY`) and the e-mail address it was registered with (`USAJOBS_EMAIL`, sent with each request because the API requires it). |
| Permission | Public data under an open licence (https://developer.usajobs.gov/guides/terms-of-service). No government seal, no implied affiliation. |
| Coverage | Remote federal jobs open to the public, at most 500. Mostly for US citizens, so every job is shown as open to the United States only. |
| Status | Written and tested against the documented format only; no real response has been read. |

### MyJobMag
| Item | Finding |
|---|---|
| Access | `/aggregate_feed.xml` on the Nigerian, Kenyan, Ghanaian and South African sites, each its own source (`myjobmag-ng`, `-ke`, `-gh`, `-za`): the 100 newest jobs with full text. |
| Permission | The feeds page offers the feed, but the terms only mention passing on job alerts. The Nigerian site is listed as a search result on the owner's decision (D-140); the other three stay `pending_review` until MyJobMag confirms. |
| Data notes | Contact persons in the feed are removed before anything is stored. Times carry no zone; the site's other feed labels the same times GMT. "Remote" does not say from where. |

### Hot Nigerian Jobs
| Item | Finding |
|---|---|
| Access | `https://www.hotnigerianjobs.com/feed/rss.xml`: about 280 posts with a short summary each. |
| Permission | No terms page was found; `robots.txt` allows search with links and short extracts. Listed as a search result on the owner's decision (D-140). |
| Data notes | Posts that announce several jobs, or name no employer, are rejected: 37 of 283 on 2026-12-24. |

### Nigeria
Read on 25 December 2026 into a local database. "Kept" is the most text that is stored (D-140).

| Source | Read / stored | In Nigeria | Kept | What the publisher says |
|---|---|---|---|---|
| `myjobnigeria` | 473 / 473 | 473 | No text | The terms forbid storing or showing content without written permission |
| `hotnigerianjobs` | 270 / 216 | 216 | 200 characters | No terms page. `robots.txt` allows search with links and short extracts |
| `jobzilla` | 200 / 199 | 199 | 200 characters | The same |
| `myjobmag-ng` | 100 / 100 | 100 | 200 characters | Offers its feed and a job widget to other sites; the terms do not mention the feed |
| `greenhouse-moniepoint` | 48 / 48 | 30 | 200 characters | Public board; the employer has not been heard |
| `nelex` | 15 / 15 | 15 | No text | No terms page; `robots.txt` allows everything |
| `bamboohr-flutterwavego` | 8 / 8 | 6 | 200 characters | Public board; the employer has not been heard |
| `workable-kuda` | 2 / 2 | 2 | 200 characters | Public board; the employer has not been heard |
| Jobberman | Not imported | | Link only | The terms forbid it; `robots.txt` closes the job pages to programs |

- **Together:** 1,053 adverts in Nigeria, 12 of them from `remotefirstjobs` and `himalayas`: 897 different jobs after merging (D-147). Another 789 remote jobs elsewhere state that they are open to people in Nigeria, almost all from `himalayas` and `realworkfromanywhere`.
- **MyJobNigeria** names a recruiter with "via". It is shown as who posted the job, not as the employer.
- **NELEX** has no feed and lists its oldest adverts first. SCREED reads the last four pages once a day and keeps adverts of the last 60 days. Most name no employer, and SCREED shows none.
- **Moniepoint** and **Flutterwave** also have jobs outside Nigeria; these keep their own country.

### Ashby and Recruitee
Public job-board endpoints per employer (`INGESTION_ASHBY_BOARDS`, `INGESTION_RECRUITEE_BOARDS`), the same position as Greenhouse and Lever: technically open, no licence for third parties stated. Each board stays `pending_review` until that employer gives permission. No board is configured.

### More employer feeds
Each needs that employer's permission, like Greenhouse, or the owner's decision to list it as a search result (D-140).

| System | Endpoint | Gives | Does not give |
|---|---|---|---|
| Pinpoint | `https://{company}.pinpointhq.com/postings.json` | Full text, work mode, pay when the employer shows it | Country, publication date |
| Personio | `https://{company}.jobs.personio.de/xml` | Full text, offices, seniority | Country, work mode, publication date (only the date the position was created) |
| Teamtailor | `https://{company}.teamtailor.com/jobs.rss`, 100 jobs a page | Full text, city and country, work mode | Employment type, pay |
| Breezy HR | `https://{company}.breezy.hr/json` | Country, employment type, pay as text | Job description |
| BambooHR | `https://{company}.bamboohr.com/careers/list`, then one request for each posting | Full text, country, employment type | Pay. Employers with more than 100 postings are refused |
| Workable | `https://apply.workable.com/api/v1/widget/accounts/{company}` | Full text, country, employment type | Pay |
| SmartRecruiters | `https://api.smartrecruiters.com/v1/companies/{company}/postings`, then one request for each posting | Full text, country, employment type | Pay. Employers with more than 500 postings are refused |

Read on 2026-12-24 from the systems' own demonstration or public boards: 87 real records, none rejected. For remote jobs these feeds give the office, not where the employee may live, so eligibility is "not stated". The SmartRecruiters recruiter name and photo are never read. Its requests for single postings are not counted in the run's request budget; the 500 limit bounds them.

### Boards read through one connector
`connectors/feed_boards.py` holds one record for each of 28 boards that publish a feed or API without a key: address, page limit, what it says about reuse, and how its fields are read. Adding a board of this kind means adding a record, a sample answer in `tests/feed_board_answers.py` and, if its terms allow it and its jobs are sound, its key in `APPROVED_SOURCES`.

Three are permitted: **Teaching Vacancies** (Open Government Licence; no fee may be charged for contacting, interviewing or hiring), **Jobs NYC** (city law forbids licence requirements on its open data) and the **Python Job Board** (posts are licensed to all users of the site). All three are approved. The Python Job Board's feed gives no dates and keeps jobs whose page is gone, so the connector reads each job's page too (up to 20 requests). For the others the publisher has not confirmed the use; five of them are listed on the owner's decision. The list with evidence is in [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md).

Rules they all share:

- None is known to return its complete list, so a job is never closed for being absent. When a feed does not say whether more pages follow, the run ends as `partial`, not as a success.
- A link must lead to the board's own page; any other link is refused. Tracking parameters are removed.
- The name of the person who posted a job is never read.
- Facts are kept only when stated plainly. A board that gives no employer (WordPress Jobs, Vacancy Mail, Elixir Jobs) shows none; the DevITjobs feeds hold no job text; pay that is not a plain range is left out.
- `mycareersfuture`: an employer or salary that the advert hides stays hidden.

### Permission request: Remote OK
For the owner to send; it has not been sent. An answer counts only if it covers every point in writing. No answer, a general "sure", or the fact that the API works is not permission.

> Subject: Permission to show Remote OK jobs in SCREED
>
> Hello, SCREED (https://screed-flux-build.vercel.app) helps people find jobs, on a website and in a Telegram Mini App. We would like to include the jobs from https://remoteok.com/api. Please confirm that we may:
> 1. use the API for a commercial service, including one that may charge its users later;
> 2. store the job data and show the title, employer, description, location and tags on our website, in the Mini App and in job alerts;
> 3. read the API at most once every two hours.
>
> Every job would name Remote OK as its source and link to its Remote OK page with a followed link, also for applying. We do not use your logo, and we do not pass the jobs on to other job boards. Is there anything you would like us to do differently, or any fee? Thank you.

### Contact details in adverts (all sources)
The import removes personal e-mail addresses and phone numbers from the title, text and location before anything is stored (`ingestion/contacts.py`), and points to the original posting instead. Shared mailboxes such as `accommodations@` or `careers@` stay: they name no person, and applicants need them. The application link is never changed. Links inside the text keep their numbers, except chat links to one person (WhatsApp, Telegram); a personal e-mail address goes there too. Anything not clearly shared counts as personal. A person's name in the text can remain, and so can a phone number without a country code or a leading 0.

### Assessed, not implemented
See [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md).

## Coverage assessment
*Assessed on 24 December 2026, when only Jobicy ran. Now: "Current status" above.* **No coverage is claimed for a source that has not run in production.** What one test import of the other four contained is in [GLOBAL_DISCOVERY.md](GLOBAL_DISCOVERY.md).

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

**Nigeria and other African markets:** none of the implemented sources is shown to cover Nigeria at useful volume. Greenhouse/Lever coverage depends entirely on which employers the owner selects (and obtains permission from); Jobicy covers remote roles whose region includes the candidate; Adzuna's African coverage could not be verified. Connectors for MyJobMag (four countries) and Hot Nigerian Jobs are ready and wait for the publishers' permission; they would be the first sources with useful volume in Africa. Jobberman and BrighterMonday forbid copying. Measuring real coverage requires an approved, enabled source and a supervised trial run.

## Activation procedure
For any live source, in order:

1. **Owner decision** recorded in writing (issue or PR comment) with the evidence the assessment requires: for Greenhouse/Lever, each employer's permission; for Adzuna, an executed licence; for Jobicy, acceptance of its attribution and link terms.
2. **Code review**: for an employer add an `EmployerAuthorization` (docs/SOURCE_PERMISSIONS.md; it also configures the board, so skip step 3). For any other source add its key (e.g. `adzuna-za`, `jobicy-emea`) to `APPROVED_SOURCES` in `apps/api/src/screed_api/ingestion/approvals.py` and update this document's status. Merging this change is the approval.
3. **Configuration** (environment, never committed):
   - Greenhouse: `INGESTION_GREENHOUSE_BOARDS=[{"token":"<board_token>","company":"<Employer name>"}]`
   - Lever: `INGESTION_LEVER_SITES=[{"token":"<site>","company":"<Employer name>","region":"global"}]`
   - Adzuna: `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` (secret store only), `ADZUNA_COUNTRIES=["za"]`
   - web3.career: `WEB3CAREER_API_TOKEN`; USAJOBS: `USAJOBS_API_KEY`, `USAJOBS_EMAIL` (secrets of the GitHub `production-worker` environment)
   - Jobicy: optional `JOBICY_GEO=["emea"]` (empty = all regions, source key `jobicy`)
4. **Adzuna only**: add the per-advert "Adzuna" label to search and match cards before enabling.
5. **Deploy, then switch it on.** Nothing starts by itself. Follow [GLOBAL_DISCOVERY.md](GLOBAL_DISCOVERY.md), then enable the source with `POST /v1/admin/sources/{source_key}/status {"enabled": true}`.
6. **Check** in `GET /v1/admin/sources/readiness` that no blocker remains, then watch the first run and its rejections in `/v1/admin/runs`, and disable with a reason if anything is wrong. After the first successful run, review `GET /v1/admin/coverage?source_key=<key>` as described in `docs/SOURCE_COVERAGE.md`.

To withdraw a source: disable it with a reason (immediate), then remove it from `APPROVED_SOURCES`. Listings already ingested are kept with provenance; deleting them (e.g. Adzuna on licence termination) is a destructive database operation that needs owner approval.

## Source review register
Moved to [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md), which is generated from the code so that the two cannot disagree.

Source selection also depends on unresolved product decisions (launch countries and job categories — see `docs/DECISIONS.md`).

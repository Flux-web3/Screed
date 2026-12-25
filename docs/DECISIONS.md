# SCREED Decision Log

This log separates current direction from proposals and open decisions.

## Accepted direction

### D-001 — Product identity
SCREED is the product name.

### D-002 — Product surfaces
SCREED has a standalone responsive website, a Telegram Mini App using that same website, and a Telegram bot for onboarding and notifications.

### D-003 — One backend and canonical data model
The website, Mini App and bot share one backend and central job catalogue.

### D-004 — No workflow automation platform dependency
Core scheduling, ingestion, matching and notifications will be implemented in SCREED-owned application code. n8n, Zapier and Make are not required runtime dependencies.

### D-005 — Public source repository
The owner intentionally created Flux-web3/Screed as a public GitHub repository.

### D-006 — PostgreSQL and Neon initial target
PostgreSQL is the initial database model and Neon is the initial provider target. Production plan/capacity is not approved and must be based on measured workload.

### D-007 — Modular monolith
Use one web application, one API and a separately deployed worker initially. Do not introduce microservices without evidence.

### D-008 — Ingestion lives in the backend package; the worker is a separate process
Implemented in Build 2. The ingestion framework is a module of `screed_api` (`screed_api.ingestion`) so the API and the worker share models and business logic (modular monolith, D-007). The worker is a separate *process/deployment* that imports it; it is not a separate codebase. Trade-off: one Python package to version; avoids duplicating models across services.

### D-009 — Conservative deduplication
Implemented in Build 2. Within a source: external ID, else canonical URL. Across sources: only equal job-specific canonical URLs with the same resolved company. No title/fuzzy matching. Company names keep legal suffixes. Trade-off: some true duplicates remain separate; false merges (worse for users and provenance) are avoided. Fuzzy evidence can be added later as an explicit, tested rule.

### D-010 — Run exclusivity and recovery without advisory locks
Implemented in Build 2. A partial unique index allows one `running` run per source; runs heartbeat per page and are reclaimed as `failed/abandoned` after `INGESTION_STALE_RUN_AFTER_SECONDS`. Session-level advisory locks were rejected because they do not survive Neon's transaction-mode pooler.

### D-011 — Source authorization declared in code, enabled by operators
Implemented in Build 2. Approval status is part of the connector (reviewed change); `sources.is_enabled` is the operational kill switch; live sources register disabled. Fixture sources are refused when `ENVIRONMENT=production` unless explicitly allowed.

### D-012 — Primary source owns canonical job content
Implemented in Build 2. The listing that created a job owns its content fields; other sources keep their own listing snapshots. Field-level merging across sources (with provenance per field) is deferred to the job-intelligence batch.

### D-013 — Stacked delivery while Build 1 is unmerged
Build 2 is developed on a branch stacked on the verified Build 1 head (`9d8a2ea`, PR #2) and its PR targets `build/1-api-neon-foundation`, so its diff contains only Build 2. When PR #2 merges, the Build 2 PR is retargeted to `main`. Nothing is merged without owner authorization.

### D-014 — Deterministic, versioned enrichment with source precedence
Implemented in Batch 2. Enrichment is rule-based and versioned (`CLASSIFIER_VERSION`). A value the source published always wins; inference only fills gaps, at confidence ≥ 0.5, for whitelisted fields; extracted text must appear verbatim in the source; per-field provenance is stored. An `Extractor` protocol allows a future model-based extractor under the same guards, but **no AI provider is selected** — that remains an owner decision. Rationale: explainable, reproducible results and no fabricated job facts.

### D-015 — Lifecycle closes, never deletes; only full snapshots prove absence
Implemented in Batch 2. Jobs move `open → possibly_stale → closed` (`expired`/`delisted`/`unverified`) using thresholds `LIFECYCLE_STALE_AFTER_HOURS` (72) and `LIFECYCLE_CLOSE_AFTER_DAYS` (21). A listing is marked missing only after a successful run of a connector that declares `full_snapshot`; partial/failed runs prove nothing. Job rows are kept for history and deduplication. The thresholds are engineering defaults, adjustable by configuration, pending product review.

### D-016 — Search in PostgreSQL; migration-only search objects
Implemented in Batch 2. Full-text search uses a generated weighted `tsvector` with a GIN index (`english` configuration), skills use JSONB GIN, location uses `pg_trgm`. No external search service. The generated column and operator-class indexes are owned by the migration and excluded from autogenerate (`screed_api.db.search`). Revisit only when measured query plans or relevance demand it.

### D-017 — Keyset pagination by default, bounded offsets for ranked orderings
Implemented in Batch 2. `recent` uses `(listed_at, id)` keyset cursors; `relevance` and `salary` use offsets capped at 1000. Cursors are opaque, bound to their ordering and validated. Salary ordering/filtering is per currency with fixed annualization multipliers and no currency conversion (open decision: salary normalization and currencies).

### D-018 — Database-backed scheduler with leases, not a queue service
Implemented in Batch 2. Schedules and history live in PostgreSQL (`scheduled_tasks`, `task_runs`, `worker_heartbeats`); claims use `FOR UPDATE SKIP LOCKED` plus an expiring lease (no session advisory locks — PgBouncer transaction mode). The worker sleeps until the next due task and releases connections so Neon can suspend. No Redis/queue/workflow platform is required (D-004). Revisit if task volume outgrows a table-based scheduler.

### D-019 — Synthetic data is labelled and never served in production
Implemented in Batch 2. Jobs from fixture sources carry `is_synthetic = true`, exposed in every API response; when fixtures are not allowed (production) synthetic jobs, their companies and fixture sources are excluded from all public endpoints and fixture ingestion is not scheduled.

### D-020 — Interim operator authentication and abuse controls
Implemented in Batch 2. Admin endpoints use a single bearer token (`ADMIN_API_TOKEN`, off when unset) until accounts and roles exist; public endpoints use an in-process per-IP token bucket. Both are documented as interim; per-user roles and a shared/edge rate limiter are expected with Batch 3 / Batch 7.

### D-021 — Built-in email + password authentication (provider decision still open)
Implemented in Batch 3 (`screed_api.auth`). Accounts use email + password with **Argon2id** hashes (`argon2-cffi`, library defaults: 64 MiB, t=3, p=4; rehashed on login when parameters change). Hosted providers (Neon Auth, Supabase Auth, Clerk, Auth0) were considered and not adopted: they add a paid or external dependency, would split identity from the SCREED-owned database, and the Telegram identity must be first-class anyway. The model keeps credentials separate from identities, so an external or OAuth provider can be added later without migrating users. **Owner decision still open:** whether to keep built-in auth for launch or adopt a provider (no paid service was introduced).

### D-022 — Opaque bearer session tokens, stored only as digests
Implemented in Batch 3. Login returns an opaque random token (`scr_s_` + 256 bits); only its SHA-256 digest is stored, so a database leak does not yield usable sessions. Sessions have an absolute lifetime (`AUTH_SESSION_TTL_HOURS`, 720) and an idle timeout (`AUTH_SESSION_IDLE_TIMEOUT_HOURS`, 168), are individually revocable, capped per user (oldest revoked beyond `AUTH_MAX_SESSIONS_PER_USER`), and all revoked on password change/reset or account disable. Bearer headers (not cookies) were chosen because the same API serves the website, the bot backend and the Mini App; CSRF protection is therefore not needed, and CORS never enables credentials. JWTs were rejected: they cannot be revoked without the same server-side lookup. Revisit cookie sessions if the website needs SSR with HttpOnly cookies.

### D-023 — Enumeration-safe account flows; email delivery deferred
Implemented in Batch 3. Registration and password-reset requests always answer 202 with the same body; a duplicate registration creates nothing and instead emails the existing owner. Login failures, lockouts and unknown accounts all return the same 401 and verify against a dummy hash for comparable timing. One-time tokens (`scr_t_`, verification 48 h, reset 30 min) are single-use, digest-only and superseded by newer ones. Emails go through a `Mailer` interface after the transaction commits; **no email provider is chosen**, so the default `NullMailer` logs only the message kind (never the link). Consequently `AUTH_REQUIRE_VERIFIED_EMAIL` defaults to false; enabling it requires an owner-approved provider.

### D-024 — Identity model separate from credentials; Telegram linking is a contract only
Implemented in Batch 3. `users` (account + status) ← `user_identities` (provider ∈ email/telegram/oauth, unique `(provider, provider_subject)`, at most one email and one Telegram identity per user) and `user_credentials` (password hash, lockout state). `auth.service.link_identity` is the only way to attach a non-email identity and must only be called after a provider-specific verifier has proven ownership (Telegram login widget / Mini App init-data validation, Batch 4–5). *Batch 4 update:* the bot deep-link challenge (D-030) is now the Telegram verifier; Mini App init-data validation remains Batch 5.

### D-025 — Named preference profiles with a versioned criteria document
Implemented in Batch 3. A user may keep up to `MATCH_MAX_PREFERENCE_PROFILES` (5) named profiles, exactly one default (partial unique index). Criteria are a validated JSONB document with `schema_version` (=1) using the Batch 2 taxonomy values (seniority, employment type, work mode, job function, canonical skills); a SHA-256 fingerprint of the normalised document versions it. Updates increment `version`; clients may send `expected_version` for optimistic concurrency (409). Notification settings are stored and validated but **not delivered**; no frequency or cap defaults are invented (owner decision). *Batch 4 update:* delivery controls moved to the account level (D-029); a profile now only carries `include_in_alerts`, an optional `min_score` and a job-function filter.

### D-026 — Deterministic, explainable matching engine
Implemented in Batch 3 (`screed_api.matching.engine`). A pure function scores ten dimensions with configurable integer weights (title 20, function 10, skills 20, seniority 10, employment type 5, work arrangement 10, location 10, salary 7, freshness 5, quality 3) over the dimensions the user expressed a preference for; unknown job data scores 0 and is reported as missing information. Hard constraints (closed job, excluded skill/keyword, employment type, remote-only conflict, country without relocation, strict salary floor) are evaluated separately and make a job ineligible. A title-only match is capped at 74 (cannot be strong); no title/function/skill overlap caps at 49 (weak). Categories: strong ≥ 75, partial ≥ 50, weak, insufficient information (no relevance criteria, or ≥ 40 % of preference weight unknown), ineligible. Salaries are compared only in the same currency (annualised); there is **no currency conversion**. Every result carries `model_version` = base version + digest of the configuration, so any weight change invalidates stored matches.

### D-027 — Stored matches with fingerprints; stale matches are never served as current
Implemented in Batch 3. `job_matches` stores score, category, explanation, model version, preference fingerprint and job version (`jobs.content_changed_at`, a new marker bumped only by material content, enrichment or status changes — `updated_at` is touched by every ingestion run). Recommendations return only rows whose model version, fingerprint and job version still equal the live values, for jobs still listed. The worker task `maintenance:matching` refreshes due profiles incrementally (only jobs changed since the watermark, with 1 h overlap) and fully when inputs/model change or daily; users may trigger a rate-limited synchronous recalculation. Ineligible results and scores below `MATCH_MIN_STORED_SCORE` are not stored.

### D-028 — Export, deletion and retention for account data
Implemented in Batch 3. `GET /v1/me/export` returns all personal data (no hashes or token digests). `DELETE /v1/me` (password re-confirmation) hard-deletes the user and cascades to identities, credentials, sessions, tokens, profile, preferences, saved jobs and matches; security audit events are kept with `user_id` set to NULL and hold no personal data or secrets. Expired/revoked sessions and used tokens are pruned after 7 days; audit events after `SECURITY_AUDIT_RETENTION_DAYS` (365). Saved jobs are soft-unsaved (history kept); catalogue jobs referenced by saves cannot be deleted (`RESTRICT`).

### D-029 — Account-level alert settings; launch defaults confirmed by the owner
Implemented in Batch 4. Delivery controls (enabled, pause, frequency, minimum score, daily cap, quiet hours, time zone) live in `user_notification_settings`, one row per user; `NULL` means "use the configured default", so operators can change defaults without rewriting user data. Alerts are **opt-in**: neither creating an account nor linking Telegram enables them (`enabled` defaults to false). *Owner-confirmed launch defaults (Batch 4 follow-up):* frequency `immediate`, **minimum match score 50** (the owner set 50 rather than the earlier provisional 75, so partial matches qualify), at most 10 alerts per rolling 24 h, the user's IANA time zone with UTC as fallback, daily digests at 09:00 local and weekly digests on Mondays at the same time, no quiet hours unless the user sets them. Every value can be changed by the user (API and bot); `NULL` keeps following the configured default (`NOTIFY_DEFAULT_*`). Operational limits: jobs listed within 7 days for first alerts, alerts expire 72 h after creation (digest items 72 h after their digest). These are product defaults, **not commercial entitlements**. Profiles keep `include_in_alerts`, an optional per-profile `min_score` (wins over the account value) and a job-function filter. Migration 0005 converts Batch 3 profile documents (which never delivered anything) to this shape. **No plan restrictions:** every user has the same capabilities; there is no subscription, tier or billing logic (owner decision, Batch 4 follow-up).

### D-030 — Telegram linking by single-use deep-link challenge
Implemented in Batch 4. A signed-in user calls `POST /v1/me/telegram/link` and gets `https://t.me/<bot>?start=<code>`: 192 random bits, stored only as SHA-256, valid 10 minutes, superseding older codes, at most 5 per hour per user. The bot consumes it from `/start <code>` in a **private** chat, locking the row (`FOR UPDATE`) so a code links once. The Telegram user id comes from the webhook update (authenticated by the webhook secret), never from a client payload. A Telegram account already linked elsewhere, an account already linked to another Telegram user, or a group chat counts as a failed attempt; the code is refused after 3. Unlinking (API or bot with confirmation) deletes the identity, revokes the channel and cancels queued alerts, but keeps the account, preferences, saved jobs and notification history. Login with Telegram (widget/Mini App) is not implemented.

### D-031 — Webhook delivery of updates, with idempotent storage
Implemented in Batch 4. Production uses Telegram webhooks, not long polling. `POST /v1/telegram/webhook` answers 404 unless a token and secret are configured, checks `X-Telegram-Bot-Api-Secret-Token` in constant time, bounds the body, records `update_id` in `telegram_updates` (`ON CONFLICT DO NOTHING`, pruned after 7 days) in the same transaction as the bot's state change, and sends replies after the HTTP response. Replies are best effort and never retried, so a Telegram outage cannot cause redelivered (duplicate) updates. Registration is an operator action (`screed-telegram set-webhook`) and has **not** been performed.

### D-032 — Notification pipeline on the existing worker, with a database outbox
Implemented in Batch 4. Three worker tasks (no n8n, Zapier or Make): `notifications:generate` (stored matches → `notifications`, every 15 min), `notifications:deliver` (every 5 min), and `notifications:maintenance` (hourly: expiry, lease recovery, pruning, health). Generation and delivery are scheduled **only when `TELEGRAM_BOT_TOKEN` is set**, so an unconfigured deployment does not poll the database (Neon compute). Generation decides eligibility in SQL per batch of users, never holds a network call, and uses a per-user watermark with one hour of overlap. Each notification keeps the user, job, profile, match, channel, kind, eligibility decision, score, template version, timestamps, status, attempts, provider message id and a sanitized error; every status change is appended to `notification_transitions`.

### D-033 — Deduplication by (user, job, episode); one coalesced update alert for material changes
Implemented in Batch 4. `uq_notifications_user_job_episode` makes a second notification for the same job impossible, whatever the number of matching profiles (the best score wins) or concurrent generators. The episode is `first`, or `reopen:<time>` after a closed job is listed again (ingestion records `jobs.reopened_at`), which yields one `job_reopened` alert. *Batch 4 follow-up (owner decision):* a **material change** yields a `job_updated` alert (episode `update:<time>`, migration 0006). Material facts are salary amount, currency or period; country, city or location text; work arrangement; employment type; closing date; skills; required and preferred qualifications — normalized (`notifications/facts.py`: case, whitespace, list order, punctuation and decimal formatting do not count), so description wording, formatting, URLs and tracking parameters never trigger one. The baseline is the facts snapshot stored on the user's last **delivered** alert for that job (`notifications.job_facts`, captured at claim), so only users who received an alert are eligible and rows from before 0006 (no snapshot) never trigger one. All first-alert eligibility rules apply except the listing-age limit, and the match must be **current** (recalculated for the job's present content): a stale match produces nothing at generation and makes a queued update wait (`awaiting_rescore`, 15 min) at claim; a match that no longer qualifies cancels it (`no_longer_matching`). Cooldown: no update while any alert for that user and job is queued or processing, and none within `NOTIFY_UPDATE_COOLDOWN_HOURS` (24) of the last delivered update; changes made meanwhile are **coalesced**, because the diff is always against the last delivered snapshot and a queued update recomputes its changes at claim (cancelled as `change_reverted` if nothing differs any more). Update alerts count towards the daily cap. A partial unique index (`uq_notifications_one_inflight_update`) keeps concurrent generators to one in-flight update per user and job; reopen and first-listing behaviour is unchanged (an update is never generated for a job reopened after the baseline; the reopen alert covers it).

### D-034 — Delivery with leases; sent only on Telegram confirmation
*Amended by D-097: an alert whose outcome is unknown is no longer sent again.*

Implemented in Batch 4. Delivery claims due rows with `FOR UPDATE SKIP LOCKED`, re-checks them (account active, alerts on and not paused, active channel, job open, quiet hours, rolling daily cap), sets a 5-minute lease and commits **before** calling Telegram. The outcome is recorded in a separate short transaction, guarded by status and lease owner; `sent` requires a Telegram `message_id`. Temporary errors retry with exponential backoff (60 s doubling to 1 h, `retry_after` honoured, at most 6 attempts); 429 pauses the whole sender and does not use up an attempt; blocked bot or missing chat fails permanently and marks the channel `blocked` (cancelling queued alerts) until the user writes to the bot again; formatting and other 400 errors fail permanently; a rejected token stops the run. Exactly-once is not possible with the Bot API; D-097 says what happens when the outcome is not known.

### D-035 — Rate limiting and backpressure in the sender
Implemented in Batch 4. A per-process `SendThrottle` keeps under 20 messages/s globally (configurable, ≤ 30) and 1 s between messages to one chat, and pauses after a 429 for `retry_after`. Each delivery run is bounded (500 messages, 240 s, batches of 50). When a pause would exceed the remaining time, unsent claimed rows are handed back (`pending`, attempt not counted). With several worker processes the global limit is per process; operators should run one delivery worker or lower the rate accordingly.

### D-036 — HTML message templates with strict escaping
Implemented in Batch 4 (`tg-alert-1`). Messages use Telegram HTML; every dynamic value is escaped, only `<b>`, `<i>` and `<a href>` with http(s) URLs are produced, missing fields are omitted (never shown as known), and messages stay within 4096 characters. Alerts carry Apply, Why this match?, Save and View on SCREED buttons (the last only when `PUBLIC_WEB_URL` is set). Digests list at most 10 jobs per message.

### D-037 — Next.js + React + TypeScript for the website and Mini App
Accepted in Batch 5. One Next.js (App Router) application serves the website and the Telegram Mini App, with shared components, routes, design tokens and API types.

Why Next.js:
- server rendering gives SEO and fast first paint for public job pages;
- route handlers give a same-origin backend-for-frontend without another service;
- it has a large ecosystem.

Pinned exactly in `package-lock.json`: Next 16, React 19 and TypeScript 5.9 (TypeScript 7 was skipped for tooling compatibility). Types are generated from the FastAPI OpenAPI export with `openapi-typescript`, and business rules stay in the API. Alternatives: a Vite SPA (weaker SEO, needs a separate BFF) and Remix (smaller ecosystem).

### D-038 — Same-origin BFF with HttpOnly cookie sessions
Accepted in Batch 5. The browser never sees API tokens: they live in an HttpOnly cookie set by Next.js route handlers, and browser calls go through an allow-listed proxy. State changes need a custom CSRF header plus a same-origin check.

Alternatives:
- bearer tokens in `localStorage` (exposed to XSS; forbidden by the directive);
- CORS calls from the browser to the API (cross-site cookies and a wider attack surface).

Cost: one extra hop per browser action.

### D-039 — Mini App sign-in only for already-linked Telegram identities
Accepted in Batch 5. The API validates raw `initData` with Telegram's HMAC procedure, a freshness window (default 1 h) and strict parsing. It signs in only an identity already linked through the bot's single-use code flow (D-030), and never creates or attaches accounts from init data. Unlinked users are shown how to link.

Ed25519 third-party validation is not used, because SCREED holds the bot token. Mini App sessions use `SameSite=None; Secure; Partitioned` cookies so they work in Telegram Web's frame.

### D-040 — JobPosting structured data only for verified genuine listings
Accepted in Batch 5. JSON-LD is emitted only for listings that are non-synthetic and open, and that have a description, a publication date, a company and a place (or remote with a country). It uses only API facts. Unknown salary, closing date and employment type are omitted, never guessed.

Synthetic, closed and incomplete listings get none. Private pages are `noindex`. The sitemap lists only the public entry points (home and search); job pages are discovered through search.

### D-041 — Frontend testing against a contract-checked mock API
Accepted in Batch 5. The end-to-end tests run the production build against an in-memory mock API. Contract tests validate the mock's responses, the frontend's enums and the preference payloads against `openapi.json` with Ajv. CI also fails when `openapi.json` or the generated types are stale, so the mock cannot drift silently from the real API.

The real API is covered by its own PostgreSQL test suite. No live-environment verification is claimed.

### D-042 — Live-source approval is a reviewed code change, per source key
Accepted in Batch 6. `APPROVED_SOURCES` in `ingestion/approvals.py` lists approved source keys; it is empty. Approval is per source key (per employer board for Greenhouse and Lever, per country for Adzuna, per region for Jobicy), so permission from one employer never covers another. Configuring a board only registers it as `pending_review` and disabled. The admin kill switch can disable any source but can enable a live source only when its code-level status is `approved` (409 otherwise).

### D-043 — Provider terms gate attribution and structured data
Accepted in Batch 6. Each source policy carries `attribution_text`, `attribution_url`, `structured_data_allowed` and `terms_reviewed_on`. The API exposes them on every listing; the website links the attribution and emits JobPosting JSON-LD only when every present listing's source allows structured data (all live sources: not allowed until confirmed). Some providers (Himalayas, Remotive) explicitly forbid passing listings to search engines.

### D-044 — No inferred salaries or dates from aggregators
Accepted in Batch 6. Adzuna salaries lack a stated currency and period and may be predictions, so they are kept in listing metadata (`salary_reported`) and never become job salary fields. Adzuna `created` and Lever `createdAt` are kept in metadata, not used as publication dates. Work mode comes only from an explicit provider field or the whole words "remote"/"hybrid" in the provider's own location label.

### D-045 — Full-snapshot lifecycle only for complete employer boards
Accepted in Batch 6. Greenhouse and Lever return an employer's complete current board, so they are `full_snapshot` sources: listings absent after a fully successful run are marked missing. Adzuna (incremental by days) and Jobicy (7-day publication window; its docs say absence does not mean closure) are not, so absence never closes a job. A failed or partial run never marks anything missing (D-015, unchanged).

### D-046 — Minimum run interval per source; no new infrastructure
Accepted in Batch 6. Connectors declare `min_run_interval_seconds` (Jobicy 2 h, Adzuna 1 h), and the scheduler uses the larger of that and `WORKER_INGESTION_INTERVAL_MINUTES`. Existing leases, one-running-run-per-source, rate limiter and retry policy are reused; no Redis, queue service or workflow platform was added. Three consecutive failures mark a source `failing` and log an `alert=source_failing` error once.

### D-047 — Shared rate limits in PostgreSQL, not Redis
Accepted in Batch 7. Per-process token buckets let N API instances allow N× the limit. Limits now live in `rate_limit_counters`:
- a sliding-window counter (previous + current window), updated by one atomic `INSERT … ON CONFLICT DO UPDATE … RETURNING`;
- keys are HMAC-SHA-256 under `RATE_LIMIT_HASH_SECRET`, so no raw IP or email is stored;
- expired rows are pruned by the worker.

Redis was rejected. It would be a new paid or always-on service, and at SCREED's traffic one indexed upsert per limited request is cheap.

On a database error the limiter fails open and logs a warning. A database outage already fails the request's own work, and failing closed would add a second outage mode.

`RATE_LIMIT_BACKEND=memory` remains for local development only.

### D-048 — Provider-independent email; "unavailable" is reported, never hidden
Accepted in Batch 7. The `Mailer` interface has four backends: `none` (default), `memory` (tests), `file` (local `.eml`) and `smtp` (any provider; TLS required). No provider is chosen; that is an owner decision.

With `none`, the following state that no email was sent:
- the register, reset and verification responses;
- their `email_delivery` field;
- `GET /v1/capabilities`;
- the website.

Delivery outcomes are logged with the message kind, outcome and recipient domain only.

### D-049 — Production startup guard
Accepted in Batch 7. With `ENVIRONMENT=production`, the API, worker, ingestion and Telegram CLIs, and the web server refuse to start on unsafe or missing security settings. They report variable names only. Unsafe configuration can therefore never fall back silently to development defaults. Tests and local servers are unaffected. `SCREED_LOCAL_TEST_MODE` lets the web test harness run a production build on plain http and must never be set in a deployment.

### D-050 — Liveness, readiness and operational health are separate
Accepted in Batch 7.
- `/health/live` never touches the database. It is what Render polls, so Neon can scale to zero.
- `/health/ready` checks connectivity and the migration head, and returns 503 if either fails. It is used after deploys and by sparse monitoring.
- `/v1/admin/health` (admin token) reports operational state with reason codes. It shows no secrets or personal data, and counts configuration problems rather than listing them.

### D-051 — Authenticated client-address relay from the website to the API
Accepted in Batch 7. On Render's free plan the website must call the API's public URL, so the API's "rightmost `X-Forwarded-For`" is the web server's own address. The website therefore sends `X-Screed-Client-IP` with a shared secret (`X-Screed-Relay-Secret`).

The API accepts the address only when:
- the secret matches (constant-time comparison);
- the value parses as an IP address.

Otherwise it falls back to the existing rules. The exact proxy chain on Render must be verified on a staging deploy.

### D-052 — Free-plan Blueprint; no paid service without the owner
Accepted in Batch 7.
- `render.yaml` declares only free web services, with `autoDeploy: false`. The background worker is excluded because it would be paid; its options are documented.
- Migrations are a separate reviewed step, because pre-deploy commands are paid.
- CI validates the Blueprint: no committed secrets, free plans only, known variables, values that pass the guard.
- Nothing has been applied.

### D-053 — Migrations take a PostgreSQL advisory lock
Accepted in Batch 8. `migrations/env.py` takes `pg_advisory_xact_lock` inside the migration transaction. Two concurrent `alembic upgrade` runs (two deploys, or a deploy plus an operator) previously raced and one failed with "already exists". Now the second waits, then finds nothing to do. The lock is transaction-scoped, so a crashed run cannot leave it behind. Historical migrations are unchanged.

### D-054 — The worker refuses a schema that is behind its code
Accepted in Batch 8. `screed-worker run` and `once` check the migration state before doing anything and exit with code 3 (`schema_not_ready`) when the database is `pending` or `not_migrated`.
- **The scheduled run fails too** (owner decision, 24 December): `batch` exits with 3 and the workflow keeps that code. A run that did no work is not a success. The worker never applies migrations; that stays a separate, approved step.
- A database that is `ahead` (a rolled-back release) only logs a warning, because migrations are additive.
- Readiness and the worker share `db/migration_state.py`. It also finds `migrations/` from the working directory, so a non-editable install (Render) no longer reports `unknown`.

### D-055 — The worker waits out database outages
Accepted in Batch 8. `run_forever` used to exit on the first connection error. It now treats `DBAPIError`/`DisconnectionError` as an outage:
- logs the error class only;
- drops pooled connections;
- retries with capped exponential backoff and jitter (5 s doubling to 300 s).

Correctness still rests on leases: a result that could not be recorded leaves the lease, and the task reruns after expiry (at-least-once). `once` always records its stop.

### D-056 — Logical backups with a verifiable manifest; restores only into empty databases
Accepted in Batch 8. `python -m screed_api.recovery` wraps `pg_dump -Fc` and `pg_restore --single-transaction --exit-on-error`:
- A manifest of per-table counts and md5 checksums, constraints, indexes and revision makes "restored correctly" checkable.
- `verify` checks foreign-key orphans, key duplicates, unvalidated constraints and migration state.
- Credentials reach the tools only through libpq environment variables.
- The tool refuses to restore into a database that has tables. Replacing live data (Neon instant restore, or switching the database URL) is an owner-approved step in `docs/RECOVERY.md`, not something code does.

Neon instant restore remains the first choice for recent mistakes; dumps cover data older than the history window (6 h on Free) and provider moves.

### D-057 — Retention classified; heartbeat pruning added; no user-data policy changed
Accepted in Batch 8. Every pruning rule is classified in `docs/RECOVERY.md` as either a safe engineering default (operational data) or a period that needs owner or legal approval (personal data).
- One gap was fixed: `worker_heartbeats` grew by a row per worker start. Rows of workers silent for `WORKER_HISTORY_RETENTION_DAYS` are now pruned with the other worker history.
- `source_runs` (provenance) and all user data keep their current behaviour, pending owner decisions.

### D-058 — Source readiness is a view; unknown is never approval
Accepted in Batch 9. `ingestion/readiness.py` records, per provider family, only facts that `docs/SOURCES.md` documents:
- credentials;
- commercial-use, employer-permission, attribution and application-link requirements;
- structured-data permission;
- documented geography, country basis and rate limits;
- evidence required and activation blockers.

Anything not verified is `unknown` (never `no`). `GET /v1/admin/sources/readiness` combines these facts with the existing run gate (`not_runnable_reason`) and the code-level authorization. It approves and enables nothing.

The authorization model is unchanged: code-level approval (`APPROVED_SOURCES`, still empty) plus the operator kill switch. Approval still registers a source disabled (state `approved_disabled`).

### D-059 — Coverage counts only real listings; no composite score; no new index
Accepted in Batch 9. `GET /v1/admin/coverage` and `/coverage/quality` aggregate in PostgreSQL. The full counting rules are in `docs/SOURCE_COVERAGE.md`.
- **Eligible listing:** a live source **and** a non-synthetic job.
- **Job and listing counts are separate:** job level is distinct jobs, listing level is `job_sources` rows.
- **Country:** known only from a two-letter upper-case `country_code`, which connectors set from structured fields and never infer. Everything else is unknown.
- **No eligible data:** "not measurable" with null metrics, not zeros.
- **No composite source-quality score:** the underlying counts are exposed.

Query plans on 20,000 generated listings showed scans with hash or group aggregates, the right plan for whole-catalogue counts, and index use for windowed run queries. So no migration or index was added. A scheduled snapshot is the planned answer if real volumes make the live report slow.

### D-060 — Operator console signs in with the API admin token, kept only in an /admin cookie
Accepted in Batch 9 as an interim operator surface. The web app had no admin UI and SCREED has no admin role, only the API's `ADMIN_API_TOKEN`.

How the console works:
- It is off unless `SCREED_ADMIN_UI_ENABLED=true`.
- The operator enters the admin token. The web server verifies it with the API, then stores it only in an `HttpOnly`, `Secure` (in production), `SameSite=Strict` cookie with `Path=/admin` and an 8-hour lifetime.
- Sign-in and sign-out require same-origin requests with the CSRF header.
- The console is read-only, not linked anywhere, `noindex`, `no-store`, and absent from the Mini App.
- The public BFF proxy still refuses admin paths.

Why: the alternative was giving the web server the admin token. Anyone who could reach `/admin` would then be an admin unless a second authentication system were added, which would weaken, not preserve, the existing model.

Trade-offs, for the owner:
- The shared token identifies no individual operator.
- Rotating it signs every operator out.

Per-operator admin accounts are an open decision.

### D-061 — Runtime Python dependencies are pinned in a lock file
Accepted in Batch 10. `render.yaml` used to run `pip install .`, which resolves the newest versions allowed by `pyproject.toml` at deploy time. A deploy could therefore run dependency versions CI never tested. `apps/api/requirements.lock` now pins every runtime package. Render and CI both install it, CI proves the lock alone runs the app, and `pip-audit --strict` checks it on every commit. Development tools stay unpinned and constrained by the lock.

### D-062 — The website's platform health check never calls the API
Accepted in Batch 10. Render's health check for `screed-web` was `/`. That page lists jobs from the API, so every check would wake the API and Neon and keep both from sleeping (cost on the free plans). `/healthz` reports only that the Next.js process is up and its commit. Whether the website reaches the API is checked by `release verify`, on demand.

### D-063 — Deploys go through one gated, manual workflow; nothing deploys on push
Accepted in Batch 10. `.github/workflows/deploy.yml` is manual only, needs a typed confirmation and the `production` environment's reviewers. It refuses a commit that is not on `main` or lacks a successful run of every CI job, and it refuses to migrate without a named restore point. It deploys code only after the migration succeeds and confirms each service serves the requested commit before verifying. Render's `autoDeploy` stays off. Nothing is rolled back automatically: an automatic data rollback would be destructive, and a code rollback is the same workflow run with the previous commit. A test asserts the gates and their order.

### D-064 — Monitoring uses the API's own admin health and a scheduled GitHub workflow
Accepted in Batch 10. No paid monitoring service. `/v1/admin/health` detects the release-relevant failures, adding source-authorization violations, database growth and the API's recent 5xx count. The hourly **Production monitor** workflow alerts through GitHub's failure emails. The 5xx count is per process and in memory: a durable metric would need storage or a service, which was not justified at this stage.

### D-065 — No worker in production until a live source is approved
Recommended in Batch 10, pending the owner (gate G5). The free plan cannot run the worker, and while `APPROVED_SOURCES` is empty a worker has nothing to ingest and no real job to alert on. Before alerts are offered, a continuously running worker (option A, paid) is recommended. The scheduled-Actions option (C) was not implemented: it would put the production database URL and bot token into Actions secrets for a less reliable schedule.

### D-066 — Host the API and website on Vercel; Render removed
Accepted by the owner on 2026-12-22. The owner's single free Render workspace was suspended after another project used its 5 GB monthly bandwidth, and Render refuses a second workspace without a card; Koyeb's pricing page lists no free plan. Both apps now run as Vercel Hobby projects in `fra1`: the API as one Python function (`apps/api/index.py`), the website as Next.js. Git never deploys production; the gated workflow uploads the exact commit with a pinned Vercel CLI and labels it with `SCREED_RELEASE_COMMIT`. Trade-offs: Hobby is non-commercial (Pro needed once SCREED earns money), and the API has no always-on process (none was needed; the worker stays on GitHub Actions). `render.yaml` was deleted; older documents that describe Render are historical.

### D-067 — Telegram is the identity foundation; the website is a companion
The bot and the Mini App create or find the account from the verified Telegram user id (`ensure_account`). The website signs in with a bot-approved, single-use, 5-minute request (confirm word, approver-bound, hashes only). Email registration stays open as a secondary path and still links Telegram before the account area is used. A Telegram-only account with no data is released when its identity is linked to another account; one with data is never merged silently. See docs/TELEGRAM_FIRST.md.

### D-068 — Jobicy is the first approved live source
Accepted by the owner's merge of this change. Jobicy's published terms allow commercial use, storage and redistribution without a separate agreement, on condition of a linked credit and apply links to Jobicy's own job pages. The credit is therefore shown wherever a job is listed (web, Mini App, Telegram), driven by the source's policy. Approval does not enable it: an operator still switches the source on. Greenhouse, Lever and Adzuna stay unapproved.

### D-069 — Who may apply to a remote job is a fact, not a guess
A remote job's eligibility is stored as a scope: `worldwide`, `countries`, `regions` or `unspecified`, with the countries and regions the source names (migration 0016, `screed_api.geo`). A label with any part SCREED does not recognise is `unspecified`: a partial reading could wrongly exclude someone. All 150 labels in a full Jobicy pass (1,590 jobs, 2026-12-22) are recognised. Regions are read broadly (Europe is the continent), so a borderline country is shown the job.

Matching (`match-2026.12.2`): a remote job closed to all the user's countries is `ineligible`. A user who would relocate still sees it, capped at 74 (never "strong") with the reason. Unspecified eligibility is unknown, earns no points and is reported as missing. The country filter in search and saved searches now includes remote jobs open to that country.

### D-070 — Closed jobs nobody touched can be removed; off by default
A job is removable only when it has been closed and unseen for `JOB_RETENTION_DAYS` (30) **and** nothing refers to it: no save (even if later unsaved), application, notification, report, preparation plan, document, decided duplicate review or other job. Any foreign key to `jobs` added later protects the job automatically. Its own listings, match scores and undecided duplicate suggestions go with it. The rule is checked again inside the DELETE, under a row lock, so a save made at that moment wins. Until the owner sets `SCREED_JOB_RETENTION_ENABLED=true`, the daily prune only counts what it would remove (`job_retention` in the task run).

### D-071 — A job that left a seven-day feed is not stale
Jobicy's feed shows only the last seven days, and absence "does not mean it has closed". While a source with `feed_window_days` states a closing date still ahead, its job stays open, for at most 35 days after it was last seen (Jobicy listings run 30–31 days). Jobs without a closing date, and all other sources, age as before.

### D-072 — Storage and compute on Neon Free
Admin health reports a forecast from measured figures (`storage.forecast`) and turns degraded (`database_capacity_low`) when storage would run out. Measured on the real feed: 22.5 KB per job, 227 jobs a day, 31 days open. Neon Free allows 1 GB per project: without retention that lasts about 200 days; with it, the catalogue levels off near 13,900 jobs and 325 MB. This covers jobs, listings and indexes for one source; stored matches grow with users, which the live forecast includes. The scheduled worker runs twice an hour instead of four times: each run keeps the database awake for its own length plus five idle minutes, and Neon Free allows 100 compute hours a month (400 hours at 0.25 CU).

### D-073 — The worker does not need the webhook secret; alerts have their own switch
Only the API receives Telegram webhooks, so only the API and the Telegram operator tool require `TELEGRAM_WEBHOOK_SECRET`. The worker sends messages and needs just the bot token, which the workflow passes on only when the variable `SCREED_ALERTS_ENABLED` (of the `production-worker` environment, or of the repository) is `true`. Storing the token does not start alerts.

### D-074 — No daily cap; alerts are consolidated
Owner decision, replacing the cap in D-029. There is no limit on how many jobs a user may hear about. Everything due for a user goes out together, best match first, in one message, however many batches the worker works in. It continues in another message only when Telegram would not accept more: 4,096 visible characters (link addresses do not count), or 100 links and bold parts, which is 24 jobs with their usual links. Telegram does not publish that second limit; past it links stop working. No job, title or link is cut, numbering continues across the messages, and each message records its own outcome, so a part that failed is retried alone. A message that is too long is refused and recorded as failed, never as sent. A single "as soon as a match appears" alert keeps its full card and buttons. The column `user_notification_settings.max_per_day` is unused and kept so older code still runs; the API ignores the old field.

### D-077 — One design system and one workspace
The web app and the Mini App were redesigned on one stylesheet of tokens and components (`docs/DESIGN_SYSTEM.md`), with no UI library. No API contract, session or Telegram behaviour changed.
- **Navigation:** `lib/account-nav.ts` drives the sidebar, tabs, tab bar and "More" page.
- **`/dashboard` is now an overview; ranked jobs moved to `/matches`.** Bot buttons and links to `/dashboard` still work, and `start=matches` opens the new page.
- **Setup is guided at `/onboarding`.** No setup state is stored: each step is done when the profile data behind it exists. After registering, people continue there; linking Telegram is its first step.
- **"What to do next" is computed, not predicted:** from interview dates, overdue follow-ups, unreviewed resumes, stale matches and profile gaps, in that order (`lib/next-actions.ts`).
- **Theme** follows the device unless chosen; the choice is one optional cookie, `screed_theme`, set only when someone picks a theme and deleted by "Match device theme". It is described in the draft privacy notice.

### D-078 — The best of both designs
A second design pass (`docs/DESIGN_AUDIT.md`) audited the D-077 build and compared it page by page with its replacement. The owner chose to keep the original landing hero; the brand-blue button, hexagon scores and navy "Next step" also stay from the first build. Everything else uses the second.
- **No API change.** Limits found on the way are listed in `docs/DESIGN_AUDIT.md`, section 6.
- **The career map is not a score.** Each of its six sides has a yes/no test on real records (`lib/career-map.ts`).
- **Dates show in the reader's time zone** in the browser; the server still renders UTC.
- **Focused Mini App screens use Telegram's main button** and hide the tab bar meanwhile.

### D-079 — A Vercel schedule starts the GitHub worker; GitHub's schedule stays as fallback
GitHub started its half-hourly schedule 4–10 hours apart. A Vercel Schedule (not a legacy Cron Job, which Hobby limits to once a day) now calls a private function every two hours, and that function starts the existing `worker.yml`. Vercel holds no ingestion code and no database access. A trigger counts as successful only when GitHub names the run it created. It fires at minute 10 because Jobicy asks for passes away from minute 00; imports follow about every 3.5 hours, within Jobicy's advice of a few passes a day. The function lives in the website project because the FastAPI build emits no second function and Vercel's Python schedules are still experimental. Origin, times and run ID are stored in the existing `task_runs.details` and `worker_id`, so no migration was needed. GitHub access is a GitHub App through Vercel Connect (owner decision, replacing a stored personal token): each trigger gets a token that lasts at most an hour, limited to this repository and `Actions: write`, and no GitHub credential is stored in the project. It uses the documented REST call rather than the SDK, which would add 19 packages. Off until the owner authorises the connector and sets `SCREED_WORKER_TRIGGER_ENABLED=true`. Runbook: `docs/WORKER_SCHEDULING.md`.

### D-080 — Applications can be worked from the chat, and a reminder is sent once
From the CM-01 audit (`docs/CAREER_MANAGEMENT.md`). (D-079 is used by an open pull request.)
- **One reminder per time.** A follow-up or interview time that was reminded, or whose reminder the user cancelled, is not reminded again by an unrelated edit. Choosing a new time is what makes a new reminder.
- **A follow-up ends as sent or not needed**, with an optional channel, in the append-only history. It reuses the `follow_up_cleared` event, so no migration. SCREED records what the user did and never contacts an employer.
- **The bot acts on applications**: track a job, open one, change its status, record or move a follow-up. It uses the same service as the website, finds an application only together with its owner, and never shows notes or contacts in chat.
- **Workspace buttons open the Mini App**, where the user is signed in, not the website in a browser.
- **History names the surface** (website, Mini App or bot) from the session, not from anything the client sends.

### D-081 — An application begins before it is sent, and can be made again
Batch 2 of `docs/CAREER_MANAGEMENT.md`, migration 0017.
- **Interested and Preparing are not applied.** They have no applied date, and the database refuses a sent application without one. Analytics count only sent applications.
- **Tracking a job starts at Preparing.** Before, opening a job and choosing Track application recorded it as applied today, which was often untrue.
- **One open attempt per job, any number of closed ones.** Apply again creates a new record instead of reopening the old one, so the first attempt's dates and outcome survive.
- **Archive is reversible and read-only.** Deleting stays separate and permanent.
- **"Today" is the user's own day**, from the time zone in their alert settings.
- **The downgrade refuses** while rows use the new options. Losing a user's history silently is worse than a blocked rollback.

### D-082 — A vacancy from elsewhere is read, reviewed, then saved
Batch 3 of `docs/CAREER_MANAGEMENT.md`.
- **Nothing is an application until the user confirms it.** What was read is a draft, deleted after a week. Each value shows how sure the reading is and the words it came from. What was not found stays empty.
- **Fixed rules read the text, not an AI service.** The same text always gives the same answer, nothing leaves SCREED, and it costs nothing. The price is that unusual layouts give fewer values.
- **SCREED does not open a pasted link.** It is stored, compared with SCREED's own listings and with the user's applications, and the user adds the text. Fetching pages needs the owner's decision: sources differ in what they permit, and it adds a server-side request risk.
- **A picture is read on the user's device**, by an open-source recogniser this site serves itself. The picture is never uploaded. A PDF or Word file is read on the server and not kept.
- **The server decides where a value came from.** A client cannot claim that a value was read when the user typed it.
- **A captured vacancy is private.** It never becomes a public job. If SCREED lists the same link, the user may choose to link the two.

### D-083 — History is what happened, corrected in the open
Batch 3, migration 0018.
- **The user can record what happened elsewhere** (email, message, call, meeting, assessment, offer, note) with the day it happened. History is ordered by that day.
- **A correction is a new entry that points at the old one.** The history shows the corrected text and keeps the first version readable. "It did not happen" takes an entry back the same way. A status change can get another date or note, but is undone only by another status change.
- **Every entry says who recorded it and from where.** No employer reports to SCREED, and the page says that nothing in it is confirmed by one.
- **Contacts can be deleted for good.** History names only their role, so it holds no personal details after that.
- **The calendar and the timeline are read from existing records.** Neither has a table of its own, so they cannot disagree with the application.

### D-084 — Deleting, signing out and exporting work for Telegram accounts
Three production defects found in the release-readiness check, fixed together. No migration. (D-079 to D-083 belong to open branches.)
- **Deletion without a password.** Accounts created from Telegram have no password, so `DELETE /v1/me` always refused them. They now send `confirm: "DELETE"` from a session opened in the last 15 minutes; an older one gets 403 `reauthentication_required`. Without a password every session was opened by a sign-in Telegram verified, so a recent session is the proof a password would be. Accounts with a password still need it, even in the Mini App. `GET /v1/me` has a new `has_password` field.
- **What deletion leaves.** The user row's cascade removes every session on every device and all personal data. Security events and webhook records (`telegram_updates`, kept 7 days so a repeated update is ignored) stay without an owner. Opening the bot again creates a new, empty account.
- **Telegram cannot be unlinked when it is the only way to sign in** (409 `only_sign_in_method`, website and bot). The next Telegram sign-in would open a new account and leave the old one, with its data, out of reach of its owner. An account already in that state is told to connect Telegram again, and is not signed out. Unlinking also removes the Telegram id from webhook records, because a later deletion could no longer find them.
- **Two session cookies.** The website cookie and the Mini App's partitioned cookie share a name but are separate in the browser, and sign-out cleared only the first. Clearing now covers both, signing in one way clears the other, and sign-out ends every session token the browser sent. `/login` checks that a session is alive before skipping the form, because a browser signed out from another device was sent in circles.
- **Export follows the model.** `account_export.py` lists where each user table appears and why any column is left out. A test compares it with the database models, so a new table or column fails CI until someone decides. This added saved searches, job reports, identities, sign-in records, bot message records, alert history and match explanations. The response is streamed, because Vercel limits other responses to 4.5 MB.
- **Release order: API, then website.** The website reads `has_password`, which an older API does not send, so it would ask everyone to type DELETE and the older API would refuse. The deploy workflow already releases the API first. See `PRODUCTION_LAUNCH.md` sections 3 and 9.

### D-086 — A follow-up date is a suggestion with its reasons
Batch 4 of `docs/CAREER_MANAGEMENT.md`, migration 0019.
- **The employer's word comes first.** "Do not contact us" stops suggestions. A date they gave to answer by is waited out. Then comes the user's own date, and only then general guidance.
- **The general guidance is 10 days after applying and 7 days after contact or an interview**, set by `FOLLOW_UP_AFTER_APPLICATION_DAYS` and `FOLLOW_UP_AFTER_CONTACT_DAYS`. After two follow-ups without an answer (`FOLLOW_UP_MAX_UNANSWERED`), SCREED stops suggesting. In a [2017 Robert Half survey in Canada](https://press.roberthalf.ca/2017-09-19-The-Art-of-Following-Up?asPDF=1), 43% of managers named one to under two weeks after applying and 19% less than a week. Such surveys are old and small, and [another](https://www.novoresume.com/career-blog/follow-up-on-job-application) found that 41% of hiring managers want no follow-up at all, so the page calls it a recommendation.
- **Every suggestion shows its evidence**: what the user recorded, what the posting says (quoted), a date in the history, or general guidance.
- **Nothing is scheduled until the user accepts.** A dismissed suggestion returns only when something new happened.
- **SCREED writes a message to copy and never sends it.** It uses only recorded facts and lists what is missing. "Sent" is what the user says they did.

### D-087 — Preparation shows evidence, and says when it has none
- **Each requirement is compared with confirmed profile entries and with the resume chosen for that application.** The result is supported, in the profile but not in that resume, partly shown, or not found. What fixed rules cannot judge is left to the user.
- **No description, no requirements.** The plan asks for the description, and says when it changed, closed or is over 30 days old.
- **Research needs a source and a day.** Suggested points and questions come from recorded facts and are kept only when the user chooses them.

### D-088 — Interviews keep their time zone, and offers are not ranked
- **An interview time is stored in UTC with the time zone of the invitation**, and shown in both when they differ. Moving or cancelling one records the old time and the reason.
- **Reminders due together go out as one message**, still without a daily limit. A failed one stays visible and is sent again only when the user asks. Each reminder in a message keeps its own state under D-097.
- **Offers are shown side by side in the user's own figures.** SCREED converts no currency, estimates no yearly pay from hourly or daily pay, and names no best offer.
- **Pay, notes and reviews stay out of chat and out of logs.** The bot says that an offer needs an answer, not what it is worth.

### D-089 — Alerts are opt-in, edited in the chat, and never a backlog
Owner decisions: new matches of 50% and above are sent in the bot, alerts can be edited there, and they start only when the user turns them on. This confirms D-029's opt-in; connecting the bot changes nothing.
- **Activation is the user's own act:** "Turn alerts on" in the bot, `/alerts on`, or the Alerts page. Turning them on again after turning them off is a new activation.
- **No backlog.** A job is alerted only if SCREED found it, or saw it reopen, after the latest activation *and* within the last 24 hours (`NOTIFY_NEW_JOB_HOURS`). The first rule covers opting in. The second covers everything else that could release old jobs at once: a pause that ends, a lower minimum, edited preferences, an unblocked bot, a saved search, or the operator switching delivery on after users opted in. The first production account had 251 eligible matches when this was measured, about 11 messages. All of them stay in the app.
- **The cost:** if the worker does not run for more than 24 hours, jobs found before that window are not alerted. They are still in the user's matches.
- **Edited in the chat.** `/alerts`, `/settings` and "Edit alerts" under every alert open a panel whose buttons change on/off, minimum match, frequency, pause and quiet hours, updating the message in place. The typed commands and the Alerts page still offer every value.
- **No migration.** The settings row's `created_at` now means "when alerts began" and moves on each activation. A separate column would be clearer, but its migration number would collide with #38 and #40, and nothing else reads this value.
- `SCREED_ALERTS_ENABLED` (D-073) still decides whether the worker sends anything.

### D-090 — A lost connection recovers by itself
A link tapped without a connection used to fall back to a full page load, which left phones and the Mini App on the browser's own error page with nothing of SCREED left to recover. The web app now uses Next.js's offline support (`experimental.useOffline`): the tap waits, a notice says why, and the page opens when the connection returns. Error pages reload their data with `retry`, on request and on reconnecting. The option is marked experimental, so check it when upgrading Next.js; `tests/e2e/miniapp.spec.ts` covers it. A full page load that fails (opening the app itself with no connection) is still the browser's to report.

### D-091 — A resume and cover letter for each application, two pages at most
Owner request: a resume of at most two pages from the profile, and a personalised resume and cover letter for each application, reviewed first, as PDF.
- **One step per application.** "Create resume and cover letter" makes both, built by the existing fixed rules from the user's own profile and the listing. Asking again changes nothing. Neither is recorded as submitted, and nothing goes to an employer.
- **Two pages is a hard limit.** Type shrinks by up to 10% first; then the least useful lines are hidden: extra details first, older roles before recent ones. Hidden lines stay in the document and can be switched back on. If a user's own changes run over, the editor says so, offers "Fit to two pages", and files are refused until it fits. The count is the PDF's; Word files use the same type sizes, but Word lays out its own pages, so their length can differ.
- **A way to reply.** The account's email heads new documents; the user can change or remove it.
- **PDF in the chat, only on request.** Downloads are unreliable inside Telegram's Mini App window, so the document page there can send the PDF to the user's own bot chat. This replaces "never sent to Telegram" for documents; interview preparation keeps that promise. The file then sits in the user's Telegram history, where deleting the SCREED account does not remove it. 20 files an hour at most.
- **No AI.** Wording from a language model would need a paid provider and would send profile data to it. That needs the owner's approval.

### D-092 — A late worker run finishes what it starts
Due tasks run most overdue first. After hours without a run everything is overdue, and matching and alerts came before the import that gives them work. In production on 23 December the 15:36 run imported 70 jobs and matched none of them; with alerts on, a new job would have taken up to four runs, 5 to 10 hours apart, to reach the user.
- **One follow-up pass** at the end of `screed-worker batch`: matching, then queueing alerts, then sending, each only if something it depends on succeeded after it last ran. It respects the deadline, stop signals, leases and the backoff of a failed task.
- **A profile is due for matching when a job changed after it was last matched**, not only after `MATCH_REFRESH_INTERVAL_MINUTES`.
- This does not make GitHub start runs on time. That is #37.

### D-093 — Jobicy imports start at least 61 minutes apart, whatever starts them
Owner decision. Jobicy's terms allow one automated pass an hour. Only the two-hour schedule kept to that: a failed import was retried after about a minute, `screed-ingest run` and the operator's "run now" ignored the last import, and a crashed run could be replaced after 31 minutes. Production never broke the limit; its imports have all succeeded.
- **One check, where every import starts.** `start_run` compares the time with `sources.last_run_started_at` while holding the source's row lock, so simultaneous starts let one through. The start is saved before the first request, so failed and crashed imports count. No migration.
- **61 minutes, not 60.** The start is recorded just before the first request; the extra minute keeps the requests themselves an hour apart.
- **Failed imports** are retried no sooner than 61 minutes after they end. A due import that is refused runs at the first permitted time and keeps its failure streak. The two-hour schedule is unchanged.
- **"Run now"** queues the import for the first permitted time and returns it as `earliest_start_at`.
- **Waits Jobicy asks for are kept in full** (owner decision, same day). The shared retry policy cut `Retry-After` to 30 seconds and forgot it when the import ended. For Jobicy, a wait of up to 30 seconds is now slept in full before the next try; a longer one ends the import. Either is saved first, in `sources.sync_state` (`not_before`), and `start_run` refuses any start before it. The later of this and the 61 minutes applies.
- **A 429 without a readable `Retry-After`** is given 61 minutes. Jobicy says only "wait before retrying"; its one stated unit is a pass an hour. Server errors without a `Retry-After` are retried as before.
- **No lost waits: fail closed** (owner decision, same day). If the database was down when a wait had to be saved, only the 61 minutes were left. Now every Jobicy request is marked in the database before it is sent, and the mark goes in the transaction that records the answer. A mark left behind refuses every start until an operator settles it (OPERATIONS.md). An outage shorter than about five minutes is waited out. The price: a process killed while a request is under way blocks Jobicy too, because SCREED cannot tell that from a lost wait. Between requests it does not.
- **`sync_state`, not a new column.** The scheduled worker runs `main` as soon as a change is merged, before a deployment migrates the database, so a new column would have stopped imports in between.
- **Only Jobicy** sets `min_start_interval_seconds` and `unspecified_wait_seconds`; every other source keeps the shared retry policy. The limit is per source: approving a regional Jobicy feed would need one shared by all of them. It is also per database, so a second environment importing from Jobicy would keep its own count.

### D-094 — The worker says how it runs; a check that could not be made is a problem
Health assumed a long-running worker unless told otherwise, so a healthy scheduled worker always read as down. With the setting corrected, its waiting tasks still read as overdue.
- **The mode comes from the worker's heartbeat** (`OPS_WORKER_MODE=auto`). A batch marks its worker id; no migration.
- **Scheduled work is late only if a run missed it**: due before the last finished batch started and still due, or waiting longer than the allowed gap. A batch that was killed does not count as a run, which is stricter than before.
- **The monitor checks the Telegram webhook** through the API, so the product token stays in one place. If that or any other check cannot be made, it reports that instead of passing.
- **A heartbeat service watches the monitor and the backup.** It is required, not optional: without it nobody would learn that a schedule had stopped.

### D-095 — Backups live in a private repository and are proven on the runner
The old workflow would have kept nothing: its restore test needed a Neon branch, the project had used all 10, and it encrypted only after that test. It would also have published encrypted personal data and table counts as artifacts of a public repository.
- **A separate private repository** holds the workflow, its secrets and the files. The public one holds the tool and a template. The tool asks GitHub and refuses to run anywhere that is not private.
- **Store first, test second, delete last.** A failed test never costs the backup, and the job that tests cannot delete. Only a verified backup takes one of the 14 places, so failures never push out one that works.
- **The stored file is what gets tested.** Each run adds a key of its own, reopens the downloaded file with it, restores into PostgreSQL on the runner and compares every row. The owner's private key never leaves the owner. No Neon branch or API key.
- **One snapshot** for dump and checksums. Checksums use byte order, UTC and fixed formats: Neon sorts by `C.UTF-8` and the runner by `en_US`, so the old ones would have called a perfect restore damaged.
- **Limits are checked before the dump**, against an upper bound: 100 MB a backup, 2.5 GB in any 31 days. Neon Free suspends the database beyond 5 GB. The first version added up the text of the rows and was up to 46% too low. An attempt without a record counts as the largest allowed.
- **The backup role cannot change SCREED's data**, and the tool refuses one that could. It is not strictly read-only: no Neon customer can stop a role from creating large objects or changing its own password. The leftovers, the options we checked and the clean-up are in `SECURITY.md` and `RECOVERY.md` section 7; admin health now watches every database and reports large objects. The manifest is encrypted too, and logs carry no counts, rows or hosts.
- **The tool is pinned** to a full commit id that the owner reviewed. There is no default: following `main` would let any merge run code beside the database's address.

### D-096 — A failure that will not end by itself is reported the first time
Health reported a failing import after three in a row. For Jobicy that could take most of a day, and after a long requested wait it never happened: refused imports are not failures, so the count stayed at one.
- **What the problem needs decides, not the count.** A lost answer, a wait of more than two hours and an error that will not end by itself are reported at once. Timeouts, server errors and short waits still need three in a row; the import has already retried them.
- **Unknown error codes are reported at once.** Only a listed code may wait for a streak.
- **`degraded`, not `failing`:** the service works; the catalogue ages.
- **A restore puts Jobicy on hold.** A backup brings back old limits, and SCREED cannot tell that it was restored. The runbook therefore sets D-093's own mark, which every start already respects, and 61 minutes. The spacing code is unchanged.

### D-097 — Reminders are opt-in, and a lost answer from Telegram is not a failure
Owner decision. Two faults were found while alert delivery was still off; production had sent nothing.

**Consent.** A user without a settings row was treated as having asked for application reminders, and a new row turned them on, so turning on job alerts turned on reminders too.
- A missing row, a missing value and a new row all mean **off**, in the service, the API and the settings form. Only the user's own choice turns reminders on. Alerts and reminders never move each other.
- Consent, pause, account and chat ownership are checked when a message is claimed and again just before it is sent.
- **The choice is on record.** Older code, which stays live until the API is deployed, writes `true` for users who only turned on alerts. So `reminders_enabled` counts only together with the audit event `application_reminders_chosen`, written when the user turns reminders on. That event is kept as long as the account. Without it reminders are off and are shown as off. Someone who opts in through the older API has to do it once more after the deployment: better than a message nobody asked for.
- **No migration.** The column's database default is still `true`, but no code path relies on it. Production had no settings rows when this was written (2026-12-23).

**Delivery.** A timeout was treated as "not sent" and retried, although Telegram may have accepted the message. The Bot API has no idempotency key and no way to ask, so exactly-once is impossible. There are three outcomes:

| Outcome | When | Job alert | Application reminder |
|---|---|---|---|
| Confirmed sent | Telegram returned a message id | `sent` | `sent` |
| Confirmed not sent | Telegram refused it, or no connection was made | Retried with backoff, at most `NOTIFY_MAX_ATTEMPTS` | The same |
| Unknown | Timeout or disconnect after connecting, a 5xx, an unreadable answer, or the worker died while sending | `failed` / `delivery_unknown`, never sent again; stays in the app | Sent **once** more, marked as a possible repeat; then `failed`, visible in the app |

- **Why they differ.** A missed alert is still a match in the app. A missed interview reminder can cost the interview, and seeing it twice costs little. The one repeat is not renewed by other errors in between, and it is checked again first: an interview that has passed is not repeated.
- **A marker before every message** (`status_reason = sending`, committed first) tells a worker that died before sending, which is retried, from one that died while sending, which is unknown.
- **Saving is retried, not sending.** After Telegram confirms, the outcome is saved again for about 30 seconds in new sessions. If that fails, the run stops with an error naming the Telegram message id, and the message becomes unknown when its lease ends. A confirmation that arrives late corrects an unknown outcome.
- **An outage does not use up everything.** After three unknown outcomes in a row, with no answer from Telegram in between, the worker stops sending. The count runs across batches, runs and both job alerts and reminders. Every scheduled run is a new process, so each delivery run saves the count and the end of the pause in its record (`task_runs.details.breaker`), and the next process continues from it for up to 24 hours. A run that is killed saves nothing; the one after it then allows itself three messages again. After `NOTIFY_RETRY_MAX_SECONDS` it tries again, and one more unknown outcome stops it again. What it had not sent waits.
- **Only Telegram can refuse for good.** An answer that is not the Bot API's own (a proxy's HTML page, a body without its fields) never ends a message as refused. 429 waits for `Retry-After` (at most an hour), other 3xx and 4xx are retried, 5xx and unreadable 2xx are unknown.
- **A new interview time is a new reminder**, however close it is to the old one. The interview's history says when it was last moved; reminders made before that do not count for the new time.
- **Operators cannot requeue** a `delivery_unknown` alert: the retry endpoint answers 409.
- **One time, one reminder.** An edit changes the reminder in place, and one that was stopped is put back, not replaced. So switching reminders off and on, notes, pauses, closing and reopening, restarts and other errors do not earn a second repeat, and a sent reminder is not sent again. A new time makes a new reminder, and so does moving an interview. The older API still replaces reminders on every edit, so the worker reads what became of the earlier ones for the same time.
- **An edit wins over a worker.** Edits and the last check before sending lock the application first. A changed time, a closed application or a withdrawn consent takes the reminder away from the worker that holds it, also from one that crashed. The message is written from what is true at that check.
- **A reminder comes back when the reason has passed.** Reminders stopped because they were off, Telegram was blocked or disconnected, or the account was disabled are queued again when that is over, custom ones too, if they are at most 48 hours late. Older ones stay visible as they ended. What the user cancelled comes back only when the user adds it again. Time spent in a pause does not count as lateness.
- **One message, several reminders.** Each is checked by itself right before sending: one that was moved, archived or switched off is taken out and the others go. If the answer is lost, each is repeated once, marked. What does not fit waits for the next message and is not taken for sent.
- **Preparation, closing dates and offers follow the same rules.** A closing date or a day to answer that moves is a new reminder. The same morning in another time zone is not.
- **The user can send a failed reminder again by hand.** It needs reminders to be on, starts a new limited count of attempts, and keeps the mark of an unknown outcome: the message says it may be a repeat, and another lost answer ends it.
- **After a restore from a backup** (D-099), reminders that were due are not put back, and a choice made after the backup is carried over with its record.
- **What cannot be stopped:** a change saved after the last check, while the request to Telegram is on its way.
- **The price:** an alert whose answer was lost may never have reached Telegram, and one reminder may arrive twice.

### D-098 — The daily backup holds user data, not the job catalogue
A daily copy of the whole database would have passed its own limit of 2.5 GB in 31 days within a month: the catalogue grows by about 5 MB a day (D-072).
- **What users entered is copied whole; the catalogue is not.** Jobs come back with the next imports. The few that user data refers to are kept, found through the database's foreign keys. Matches are calculated again. The history of sent alerts is dropped because it points at almost every job.
- **Copied unless named.** Only seven tables are partial. A new table is included by default, and a new reference that would break the copy stops it with an error.
- **The size now follows the users.** Today 7% of Neon's 5 GB, about 25% with 50 very active users after a year.
- **Refusal cannot be silent.** A warning at half the limit, a failed heartbeat on refusal, the age of the newest verified backup in the message, and files kept for 90 days while backups fail.
- **Rejected:** weekly full backups (up to a week of user data lost), changes only (a restore would need an unbroken chain), a paid plan.
- **Cost:** after a restore from a file the catalogue starts nearly empty, and closed jobs nobody saved are gone. Neon's own restore brings everything back, for 6 hours.

### D-099 — A restored database is unsafe until its past has been undone
A backup brings back revoked sessions, old passwords, alerts, sources and deleted accounts.
- **One command, one transaction** (`after_restore secure`). Until it has run, a database restored from a file refuses every write.
- **The database from before the restore is the truth** about access: accounts, passwords, sign-in methods and alert choices follow it. It is only read.
- **When in doubt, closed.** Accounts it does not explain are disabled, not deleted and not opened. Without it, every account is disabled and every password removed; each person gets a new link at the registered address.
- **Alerts and sources stay off** until a person confirms them. Alerts return only for those who had them, for jobs found from then on.
- **Limit:** single items users deleted since the backup come back. Recording every deletion elsewhere would keep the very data people asked to delete.

### D-100 — Workflows that see production secrets run only code we named
- **Actions are pinned to commits, Python packages to file hashes** (`requirements.workflow.lock`), in every workflow with a secret. The project itself is run from the checkout, so nothing is built or resolved.
- **A secret is given to the step that uses it**, never to the job, so installers and Actions do not see it. Checkouts do not keep GitHub's token.
- **Pull requests get no secrets**; the five required checks need none.
- What remains is listed in `SECURITY.md`, "Workflows and their dependencies".

### D-101 — Health is never "ok" while no source can bring jobs
The source checks looked only at sources that are switched on. With none on, all of them passed.
- **`no_live_source`, reported at once,** when no source is live, switched on and approved in the reviewed code. A row that merely says "approved" does not count, and neither does a fixture.
- **`degraded`, not `failing`:** people can still use SCREED. The monitor sends one message, then its usual reminders, and one when it is over.
- **Also for a deliberate stop.** There is no switch to silence it: an ageing catalogue is worth a reminder.

### D-102 — The worker aims to start every two hours, and GitHub's schedule is split over twelve lines
One half-hourly cron line got under four starts a day, 4.6 to 9.8 hours apart, while a daily line was late but never lost. That fits GitHub keeping one late event per line, so the schedule is now twelve lines with two starts a day each, one an hour in total. This is an inference from three days of history and has to be confirmed on `main`; if it is wrong the schedule is no worse than before. The aim is a run at least every two hours; more than three since the last finished run is reported by the run itself. The Vercel schedule (D-079) stays the way to get there without depending on GitHub's. No new service, no change to import intervals. Figures, targets and options: `docs/WORKER_SCHEDULING.md`.

### D-106 — Alerts that cannot be sent are reported
On 24 December a run had alert delivery off and still ended as a success. The worker got no token and could not tell "switched off" from "the token is missing". Admin health did not mention it either.
- **The switch now travels apart from the token.** On without a token, every other task runs, alerts queue, `notifications:deliver` fails and the run ends with exit 6. Off is what it was: exit 0, no alert tasks. The run's summary says which.
- **Only an explicit `true` sends, in every environment.** A missing switch means off, also with a token. Before, a token alone turned sending on, so a worker started some other way than `worker.yml` could have sent alerts nobody had switched on.
- **The tasks check the switch themselves.** A sending task that is still scheduled, for example by a worker with older settings, ends as `skipped` with `alerts_off`. Queued alerts stay untouched and expire as usual. That the workflow withholds the token is a second lock.
- **A worker reads the switch when it starts.** Turning it off does not stop a run in progress (at most 13 minutes); cancelling that run does.
- **Health names the state** in `alerts.delivery`: `on`, `switched_off`, `not_configured`, `token_rejected` or `failing`, also while no user has alerts on.
- **Exit 6 replaces 0 and 1 only.** A schema behind the code stays exit 3 (D-054), and 4 and 5 stay too: they say what stopped the run itself, and a missing token must not hide that. The summary still says that the token is missing.
- **Health has an `alerts` block** with a category for each problem, because each needs somebody else: `configuration` (the owner), `permanent` (Telegram refuses the chat or message), `transient` (retries go on), `unknown` (Telegram did not confirm it, so it is not sent again, D-097). It names the task, the impact and counts, never a user, an address or Telegram's words.
- **`degraded`, not `failing`:** the site and the matches still work.
- **Only users who turned alerts on count.** A missing or rejected token is the exception: it is reported before anyone waits for an alert.
- **It ends with evidence about the same cause.** A run with nothing to send does not prove that a rejected token works again; a delivery to that user does. A message refused for its content stays reported for 24 hours.
- **`alerts_rejected` and `alerts_delayed` replace `notifications_failed_24h`,** which stayed for 24 hours even after everything had recovered. The counts behind it are still in the response.
- **Nothing is sent differently.** Retries, deduplication, limits, preferences and the schedule are unchanged. No migration.

### D-105 — Posts from communities are leads, checked by fixed rules
SCREED does not read Telegram, Reddit, X or LinkedIn itself: their terms or costs rule it out. A user brings the post, and SCREED says what kind of place it comes from and which of its words deserve care.
- **Fixed rules, not a score.** Each warning quotes the words it is about, so the user can judge it. A score or a "verified" badge would promise something that nobody checked.
- **Nothing is blocked.** Small employers do use free email addresses and WhatsApp, above all where career pages are rare.
- **Nothing is stored or shared.** Warnings are worked out when a draft is shown, so better rules apply to old drafts at once. A user's post never becomes a public job. (2026-12-24)

### D-108 — Analytics replay the history
CM-08 of `docs/CAREER_MANAGEMENT.md`. No migration and nothing stored.
- **The history as it now reads decides,** with corrected dates, not the present status. An offer that was declined was still an offer.
- **Moving back is a correction.** Nobody returns from Interview to Applied, so doing that takes the later stages out. Going from Interview to Assessment does happen, and keeps both.
- **Unknown stays unknown.** An application added when it was already further along has no response time, instead of a wrong one.
- **Medians for time in a stage,** because one forgotten application would pull a mean up. Unfinished stays are shown apart, as the longest wait now.
- **Groups are compared, not explained.** Each source or channel shows its counts, and a percentage only from 5 applications. The page says that a higher rate is a hint, and that an answer after a follow-up is not proof that it helped. (2026-12-24)

### D-109 — An opened application link is remembered for 72 hours, and is not an application
People who followed "Apply" had no way back to the job unless they had saved it.
- **Opening is not applying.** SCREED cannot see what happens on another site, so a click never creates or changes an application.
- **One row per user and job,** renewed by a later click. It points at the job and copies nothing. Signed-out visitors leave no record.
- **Hidden on time, deleted daily.** The list leaves out what has expired; the existing prune task deletes it. No new task or service.
- **The link never waits.** Recording runs beside it, and its failure is not shown.
- **Not covered:** links in Telegram chat messages open without SCREED knowing.

Behaviour, API and what the design must settle: `docs/APPLICATION_LINKS.md`.

## Proposed, not yet accepted

### D-085 — How someone who forgot their password deletes their account
**Proposed; nothing is built.** An account with a password cannot be deleted without it, and email reset is off (`EMAIL_BACKEND=none`). Telegram, if linked, still signs these users in, so they can export their data and turn alerts off. Without Telegram or a live session they are locked out.

**Recommended: turn on password reset by email.** The reset flow exists and is tested. It proves control of the account's address, ends every session, and the user then deletes with the new password. No new way to delete is needed. Before turning it on:
1. The owner chooses an SMTP provider and sender domain (SPF, DKIM, DMARC). Vercel leaves ports 465 and 587 open.
2. Reset requests must take the same time whether or not the address has an account. The message is sent inside the request today, so with a real provider the delay would reveal which addresses are registered.
3. Signed-in users confirm their address first. Email has never been on, so no address has been verified, and a reset for a mistyped one would go to whoever owns that mailbox.

**Rejected: accepting a Telegram sign-in instead of the password.** Any signed-in session can link a Telegram account without the password. Someone with a stolen session could link their own Telegram, sign in with it and delete the account.

**Only if email is never offered:** a deletion request approved in the bot, separate from ordinary sign-in, allowed only for a Telegram account whose link was confirmed with the password, and carried out after 7 days with a notice to every channel and cancellation by any password sign-in. Linking would have to require the password first, which is worth doing anyway.

Support must not delete an account or change a password on request, because it has no way to check who is asking (`RECOVERY.md`).

### Also proposed
- Python + FastAPI backend.
- Python background workers.
- Which live sources to activate (Greenhouse/Lever employers, Adzuna licence) — connectors implemented and disabled; see `docs/SOURCES.md`.
- 30–60 minute initial ingestion cadence for development/beta.

## Open decisions
- Launch geography and first job categories.
- Approved initial source list and legal/contractual use rights.
- Authentication provider for launch: built-in auth is implemented (D-021); keep it or adopt a provider? No paid service introduced.
- Transactional email provider (needed before email verification can be required or reset links delivered). The interface and SMTP contract are ready (D-048). Check Render free-plan SMTP restrictions before choosing.
- Worker hosting: paid Render background worker, a paid cron job, or a free scheduled `screed-worker once` (`docs/DEPLOYMENT.md`); Batch 10 recommends none until a source is approved (D-065).
- Launch approval gates G1–G14 (`docs/PRODUCTION_LAUNCH.md` section 12), including merging PRs #2–#13, the GitHub `production` environment and whether to enable the monitor.
- Production deploy authorization, domain and uptime monitoring (`docs/LAUNCH_READINESS.md`).
- Final privacy notice and terms wording (drafts at `/privacy`, `/terms`).
- Bot username, bot ownership and webhook domain (no bot is configured; no webhook registered).
- Salary currency conversion (none implemented; salaries compare within one currency only).
- First public release scope for application tracking.
- Domain, bot username and visual identity.
- Operator identity: keep the shared admin token for the operator console (D-060) or add per-operator admin accounts with audit.
- Which `unknown` source requirements to resolve before approval (commercial use for Greenhouse/Lever, structured-data permission for all live sources, Jobicy request limits) — `docs/SOURCE_COVERAGE.md`.
- Whether to keep scheduled coverage snapshots for trends (not built; would need a retention rule).
- Public launch capacity and support operations.
- Backups (Batch 8): Neon plan and history window, a backup schedule with encrypted storage and its retention (backups keep erased users until they age out), `source_runs` retention, and inactive-account retention (`docs/RECOVERY.md`).
- Monetization and pricing.

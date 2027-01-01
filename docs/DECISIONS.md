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
Implemented in Batch 2. Enrichment is rule-based and versioned (`CLASSIFIER_VERSION`). A value the source published always wins (one exception since: D-176); inference only fills gaps, at confidence ≥ 0.5, for whitelisted fields; extracted text must appear verbatim in the source; per-field provenance is stored. An `Extractor` protocol allows a future model-based extractor under the same guards, but **no AI provider is selected** — that remains an owner decision. Rationale: explainable, reproducible results and no fabricated job facts.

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
Implemented in Batch 3 (`screed_api.matching.engine`). A pure function scores ten dimensions with configurable integer weights (title 20, function 10, skills 20, seniority 10, employment type 5, work arrangement 10, location 10, salary 7, freshness 5, quality 3) over the dimensions the user expressed a preference for; unknown job data scores 0 and is reported as missing information. Hard constraints (closed job, excluded skill/keyword, employment type, remote-only conflict, country without relocation, strict salary floor) are evaluated separately and make a job ineligible. A title-only match is capped at 74 (cannot be strong); no title/function/skill overlap caps at 49 (weak). *Update (D-176):* a partial or related title without a shared skill is capped at 64, a job that shares only the function at 59. Categories: strong ≥ 75, partial ≥ 50, weak, insufficient information (no relevance criteria, or ≥ 40 % of preference weight unknown), ineligible. Salaries are compared only in the same currency (annualised); there is **no currency conversion**. Every result carries `model_version` = base version + digest of the configuration, so any weight change invalidates stored matches.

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

### D-034 — At-least-once delivery with leases; sent only on Telegram confirmation
Implemented in Batch 4. Delivery claims due rows with `FOR UPDATE SKIP LOCKED`, re-checks them (account active, alerts on and not paused, active channel, job open, quiet hours, rolling daily cap), sets a 5-minute lease and commits **before** calling Telegram. The outcome is recorded in a separate short transaction, guarded by status and lease owner; `sent` requires a Telegram `message_id`. Temporary errors retry with exponential backoff (60 s doubling to 1 h, `retry_after` honoured, at most 6 attempts); 429 pauses the whole sender and does not use up an attempt; blocked bot or missing chat fails permanently and marks the channel `blocked` (cancelling queued alerts) until the user writes to the bot again; formatting and other 400 errors fail permanently; a rejected token stops the run. Exactly-once is not possible with the Bot API: if a worker dies after Telegram accepts a message but before the commit, the lease expires and the message is sent again. That window is one HTTP call plus one commit.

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

Matching (since `match-2026.12.2`; for a job that names only its own country see D-126): a remote job closed to all the user's countries is `ineligible`. A user who would relocate still sees it, capped at 74 (never "strong") with the reason. Unspecified eligibility is unknown, earns no points and is reported as missing. The country filter in search and saved searches now includes remote jobs open to that country.

### D-070 — Closed jobs nobody touched can be removed; off by default (replaced by D-142)
A job is removable only when it has been closed and unseen for `JOB_RETENTION_DAYS` (30) **and** nothing refers to it: no save (even if later unsaved), application, notification, report, preparation plan, document, decided duplicate review or other job. Any foreign key to `jobs` added later protects the job automatically. Its own listings, match scores and undecided duplicate suggestions go with it. The rule is checked again inside the DELETE, under a row lock, so a save made at that moment wins. Until the owner sets `SCREED_JOB_RETENTION_ENABLED=true`, the daily prune only counts what it would remove (`job_retention` in the task run).

### D-071 — A job that left a seven-day feed is not stale
Jobicy's feed shows only the last seven days, and absence "does not mean it has closed". While a source with `feed_window_days` states a closing date still ahead, its job stays open, for at most 35 days after it was last seen (Jobicy listings run 30–31 days). Jobs without a closing date, and all other sources, age as before.

### D-072 — Storage and compute on Neon Free
Admin health reports a forecast from measured figures (`storage.forecast`) and turns degraded (`database_capacity_low`) when storage would run out. Measured on the real feed: 22.5 KB per job, 227 jobs a day, 31 days open. Neon Free allows 1 GB per project: without retention that lasts about 200 days; with it, the catalogue levels off near 13,900 jobs and 325 MB. This covers jobs, listings and indexes for one source; stored matches grow with users, which the live forecast includes. The scheduled worker runs twice an hour instead of four times: each run keeps the database awake for its own length plus five idle minutes, and Neon Free allows 100 compute hours a month (400 hours at 0.25 CU).

### D-073 — The worker does not need the webhook secret; alerts have their own switch
Only the API receives Telegram webhooks, so only the API and the Telegram operator tool require `TELEGRAM_WEBHOOK_SECRET`. The worker sends messages and needs just the bot token, which the workflow passes on only when the repository variable `SCREED_ALERTS_ENABLED` is `true`. Storing the token does not start alerts.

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

### D-084 — Deleting, signing out and exporting work for Telegram accounts
Three production defects found in the release-readiness check, fixed together. No migration. (D-079 to D-083 belong to open branches.)
- **Deletion without a password.** Accounts created from Telegram have no password, so `DELETE /v1/me` always refused them. They now send `confirm: "DELETE"` from a session opened in the last 15 minutes; an older one gets 403 `reauthentication_required`. Without a password every session was opened by a sign-in Telegram verified, so a recent session is the proof a password would be. Accounts with a password still need it, even in the Mini App. `GET /v1/me` has a new `has_password` field.
- **What deletion leaves.** The user row's cascade removes every session on every device and all personal data. Security events and webhook records (`telegram_updates`, kept 7 days so a repeated update is ignored) stay without an owner. Opening the bot again creates a new, empty account.
- **Telegram cannot be unlinked when it is the only way to sign in** (409 `only_sign_in_method`, website and bot). The next Telegram sign-in would open a new account and leave the old one, with its data, out of reach of its owner. An account already in that state is told to connect Telegram again, and is not signed out. Unlinking also removes the Telegram id from webhook records, because a later deletion could no longer find them.
- **Two session cookies.** The website cookie and the Mini App's partitioned cookie share a name but are separate in the browser, and sign-out cleared only the first. Clearing now covers both, signing in one way clears the other, and sign-out ends every session token the browser sent. `/login` checks that a session is alive before skipping the form, because a browser signed out from another device was sent in circles.
- **Export follows the model.** `account_export.py` lists where each user table appears and why any column is left out. A test compares it with the database models, so a new table or column fails CI until someone decides. This added saved searches, job reports, identities, sign-in records, bot message records, alert history and match explanations. The response is streamed, because Vercel limits other responses to 4.5 MB.
- **Release order: API, then website.** The website reads `has_password`, which an older API does not send, so it would ask everyone to type DELETE and the older API would refuse. The deploy workflow already releases the API first. See `PRODUCTION_LAUNCH.md` sections 3 and 9.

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

### D-107 — Four more sources, each switched on by a person
Himalayas, jobs.ly and Platsbanken allow SCREED's use in writing. Those three are approved in code. Remote OK's notice asks for credit and says nothing about storage or commercial use, so it is not approved ([SOURCES.md](SOURCES.md)). (D-102 to D-106 are used by open pull requests.)
- **Merging or deploying starts nothing.** The worker runs `main` on a schedule, so a source that enabled itself would import minutes after a merge, before the website that shows its credit is deployed. An operator enables each source, one at a time. PR #35 proposes the opposite (D-103 there); this replaces it for these four.
- **One source per job on screen.** Several publishers require their own link and credit with their text. Text, credit and Apply link always come from one source and move together.
- **Near-certain copies merge without an operator** (extends D-009): different sources, same company and title, no conflicting fact, at least 90% of the words in common, published within 14 days, the same or no statement about who may apply, and only one such posting per source. Anything else waits for an operator. Trade-off: a wrong merge would hide a vacancy, so most copies are left for review.
- **Imports stop at 900 MB.** A failed import is better than a database that refuses every write.
- **A partial feed never closes a job for being absent** (`SourcePolicy.close_when_unseen=False`: Himalayas, Remote OK, Platsbanken). Such a job leaves the search as `possibly_stale` and closes only at its stated date. Jobicy keeps the rule it had. Trade-off: jobs without a closing date stay stored as `possibly_stale`.
- **Built is not permitted.** `OPEN_PERMISSIONS` names a source whose publisher has not answered. It stays `pending_review`. The owner can still have it switched on, but only by stating so in the request, and every operator view keeps showing the open question. Trade-off: SCREED may then run a source it was not clearly allowed to use, by a decision that is on record.
- **Remote OK is withheld** (owner's decision, 24 December 2026). `WITHHELD_SOURCES` names a built source that no request, acknowledgement, schedule, retry or command can start. Only written permission and a reviewed change that moves it to `APPROVED_SOURCES` do. Trade-off: its 100 or so jobs stay out until Remote OK answers.
- **Personal contact details are removed for every source, Jobicy included, before anything is stored.** Shared mailboxes stay: about half of the addresses in Jobicy's adverts are how an applicant with a disability asks for help. Anything not clearly shared is removed. Database errors no longer print the values they were given, because worker logs are public.
- **Search reads job titles as people write them.** A dash between spaces is punctuation, no longer "without the next word"; `-word` still excludes. Keywords also find an employer's jobs by its name, listed before jobs that only mention it. This changes search for Jobicy's jobs and saved searches too.

### D-110 — Further boards and employer feeds, built once and off
The connectors from pull requests #35, #47 and #48 are rebuilt on the rules of D-107 and replace those pull requests.
- **Nothing switches itself on.** The automatic step those pull requests proposed (D-103 there) is not used.
- **Personal contact details are removed** from every source's text in one place, the pipeline, before anything is stored (`ingestion/contacts.py`).
- **Absence closes a job only when the feed is complete**, which is true for an employer's own feed and for none of the general boards.
- **An employer's agreement is recorded in code** (`EMPLOYER_AUTHORIZATIONS`), with its dates. It approves one board; after its last day the board no longer runs.
- **A job that was posted before says so.** If the same employer closed a job with the same title and place in the last 180 days, the job page mentions it. The two are never merged.
- No migration, no paid service, no new pipeline or table.

### D-111 — Small boards share one connector, and an open question is not an approval
Boards that offer a plain feed or API without a key are records in one connector (`feed_boards.py`), not a class each. All of them can be built and tested before the publisher has answered, because building shows nobody anything. Only a published licence, with data good enough to show, puts a key in `APPROVED_SOURCES`; the Python Job Board has the first and not the second, so it is not approved. The others stay in `OPEN_PERMISSIONS`, are not scheduled while off, and need the owner's stated acknowledgement to run. (2026-12-24)

### D-126 — A remote job that names only another country is not offered
Replaces one part of D-069: until now such a job stayed listed, capped, with "check whether you are eligible". A remote job based in a country outside the user's, which does not say that it takes candidates from elsewhere, is `ineligible` for that user's matches and alerts. Most such jobs hire at home, and the user had named their countries. It stays in the search, and the reason says what is known and what is not. Someone willing to relocate still sees it, capped at 74. A job that states no country at all stays "unknown". (2026-12-25)

### D-136 — A job abroad is not put in the country of its board
46% of the listings of DevITjobs US were in Canada and were stored as jobs in the USA, with their pay as US dollars. The feed says "Canada" where it names the state, and that is read now. The other boards of the publisher do not say it, so a job whose coordinates lie outside the country gets no country. Pay abroad is left out, because the feed names no currency. In the same way "Nashville, TN" is no longer in Tunisia: a state code of the USA beside a large city of that state is not a country. Anything else stays as the source wrote it. The feeds are not switched on in production, so no stored production job is affected. (2026-12-25)

### D-139 — A town decides the country before an abbreviation does
Boards shorten states: read as country codes, "Lagos, LA" was in Laos, "Asaba, DE" in Germany, "Jos, PL" in Poland and "Minna, Niger" in Niger. `geo.country_of_place` knows the larger towns of Nigeria and 15 other African countries and lets them win over a two-letter code; a country that is written out still counts ("Lagos, Portugal"). Names with several meanings give no country. Greenhouse boards, which only have a location text, get a country this way for the first time: without one, their jobs in Nigeria would be missing from a search for Nigeria. (2026-12-25)

### D-157 — The held-back boards, more career pages and four more boards
On 25 December 2026 the owner approved the three boards that were built and refused, the employer career pages, and the sources without a connector. This records the owner's decision; **no publisher or employer has agreed**, and the earlier decision to withhold Remote OK is replaced. Everything stays off until an operator switches it on.

- **Remote OK, We Work Remotely, Authentic Jobs and CryptoJobsList** join `OWNER_DECISIONS`. We Work Remotely's API terms forbid storing its data and CryptoJobsList reserves all rights, so of these two only facts and the link are kept, no text.
- **Python Job Board** is approved: its licence always allowed it, and what was wrong with its data is solved. The connector now reads each job's page, takes the date from there and leaves out jobs whose page is gone.
- **37 more employers** are in `OWNER_BOARDS`, each checked by hand to be that employer's own board: African ones such as Sun King, M-KOPA, Jumia, One Acre Fund, Chowdeck and Cowrywise, and international ones that hire remotely or in many countries. Boards whose newest advert was years old (Vendease, PalmPay, Prospa) were left out.
- **Seven more employers**, added later the same day: Zipline (the most openings in Nigeria), Educate!, Ozow, Thunes, Supabase, Oyster and LiveKit. Large international employers with nothing in Africa and nothing open to it were looked at and left out: they would fill the database without helping anyone here.
- **Ashby labels are read like Greenhouse labels**: "Remote, Global" and "Remote, EMEA" now say who may apply when a posting gives no country. Before, 46 Supabase jobs open to people in Nigeria did not show it.
- **DjangoJobs and Elixir Jobs** are new and wait in `OPEN_PERMISSIONS`: nobody has decided on them yet.
- **Greenhouse labels are read as employers write them.** "Home based - EMEA", "Remote Sweden" and "Canada (Remote)" now say who may apply; before, a home-based job open to Nigeria was not even shown as remote. If a label only says "Hybrid", the job's offices say where.
- An advert in a feed that never says when a job ends is left out after 90 days.
- **Jobgurus** (Nigeria) has a good feed, and its terms forbid this use. It is recorded, not built. So is **Jobs in Kenya**: it checks for automated visitors before it answers, and SCREED does not work around that. (2026-12-25)

### D-140 — Eight Nigerian sources are listed on the owner's decision, as search results only
On 25 December 2026 the owner decided to list Nigerian vacancies without waiting for the publishers' answers: people read the advert and apply on the publisher's site. `approvals.OWNER_DECISIONS` holds the eight sources, what each publisher has or has not said, and how much text may be kept. **It records a decision, not a permission.**

- The import cuts every job of these sources, whatever the connector returns: title, employer, place, date, pay if stated, the publisher's name and link, and at most 200 characters of text. For MyJobNigeria, whose terms forbid copying, and for NELEX no text is kept.
- No structured data is published for them, and the job page says that the full advert is on the source's page.
- **Jobberman is not imported.** Its terms forbid it and its `robots.txt` closes the job pages to programs. The job search links to it instead.
- A publisher that objects is taken down at once: `take_down` on the source switch, or `POST /v1/admin/jobs/{job_id}/withdraw` for one advert. Neither needs a release or a migration: a listing that was taken down keeps its row, marked in `source_fingerprint`, so no import brings it back.
- Each source is still off after a release and is switched on by itself. `remoteok`, `weworkremotely` and `pythonorg` stay refused.

The risk stays with the owner: a publisher may object, above all MyJobNigeria. (2026-12-25)

### D-141 — The publication date of a job never moves later
Many sources give a listing a new date whenever they refresh it, and an import took it over: an old job looked new, rose in the list and could never grow old. A job now keeps the first date a source stated. A source may still correct it to an earlier one, and the date it states today stays on its listing (`job_sources.source_published_at`). Dates that were overwritten before this change cannot be recovered. (2026-12-25)

### D-156 — Three feeds whose dates or old adverts misled people
Checked against the adverts' own pages on 25 December 2026. **VueJobs** dates every job in its feed exactly seven days after the date on the job's page (19 of 19), so seven days are taken off. **MyCareersFuture** states Singapore days; read as UTC, 80 new jobs were dated in the future. They are now midnight in Singapore. **MyJobMag** Ghana still lists adverts from 2023 and 2024 that never said when they end: of the 54 shown as open, the site itself called 49 expired, 3 could not be found, and 2 were open, both eight weeks old. An advert without a closing date is now left out once it is 90 days old, on all four sites. Nothing is deleted: such a job is no longer confirmed by an import and leaves the search as any job does that its source stops showing.

### D-101 — Health is never "ok" while no source can bring jobs
The source checks looked only at sources that are switched on. With none on, all of them passed.
- **`no_live_source`, reported at once,** when no source is live, switched on and approved in the reviewed code. A row that merely says "approved" does not count, and neither does a fixture.
- **`degraded`, not `failing`:** people can still use SCREED. The monitor sends one message, then its usual reminders, and one when it is over.
- **Also for a deliberate stop.** There is no switch to silence it: an ageing catalogue is worth a reminder.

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
*Note of 1 January 2027: this list is from before the launch and is kept as it was. Since decided: launch geography (Nigeria first), first sources (D-107, D-140, D-157), worker hosting (D-155), deployment and bot (D-066, D-067). What is open now: [COMPLETION.md](COMPLETION.md) and [HANDOFF.md](HANDOFF.md).*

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

### D-146 — The owner asked for Nigerian jobs to be published where a publisher's terms forbid it
On 25 December 2026, told that MyJobNigeria's terms forbid storing or showing its content without written permission, the owner explicitly instructed that its jobs are published all the same, that this is recorded here, and that the owner will obtain the permission. **No permission has been given yet.**

- MyJobNigeria stays in `OWNER_DECISIONS` and is part of the sources to switch on. Nothing more of it is shown than under D-140: the facts of the job, credit and link, none of its text.
- The instruction is about showing jobs. It is not used to get past a technical barrier: **Jobberman** closes its job pages to programs in `robots.txt`, so the job search keeps linking to it. `remoteok`, `weworkremotely` and `pythonorg` were refused by decisions of their own, which this does not change.
- When a publisher agrees or objects, `SOURCE_PERMISSIONS.md` says what to do. An objection means taking down the same day.

The numbers D-143 to D-145 belong to the data-lifecycle branch. (2026-12-25)

### D-142 — Jobs are kept for 30 days from their first publication; off by default
Replaces D-070. A job published more than 30 days ago is not offered any more (D-165), yet it kept its text, search index and listings for good. With `JOB_RETENTION_ENABLED`, the daily prune removes such jobs (`catalogue.retention`). While it is off, which is the default, prune only counts them, and `GET /v1/admin/job-retention` shows the count by source and age.

- **Which date.** The original publication date of D-165; a newer date, an update or another import never makes a job younger. A job with an impossible date (more than three years before SCREED first saw it, or after) counts from the day SCREED first saw it. **A job without a date is kept for 7 days from that day** (`JOB_RETENTION_UNDATED_DAYS`, owner decision, 2026-12-28): it is never offered, and most of them come from one source.
- **What is kept, whole and for good.** Every job a user record refers to: saved (even if later unsaved), applied, hidden, viewed, marked "Not interested", reported, notified, or used in documents or preparation. Also jobs with employer evidence, a duplicate decided by a person, a listing that was taken down, and a job that others were merged into. Any `job_id` column added later protects its job without further work, foreign key or not. Presses on Apply are counted without naming anyone and carry the job's name themselves, so they protect nothing.
- **What was removed does not come back.** `removed_listings` keeps three hashes and three dates per listing, about 250 bytes in place of some 10,000. An import recognises the listing by its number or address at that source, by the address at another board, and gives the same advert posted again under a new number the date of the first one. For a job that had no date, that is the day it was first seen, so a repost with a date is not taken for a new vacancy. A repost is recognised by employer, title, place and a text of 200 characters or more; a changed text is another vacancy. This also holds after retention is switched off again. A removed listing also stays away when its source later gives it a date. It is forgotten 180 days after its source last returned it.
- **Old adverts are not stored at all** while retention is on, instead of being stored and removed the same day.
- **Repeat imports write less.** Most of an import finds listings that did not change. They now get one short statement a page that notes the sighting, and a repeat within the same run gets none and counts as a duplicate. Room on each page (`fillfactor`) and one index less let PostgreSQL leave all indexes alone. Measured with 6,000 synthetic jobs and ten repeat imports: 49 MB written instead of 2,652 MB, and the tables stayed at 103 MB instead of growing to 125 MB.
- **It cannot be undone.** Switching retention off stops further removals; it does not bring jobs back. (2026-12-28)

### D-155 — Two free schedules start the worker, and every run reports to an outside check
GitHub started the worker 4 to 10 hours apart, whatever was asked for. A Vercel schedule now asks GitHub every two hours to start the same workflow, with a one-hour token from Vercel Connect and no stored credential. GitHub's own schedule stays as the fallback: twelve lines, one a day each, because a daily line is the only kind seen to arrive every day. Nothing else changes: one run at a time, the same leases, limits and retries.

- **Off until the owner sets it up** (`SCREED_WORKER_TRIGGER_ENABLED`, the connector, `WORKER_HEARTBEAT_URL`). Alerts stay as they are.
- **At most 24 starts a day**, to stay far inside Neon's 100 free hours. An hourly fallback was rejected for that reason, and a paid scheduler because the free one has not been tried yet.
- **A source that is switched on is due at that moment**, no longer only from the next worker start (D-149), so the operator sees when it will run.
- **Tasks of a killed run are free after 25 minutes**, not two hours.
- D-150 to D-154 belong to other branches. Runbook: `docs/WORKER_SCHEDULING.md`. (2026-12-25)

### D-149 — A worker batch imports several sources side by side
One slow source used to hold up all the others. A batch now starts with the due imports, four at a time, the Nigerian sources first. Leases, run locks, rate limits, retries, the storage stop and the page transactions are the ones that were there. Three things are new because of the parallel runs: two sources of one provider never run together; an import has a time limit; and before a page looks for adverts another source already brought, it locks their addresses until it is committed, so the same advert arriving twice at once still becomes one job. A source that is switched on is due at the next worker start instead of a whole interval later. A page's jobs are written in one statement; before, there was one per combination of filled fields, and those round trips were most of the time an import took. D-148 belongs to another branch. (2026-12-25)

### D-147 — Two extracts of one advert are merged without comparing their words
Hot Nigerian Jobs and Jobzilla carry many of the same adverts. Of both only the start is kept, and they introduce the job in different words, so the rule "practically the same text" never held: in a real import of 25 December, 155 jobs would have been shown twice. If only an extract is kept of at least one side, the same title, employer and country, both dated within two days, and no conflicting city, pay or work mode count as certain. If a source lists the title twice at that employer, an operator decides, as before. The copy that names a town is kept, and both links stay on the job. (2026-12-25)

### D-148 — MyJobNigeria is linked to, not imported
MyJobNigeria's terms forbid showing its jobs without written permission, and none is held. On 25 December 2026 the owner decided to keep its import off and to send people to its own search instead. For Nigeria the job search links to MyJobNigeria's and to Jobberman's search, with the visitor's keywords. No listing of either is stored or shown. The connector stays, for the day permission arrives. (2026-12-25) Since D-183 the code refuses to switch it on.

### D-150 — "Not interested" hides a job, and its copies, for one user
**Changed by D-164 and D-165:** the button that does this is now called "Hide", and "Not interested" no longer exists.

The X on a job card, and "Not interested" on the job page, remove the job from that user's search results, matches, open-job counts, bot answers and alerts, including alerts already queued. Saved jobs, applications and the job's own page are never filtered. The filter is part of the database query (`catalogue.hidden`), so pages stay full and no job is skipped or repeated.

- **Copies.** A job the hidden one was merged into is hidden with it. So is a job from another source with the same employer and title and nothing that contradicts it in country, city, work mode or employment type. An operator's "distinct" decision wins.
- **Two vacancies of one source stay apart.** The exception is one that first appears after the hidden job closed or left the catalogue: that is the same vacancy posted or imported again.
- **No link to the catalogue.** `hidden_jobs.job_id` is not a foreign key, and the stored description of the vacancy still recognises it when it returns. Since D-142, job retention keeps hidden jobs all the same.
- "Show again" on any copy brings all of them back.

The numbers D-148 and D-149 are left free for work in progress elsewhere. (2026-12-25)

### D-151 — A phone shows one thing at a time
On screens up to 599px, in a browser and in the Mini App:

- Secondary sections of a page are closed under their heading and open with a press (`Fold`). The heading says what is inside. A link to a closed section, or a field in it that needs correcting, opens it. A new letter or a section that needs attention starts open.
- The search filters are behind one button that counts the active ones. An open group of filters pushes the rest down instead of covering it, so it closes only when pressed again.
- A section row never scrolls sideways: the first sections are tabs and the rest are in a menu that names the current one.
- A whole job card opens the job. Its buttons are at least 44px in size and keep their own work.

Nothing is removed: a wide screen shows everything open, and without JavaScript so does a phone. (2026-12-25)

### D-152 — The owner's dashboard: a stored role, and presses counted without naming anyone
`/owner` shows accounts, registrations and presses on links to original adverts for today, 7, 30 or 90 days, or chosen dates.

- **Who sees it.** The API reads a role stored in `user_roles` on every request and answers 404 to everyone else. Only an operator with the admin token gives the role, to an account that has confirmed the e-mail address or Telegram id. The website shows a link to owners but decides nothing.
- **What counts as a press.** The job page reports a press on Apply, on "Read the full advert" or on a source. The API accepts it only for a source that the job really has, and counts the same visitor pressing the same link within 10 seconds once. Links opened directly from a bot message are not counted: that would need a redirect through SCREED.
- **Visitors.** A row holds an HMAC of the account id or network address and the date. It tells visitors apart within one UTC day and cannot link two days, so the figure for a longer period adds up the visitors of each day. The page says so.
- **No invented history.** Counting starts with the first press after release. The page gives that date, and compares with an earlier period only when counting covered all of it.
- Accounts are the ones that exist now: a deleted account also leaves past days. (2026-12-25)

### D-153 — Support contacts are data that the owner edits
The owner adds, edits, orders, switches and deletes contacts at `/owner/contacts`. The public page `/support`, linked from every footer, shows the active ones and says so when there are none. No contact is written in the code.

- The API checks each value for its kind and makes the link itself: `mailto:`, `tel:`, `https://wa.me/`, `https://t.me/`, or an `https://` address without a user name or port. Nothing the owner types becomes a link as it stands.
- Only the stored role (D-152) opens the editor, and the API decides it on every request. Every change is a security event.
- The page reads the list afresh each time, so a contact that is switched off is gone at once. There can be 20 contacts. (2026-12-25)

### D-154 — "Found since your last visit" stands above the ranked matches
*The section was called "New since your last visit" until D-174: a job SCREED just found can have been published earlier.*

The matches page starts with the jobs that came since the user's previous visit: the best five, and a link to all of them. The ranked list follows under it. Scores and order do not change.

- **A visit** belongs to one preference profile and is stored on the server, so all devices and the Mini App agree. It ends after 30 minutes without looking at the matches. During a visit the section stays, so opening a job and going back does not lose it. At the next visit those jobs are not new again.
- **Reading is not a visit.** The page reports itself once it is on the screen, with the time of the calculation it showed. A page loaded ahead of time counts for nothing, and a job calculated in between stays new.
- **New** means matched for the first time after that calculation and imported at about that time or later. So edited preferences, a new score or a reopened job make nothing new. Jobs the user hid, saved or applied to are left out, and so are likely copies of a job already listed.
- **No job twice on the page.** The ranked list leaves out the jobs shown above it, on every page; the others keep their order. `GET /v1/me/recommendations` does this only when asked (`without_new`), so the dashboard and the Telegram bot are as before.
- A first visit shows the ranked list alone. A list narrowed with filters shows exactly what was asked for, without the section. (2026-12-25)
- **It never costs the list.** If the question what is new fails, the page asks for the ranked matches again without it. In production it did fail once thousands of matches were new: every new match was compared with every match, and the request ran into the time limit. Which jobs are copies of a listed one is now worked out once per request, from the suspected pairs, whose jobs are looked up by id alone. Left to choose, PostgreSQL compared all jobs with all jobs whenever its statistics were from the middle of a big import. (2026-12-27)

### D-160 — Matches by location, and regions in the profile
The matches page has a location filter: remote jobs by region, and countries, with a search and the number of matches beside each. "Add to my profile" makes the ticked places part of the matching.

- **A choice means what the listing says.** "Worldwide" finds only jobs that say so. A region finds remote jobs open to all of it: "Africa" also finds EMEA jobs, but "EMEA" does not find jobs for Europe only. A country finds jobs located there and remote jobs that name it. "Location not stated" finds the remote jobs that say nothing. Several choices are joined with "or". SCREED stores no time zones, so regions stand for them.
- **The filter narrows, the profile decides.** The filter is part of the address, changes no score and no order, and leaves out the section with new jobs (D-154). A job limited to places outside the profile is never matched, so no filter can find it. That is why a profile can now hold regions.
- **`remote_areas`** says which regions' remote jobs the user can take, beside the user's countries. When it is set, remote jobs limited to other places are left out, even if the profile names no country. Jobs open worldwide always stay. Jobs limited to a single country of the region stay out: that country's rules decide who may work there. Office jobs are not affected.
- **Nothing changes for profiles without it:** same stored document, fingerprint, scores and scoring version. It is a column of its own because older code refuses unknown keys in `criteria`, and must still run on this schema. (2026-12-25)

### D-161 — A job card can be swiped
On a touch screen, a swipe to the left hides a job and a swipe to the right opens it, in every list of job cards.

- It is a second way to do what the X and the title do, with the same request, the same "Undo" and the same message when it fails. The buttons stay, so a mouse, a keyboard and a screen reader lose nothing.
- A swipe must be clearly sideways and go a third of the card, or be short and fast. Anything else is scrolling or a press. A swipe that starts at the left edge of the screen belongs to the browser's "back".
- Nothing on the screen shows that a card can be swiped, so on a touch screen the message after pressing the X says it.
- A visitor who is not signed in can swipe to open, and has no list to clear. (2026-12-25)

### D-162 — An opened job is marked "Viewed" and stays where it is
A job whose page a signed-in user opens is recorded as viewed. It stays in that user's search results, matches and every other list, in the same place and with the same score, with the label "Viewed". The page "Viewed jobs" (Discover) lists the opened jobs, the latest first. "Mark as unviewed", there and on the job's own page, removes the mark; "Mark all as unviewed" removes all.

- **What counts as opening.** The job page on the screen, from whichever list, page or link, or the job opened in the bot. The browser reports it, not the server that prepares the page, because pages are loaded ahead of time. If the report fails, there is no label.
- **Separate from hiding.** "Hide" (D-150, called "Not interested" until D-164) is what hides a job. Viewing never hides one. A viewed job that is hidden stays on both pages and has its label again after "Show again"; marking it as unviewed does not bring a hidden job back.
- **Copies.** The label is on the job that was opened, and on the job it was merged into. A copy on another board that is still a job of its own has no label: the user has not opened that advert.
- **"Back"** shows a list from the browser's memory, so the label is also set there, without asking the server. Signing in or out forgets it.
- **For the user only.** The API says `viewed` in the lists of a signed-in user; for a visitor, and on the public job page, it is `null`.
- **Privacy.** What was opened is personal data: it is in the account export, is deleted with the account, is named in the privacy notice and is not used for matching.
- **Speed.** Hidden jobs are found through an index on the employer and the title (migration 0016g). Before, PostgreSQL worked out the title of every job on each list of a user with some fifty hidden jobs. (2026-12-25)

### D-163 — Preference profiles are easy to find
Owner request: people did not notice that they can keep several preference profiles. The limit stays at five (D-025, `MATCH_MAX_PREFERENCE_PROFILES`).

- "Career preferences" lists every profile with "Edit", and has the button "Add another profile" while there is room.
- "Edit preferences" is a button, and it opens the form of that profile directly instead of the list. (2026-12-25)

### D-164 — Viewed, Hidden and Not interested are three separate states
**Changed by D-165 and D-178:** "Not interested" was removed on 26 December and is back since D-178, with one difference: it is also no longer recommended. Viewed and Hidden are as described here.

The owner decided (2026-12-25) that a job can be in any combination of the three, and that setting or clearing one never changes another:

| | Viewed | Hidden | Not interested |
|---|---|---|---|
| Set by | opening the job | "Hide": the X, the swipe, the job page | "Not interested" on the card and the job page |
| Search, matches, new matches, bot, counts | stays, labelled | left out | stays in its place, labelled |
| Match score | unchanged | unchanged | unchanged |
| Alerts | unchanged | none | none |
| Own page | Viewed jobs | Hidden jobs | Not interested |
| Undone by | "Mark as unviewed" | "Show again" | "Remove “Not interested”" |

- **One rule in one place.** `catalogue.not_interested` names the states that stop alerts (`SILENCING`). New alerts, alerts about changes, saved searches and alerts already waiting all use it. Only `catalogue.hidden` takes jobs out of lists.
- **Hidden wins in lists.** A hidden job that is also viewed or not interesting is on none of them, but is on all three pages, and each page shows its other states. After "Show again" its other labels are back.
- **Copies.** "Not interested" covers the same copies as "Hide" (D-150, now `catalogue.marks`): otherwise the same vacancy would bring an alert from another board. Taking it back on any copy takes it off all. "Viewed" still covers only the advert that was opened (D-162).
- **Taking it back sends no backlog.** From then on the job is treated like any other: it can bring an alert if it was found in the last day, or changes later. Older ones stay unsent.
- **Existing records keep their meaning.** Until now the button said "Not interested" and hid the job. What those users got was hiding, so every such record stays hidden, and none became "Not interested". They are on the page "Hidden jobs".
- Saved jobs, applications and reminders do not depend on any of the three.
- **Speed.** Lists ask about the jobs of their page only. Finding the marks of a user who has 5,000 in each state takes about 2 ms a page of 20, in a catalogue of 40,000 jobs. (2026-12-25)

### D-165 — A job is offered for 30 days from its original publication date
Owner decision (2026-12-26). A job leaves search, matches, new matches, counts, the bot and all alerts once it was first published more than 30 days ago, even if its source still lists it.

- **One rule in one place.** `catalogue.freshness.is_fresh` is part of every query that offers jobs. A job leaves by the clock alone: no worker has to run and no status changes. The website's cache holds an answer for one minute at most, so it cannot show a job longer than that.
- **Which date.** The earliest date a source stated for the listing (`published_at`). When it was imported, updated or last seen never counts, and a later import cannot move the date forward. When the same employer posts an advert with the same title, place and text again, the new one gets the date of the first (`original_published_at`).
- **Unclear dates.** A job without a publication date is not offered. A date without a time is read as the start of that day in UTC, so it never stays longer. A time without a zone is read as UTC. A date slightly in the future is read as now; one further ahead is refused, as before.
- **Sources whose date is not the publication date.** Himalayas documents its date as the time of the last update, so it is not used and Himalayas jobs are undated (`published_at_unverified`). That includes the ones stored earlier: every import and the regular upkeep take away a date that only such a source gave (`discard_unverified_dates`). If another board also lists the job, the earliest known date stands. What the source stated stays with its listing. The owner decided (2026-12-27) that there is no exemption for the source as a whole: one of its jobs is offered only after evidence for that vacancy was recorded as below. MyCareersFuture states both the original date and that of the current posting: the original one counts.
- **Exceptions need evidence from the employer** (`catalogue.evidence`, admin API only): that applications are still open, or that a new recruitment round started. The record holds what was said, where, when it was verified and by whom, and the round. A confirmed opening keeps the job for 30 days from the confirmation, but does not make it newly posted. A new round has its own date and can bring an alert. It does not make the advert newly posted (D-174, which replaced the opposite rule of 2026-12-26). The original date is never overwritten. A crawl, a changed "updated" date, an unchanged repost, a source that says "open" and a link to the advert itself are refused. Evidence can be withdrawn, and the record stays.
- **What a user keeps.** Nothing of the user's is deleted. Saved jobs, applications, notes, follow-ups and interview preparation stay, and the advert is shown as "No longer active". Its page stays, without "Apply" and hidden from search engines.
- **"Date posted"** is a filter in search, matches, new matches and saved jobs (24 hours, 3, 7, 14 or 30 days, or all), and matches and saved jobs can be sorted by it. Search without words is sorted by it anyway.
- **"Not interested" is gone** from the website, the Mini App, the bot, the API, the export and the alert rules. "Hide" is the only way to remove a job. The table `not_interested_jobs` stays, unused, until its removal is reviewed on its own. Its records were not turned into hidden jobs. The account export says why it leaves the table out.

### D-166 — A hidden job stays on the list until its user shows it again
Owner decision (2026-12-27). It replaces the one of 2026-12-26, which cleared a hidden job from the page after 3 days. The job had to stay out of the user's lists, so after those days nobody could find it any more to bring it back.

- "Hidden jobs" lists every hidden job, however long ago it was hidden, also when it is no longer offered. "Show again" and "Show all again" work on all of them.
- No worker deletes a user's hidden jobs. They are deleted with the account.
- Hidden and Viewed stay independent of each other.
### D-167 — Several roles and several places in one search
Owner request (2026-12-25): "I want to be able to add multiple locations, and multiple roles whenever I make searches." Up to five of each. A job is found when it matches any role and any place; every other filter narrows as before.

- **API.** `q`, `location` and the new `place` can be repeated on `GET /v1/jobs`. More than five roles, or five places and locations together, is refused with 422; nothing is cut silently. Repetitions ("Lagos", "lagos") count once.
- **Two names for a place, so that no old link changes.** `location` still means the text as it is written. `place` is understood (`catalogue/places.py`, using the tables of `geo.py`), and it is what the website and the Mini App now send. A country finds its jobs and the remote jobs stated to be open there, like the country filter; a region finds the jobs of its countries and the remote jobs open to all or part of it; "Lagos, Nigeria" finds Lagos in Nigeria. Other text is looked for as written. For a job without a known country, a country's name must be a whole word: "Niger" is not in "Nigeria". Names that are also something else (Georgia) are not guessed from the text of a job in another country.
- **Lists.** "Nigeria, Ghana" is two places; "Lagos, Nigeria" and "Austin, TX" are one. The API and the website split by the same rules and are tested on the same examples (`tests/unit/place-cases.json`). The website's names come from `scripts/export_places.py`; a test fails when they are stale. One `q` is never split by the API, because an old link may contain a comma.
- **Page.** As the owner described it: "after typing Nigeria, and I click search. The search goes below. Then I can now press another location search or job search which will be added again. If I want to remove any, I can as well just cancel it or clear the lists below." Each search adds what is in the two boxes to the list of active filters and empties the boxes. Each entry can be removed on its own, and "Clear all" removes everything. With nothing new, Search changes nothing. A sixth entry stays in its box with a message, and is added when another one is removed. The address holds the whole search, so Back undoes a step. It works without JavaScript; only splitting "nurse, driver" into two roles needs it.
- **Ranking.** The role that fits a job best decides its place, not how many roles fit. A single role builds exactly the statement it did before. An exclusion ("engineer -frontend") belongs to its own role.
- **Saved searches.** No migration. One role stays in `q` and one text location in `location`; several are in `roles`, `locations` and `places`. Alerts use the same statement as the page. A release from before this one lists, mutes and deletes a search with the new fields, but cannot run it: it sends no alert for it, and jobs found meanwhile are not sent later.
- **Bot.** `/jobs` takes one text as one role, as before.
- **Speed.** In a catalogue of 40,000 jobs, one role and one country take about 60 ms, and five roles and five places about 390 ms by relevance and 110 ms by date. Ranking costs time for every advert that contains a word: five words that stand in nearly every advert took about 2 s, one such word about 0.55 s, as before. (2026-12-25)

### D-168 — A search and a match are about the role, not about words in the advert
Owner request (2026-12-26): "Whenever I search for a role, I get too many unrelated roles […] Same thing for the matches." A search for "product manager" looked for both words anywhere in the advert. Of 3,067 open jobs it found, 183 had them in the title. With the new rule it finds the 176 that are that role first, and then the roles close to it.

- **Search.** Every word must fit the job's title. A word that names a tool or technology ("python", "react") can also be one of the job's skills, and next to another word a place, "remote" or a level can come from the job's own fields ("accountant in Lagos"). An employer's name finds its jobs, as before. The words in the order typed come first, then the employer's jobs, then other titles with all the words ("Product Marketing Manager"), then related roles.
- **The same role in other words** is in one table (`intelligence/roles.py`), used by search and by matching: engineer and developer, accountant and accounting, HR and human resources, frontend and front end. PostgreSQL's word stems are no longer used for this: for them "accountant" and "account", or "product" and "production", are the same word.
- **Three levels, always in this order** (`intelligence/roles.py`, reviewed 2026-12-27). Nothing is inferred from similar words, and what else was typed ("fintech", "Lagos") must fit on every level. A role in "quotes" finds only level 1.
  1. **The role itself**, in the title.
  2. **A closely related role**, in the title: the same occupation under another name (recruiter and talent acquisition), and the owner's pair "Project Manager can pass for product manager too and vice versa". Working beside a role, the same department, another seniority or another licence is not enough. The review removed about two thirds of the first table, among them product manager and executive assistant, chief of staff or scrum master; accountant and auditor; nurse and midwife; frontend and backend.
  3. **Another title whose advert describes the role's work**: at least three different duties from a list for that role ("product roadmap", "product strategy", "user stories"). The name of the role is no duty. Only product manager and project manager have such a list, checked against the open adverts; every other role has no level 3 until its list is reviewed too.
- **Executive assistants.** The owner first said they "can also work for product manager". None of the 36 open adverts described product work, so the title alone does not count. One whose advert does describe it is found on level 3.
- **The whole advert** is searched only when asked: the link "Also show jobs that only mention these words", or `search_in=advert`. A saved search keeps that choice. Saved searches from before now follow the title too, so their alerts become fewer. A release from before this one can list, mute and delete a saved search over whole adverts, but not run it.
- **Matches.** With target titles, a job is a match only if its title is such a role: the same position (a product manager is not a marketing manager) and at least half of the words for the field. Level 2 counts as half a title match and level 3 as less, and the explanation says which it is. The same job function or the same skills do not make another title a match. Without target titles, the function or a skill must fit. Everything else is "ineligible" and no longer stored as a weak match, whatever the location or salary would add. "Software engineer" includes backend, frontend, full-stack, web and mobile work.
- **Effect.** The scoring version changes, so all matches are calculated again after the release. Users will see fewer matches; whoever wants more adds other titles to the profile.
- **Speed.** In a catalogue of 40,000 jobs whose adverts all contain the words, "product manager" takes about 200 ms and five roles about 430 ms. Level 3 costs about half of that. (2026-12-26)
- **Together with D-176** (2026-12-30). A title is read in four steps: the role itself, then part of its words, then a related role, then an advert that describes the work. Related is what this section lists or, for software, engineering and assistant titles, the same field after D-176, except two titles that name different kinds of software work (backend and frontend). In matching, "Backend Engineer" and "Python Developer" are related to "Software Engineer", not the same role: they get half the title points and at most 64 without a skill in common. "Software Engineer" in a search now finds developers of a named language on level 2, as the owner asked. A job that shares only the function is no match any more, so the limit of 59 from D-176 has no use and is gone.

### D-169 — From a shared job to a tracked application
Owner decision (2026-12-26).

- **Sharing.** "Share" on a job's page gives a link to the bot, `t.me/<bot>?start=job_<id>`. The bot shows the job; a newcomer gets an account at once. The link holds the job and nothing about who shares it. Without a configured bot it is the page's own address.
- **Profile first.** A signed-in user whose required setup steps are not done is led to them by "Apply", and back to the job afterwards. The original advert stays readable. A visitor of the website who is not signed in can still open the advert: they have no profile to finish. This is a guide on the pages, not an access rule.
- **Documents before applying.** The job's page makes the tailored resume and cover letter, with the same generator as an application's page.
- **Tracked by itself.** Opening the original advert with "Apply", or making documents, starts an application (`POST /v1/me/applications/start`), once per job. Its status is `started`, shown as "To apply". SCREED cannot see whether a form on another site was sent, so it asks "Did you apply?", and only the answer makes it "Applied", with that day's date. Until then it does not count in the analytics. Withdrawn before that, it was never sent: it keeps the day it was opened, is not called "Applied" (`sent` is false in the API) and does not count either.
- **The bot's "Apply"** opens the job's page in the Mini App, where all of this happens, because Telegram does not tell a bot that a link was opened. The list of several jobs in one message links to the pages only.
- **Schema.** `0019_started_applications` allows the status and adds two empty columns to `users`. The downgrade is refused while an application has that status.
- **Going back to the version before this.** Leave the schema. The older version reads and changes such applications without an error and loses nothing, but it does not know the status: its list and the application's page say "Applied" (the page also "closed: started"), its board leaves them out and its analytics count them. All of that is right again once the newer version is back.

### D-170 — A reminder to review applications, morning and evening
Owner decision (2026-12-26). Who has open applications and did not look at them or change them all day gets one Telegram message that evening, and one the next morning if the whole day passed that way.

- Evening is 19:00 to 23:00 and morning 08:00 to 12:00 in the user's time zone. The worker runs every two hours at best, so each is a range, and only one message is sent in it.
- Looking means opening the list or an application, on the website, in the Mini App or with `/applications`.
- It follows the user's switch for application reminders, their pause and quiet hours.
- Off until `APPLICATION_REMINDERS_ENABLED` and `APPLICATION_REVIEW_REMINDERS_ENABLED` are both on.

### D-171 — Signing in survives the switch to Telegram and back
Corrections (2026-12-28). "Continue with Telegram" is the main way in, and on a phone it takes the user out of the browser.

- **Only an answer ends the wait.** Refused and expired do. A lost connection, a server error or "too many requests" does not: the page asks again, more slowly, until a minute after the request expired. The poll cookie stays as well, so an approval already given is still collected.
- **A dropped page goes on.** A phone may unload the page while Telegram is in front. The confirmation word and the link are kept in the tab's session storage until the sign-in ends. The poll token stays in its HttpOnly cookie.
- **Inside Telegram** an ended session is renewed by the Mini App entry, on the same page, not by the website sign-in. At most once a minute, so that a client that refuses the cookie does not go round in circles.
- **The bot's workspace buttons** (`/applications`, `/interviews`, `/followups`, `/workspace`, `/profile`) open the Mini App, where the user is signed in. `/interviews` and `/followups` open pages of their own (`/applications/interviews`, `/applications/follow-ups`), which show the same records as the bot. Interviews come from `GET /v1/me/applications/interviews`, because the overview looks only 30 days ahead. The follow-ups page lists every application that is not closed, "To apply" (D-169) included, as the bot does, and states the stage.
- **Back to the same address.** Filters, view, sorting and page are kept when a page sends the user to sign in, on the website and in the Mini App. An address of over 500 characters comes back without them.
- **"Sign out on all devices"** is on the account page. The privacy notice and the terms had promised it. The notice now also names the career information, applications and Telegram records that SCREED stores.

### D-172 — An empty answer is not a list of closed jobs
Correction (2026-12-28). A source that sends its complete list has the jobs it leaves out marked as gone. When such a source answered with nothing usable, for example after a change of format, the import counted as a success and all its jobs left the lists.

- **The import is partial** (`empty_snapshot`) if it took nothing in while the source still showed 10 listings or more (`EMPTY_SNAPSHOT_FLOOR`). No job is marked as gone, the source is `degraded`, and it is named among the sources that need attention.
- **A small board may be empty.** Below 10 listings an empty answer is believed: an employer can close its last jobs.
- **"Highest salary" needs a currency**, because salaries are never converted. The search sends the currency without a minimum as well, and the option says that it needs one. Before, choosing it without a currency gave an error.

### D-173 — A saved search alerts on jobs found since its last check, not published since
Correction (2026-12-28). The rule compared a job's publication date with the time of the last check. Boards publish hours before an import finds a job, so a job published before a check and imported after it never brought an alert.

- What counts now is when SCREED found the job. The user's own start and the 24-hour rule (D-089) still apply.
- The publication date decides whether the job is recent enough: more than 7 days (`NOTIFY_MAX_JOB_AGE_DAYS`), and it brings no alert, however late it arrived. This is the rule matches already had.
- Seven days is a limit on what is worth a message, not a claim that the job is new. So no alert says "new job" any more, matches included ("Job match"). A repost counts from its first advert.
- An old job is never called new. The message is headed "Saved search" and states the original date, now also when several jobs come in one message.
- A job carries the time its import started and appears once it is saved. Each check therefore looks back one hour before the previous one, but never to before the search was saved or changed. A job already alerted is not sent again.
- Nothing changes while alerts are off.

### D-174 — A new recruitment round does not make an old advert newly published
Owner decision (2026-12-28). It changes one point of D-165, by which a new round counted as newly posted. Later that day the owner also approved three corrections: the order and the score of undated jobs, the word "new", and the operations guide. On 2026-12-29 the owner approved, one after the other:

1. the push of commit `ca29fae4` and a draft pull request for it (#89);
2. after its review, the rule for matching below, as a local correction;
3. the push of that correction (`af2b8652`) and a new description of the pull request;
4. after a second review, corrections of this text and further tests, locally only.

Not approved: marking the pull request ready, merging it, deploying it. Each needs an approval of its own. Alerts and retention are switched off and stay so.

| Date | Where | Meaning | What it decides |
|---|---|---|---|
| Original publication | `original_date`: the earlier of `published_at` and `original_published_at` | When the vacancy was first published | "Posted", "Date posted", sorting, the freshness of a match, `datePosted` for search engines, the 7 days of alerts |
| Recruitment round | `recruited_at` | When a new round started, from recorded evidence only | "Recruiting again since", 30 more days of being offered, one alert of its own |
| Confirmed opening | `open_confirmed_at` | When the employer confirmed that applications are open | 30 more days of being offered |
| Discovery | `first_seen_at` | When SCREED first found the advert | Which jobs an alert has not looked at. What is called "found". Order of undated jobs among themselves. Never shown as a publication date |
| Import and update | `last_seen_at`, `last_verified_at`, `content_changed_at`, `updated_at`, `reopened_at` | When something was read or changed | Upkeep, new matching, alert episodes. Never a publication date or a round |

- **`listed_at`** holds the original publication date, or for an undated job the time of discovery. It no longer takes the round's date. No migration: production has no round recorded, and imports write the column again.
- **"Date posted"** leaves such a job out of every range up to 30 days, because its advert is older. The job is offered without the filter, and sorted at its original date.
- **Cards and the job's page** state both dates. A match says "Published 60 days ago", not the age of the round.
- **Alerts about matches** need an advert of at most 7 days, or a verified round that started at most 7 days ago. In the second case they state both dates.
- **Alerts of saved searches** follow the same rule here, because this branch joins D-173 with this decision: `worth_an_alert` in place of the limit on `listed_at` that D-173 has by itself, and "Recruiting again since" also when several jobs come in one message. Neither pull request #88 nor #89 has that alone. With both merged as they are, a saved search would leave out an old advert in a new round and could bring an undated one. So this must be part of the release of both, before alerts are switched on.
- **An undated job gets no publication date** from evidence, a round or its discovery. It brings no alert, and a match says that the advert states no date.
- **A saved search** with a "Date posted" filter leaves an old advert out, also in a new round.
- **By date posted, undated jobs come after all dated ones**, in search, saved jobs and matches. So do equally good hits and equal salaries. Among themselves the last found comes first. They stay in every list that has no date filter.
- **An undated job gets no points for freshness**: "not stated", like any other fact an advert leaves out. That is at most 5 points of 100. Its other points and its category rules are the same.
- **Matching evaluates two groups of jobs** for a profile, each job once.
  - *Ordinary candidates:* the newest `MATCH_MAX_CANDIDATES` (5,000), by publication date, or by discovery for an undated job. The limit is the same for all of them: an older job, dated or not, can fall outside it.
  - *Jobs kept by verified evidence from the employer* (a new round or a confirmed opening, D-165), beside that number. Their adverts are old by definition. Counted among the newest they would be left out, and the daily full calculation would delete their matches. The record itself decides: it must not be withdrawn, nor be more than 30 days old. A date on the job without such a record, an import, an update or a repost gives no exception. Several records for one job count once.
  - *No upper limit is enforced* for the second group, so a profile can have more than 5,000 jobs evaluated. An operator checks and records each one by hand, so few are expected, but nothing guarantees it. Time grew about in step with their number on a synthetic catalogue of 24,788 jobs: for one profile 255 ms without any and 315 ms with 1,000 in the first measurement, 309 ms with 1,000 and 665 ms with 8,000 in a later one. These were measured on a development machine, not in production.
- **"New" is not said of a job that was only just found.** The alert history says "Match found", the matches page "Found since your last visit", alerts "Job match", and pages that offer alerts speak of jobs SCREED finds.
- **Four older defects** that the review of this decision found are corrected by D-175: second alerts, alerts about withdrawn rounds, "first published on null", and "Recruiting again since" on inactive jobs.

### D-175 — One recruitment round, one alert; a withdrawn round brings none
Four corrections the owner asked for (2026-12-29), made locally on top of D-174. The rules for telling rounds apart and for who counts as told are the developer's proposal, and the owner has not decided on them. Not approved: pushing, merging or deploying them. Alerts and retention stay switched off. No migration, and no change to the 30 days, the 7 days or the original date.

- **What was wrong.** `reopened_at` names the alert episode. Every record of a round set it to that moment, and nothing set it back. A round that was withdrawn and recorded again, or confirmed by a second record, was therefore a new episode for users who had been told about it. A withdrawn round remained an episode.
- **`reopened_at` follows the records.** It is the time the latest standing round was recorded, or the time a source listed the closed job again, if that was later. Withdrawing sets it back.
- **The same round** is one that starts on the same day (UTC), or has the same name as a record withdrawn before it, with a start at most 30 days apart. So a corrected name or a corrected start is the same round. If both change, it is another one. The same name a year later is another round too.
- **A user is told once.** No alert follows when the user already has one that was created since the round was first recorded. That counts alerts about a copy that was merged into the job. A user who was never told still gets one, also when the correction comes days later: for them it is the first news.
- **A queued alert about a withdrawn round is cancelled** (`round_withdrawn`) before it is sent. If it was never tried, it does not count as told. After an attempt it does, because it can have arrived.
- **After a withdrawal** a job is judged as itself. A recent one can bring its ordinary alert to users who have none yet, and never "Reopened job".
- **Saved searches** use the same episode as matches. Before, a match and a saved search for one round brought two alerts.
- **Changes are still announced** ("Updated job") to a user who was told before the correction.
- **An undated job stays undated.** When its evidence ends, `availability` is `undated`, not `aged_out`. The page then says that the publication date is not known, and says so too if it gets `aged_out` without a date.
- **What an employer once confirmed** ("Recruiting again since", "Employer confirmed it is open") is stated only while the job is offered: on cards, on the job's page and in Telegram. The API still returns the dates.
- **Known limit.** A round recorded after a source listed the closed job again takes the place of that earlier time. If the round is withdrawn, the earlier reopening brings no alert to a user who has not had one. This errs on the side of silence, and only matters between two runs of the worker.

### D-176 — The advert's title decides seniority; sharing "engineer" is not a match
Built and tested locally on 2026-12-29 at the owner's request to correct wrong labels. Not merged, not deployed. The rules, the measurements and the references are in [CLASSIFICATION.md](CLASSIFICATION.md).

- **A level the title states beats a job board's label.** The label stays in `field_provenance.seniority.source_value`. Without a level in the title the label is used, at confidence 0.7, and a match says whose label it is. This changes the rule "a value the source published always wins" (D-014) for seniority only.
- **A level is never worked out** from years of experience, pay or a bare "Manager". A range such as "Senior/Principal" keeps both ends.
- **The job function is read from the role**, not from the first known word in the title. Two functions are kept where the title names both. "Not one of our functions" and "cannot tell" are recorded as different answers.
- **Titles that share only a general word** (engineer, manager, officer, analyst) are not alike. Titles in the same field, such as Software Engineer and Python Developer, are *related*: always below the exact title, and never a strong match without a shared skill. That distinction is an earlier owner decision.
- **Software and other engineering are told apart when matching**, not by a new function: `engineering` keeps its meaning in saved searches and preferences.
- **Search filters and alert rules still use the first function and level only.** Saved-search alerts run on the same query, so widening it would change alerts.
- **No migration, no new column, no outside service.** The vocabulary is the same.

**To decide before alerts are switched on.** Related titles can score 50 to 64, so with the default threshold of 50 they could bring alerts that the version before did not send. Many unrelated jobs no longer could. Alerts are off and nothing about them was changed here.

### D-177 — Facts are read from the whole advert; the text is not kept
Built and tested locally on 2026-12-30 after the owner's decision of 28 December. In draft pull request #95, not merged, not deployed. Needs migration `0020_advert_facts`.

- **What changes.** For boards listed as a search result (D-140) the import used to cut the advert to its extract first and read the facts from that. It now reads skills, duties and qualifications from the whole text in memory, then keeps the extract. Of duties and qualifications at most 8 lines of 160 characters each are kept, so that they do not become a copy of the advert. Personal contact details are removed before anything is read.
- **Jobs stored before** are read when their source lists them again, at most 250 per page of an import. A digest of the text says whether it was read, and by which rules. A text that changes without changing a fact writes nothing.
- **New rules** (`rules-2026.12.11`) no longer lose such facts: reclassification sees only the extract, so it leaves them until the next import reads the text again. The headings of Nigerian boards ("Job Requirements", "Key Duties & Responsibilities") are recognised.
- **Visa sponsorship and relocation help** are "offered", "not offered" or unknown, with the advert's own sentence. A question, "may be considered", "not required" or two statements that disagree count as unknown. `support=visa_sponsorship` and `support=relocation` on `GET /v1/jobs`, saved searches and the website find only jobs that say so. They do not change a match score.
- **Level 3 of D-168** (the advert describes the role's work) is read at the same time and stored in `jobs.described_roles`. Before, it could look only at the extract. One index lookup replaces eight text searches.
- **"Updated job" alerts** compare skills and qualifications only between two readings by the same rules, so that better rules are not reported as a change by the employer.
- **Known limits.** Excluded keywords and "search the whole advert" still see only the extract. Reading takes about 5 ms for a text of 3,000 characters.

### D-178 — "Not interested" is back, as an answer to a recommendation
The owner decided on 28 December 2026 that "Not interested" is distinct from Hidden: explicit negative feedback on a recommendation, which neither deletes nor hides the job. Built and tested locally on 2026-12-30; not merged, not deployed. No migration: the table `not_interested_jobs` was kept by D-165.

- **No longer put forward:** the job and its copies are not on Home, not under "New since your last visit", not in the bot's `/recommendations` and `/highmatches`, and bring no alert. Alerts already waiting are cancelled with the reason `job_not_interested`.
- **Still there:** in the search, on the Matches page and in the bot's search, labelled "Not interested", in the same place and with the same score. Only Hide removes a job.
- **Reversible** on the card, on the job page and on the page "Not interested" (one, or all). Afterwards the job is treated like any other; no backlog is sent.
- **Independent:** Viewed, Hidden, Not interested, Saved and applications never change one another. Hidden wins in lists (D-164).
- **Older marks** from before 26 December mean the same again. None was turned into Hidden, and none of the hidden jobs becomes "Not interested".
- **Not done:** SCREED does not lower the score of similar jobs because of one mark. That would be a guess about the reason. (2026-12-30)

### D-179 — Screening, archive, contacts and offers of an application
Built and tested locally on 2026-12-30 for C-07, C-10, C-13 and C-17. In draft pull request #95, not merged, not deployed. Needs migration `0021_career_details`.

- **Screening** is a stage between Applied and Assessment. It counts as an answer from the employer. A wrong stage can be corrected, and the figures follow (D-172).
- **The archive is not a stage.** An archived application keeps its stage, history and place in the figures, but leaves the board, the overview, the calendar and the bot's lists, and its reminders are cancelled. A new stage, a new interview, or pressing Apply on a job that was only opened takes it back out, and so does the button.
- **"To apply" expires.** An advert that was opened and then not touched for 30 days is archived by the worker's regular upkeep (`maintenance:lifecycle`), unless it has a note, a later follow-up or a document. The history says that SCREED did it and why. Nothing is deleted.
- **Contacts:** up to 20 per application, beside the main contact that was there before. The history names the fields that changed, never the person.
- **An offer** holds the pay as entered, benefits, dates and the decision. The last day to answer is in the calendar while it is undecided. Offers stand side by side on `/applications/offers`. SCREED converts no currency, works out no tax and does not say which is better; a yearly figure is shown only for pay by the week, month or year.
- **Neither changes the other:** the offer's decision and the stage are both the user's to set.
- **Known limit, as in D-169.** The release before does not know `screening`. If it runs again after someone used the stage, it still reads and changes those applications, but shows them as "Applied" and leaves them off its board until the newer release is back. The downgrade of the database is refused in that case. (2026-12-30)

### D-180 — Education is compared, not scored; industry is not used
Built and tested locally on 2026-12-30 for D-28. In draft pull request #95, not merged, not deployed. No migration.

- **Education.** The job page shows what the advert asks for, in its own words, beside the highest level in the user's profile: met, not met, or nothing to compare with. "Or equivalent experience", "preferred" and "a plus" count as asking for none. Where several levels are accepted, the lowest counts ("B.Sc/HND": HND).
- **It changes no score and hides no job.** Adverts state education loosely, employers differ in how strict they are, and most adverts in the extract state none. A score that falls for it would hide jobs a user can get. The owner can decide otherwise; the level is then one more dimension of the engine.
- **Industry is not used.** No source says which industry an employer is in, and reading it from a company's name or an advert's text would be a guess. The profile keeps what the user entered. Accepted when a source gives it, or when the owner accepts a list of employers and their industries.
- **The operator's console** shows what until now only the admin API gave: how long an import took, reported jobs with a decision, failed sign-ins, registrations and request limits. Counts only, no addresses and no accounts.
- **While a page loads** a line runs along the top after 0.2 seconds, on every page. (2026-12-30)

### D-181 — Seven functions for work outside the office
Built and tested locally on 2026-12-30 for D-10. In draft pull request #95, not merged, not deployed. No migration.

- **Healthcare, education, administration, hospitality, transport, trades and facilities** join the twelve functions in search, preferences, saved searches and matches. More than half of the open Nigerian jobs had no function, so nobody could look for a teaching or nursing job by it. The rules are in [CLASSIFICATION.md](CLASSIFICATION.md).
- **Nothing that had a function gets another one**, except joint titles that begin with an assistant's role.
- **Matches do not get broader.** For a user who chose functions, these jobs counted as "outside your functions" before and still do. Only a user who chooses a new function is offered them.
- **An "AI trainer" labels data** and gets no function.
- New rules (`rules-2026.12.12`): all jobs are classified again, 10,000 in each run of the worker.

### D-182 — A run of the worker does first what users wait for
Built and tested locally on 2026-12-31. In draft pull request #95, not merged, not deployed. No migration.

The first scheduled run after the release of 30 December ended as a success without calculating a match: 35 imports, 10,000 classifications and 544 seconds of merging 184 duplicates had used up its 13 minutes. The next run did it, but that one can be hours away.

- **Order.** Imports, classification, matches, then the other due tasks, most overdue first. Matches and alerts follow once more when merging or classifying changed jobs under them.
- **Merging asks the database less.** One merge took about three seconds, because it runs some 25 statements over the network, and pairs that needed no decision any more were cleaned up after every one. Now one question settles whether any user has something on the copy; without it the seven updates of user records are left out. The clean-up runs once, at the end. Who has saved or applied to the copy keeps everything as before.
- The limits of 13 and 20 minutes stay. The gain is not measured in production. (2026-12-31)

### D-183 — Small gaps the audit of 31 December found
Built and tested locally on 2026-12-31. In draft pull request #95, not merged, not deployed. No migration.

- **MyJobNigeria cannot be switched on.** D-148 decided to link to it only, but the code still listed it as approved, so one press would have imported it. It is now in `WITHHELD_SOURCES`: every path refuses it until a reviewed change names the written permission.
- **Saved jobs are filtered by the server** (`q`, `offered`), over all of them and not over the 100 on the page.
- **`/help` names the active support contacts**, the same as the Support page.
- **A search in a country says what it leaves out:** remote jobs that do not state where they hire.
- **Journeys A, B, D, E and F each run in one test** through the real website, API, bot and database.
- **Not done:** functions of their own for agriculture, science and construction. In production they would place 56 of 1,870 open Nigerian jobs.

### D-184 — The stricter title rule is approved, with a test for every kind of wording
Owner decision (2026-12-31): the rule of D-168 stays, if it does not reject relevant jobs because of their wording. Broad industry is no substitute for the title. In draft pull request #95, not merged, not deployed. No migration.

The titles of open production jobs were read, without changing anything, and compared with common target titles. The rule was too strict in some places and too loose in others.

- **Rejected before, accepted now.** Close names of the same work: HR and people operations, sales and business development, social media and community manager, purchasing and procurement, supply chain and logistics manager, data and machine learning scientist, blockchain and smart contract engineer. "Chief Technology Officer" is "CTO". "Director of Product" counts in part, as "Head of Product" did.
- **Officer, specialist, executive, representative, associate and agent** are the same position when the words before them are the same: "IT Support Specialist" for an "IT Support Officer". They are related, not the same role.
- **Accepted before, rejected now.** Words that only say in which trade or which kind ("technical", "AI", "medical", "construction") connect nothing alone: a "Technical Account Manager" is no "Technical Product Manager". "Customer Success Manager, Product" manages customer success. A "Product Lead" is no designer or counsel for a product. An "Administrative Officer" is no audit, library or warehouse officer.
- **Shown lower:** "Product Marketing Manager" and "Product Operations Manager" for a "Product Manager". Before, they counted almost as the role itself.
- **Unclear titles** ("Manager", "Various Positions", an empty one) match nothing. Remote jobs that do not say who may apply are offered and marked as unknown; those open only elsewhere are not.
- **The search** uses the same lists of close roles, but not the rule for officers and specialists: it looks for the words that were typed.

- **Measured, not only tested.** 899 titles of open jobs were labelled by hand for 42 target titles before the rules changed. The release in production finds 74% of the fitting titles, and 70% of what it offers fits. With this rule it is 92% and 97%. The rules were corrected with these titles in view, so the figures are the upper end.
- **Product and project managers** count as related (owner). Not if the project is a building, an installation, a relocation or a clinical trial: that is a construction manager's or another trade's work. "IT Project Manager" stays related.
- **"Accounts Executive"**, officer and assistant keep the books and are related to an accountant; "Account Executive" sells. "Key Accounts Executive" and titles that name sales or clients stay with sales.
- **Secretaries.** Who works for one person at the top ("Executive Secretary", "Confidential Secretary", "Secretary to the CEO", "PA to the Principal") is related to an "Executive Assistant". Company, legal and medical secretaries are not, and "Secretary" alone does not say enough.
- **What follows a dash** does not make the role when the title has named one: "Sales Development Representative - Digital Marketing Services" is sales.
- **Known and left:** building projects whose title does not say so; general software jobs in one language or for embedded systems, offered to frontend and backend developers; titles in other languages; specialist doctors.

The cases are in `tests/test_matching_quality.py`.

### D-185 — A full encrypted backup outside Neon comes before #95 is merged or deployed
Owner decision (2026-12-31), instead of a paid Neon plan: a complete, encrypted copy of production, kept outside Neon, is made and proven by a restore before #95 and its migrations 0019 to 0021 are merged or deployed.

**Set by the owner:** encrypted before it is stored, with a key that is never kept beside it; restored into a throwaway PostgreSQL, not a Neon branch; one run at a time, started by the owner after an approval of its own, with no retry after a failure; the login for it only reads, is on for three hours at most, and is switched off when the run ends; all Neon branches and the snapshot stay.

**How it is built** (implementation, not a decision): `RECOVERY.md`, "Full encrypted backup before a release". The daily backup of D-098 is not changed by this.

### D-186 — Five permanent workstreams, one register
Owner decision (first given 2026-12-27). The workstreams are core job discovery and intelligence; job and career management; user experience and platform experience; infrastructure, automation and reliability; security and production readiness. Release management is cross-cutting, not a sixth. There is one completion register, `COMPLETION.md`, and no competing one.

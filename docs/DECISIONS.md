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
Implemented in Batch 3. `users` (account + status) ← `user_identities` (provider ∈ email/telegram/oauth, unique `(provider, provider_subject)`, at most one email and one Telegram identity per user) and `user_credentials` (password hash, lockout state). `auth.service.link_identity` is the only way to attach a non-email identity and must only be called after a provider-specific verifier has proven ownership (Telegram login widget / Mini App init-data validation, Batch 4–5). No Telegram endpoint exists yet and none is claimed to work.

### D-025 — Named preference profiles with a versioned criteria document
Implemented in Batch 3. A user may keep up to `MATCH_MAX_PREFERENCE_PROFILES` (5) named profiles, exactly one default (partial unique index). Criteria are a validated JSONB document with `schema_version` (=1) using the Batch 2 taxonomy values (seniority, employment type, work mode, job function, canonical skills); a SHA-256 fingerprint of the normalised document versions it. Updates increment `version`; clients may send `expected_version` for optimistic concurrency (409). Notification settings are stored and validated but **not delivered**; no frequency or cap defaults are invented (owner decision).

### D-026 — Deterministic, explainable matching engine
Implemented in Batch 3 (`screed_api.matching.engine`). A pure function scores ten dimensions with configurable integer weights (title 20, function 10, skills 20, seniority 10, employment type 5, work arrangement 10, location 10, salary 7, freshness 5, quality 3) over the dimensions the user expressed a preference for; unknown job data scores 0 and is reported as missing information. Hard constraints (closed job, excluded skill/keyword, employment type, remote-only conflict, country without relocation, strict salary floor) are evaluated separately and make a job ineligible. A title-only match is capped at 74 (cannot be strong); no title/function/skill overlap caps at 49 (weak). Categories: strong ≥ 75, partial ≥ 50, weak, insufficient information (no relevance criteria, or ≥ 40 % of preference weight unknown), ineligible. Salaries are compared only in the same currency (annualised); there is **no currency conversion**. Every result carries `model_version` = base version + digest of the configuration, so any weight change invalidates stored matches.

### D-027 — Stored matches with fingerprints; stale matches are never served as current
Implemented in Batch 3. `job_matches` stores score, category, explanation, model version, preference fingerprint and job version (`jobs.content_changed_at`, a new marker bumped only by material content, enrichment or status changes — `updated_at` is touched by every ingestion run). Recommendations return only rows whose model version, fingerprint and job version still equal the live values, for jobs still listed. The worker task `maintenance:matching` refreshes due profiles incrementally (only jobs changed since the watermark, with 1 h overlap) and fully when inputs/model change or daily; users may trigger a rate-limited synchronous recalculation. Ineligible results and scores below `MATCH_MIN_STORED_SCORE` are not stored.

### D-028 — Export, deletion and retention for account data
Implemented in Batch 3. `GET /v1/me/export` returns all personal data (no hashes or token digests). `DELETE /v1/me` (password re-confirmation) hard-deletes the user and cascades to identities, credentials, sessions, tokens, profile, preferences, saved jobs and matches; security audit events are kept with `user_id` set to NULL and hold no personal data or secrets. Expired/revoked sessions and used tokens are pruned after 7 days; audit events after `SECURITY_AUDIT_RETENTION_DAYS` (365). Saved jobs are soft-unsaved (history kept); catalogue jobs referenced by saves cannot be deleted (`RESTRICT`).

## Proposed, not yet accepted
- Next.js + React frontend.
- Python + FastAPI backend.
- Python background workers.
- Render hosting.
- Greenhouse, Lever and Adzuna as candidate source integrations.
- 30–60 minute initial ingestion cadence for development/beta.

## Open decisions
- Launch geography and first job categories.
- Approved initial source list and legal/contractual use rights.
- Authentication provider for launch: built-in auth is implemented (D-021); keep it or adopt a provider? No paid service introduced.
- Transactional email provider (needed before email verification can be required or reset links delivered).
- Notification frequency, caps and quiet-hour defaults (settings are stored; no defaults invented).
- Subscription/plan restrictions on preference profiles or recommendations (none implemented).
- Salary currency conversion (none implemented; salaries compare within one currency only).
- First public release scope for application tracking.
- Domain, bot username and visual identity.
- Public launch capacity, backup/restore and support operations.
- Monetization and pricing.

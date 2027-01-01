# SCREED System Architecture

## Architecture rule
Start with a modular monolith and a separately deployed background worker. Do not introduce microservices, Redis, a vector database or a separate search service before a measured requirement justifies them.

State of 1 January 2027: what is described here runs in production (`1e26c8cd`), unless it names a decision that [COMPLETION.md](COMPLETION.md) marks with "Release".

## Components

### Web application
Implemented in Batch 5 (`apps/web`): Next.js + React + TypeScript (D-037). It serves the public job-search website and the Telegram Mini App from the same routes and components. The browser talks only to the Next.js server, which is a backend-for-frontend (D-038):
- Server Components and route handlers call the FastAPI API server-side. The API session token is kept in an HttpOnly cookie.
- Browser actions go through an allow-listed, CSRF-checked proxy (`/api/proxy/*` → `/v1/*`, never `/v1/admin`).
- The web server has no database access and no secrets.

API types are generated from the exported OpenAPI document. Mini App sign-in posts Telegram's raw `initData` to `POST /v1/auth/telegram/miniapp` (D-039).

### Backend API
Python + FastAPI. Owns authentication/authorization, search, job details, preferences, saved searches, saved jobs, applications and admin endpoints. Long-running work is enqueued, not executed inside user-facing HTTP requests. All of these are implemented, and beside them documents, interview preparation, job states (saved, viewed, hidden), the owner's dashboard and the Telegram webhook: `apps/api/src/screed_api/api/`.

### Ingestion framework (implemented, Build 2)
`screed_api.ingestion` — connector contract, registry and authorization gate, rate limiter, retry with exponential backoff and full jitter, HTTP helper, normalization, batched persistence with conservative deduplication, and run lifecycle. Entry points: the `IngestionPipeline` class and the `screed-ingest` CLI. See `docs/SOURCES.md`.

Live connectors (Batch 6, `ingestion/connectors/`): `greenhouse` (one source per configured employer board), `lever` (per employer site, global or EU host), `adzuna` (per configured country, needs credentials), `jobicy` (per region filter). They share `connectors/common.py` (HTML-to-text, explicit work-mode/employment/salary/date mapping, per-field provenance in `source_metadata.provenance`) and `HttpJsonClient` with a fixed host allowlist. `build_default_registry(settings)` registers fixtures plus every configured live connector; authorization comes from `ingestion/approvals.py`: approved keys, keys whose permission is still open, and withheld ones. More connectors followed: [SOURCES.md](SOURCES.md). The worker registers every source row at start (`sync_registered_sources`) so the admin API shows sources before they ever run, and schedules a source no more often than its `min_run_interval_seconds`. 35 live sources are on in production (1 January 2027).

```mermaid
sequenceDiagram
  participant P as Pipeline
  participant C as Connector
  participant DB as PostgreSQL
  P->>DB: tx: register source, authorization gate, reclaim stale runs, start run
  loop each page (bounded)
    P->>P: rate limiter wait
    P->>C: fetch_page(cursor) [retry/backoff, no DB connection held]
    P->>P: normalize + validate in memory
    P->>DB: tx: batched upserts + run counters + cursor checkpoint
  end
  P->>DB: tx: finish run (succeeded / partial / failed), source health, sync state
```

### Job intelligence (implemented, Batch 2)
`screed_api.intelligence` — deterministic, versioned enrichment applied on every ingestion write and backfilled by the worker (`reclassify`) whenever `CLASSIFIER_VERSION` changes. It normalizes vocabularies (seniority, employment type, work mode, job function), extracts skills, responsibilities and qualifications from description sections, annualizes salaries with fixed multipliers (no currency conversion), and scores metadata quality 0–100 with flags. Precedence is fixed: **a value the source published wins**, except that a seniority label gives way to a level the advert's own title states (D-176, [CLASSIFICATION.md](CLASSIFICATION.md)); otherwise the highest-confidence proposal ≥ 0.5 from an `Extractor`; otherwise unknown. Extractors may only propose whitelisted fields, and extracted text must occur verbatim in the source text, so a future model-based extractor cannot invent facts. Every value's origin is recorded in `jobs.field_provenance` (`source`, `inferred`, `extracted`, `derived`, `source_unrecognized`). No AI provider is used or required.

### Job lifecycle (implemented, Batch 2)
`screed_api.catalogue.lifecycle` — `open → possibly_stale → closed` with `closed_reason` `expired` (closing date passed), `delisted` (every listing missing longer than the close threshold) or `unverified` (not re-verified by any source within the close threshold). Jobs from a partial feed are never closed as `unverified` (D-107). Listings are marked `missing_since` only after a *successful full-snapshot* run of their source; partial or failed runs never mark anything missing. Reappearing listings reopen their job. Nothing is deleted.

### Search API (implemented, Batch 2)
`screed_api.api` — public read endpoints `/v1/jobs`, `/v1/jobs/{id}`, `/v1/companies`, `/v1/companies/{id}`, `/v1/sources`; token-protected operator endpoints under `/v1/admin`. PostgreSQL full-text search over a generated, weighted `tsvector` (title A, description B) with a GIN index, employer names (their jobs first; skipped when the query excludes a word), JSONB skills containment (GIN), trigram location matching, keyset pagination for the default `recent` ordering and bounded offsets for `relevance`/`salary`. Each request runs in one read transaction with a `statement_timeout`. Synthetic (fixture) jobs are labelled `is_synthetic` and are excluded everywhere when fixtures are not allowed (production).

### Background worker (implemented, Batch 2)
`screed-worker` (`screed_api.worker`) — an independent process, separate from the API, that runs scheduled tasks stored in PostgreSQL (`scheduled_tasks`): fixture/approved-source ingestion, lifecycle refresh, enrichment backfill, stale-run recovery, history and auth-record pruning, and match recalculation. Tasks are claimed with an expiring lease via `FOR UPDATE SKIP LOCKED`, so several workers can run safely and a crashed worker's task is reclaimed after its lease. Failures retry with capped exponential backoff and jitter; every attempt is recorded in `task_runs`; liveness is recorded in `worker_heartbeats`. Between tasks the worker sleeps until the next due task (bounded by `WORKER_MAX_SLEEP_SECONDS`) and closes its pooled connections first, so Neon can scale to zero. In production it is started by GitHub Actions in bounded batches (`screed-worker batch`), not as a permanent process: [WORKER_SCHEDULING.md](WORKER_SCHEDULING.md). Telegram delivery is built and off.

```mermaid
flowchart LR
  W[screed-worker] -- claim (SKIP LOCKED, lease) --> ST[(scheduled_tasks)]
  W --> I[ingest:source] --> P[IngestionPipeline + enrichment]
  W --> L[lifecycle] & R[reclassify] & RR[recover_runs] & PR[prune]
  W -- outcome --> TR[(task_runs)]
  W -- heartbeat --> WH[(worker_heartbeats)]
```

### Accounts and authentication (implemented, Batch 3)
`screed_api.auth` — built-in email + password accounts (Argon2id), opaque bearer session tokens stored as SHA-256 digests, single-use one-time tokens for email verification and password reset, lockout and per-client rate limiting, enumeration-safe responses, a security audit trail, and a `Mailer` interface (default `NullMailer`: no email is sent until a provider is chosen; Batch 7 adds SMTP/file/memory backends and honest "unavailable" reporting). Identities (`email`, `telegram`, `oauth`) are separate from credentials; `link_identity` is the contract the Telegram batch will call after verifying Telegram data. FastAPI dependency `PrincipalDep` resolves the session for every `/v1/me/*` route; routes never accept a user id.

### Preferences and matching (implemented, Batch 3)
`screed_api.preferences` validates preference criteria (taxonomy values from Batch 2, canonical skills) and fingerprints them; `profile_criteria` puts the stored document and the `remote_areas` column together. `screed_api.matching.engine` is a pure, deterministic scorer producing a 0–100 score, a category and a structured explanation; `screed_api.matching.service` persists results in `job_matches`, versioned by model version, preference fingerprint and job content version, so outdated results are never listed as current. Recalculation runs in the worker (`maintenance:matching`, incremental by `jobs.content_changed_at`) or on a rate-limited user request — never on read.

```mermaid
flowchart LR
  PP[(preference_profiles)] -- criteria + fingerprint --> E[matching.engine evaluate]
  J[(jobs: open, recent)] -- facts --> E
  E -- score, category, explanation --> JM[(job_matches)]
  JM -- current rows only --> R[/v1/me/recommendations/]
  W[screed-worker maintenance:matching] --> E
  U[POST .../recalculate] --> E
```

### Database
PostgreSQL. Neon is the initial hosting target. Keep provider-specific connection settings at the infrastructure boundary and migrations portable.

### Telegram
Telegram Bot API for commands, alerts and digests. The Mini App is the same web frontend (`/miniapp` entry). Its initialization data is validated by the API using Telegram's official HMAC procedure, with freshness checks, and the account for that Telegram user is found or created (D-039, D-067; see TELEGRAM_FIRST.md).

### Notifications and Telegram bot (implemented, Batch 4; the bot is live, alert delivery is off and was only tested against a mocked Telegram)
- `screed_api.telegram.client` — a minimal client for the official Bot API over HTTPS (`httpx`), with timeouts, envelope validation, error classification (retryable, rate limited, blocked, invalid chat, invalid format, bad request, configuration) and no token in any error or log line. `SendThrottle` paces messages globally and per chat and honours `retry_after`.
- `POST /v1/telegram/webhook` (`api/telegram_webhook.py`) — secret-token authenticated, idempotent per `update_id`, short database work only; replies are sent after the response. The bot (`telegram/bot.py`) handles `/start [code]`, `/help`, `/settings`, `/alerts`, `/pause`, `/resume`, `/minscore`, `/frequency`, `/quiet`, `/timezone`, `/recommendations`, `/top`, `/saved`, `/history`, `/unlink` and inline buttons (job details, why this match, save, unlink confirmation). It reads stored matches and the matching engine's explanation; it never runs matching or ingestion.
- `notifications/service.py` — linking challenges, unlinking, channel state and alert settings, shared by the API and the bot.
- `notifications/generation.py` → `notifications/delivery.py` → `notifications/maintenance.py` — worker tasks (below). `notifications/schedule.py` holds the pure time rules (quiet hours, digests, time zones, expiry, backoff) and `notifications/render.py` the HTML templates. `notifications/facts.py` normalizes the material job facts compared for update alerts (D-033).

Pipeline stages are separate: match detection (Batch 3 matching) → eligibility and event creation (generation, SQL) → scheduling (`scheduled_at`, `expires_at`) → claim and re-check (lease) → rendering → Telegram call (no transaction open) → outcome recording → retry, expiry and lease recovery. Delivery is at-least-once (D-034).

### Production hardening (implemented, Batch 7)
- `screed_api.ratelimit`: a shared sliding-window rate limiter backed by PostgreSQL (`rate_limit_counters`, D-047).
  - One atomic upsert per limited request; HMAC-keyed rows, so no raw IPs.
  - It fails open on database errors.
  - `MemoryRateLimiter` is the local-only alternative.
  - Used by the `/v1/*` middleware and the auth, password-reset (per address) and Mini App sign-in throttles.
- `screed_api.observability`: a pure ASGI middleware that assigns or propagates `X-Request-ID`, writes the access log line and turns unhandled exceptions into a generic 500 that carries the request id.
- `screed_api.auth.mailer`: a provider-independent `Mailer` with four backends (D-048):
  - `NullMailer`: delivery unavailable; this is reported, never hidden;
  - `MemoryMailer`: tests;
  - `FileMailer`: local `.eml` files;
  - `SmtpMailer`: STARTTLS or implicit TLS only.

  `GET /v1/capabilities` tells clients whether email works.
- `config.require_safe_production`: the API, worker and CLIs refuse unsafe production settings at startup. `apps/web/src/instrumentation.ts` does the same for the web server (D-049).
- Health is split three ways (D-050): `/health/live` (process), `/health/ready` (database plus migration head) and `/v1/admin/health` (worker, tasks, sources, delivery, email).
- The website names the visitor to the API through an authenticated relay header when a second proxy sits between them (D-051).

### Hosting
Hosting is Vercel (D-066): the API as one Python function (`apps/api/vercel.json`, `index.py`) and the website as Next.js, both in Frankfurt; in production since December 2026 (`docs/PRODUCTION_LAUNCH.md`). The website calls the API's public https address. The worker is a scheduled GitHub workflow that checks out `main`, not the deployed release ([#85](https://github.com/Flux-web3/Screed/pull/85) would change that). The database is Neon. Before the move the plan was Render: [DEPLOYMENT.md](DEPLOYMENT.md).

## Data flow
```mermaid
flowchart TD
  S[Approved job sources] --> C[Source connectors]
  C --> N[Normalize and validate]
  N --> D[Deduplicate and upsert]
  D --> DB[(PostgreSQL catalogue)]
  DB --> M[Preference matching - worker]
  M --> G[Alert generation - worker]
  G --> Q[(notifications outbox)]
  Q --> W[Delivery worker: claim, send, record]
  W -->|sendMessage| T[Telegram Bot API]
  T -->|webhook updates| API[FastAPI]
  U[Browser: website / Telegram Mini App] --> BFF[Next.js server - BFF, HttpOnly session cookie]
  BFF --> API
  API --> DB
```

## Workload separation
- User requests are short, bounded API operations.
- Source network requests happen outside database transactions.
- Ingestion writes are batched.
- Notification delivery is asynchronous and retryable.
- Public catalogue reads may be cached; private user data must never be shared across users through cache keys.
- Liveness endpoints must not query the database just to prove the web process is alive.

## Scalability
Scale API and worker independently. Measure query plans, compute use, storage, egress, source reliability and delivery backlog before increasing infrastructure complexity.

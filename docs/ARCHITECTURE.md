# SCREED System Architecture

## Architecture rule
Start with a modular monolith and a separately deployed background worker. Do not introduce microservices, Redis, a vector database or a separate search service before a measured requirement justifies them.

## Components

### Web application
Proposed: Next.js + React (see DECISIONS — not yet accepted; no frontend code exists yet). Serves the public job-search website and Telegram Mini App. The browser calls the backend API; it must not connect directly to PostgreSQL.

### Backend API
Python + FastAPI. Owns authentication/authorization, search, job details, preferences, saved searches, saved jobs, applications and admin endpoints. Long-running work is enqueued, not executed inside user-facing HTTP requests. Implemented so far: health endpoints (Build 1) and the read-only search, catalogue and operator endpoints (Batch 2); accounts, preferences and saved items are later batches.

### Ingestion framework (implemented, Build 2)
`screed_api.ingestion` — connector contract, registry and authorization gate, rate limiter, retry with exponential backoff and full jitter, HTTP helper, normalization, batched persistence with conservative deduplication, and run lifecycle. Entry points: the `IngestionPipeline` class and the `screed-ingest` CLI. Only synthetic fixture connectors exist. See `docs/SOURCES.md`.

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
`screed_api.intelligence` — deterministic, versioned enrichment applied on every ingestion write and backfilled by the worker (`reclassify`) whenever `CLASSIFIER_VERSION` changes. It normalizes vocabularies (seniority, employment type, work mode, job function), extracts skills, responsibilities and qualifications from description sections, annualizes salaries with fixed multipliers (no currency conversion), and scores metadata quality 0–100 with flags. Precedence is fixed: **a value the source published always wins**; otherwise the highest-confidence proposal ≥ 0.5 from an `Extractor`; otherwise unknown. Extractors may only propose whitelisted fields, and extracted text must occur verbatim in the source text, so a future model-based extractor cannot invent facts. Every value's origin is recorded in `jobs.field_provenance` (`source`, `inferred`, `extracted`, `derived`, `source_unrecognized`). No AI provider is used or required.

### Job lifecycle (implemented, Batch 2)
`screed_api.catalogue.lifecycle` — `open → possibly_stale → closed` with `closed_reason` `expired` (closing date passed), `delisted` (every listing missing longer than the close threshold) or `unverified` (not re-verified by any source within the close threshold). Listings are marked `missing_since` only after a *successful full-snapshot* run of their source; partial or failed runs never mark anything missing. Reappearing listings reopen their job. Nothing is deleted.

### Search API (implemented, Batch 2)
`screed_api.api` — public read endpoints `/v1/jobs`, `/v1/jobs/{id}`, `/v1/companies`, `/v1/companies/{id}`, `/v1/sources`; token-protected operator endpoints under `/v1/admin`. PostgreSQL full-text search over a generated, weighted `tsvector` (title A, description B) with a GIN index, JSONB skills containment (GIN), trigram location matching, keyset pagination for the default `recent` ordering and bounded offsets for `relevance`/`salary`. Each request runs in one read transaction with a `statement_timeout`. Synthetic (fixture) jobs are labelled `is_synthetic` and are excluded everywhere when fixtures are not allowed (production).

### Background worker (implemented, Batch 2)
`screed-worker` (`screed_api.worker`) — an independent process, separate from the API, that runs scheduled tasks stored in PostgreSQL (`scheduled_tasks`): fixture/approved-source ingestion, lifecycle refresh, enrichment backfill, stale-run recovery and history pruning. Tasks are claimed with an expiring lease via `FOR UPDATE SKIP LOCKED`, so several workers can run safely and a crashed worker's task is reclaimed after its lease. Failures retry with capped exponential backoff and jitter; every attempt is recorded in `task_runs`; liveness is recorded in `worker_heartbeats`. Between tasks the worker sleeps until the next due task (bounded by `WORKER_MAX_SLEEP_SECONDS`) and closes its pooled connections first, so Neon can scale to zero. Telegram delivery and preference matching are later batches.

```mermaid
flowchart LR
  W[screed-worker] -- claim (SKIP LOCKED, lease) --> ST[(scheduled_tasks)]
  W --> I[ingest:source] --> P[IngestionPipeline + enrichment]
  W --> L[lifecycle] & R[reclassify] & RR[recover_runs] & PR[prune]
  W -- outcome --> TR[(task_runs)]
  W -- heartbeat --> WH[(worker_heartbeats)]
```

### Database
PostgreSQL. Neon is the initial hosting target. Keep provider-specific connection settings at the infrastructure boundary and migrations portable.

### Telegram
Telegram Bot API for commands, alerts and digests. The Mini App is the same web frontend. Telegram Mini App initialization data must be validated server-side using the official procedure.

### Hosting
Render is the proposed initial hosting platform:
- Web/API service.
- Separate background worker service.
- Shared external PostgreSQL database.

## Data flow
\`\`\`mermaid
flowchart TD
  S[Approved job sources] --> C[Source connectors]
  C --> N[Normalize and validate]
  N --> D[Deduplicate and upsert]
  D --> DB[(PostgreSQL catalogue)]
  DB --> M[Saved-search matching]
  M --> Q[Notification outbox]
  Q --> W[Telegram delivery worker]
  W --> T[Telegram bot]
  U[Website / Telegram Mini App] --> API[FastAPI]
  T --> API
  API --> DB
\`\`\`

## Workload separation
- User requests are short, bounded API operations.
- Source network requests happen outside database transactions.
- Ingestion writes are batched.
- Notification delivery is asynchronous and retryable.
- Public catalogue reads may be cached; private user data must never be shared across users through cache keys.
- Liveness endpoints must not query the database just to prove the web process is alive.

## Scalability
Scale API and worker independently. Measure query plans, compute use, storage, egress, source reliability and delivery backlog before increasing infrastructure complexity.

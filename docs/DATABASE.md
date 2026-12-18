# SCREED Database Design and Neon Operating Model

## Provider and data model
PostgreSQL is the selected database model for the initial implementation. Neon is the initial provider target; keep provider selection isolated from product and data-access code.

Use one shared multi-tenant database. All users share the canonical job catalogue. User-specific preferences, saved searches, saved jobs and applications are scoped to the authenticated user.

## Implemented schema (Alembic head: `0003_intelligence_search_worker`)

| Revision | Tables / changes |
|---|---|
| `0001_initial_schema` (Build 1) | `companies`, `sources`, `source_runs`, `jobs`, `job_sources` with constraints and indexes. |
| `0002_ingestion_framework` (Build 2, additive) | `sources`: `source_kind`, `authorization_status`, `policy` (JSONB), `sync_state` (JSONB), `health_status`, `consecutive_failures`, `last_run_started_at`, `last_success_at`, `last_failure_at`, `last_error_summary`. `source_runs`: `trigger`, `heartbeat_at`, `error_code`, `last_cursor`, counters (`inserted`, `updated`, `unchanged`, `merged`, `duplicate`, `pages_fetched`, `retry`, `rate_limit_wait_ms`), partial unique index `uq_source_runs_one_running_per_source`. New `source_run_rejections`. `jobs.primary_source_id` + `ix_jobs_canonical_url`. `job_sources`: `url_is_job_specific`, `last_source_run_id`, `source_metadata` (JSONB), `raw_payload` (JSONB, only when source policy permits), `updated_at`, `ix_job_sources_canonical_url`. |
| `0003_intelligence_search_worker` (Batch 2, additive) | `jobs`: lifecycle (`listed_at` NOT NULL, `closes_at`, `closed_reason` ∈ expired/delisted/unverified, `status_changed_at`), `is_synthetic`, enrichment (`job_function`, JSON `skills`, `responsibilities`, `required_qualifications`, `preferred_qualifications`, `quality_flags`, `field_provenance`, `quality_score` 0–100, `classifier_version`), `salary_annual_min/max` NUMERIC(16,2), generated `search_vector` tsvector. Indexes: `ix_jobs_status_listed_at (status, listed_at, id)`, `job_function`, `seniority`, `(salary_currency, salary_annual_max)`, `closes_at`, `classifier_version`, GIN `skills`, GIN `search_vector`, trigram GIN `location_text` (`pg_trgm` extension). `job_sources.missing_since`; `source_runs.missing_count`. New tables `scheduled_tasks`, `task_runs`, `worker_heartbeats`. Backfill: `listed_at = coalesce(published_at, first_seen_at)`; `is_synthetic` from the primary source's kind. |

Existing `sources` rows upgrade to `source_kind='live'`, `authorization_status='pending_review'`, so nothing pre-existing becomes runnable without review. A check constraint keeps `source_kind='fixture'` and `authorization_status='fixture'` consistent.

Downgrading 0003 drops its columns, indexes and tables but deliberately leaves the `pg_trgm` extension installed (other objects may depend on it).

### Migration-only objects
`jobs.search_vector` (a `GENERATED ALWAYS … STORED` column) and the two expression/operator-class indexes `ix_jobs_search_vector` and `ix_jobs_location_text_trgm` exist only in the migration. They are listed in `screed_api.db.search` (`MIGRATION_ONLY_COLUMNS`, `MIGRATION_ONLY_INDEXES`) and excluded from autogenerate through `include_object`, so `alembic check` stays meaningful for everything else. Queries reference the vector through `JOBS_SEARCH_VECTOR`. The text-search configuration is fixed to `english`; changing it requires a new migration that recreates the column.

### Search query pattern
- Filters always start from `status = 'open'` (plus `possibly_stale` on request) and `NOT is_synthetic` outside fixture environments, served by `ix_jobs_status_listed_at`.
- Default ordering `listed_at DESC, id DESC` uses keyset pagination (cursor = last row's `(listed_at, id)`), which stays constant-cost at any depth.
- `relevance` (`ts_rank_cd`) and `salary` orderings use bounded offsets (max 1000) because their keys are not stable keyset columns.
- Salary filters and ordering compare `coalesce(salary_annual_max, salary_annual_min)` **within one currency**. Annualization multipliers: year 1, month 12, week 52, day 260, hour 2080. There is no currency conversion; jobs without a published salary never match a salary filter.
- Only the list columns needed for a result card are selected.
- Each API request sets `statement_timeout` transaction-locally.

### Worker state
`scheduled_tasks` holds one row per task key (`ingest:<source_key>`, `maintenance:*`) with interval, next run, lease owner/expiry and failure streak; schedules that are no longer desired are disabled, never deleted. `task_runs` is append-only history pruned after `WORKER_HISTORY_RETENTION_DAYS` (default 30), together with `source_run_rejections` of runs older than that. Catalogue rows (jobs, listings, companies, source runs) are never pruned.

### Ingestion write pattern
- Per page: fetch with no connection checked out → validate in memory → one transaction with a constant number of statements (company upsert + lookup, listing lookup, cross-source lookup, one batched `INSERT` per table, batched `UPDATE`s, run counters).
- Job IDs are generated client-side (UUIDv4) so job inserts are a single batched statement.
- Run exclusivity uses the partial unique index rather than session advisory locks, which are unsafe behind Neon's transaction-mode PgBouncer.
- `updated_at` is set explicitly by ingestion writes (core-level bulk statements bypass ORM `onupdate`).
- Enrichment runs in memory before the write; its columns are part of the same batched statements. Changing `CLASSIFIER_VERSION` changes the content fingerprint, so the first run after an upgrade reports existing jobs as `updated` once.
- Successful full-snapshot runs mark absent listings `missing_since` in one set-based `UPDATE`.

## Proposed entities
| Entity | Purpose |
|---|---|
| source_run_rejections | Bounded sample of rejected candidates with reason codes (implemented) |
| users | Internal user identity and auth-provider mapping |
| user_preferences | Candidate and notification preferences |
| companies | Normalized employer identity |
| sources | Registered job providers/connectors |
| source_runs | Connector execution history and counts |
| jobs | Canonical vacancy |
| job_sources | Original source records and provenance |
| job_history | Material changes to a job |
| saved_searches | User-owned search and alert rules |
| saved_jobs | User bookmarks |
| applications | User-managed application pipeline |
| notification_outbox | Durable pending notification intents |
| notification_logs | Delivery outcomes and retries |
| taxonomy | Controlled role, industry and seniority classifications |

## Data rules
- Keep salary amount, currency and pay period separate.
- Keep source publication time separate from first-seen, last-seen and last-verified times.
- Use nullable fields when sources do not provide information.
- Preserve original job URLs and source attribution.
- Store timestamps in UTC; localize in the UI.
- Store raw source payloads only when source terms and retention policy permit.
- Add a unique constraint for a stable source ID within a source.
- Add a unique constraint on user_id + job_id for saved jobs.
- Use Alembic migrations checked into `apps/api/migrations/versions/` (`database/migrations/` holds only notes).

## Multi-tenant authorization
Every user-owned row must be scoped to the authenticated principal. A user must never read or mutate another user's preferences, searches, saved jobs or application records. Test both allowed and denied paths. Never expose privileged database credentials to the browser.

## Neon compute model
Neon's Free compute allowance is shared by the SCREED project, not allocated separately to each registered user. Compute-hours are approximately provisioned compute units multiplied by active time.

At 0.25 CU, 100 CU-hours represents up to 400 active hours in a 30-day month, before compute scaling and other plan limits. Autosuspend controls idle usage, but it does not make database activity free.

Neon scales compute to zero after its configured idle window (five minutes in the current baseline). Requests and worker operations can wake the shared compute. Busy traffic can keep it active longer or require more compute.

## Required efficiency rules
1. Start with the smallest suitable compute size and measure latency.
2. Keep autosuspend enabled. Do not send synthetic database pings or keepalive queries.
3. Keep liveness endpoints stateless and independent of database queries.
4. Use Neon's pooled endpoint for runtime connections where compatible.
5. Use bounded connection pools; release connections and transactions promptly.
6. Never hold a database transaction open during external network requests.
7. Fetch externally first, normalize in memory, then batch inserts/upserts.
8. Coalesce ingestion into configurable batches where source freshness allows. Start by testing 30–60 minute intervals rather than many small writes.
9. Avoid aggressive database polling.
10. Cache suitable public data and taxonomy; never share private data across users.
11. Debounce search, paginate responses and select only fields needed for each view.
12. Add indexes based on observed queries and query plans.
13. Track compute-hours, active time, scale-up events, storage, egress, latency and pool saturation.

## Workload warning
A frequent schedule can consume compute even when queries are short, because the autosuspend idle period follows activity. A 15-minute schedule can incur an active period plus idle tail each cycle. Estimate with measured activity, not query count alone.

A fixed number of CU-hours does not guarantee a user count. Concurrent traffic, query complexity and compute scaling matter. Load-test representative search and ingestion workloads before public launch.

## Initial Free-tier guardrails
Internal alert suggestions: 60 CU-hours/month (warning), 80 (high warning), and define a corrective action before 90. These are SCREED guardrails, not provider-enforced limits.

## Capacity policy
- Development: Neon Free with sample data, autosuspend and strict metering.
- Limited beta: Free only while measured usage, latency and availability are acceptable.
- Public production: select capacity from observed compute, concurrency, storage, egress, backup and recovery needs. Do not promise production uptime on a capped Free allowance.

## Portability
- Keep SQL migrations in version control.
- Use standard PostgreSQL features where practical.
- Keep database access behind the API/data-access layer.
- Keep auth-provider integration replaceable.
- Never connect directly from the browser.
- Test migrations, export and restore before a provider change.

## Official references
- https://neon.com/pricing
- https://neon.com/docs/introduction/autoscaling
- https://neon.com/docs/connect/connection-pooling

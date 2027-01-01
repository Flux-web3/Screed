# SCREED Database Design and Neon Operating Model

## Provider and data model
PostgreSQL 16 on Neon Free, in production since December 2026. Keep provider selection isolated from product and data-access code.

Use one shared multi-tenant database. All users share the canonical job catalogue. User-specific preferences, saved searches, saved jobs and applications are scoped to the authenticated user.

## Implemented schema (Alembic head: `0021_career_details`; production is at `0018_job_retention`)

**Production verified on 1 January 2027, 01:28 UTC:** `0018_job_retention`, 64 tables, 197 indexes. Migrations 0019 to 0021 exist only on draft [#95](https://github.com/Flux-web3/Screed/pull/95); CI applied them to test databases, and none of them has touched production.

| Revision | Tables / changes |
|---|---|
| `0001_initial_schema` (Build 1) | `companies`, `sources`, `source_runs`, `jobs`, `job_sources` with constraints and indexes. |
| `0002_ingestion_framework` (Build 2, additive) | `sources`: `source_kind`, `authorization_status`, `policy` (JSONB), `sync_state` (JSONB), `health_status`, `consecutive_failures`, `last_run_started_at`, `last_success_at`, `last_failure_at`, `last_error_summary`. `source_runs`: `trigger`, `heartbeat_at`, `error_code`, `last_cursor`, counters (`inserted`, `updated`, `unchanged`, `merged`, `duplicate`, `pages_fetched`, `retry`, `rate_limit_wait_ms`), partial unique index `uq_source_runs_one_running_per_source`. New `source_run_rejections`. `jobs.primary_source_id` + `ix_jobs_canonical_url`. `job_sources`: `url_is_job_specific`, `last_source_run_id`, `source_metadata` (JSONB), `raw_payload` (JSONB, only when source policy permits), `updated_at`, `ix_job_sources_canonical_url`. |
| `0003_intelligence_search_worker` (Batch 2, additive) | `jobs`: lifecycle (`listed_at` NOT NULL, `closes_at`, `closed_reason` ∈ expired/delisted/unverified, `status_changed_at`), `is_synthetic`, enrichment (`job_function`, JSON `skills`, `responsibilities`, `required_qualifications`, `preferred_qualifications`, `quality_flags`, `field_provenance`, `quality_score` 0–100, `classifier_version`), `salary_annual_min/max` NUMERIC(16,2), generated `search_vector` tsvector. Indexes: `ix_jobs_status_listed_at (status, listed_at, id)`, `job_function`, `seniority`, `(salary_currency, salary_annual_max)`, `closes_at`, `classifier_version`, GIN `skills`, GIN `search_vector`, trigram GIN `location_text` (`pg_trgm` extension). `job_sources.missing_since`; `source_runs.missing_count`. New tables `scheduled_tasks`, `task_runs`, `worker_heartbeats`. Backfill: `listed_at = coalesce(published_at, first_seen_at)`; `is_synthetic` from the primary source's kind. |
| `0004_accounts_prefs_matching` (Batch 3, additive) | `jobs.content_changed_at` (NOT NULL, backfilled from `updated_at`, indexed): bumped only by material content, enrichment or status changes. New tables: `users` (status), `user_identities` (unique `(provider, provider_subject)`; partial unique one identity per provider per user except `oauth`), `user_credentials` (PK `user_id`; Argon2id hash, failure counter, lock), `auth_sessions` (unique `token_hash`, expiry, revocation), `auth_tokens` (one-time verification/reset digests), `security_audit_events` (`user_id` ON DELETE SET NULL), `user_profiles` (PK `user_id`), `preference_profiles` (JSONB `criteria`/`notifications`, `version`, `fingerprint`, matching watermarks; unique `(user_id, name)`, partial unique one default per user), `saved_jobs` (unique `(user_id, job_id)`, soft unsave, partial index on active saves; `job_id` ON DELETE RESTRICT), `job_matches` (unique `(preference_id, job_id)`, score 0–100 check, category check, `model_version`, `preference_fingerprint`, `job_version`, JSONB explanation, `previous_score`/`score_changed_at`; index `(preference_id, score, job_id)`). All user-owned tables cascade from `users`. |
| `0005_notifications_telegram` (Batch 4, additive) | `jobs.reopened_at` (set by ingestion when a closed job is listed again). New tables: `user_notification_settings` (PK `user_id`; `enabled`, `paused_until`, nullable overrides `frequency`/`min_score`/`max_per_day`/`quiet_hours_start`/`quiet_hours_end`/`timezone`, generation watermark `generated_through`, `version`), `notification_channels` (channel, `identity_id` ON DELETE SET NULL, `address` = Telegram chat id, status active/blocked/revoked; partial unique: one active channel per user and channel, one active user per address), `telegram_link_challenges` (unique `code_hash` SHA-256, status, expiry, failed attempts), `notifications` (user, job, profile, match, channel, kind, `episode_key`, JSONB `eligibility`, score, template version, status, timestamps, attempts, lease, provider message id, sanitized error, `read_at`; unique `(user_id, job_id, episode_key)`; partial index on due rows; checks for status, kind, score, lease while processing and `sent_at` when sent), `notification_transitions` (append-only status log), `telegram_updates` (processed `update_id`s). Data: profile `notifications` documents converted to `{include_in_alerts, min_score, job_functions}`; the downgrade restores the Batch 3 shape with alerts off and drops the Batch 4 tables (verified in CI). |
| `0006_job_update_alerts` (Batch 4 follow-up, additive) | `notifications.job_facts` (JSONB, nullable: the material facts shown to the user, captured at claim; NULL for older rows), kind check now allows `job_updated`, partial unique index `uq_notifications_one_inflight_update` on `(user_id, job_id)` for queued/processing `job_updated` rows. Existing notifications are untouched; the downgrade deletes only `job_updated` rows (verified in CI, `scripts/migration_probe_0006.py`). |
| `0007_source_kill_switch` (Batch 6, additive) | `sources.disabled_reason` (TEXT, nullable, check `ck_sources_disabled_reason_length` ≤ 500 characters) and `sources.enabled_changed_at` (timestamptz, nullable): why and when an operator last switched a source. Existing rows keep their `is_enabled` value and get NULLs (no invented reason). The downgrade drops both columns and keeps every source row (verified in CI, `scripts/migration_probe_0007.py`). |
| `0008_shared_rate_limits` (Batch 7, additive) | New table `rate_limit_counters`. Columns: `key_hash` (64-char HMAC-SHA-256, primary key), `scope`, `period_seconds`, `window_start`, `current_count`, `previous_count`, `expires_at`. Checks `ck_rate_limit_counters_nonnegative_counts` and `ck_rate_limit_counters_positive_period`; index `ix_rate_limit_counters_expires_at` for pruning. Holds shared rate-limit state across API instances (D-047). No raw IP addresses or emails, only keyed hashes. Rows expire after two windows and are pruned by the worker. Existing data is untouched; the downgrade drops only this table (verified in CI, `scripts/migration_probe_0008.py`). |
| `0009_saved_searches_job_reports` (additive) | New table `saved_searches` (`user_id` → users ON DELETE CASCADE, `name` unique per user, `query` JSON of `GET /v1/jobs` filters, `alerts_enabled`, `checked_through` alert watermark; partial index `ix_saved_searches_alerts`). New table `job_reports` (one per user and job, `reason` ∈ expired/spam/inaccurate/duplicate/other, `status` open/resolved/dismissed). Notification kind `saved_search` added to `ck_notifications_valid_kind`. The downgrade deletes saved-search notifications and drops both tables. |
| `0010_duplicate_review` (additive) | New table `job_duplicate_candidates` and column `jobs.duplicate_of_job_id`; the closed reason `duplicate`. The downgrade labels such jobs `delisted` and loses the review history. |
| `0011_applications` (additive) | New tables `applications`, `application_events`, `application_interviews`, `application_reminders`; `user_notification_settings.reminders_enabled`. The downgrade deletes users' applications. |
| `0012_candidate_profile` (additive) | New tables `profile_experiences`, `profile_education`, `profile_certifications`, `profile_projects`, `profile_languages`, `candidate_skills`, `resume_documents`, `resume_extractions`, `profile_change_events`; new columns on `user_profiles` and `applications`. Resume files are not stored. |
| `0013_interview_prep` (additive) | New tables `prep_plans`, `prep_tasks`, `prep_questions`, `star_answers`, `practice_sessions`, `practice_responses`, `prep_events`. |
| `0014_career_documents` (additive) | New tables `career_documents`, `document_versions`, `application_documents`, `document_events`. Generated files are not stored. |
| `0015_telegram_login` (additive) | New table `telegram_login_requests`: website sign-in approved in the bot (D-067). |
| `0016_remote_eligibility` (additive) | `jobs.remote_scope` (nullable; check `ck_jobs_valid_remote_scope`: worldwide, countries, regions, unspecified), `eligible_countries` and `eligible_regions` (JSONB lists, default `[]`): who may apply to a remote job (D-069). Older code still runs. |
| `0016a_hidden_jobs` (additive) | New table `hidden_jobs`: the jobs a user hid (D-150; the button was called "Not interested" until D-164). `user_id` → users ON DELETE CASCADE, unique `(user_id, job_id)`, index `(user_id, hidden_at, id)`. `job_id` is not a foreign key and the row stores title, company, place, work mode, employment type and source ids, so hiding never keeps a job in the catalogue and is not forgotten when a job is dropped and imported again. No existing table changes and older code still runs; the downgrade drops only this table. |
| `0016b_owner_dashboard` (additive) | New table `user_roles` (`user_id` → users ON DELETE CASCADE, `role` checked to be `owner`, `granted_at`; primary key `(user_id, role)`). New table `apply_clicks`: one row per press on a link to a job's original advert (D-152), with the job's and source's names at the time and a visitor key that changes daily; indexes on `clicked_at` and on visitor, job, source and time. It has no foreign key. No existing table changes and older code still runs; the downgrade drops both tables. |
| `0016c_support_contacts` (additive) | New table `support_contacts` (`kind` checked to be email, whatsapp, phone, telegram or other; `label`, `value`, `note`, `active` default false, `position`, timestamps) for the public Support page (D-153). No existing table changes and older code still runs; the downgrade drops only this table. |
| `0016d_match_visits` (additive) | New table `match_visits`: when a user last looked at the matches of a preference profile (D-154). `preference_id` (primary key) → preference_profiles and `user_id` → users, both ON DELETE CASCADE; `last_seen_at`, `seen_through`, `previous_seen_at`, `new_after`; index on `user_id`. No existing table changes and older code still runs; the downgrade drops only this table. |
| `0016e_remote_areas` (additive) | New column `preference_profiles.remote_areas` (JSONB, NOT NULL, default `[]`): regions whose remote jobs the user can take, beside the countries in `criteria` (D-160). It is a column because older code refuses keys in `criteria` that it does not know. Older code still runs and ignores it; the downgrade drops only this column. |
| `0016f_viewed_jobs` (additive) | New table `viewed_jobs`: the jobs a user has opened (D-162), with the columns of `hidden_jobs` and `viewed_at` in place of `hidden_at`. The lists read only `user_id` and `job_id`. `user_id` → users ON DELETE CASCADE, unique `(user_id, job_id)`, index `(user_id, viewed_at, id)`. No existing table changes and older code still runs; the downgrade drops only this table. |
| `0016g_copy_index` (additive) | New index `ix_jobs_company_title_key` on `jobs (company_id, title key)`, where the title key is the expression in `catalogue.marks`. It finds the copies of hidden and "Not interested" jobs (D-150, D-162, D-164). About 2.5 MB for 40,000 jobs. Creating it holds back writes to `jobs` for the second or so it takes. Older code still runs and does not need it. |
| `0016h_not_interested_jobs` (additive) | New table `not_interested_jobs`: the jobs a user wants no alerts about (D-164), with the columns of `hidden_jobs` and `not_interested_at` in place of `hidden_at`. `user_id` → users ON DELETE CASCADE, unique `(user_id, job_id)`, index `(user_id, not_interested_at, id)`. No row is copied: every hidden job stays hidden, as it is. No existing table changes. Older code still runs and ignores the table, so after a rollback these jobs can bring alerts again until the new code is back; the downgrade drops only this table, with the marks in it. **Deprecated by D-165:** no code reads or writes it any more. The table and its rows stay until a separately reviewed migration removes them. |
| `0017_job_freshness` (additive) | For the 30-day rule (D-165). New nullable columns on `jobs`: `original_published_at` (date of an earlier advert with the same text), `recruited_at` (start of a confirmed new round), `open_confirmed_at` (the employer confirmed that applications are open). New table `job_recruitment_evidence`: what the employer said, where, when it was verified and by whom, the round, the original publication date, and who withdrew it and why. `job_id` → jobs ON DELETE RESTRICT, so a job with evidence cannot be deleted by accident. No row is rewritten and older code still runs; the downgrade drops the table, with its records, and the three columns. |
| `0018_job_retention` (additive) | New table `removed_listings` (D-142): hashes of the listing, its address and its text, the first publication date, the last sighting and the removal. No foreign key and nothing about a person; empty while retention is off. `fillfactor` 50 on `jobs` and 70 on `job_sources` for pages written from now on. The index `ix_job_sources_source_last_seen` goes: no query needs it, and it made every repeat import rewrite all indexes. No row is rewritten and older code still runs, but it does not read `removed_listings`. |
| `0019_started_applications` (additive) | The status `started` is allowed on `applications` (D-169). New nullable columns on `users`: `applications_reviewed_at` and `applications_reminded_at` (D-170). No row changes. The downgrade is refused while an application has the new status. |
| `0020_advert_facts` (additive) | New on `jobs` (D-177): `visa_sponsorship` and `relocation_support` (`offered`, `not_offered` or empty) and `described_roles` (JSON list, partial GIN index). No row is rewritten: imports fill them. The previous release ignores them. |
| `0021_career_details` (additive) | For D-179. The stage `screening` and seven kinds of history entry are allowed. New nullable column `applications.archived_at`. New tables `application_contacts` and `application_offers` (one offer per application). No row changes. The downgrade is refused while an application has the new stage or a new kind of entry; otherwise it drops both tables with their rows. |

**Before and after 0019 to 0021 in production**
- *Going up* adds columns, tables, one partial index (empty at first) and wider check constraints. PostgreSQL checks the existing rows once for each constraint and blocks writes to that table for that moment. No worker run may be active: one that starts in between ends with exit code 3 and imports nothing.
- *Order.* The scheduled worker runs the code of `main`, not the deployed release (until #85). From the merge until the migration every worker run therefore ends with exit code 3 and imports nothing. That is safe, but it is an outage of the imports: merge, restore point, migration and deployment belong together.
- *Afterwards* the worker classifies every job again and calculates all matches again, in the runs that follow. The three new columns on `jobs` fill as adverts are imported again.
- *Going back* means the previous application on the new schema, not a downgrade. Checked with the code of `1e26c8c` on this schema: it reads and changes applications in every new stage without an error and loses nothing. It is still not fully compatible. "To apply" and "Screening" look like "Applied" in its lists and are missing from its board, archived applications are back among the others, and contacts, offers and "Not interested" cannot be seen. All of that is right again once the newer version is back.
- *If a release has to be reversed after people used the new stages:* prefer a correction on top of it. If the application must go back, pause the scheduled worker first, because `main` still holds the new code. Then redeploy the previous website and API and leave the schema and the data alone; do not rewrite stages. Restoring a backup is for damaged data only: it loses everything entered since.
- *Do not downgrade the schema in production.* The database refuses it while rows use the new values. Where it does not refuse, contacts, offers and archive dates are deleted.
- A restore point is made before the migration. Creating it needs the owner's approval.

Existing `sources` rows upgrade to `source_kind='live'`, `authorization_status='pending_review'`, so nothing pre-existing becomes runnable without review. A check constraint keeps `source_kind='fixture'` and `authorization_status='fixture'` consistent.

Downgrading 0003 drops its columns, indexes and tables but deliberately leaves the `pg_trgm` extension installed (other objects may depend on it).

### Migration-only objects
`jobs.search_vector` (a `GENERATED ALWAYS … STORED` column) and the expression/operator-class indexes `ix_jobs_search_vector`, `ix_jobs_location_text_trgm` and `ix_jobs_company_title_key` exist only in the migrations. They are listed in `screed_api.db.search` (`MIGRATION_ONLY_COLUMNS`, `MIGRATION_ONLY_INDEXES`) and excluded from autogenerate through `include_object`, so `alembic check` stays meaningful for everything else. Queries reference the vector through `JOBS_SEARCH_VECTOR`. The text-search configuration is fixed to `english`; changing it requires a new migration that recreates the column.

### Search query pattern
- Filters always start from `status = 'open'` (plus `possibly_stale` on request), the 30-day rule (`catalogue.freshness.is_fresh`, D-165) and `NOT is_synthetic` outside fixture environments, served by `ix_jobs_status_listed_at`.
- `reopened_at` names the alert episode: when a source listed the closed job again, or when the latest round that was not withdrawn was recorded, whichever is later (D-175). It is never a publication date.
- `listed_at` is the original publication date, else `first_seen_at`, which orders undated jobs among themselves only. A new recruitment round (`recruited_at`) does not change it (D-174).
- Default ordering: jobs with a publication date by `listed_at DESC, id DESC`, then the undated ones in the same way (D-174). `search_rows` reads the two groups one after the other, the second only when a page is not full, so both use the index: one `ORDER BY` over both would sort the whole catalogue. Keyset pagination (cursor = group and `(listed_at, id)` of the last row) stays constant-cost at any depth.
- `relevance` (`ts_rank_cd`) and `salary` orderings use bounded offsets (max 1000) because their keys are not stable keyset columns.
- Salary filters and ordering compare `coalesce(salary_annual_max, salary_annual_min)` **within one currency**. Annualization multipliers: year 1, month 12, week 52, day 260, hour 2080. There is no currency conversion; jobs without a published salary never match a salary filter.
- Only the list columns needed for a result card are selected.
- Each API request sets `statement_timeout` transaction-locally.

### Account and matching query patterns (Batch 3)
- Session lookup is one indexed query on `auth_sessions.token_hash` joined to `users`; `last_used_at` is written at most every 5 minutes per session.
- Saved jobs and recommendations use keyset pagination (`(saved_at, id)`, `(score, job_id)` / `(first_matched_at, job_id)`) joined to `jobs`/`companies` for card columns in a single query (no N+1).
- Recalculation reads candidates in one query (open/possibly-stale jobs that the 30-day rule of D-165 still offers): the newest `MATCH_MAX_CANDIDATES`, and beside them all jobs with a standing record in `job_recruitment_evidence`, without an upper limit (D-174). It scores in memory and writes with batched `INSERT … ON CONFLICT` (500 rows) plus set-based deletes, in one short transaction per profile. The worker locks due profiles with `FOR UPDATE SKIP LOCKED`.
- Downgrading 0004 drops all account tables (account data is lost by design) and `jobs.content_changed_at`; catalogue data is preserved (verified in CI).

### Notification query patterns (Batch 4)
- Update alerts (D-033): per user batch, a second statement takes each user's latest `sent` notification per job within `NOTIFY_UPDATE_LOOKBACK_DAYS` (30, via `ix_notifications_user_sent`), keeps jobs whose `content_changed_at` is newer, applies the same eligibility with a current match, and excludes pairs with an in-flight notification or a sent update inside the cooldown; Python then compares the stored facts snapshot with the job's present facts. Concurrent inserts are made no-ops by `uq_notifications_one_inflight_update`.
- Generation selects eligible users in keyset batches (`user_notification_settings.user_id`), then one SQL statement per batch joins `job_matches`, `preference_profiles`, `jobs` and `job_sources` with every eligibility rule, picks the best match per (user, job) with `DISTINCT ON`, and inserts with `INSERT … ON CONFLICT DO NOTHING`. Only matches computed (or jobs reopened) after the user's watermark, minus one hour, are read.
- Delivery claims due rows through the partial index `ix_notifications_due` with `FOR UPDATE SKIP LOCKED` (50 per batch), loads their users, settings, channels and jobs in one query each, and commits before any network call. Outcomes are written one message at a time in short transactions.
- Due rows are claimed per user, the longest-waiting user first, and sent as one consolidated message. There is no daily cap (D-074).
- Retention (hourly maintenance): `telegram_updates` 7 days, link challenges 30 days after expiry, transitions 90 days, finished notifications `NOTIFY_HISTORY_RETENTION_DAYS` (180).
- Neon: generation and delivery are only scheduled when a bot token is configured; maintenance runs hourly.

### Worker state
Migrations run in one transaction under a PostgreSQL advisory lock (D-053). A failed or interrupted upgrade leaves the previous revision intact, and concurrent upgrades are serialised. Upgrades from every earlier revision are tested to converge on the fresh-install schema, and downgrades of 0007 and 0008 drop only what they added, with its data (Batch 8; `docs/RECOVERY.md`).

`scheduled_tasks` holds one row per task key (`ingest:<source_key>`, `maintenance:*`) with interval, next run, lease owner/expiry and failure streak; schedules that are no longer desired are disabled, never deleted. `task_runs` is append-only history pruned after `WORKER_HISTORY_RETENTION_DAYS` (default 30), together with `source_run_rejections` of runs older than that. `worker_heartbeats` of workers silent for the same period are pruned too (Batch 8). Companies and source runs are never pruned; jobs and their listings only by job retention, which is off. The full retention classification and the backup and restore tooling are in `docs/RECOVERY.md`.

### Ingestion write pattern
- Per page: fetch with no connection checked out → validate in memory → one transaction with a constant number of statements (company upsert + lookup, listing lookup, cross-source lookup, one batched `INSERT` per table, batched `UPDATE`s, run counters).
- Job IDs are generated client-side (UUIDv4) so job inserts are a single batched statement.
- Run exclusivity uses the partial unique index rather than session advisory locks, which are unsafe behind Neon's transaction-mode PgBouncer.
- `updated_at` is set explicitly by ingestion writes (core-level bulk statements bypass ORM `onupdate`).
- Enrichment runs in memory before the write; its columns are part of the same batched statements. Changing `CLASSIFIER_VERSION` changes the content fingerprint, so the first run after an upgrade reports existing jobs as `updated` once.
- Successful full-snapshot runs mark absent listings `missing_since` in one set-based `UPDATE`.

## Entities
The main tables. `job_history`, `notification_outbox`, `notification_logs` and `taxonomy` were planned under these names and never built.

| Entity | Purpose |
|---|---|
| source_run_rejections | Bounded sample of rejected candidates with reason codes (implemented) |
| users, user_identities, user_credentials, auth_sessions, auth_tokens, security_audit_events | Accounts, identities, sessions and audit trail (implemented, Batch 3) |
| user_profiles, preference_profiles | Profile and preference profiles incl. stored notification settings (implemented, Batch 3) |
| job_matches | Stored, versioned match results (implemented, Batch 3) |
| companies | Normalized employer identity |
| sources | Registered job providers/connectors |
| source_runs | Connector execution history and counts |
| jobs | Canonical vacancy |
| job_sources | Original source records and provenance |
| saved_searches | User-owned search and alert rules |
| saved_jobs | User bookmarks (implemented, Batch 3) |
| hidden_jobs | Jobs a user hid from their lists (D-150, D-166) |
| job_recruitment_evidence | What an employer said that keeps an older job in discovery (D-165) |
| not_interested_jobs | Jobs the user does not want recommended (D-178) |
| viewed_jobs | Jobs a user has opened, with the last time (D-162) |
| user_roles | Roles an operator gave to an account; only `owner` exists (D-152) |
| apply_clicks | Presses on links to original adverts, without naming a person (D-152) |
| support_contacts | Ways to reach support, edited by the owner (D-153) |
| match_visits | When a user last looked at the matches of a profile (D-154) |
| applications | User-managed application pipeline |
| application_contacts | People at the employer, up to 20 per application (D-179) |
| application_offers | The offer of an application as the user wrote it down (D-179) |
| notifications, notification_transitions | Alerts waiting, sent or failed, and every change of their state. Empty in production: alerts are off |
| removed_listings | Hashes of listings that job retention removed (D-142). Empty while it is off |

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

## Storage and retention
Read in production on 1 January 2027, 01:34 UTC. The server's databases hold 411 MB of the free plan's 1 GB. Largest tables, with indexes: `jobs` 282 MB, `job_sources` 56 MB, `job_matches` 31 MB; all others are under 3 MB each.

- **Growth.** Almost all of it is the catalogue, and it grows with the number of sources. Unchanged listings are not rewritten (D-16 in COMPLETION.md).
- **Stops.** Health warns at 750 MB. Imports stop at 900 MB; everything else goes on.
- **Job retention** (D-142) would remove adverts older than 30 days that no user record refers to. It is built and **off**; switching it on is the owner's decision. Everything users entered is kept whatever its age.
- **Other periods:** RECOVERY.md, "Retention".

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

# SCREED Operations and Observability

## Processes
- Web/API: interactive requests only; keep request work bounded.
- Worker: scheduled ingestion, matching, verification and Telegram notifications.
- Database: shared Neon PostgreSQL.
- Telegram: Bot API webhook or controlled polling according to deployment configuration.

## Neon operations
- Autosuspend enabled.
- No synthetic database pings.
- Runtime uses pooled connections where supported.
- Migration/admin path uses direct connection only when required.
- External source fetches happen before database transactions.
- Use batch writes and bounded connection pools.
- Watch compute-hours, storage, egress, active time and compute scaling.
- Define a paid-plan or controlled-degradation response before Free quota exhaustion.

## Running ingestion (Build 2)
From `apps/api` with `DATABASE_URL` set:

```bash
screed-ingest list                    # registered connectors and authorization state
screed-ingest run fixture_board_a     # one run now; prints a JSON run report
```

Exit codes: `0` succeeded, `1` partial/failed run, `2` source not runnable (disabled, not approved, or fixture in production), `3` another run for the source is in progress. Scheduled runs are executed by the worker (below).

A run whose connector returns a cursor it already returned ends as `partial` with `error_code = cursor_loop` instead of looping. Only connectors that declare `full_snapshot=True` (every successful run returns the complete current set) mark absent listings `missing_since`, and only after a `succeeded` run.

### Run statuses
| Status | Meaning |
|---|---|
| `running` | In progress; heartbeat updated after every committed page. At most one per source. |
| `succeeded` | Every page fetched and committed. Rejected records do not fail a run. Sync state advances. |
| `partial` | Some pages committed, then a failure (`error_code`), or `page_limit_reached`. Committed work is kept. |
| `failed` | Nothing committed (failure on the first page), or reclaimed as `abandoned`. |

Source health: `healthy` after a success; `degraded` after 1–2 consecutive failures/partials; `failing` after 3 or more. A run whose heartbeat is older than `INGESTION_STALE_RUN_AFTER_SECONDS` (default 1800) is marked `failed/abandoned` when the next run starts.

### Useful queries
```sql
SELECT source_key, is_enabled, authorization_status, health_status, consecutive_failures,
       last_success_at, last_error_summary FROM sources ORDER BY source_key;
SELECT status, error_code, fetched_count, accepted_count, rejected_count, inserted_count,
       merged_count, retry_count, rate_limit_wait_ms, started_at, finished_at
  FROM source_runs ORDER BY started_at DESC LIMIT 20;
SELECT reason_code, count(*) FROM source_run_rejections GROUP BY 1 ORDER BY 2 DESC;
```

### Disable a source
`UPDATE sources SET is_enabled = false WHERE source_key = '...';` — preserved across re-registration.

## Running the worker (Batch 2)
From `apps/api` with `DATABASE_URL` set:

```bash
screed-worker run      # long-running process (deploy as a separate background worker)
screed-worker once     # run every task due now, print a JSON report, exit (cron-style / CI)
screed-worker status   # schedules, last outcomes and worker heartbeats as JSON
```

`run` handles SIGTERM/SIGINT gracefully: it finishes the current task, records a stopped heartbeat and exits. Several workers may run at once; each task is leased with `FOR UPDATE SKIP LOCKED`, and a lease that outlives `WORKER_LEASE_SECONDS` (default 7200) is reclaimed by another worker, whose claim closes the orphaned `task_runs` row as `failed`.

### Schedules
| Task key | Default interval | Setting | Does |
|---|---|---|---|
| `ingest:<source_key>` | 60 min | `WORKER_INGESTION_INTERVAL_MINUTES` | One ingestion run. Fixture sources only where fixtures are allowed and `WORKER_SCHEDULE_FIXTURE_SOURCES=true`; live sources only when approved in code (they still need `sources.is_enabled`). |
| `maintenance:lifecycle` | 60 min | `WORKER_LIFECYCLE_INTERVAL_MINUTES` | Expire/stale/close/reopen jobs (`LIFECYCLE_STALE_AFTER_HOURS`=72, `LIFECYCLE_CLOSE_AFTER_DAYS`=21). |
| `maintenance:reclassify` | 6 h | `WORKER_RECLASSIFY_INTERVAL_MINUTES` | Re-enrich jobs whose `classifier_version` is missing or outdated, in batches of 500. |
| `maintenance:recover_runs` | max(1 h, stale-run threshold) | — | Mark ingestion runs without a recent heartbeat `failed/abandoned`. |
| `maintenance:prune` | 24 h | `WORKER_HISTORY_RETENTION_DAYS`=30, `SECURITY_AUDIT_RETENTION_DAYS`=365 | Delete old `task_runs`, old runs' rejection samples, expired/used auth sessions and tokens, and old audit events. Never catalogue rows. |
| `maintenance:matching` | 60 min | `MATCH_REFRESH_INTERVAL_MINUTES` | Recalculate stored matches for due preference profiles (Batch 3). |

Outcomes: `succeeded`; `skipped` (source disabled/not runnable or busy — not counted as a failure); `failed` (retried after `min(retry max, interval, base × 2^(n−1))` + jitter, `WORKER_RETRY_BASE_SECONDS`=60, `WORKER_RETRY_MAX_SECONDS`=3600). A `partial` ingestion run counts as a succeeded task (committed work is kept and the run is visible in `source_runs`). Schedules removed from the plan (for example fixture sources in production) are disabled, not deleted.

`maintenance:matching` (every `MATCH_REFRESH_INTERVAL_MINUTES`, default 60) recalculates up to `MATCH_MAX_PROFILES_PER_RUN` (200) due preference profiles, one short transaction each: incremental (only jobs changed since the last run) unless the criteria or scoring model changed, it was never calculated, or the last full run is over 24 h old. A failing profile is counted in the task details and retried next run without blocking others. `maintenance:prune` also deletes expired/revoked sessions and used tokens (7-day grace) and audit events older than `SECURITY_AUDIT_RETENTION_DAYS`.

### Neon idle behaviour
The worker never polls on a fixed short interval. After each pass it sleeps until the next due task (at most `WORKER_MAX_SLEEP_SECONDS`, default 3600) and closes its pooled connections before sleeping, so with hourly schedules Neon can suspend between passes. Shorter intervals keep compute awake longer — measure before tightening.

## Operator API (Batch 2)
Set `ADMIN_API_TOKEN` (a long random value, server-side only) to enable; unset means 404. Send `Authorization: Bearer <token>`.

| Endpoint | Returns |
|---|---|
| `GET /v1/admin/overview` | Catalogue (jobs by status, synthetic jobs, listings, missing listings, companies, freshness), ingestion (sources, running runs) and worker (overdue/failing tasks, last activity) summaries. |
| `GET /v1/admin/sources` | Every source with kind, authorization, enabled flag, health, failure streak, last success/failure and error summary. |
| `GET /v1/admin/runs?source_key=&status=&limit=` | Recent ingestion runs with all counters. |
| `GET /v1/admin/runs/{id}/rejections` | Recorded rejection samples with reason codes. |
| `GET /v1/admin/worker` | Schedules, recent task runs and worker heartbeats. |
| `GET /v1/admin/jobs/quality` | Quality-score buckets, quality-flag counts and the number of jobs not yet classified by the current version. |

### Accounts (Batch 3)
- Disable or re-enable an account (revokes its sessions on disable):
  `curl -X POST -H "Authorization: Bearer $ADMIN_API_TOKEN" -H 'Content-Type: application/json' -d '{"status":"disabled"}' $API/v1/admin/users/<user_id>/status`
- No email provider is configured: verification and reset emails are **not sent** (the `NullMailer` logs only the message kind). Keep `AUTH_REQUIRE_VERIFIED_EMAIL=false` until a provider is approved and wired.
- Security events: `SELECT event_type, count(*) FROM security_audit_events WHERE created_at > now() - interval '1 day' GROUP BY 1;` — a spike in `login_failed`/`login_blocked` indicates credential stuffing.
- Match freshness: `SELECT count(*) FILTER (WHERE matches_computed_at IS NULL) AS never, count(*) FILTER (WHERE matches_fingerprint IS DISTINCT FROM fingerprint) AS stale FROM preference_profiles WHERE is_active;`

### Useful worker queries
```sql
SELECT task_key, enabled, next_run_at, last_status, consecutive_failures, lease_owner, last_error
  FROM scheduled_tasks ORDER BY next_run_at;
SELECT task_key, status, attempt, started_at, duration_ms, error FROM task_runs
  ORDER BY started_at DESC LIMIT 20;
SELECT worker_id, last_seen_at, current_task, tasks_succeeded, tasks_failed, stopped_at
  FROM worker_heartbeats ORDER BY last_seen_at DESC;
```

Logs: set `LOG_FORMAT=json` in deployed environments for one JSON object per line with structured fields (`task_key`, `status`, `attempt`, `duration_s`, `source_key`, …).

## Initial ingestion cadence
Start with configurable 30–60 minute batches during development and beta. Tune per-source cadence to source rules, freshness needs and measured Neon consumption. Do not hard-code a universal 15-minute fetch cadence before measuring.

## Metrics
- Source fetch success, duration and freshness.
- Jobs fetched, accepted, rejected, updated and deduplicated.
- Median discovery delay and stale-listing rate.
- Invalid application-link rate.
- Database compute-hours, storage, egress and query latency.
- Connection pool saturation and slow-query count.
- Notification outbox depth, retries and Telegram delivery success.
- API latency and error rate.

## Suggested Free-tier guardrails
- 60 CU-hours/month: warning.
- 80 CU-hours/month: high warning.
- Before 90 CU-hours: execute the agreed mitigation or capacity plan.

These are internal guardrails, not Neon limits or guarantees.

## Recovery
- Source failures: exponential backoff, source disable switch and visible run status.
- Worker restart: tasks are idempotent; an interrupted task's lease expires and another worker (or the restarted one) re-runs it; its orphaned `task_runs` row is closed as failed. The durable notification outbox (later batch) will prevent duplicate delivery.
- Stuck task: inspect `scheduled_tasks.lease_owner/lease_expires_at`; it is reclaimed automatically after the lease. To pause a task, `UPDATE scheduled_tasks SET enabled = false WHERE task_key = '...'` (the next worker start re-enables tasks that are still planned — remove the source's approval or disable the source instead for a durable stop).
- Telegram failure: retry transient errors; mark permanent user/channel failures.
- Database exhaustion: alert, stop nonessential ingestion, preserve collected work and follow the capacity decision. Do not silently drop notifications.
- Data recovery: maintain a tested backup/export and restore procedure before public launch.

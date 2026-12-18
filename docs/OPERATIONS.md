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

Exit codes: `0` succeeded, `1` partial/failed run, `2` source not runnable (disabled, not approved, or fixture in production), `3` another run for the source is in progress. There is no scheduler yet; the worker arrives in the next batch.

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
- Worker restart: idempotent tasks and durable outbox prevent duplicate processing/delivery.
- Telegram failure: retry transient errors; mark permanent user/channel failures.
- Database exhaustion: alert, stop nonessential ingestion, preserve collected work and follow the capacity decision. Do not silently drop notifications.
- Data recovery: maintain a tested backup/export and restore procedure before public launch.

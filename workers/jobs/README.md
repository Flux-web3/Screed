# SCREED Jobs Worker

The background worker is implemented (Batch 2) as the `screed-worker` command in the backend package (`apps/api/src/screed_api/worker`), per D-008: a separate process/deployment importing the shared package, not a separate codebase. This directory holds no code.

```bash
cd apps/api
screed-worker run      # long-running worker
screed-worker once     # run due tasks once and exit
screed-worker status   # schedules, outcomes and heartbeats
```

It schedules ingestion (fixture sources outside production; live sources only once approved), lifecycle refresh, enrichment backfill, stale-run recovery and history pruning, using database-backed leases so several workers can run safely. It uses bounded batches, idempotent tasks and retry/backoff, fetches remote sources before opening database transactions, and sleeps until the next due task without polling or keepalive queries.

Preference matching, the notification outbox and Telegram delivery are later batches. Operating details: `docs/OPERATIONS.md`.

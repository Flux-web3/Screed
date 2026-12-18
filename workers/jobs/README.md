# SCREED Jobs Worker

Planned Python background worker for source ingestion, normalization, validation, deduplication, preference matching, notification outbox processing and Telegram delivery.

The worker is separate from the API. Use bounded batches, idempotent operations and retry/backoff. Fetch remote sources before opening database transactions. Avoid high-frequency database polling and synthetic keepalive queries.

## Status
Not implemented yet (next batch). The ingestion pipeline it will schedule already exists in `apps/api/src/screed_api/ingestion` and can be run manually with `screed-ingest` (see `docs/OPERATIONS.md`). Per D-008 the worker will be a separate process/deployment importing that package, not a separate codebase.

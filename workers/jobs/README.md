# SCREED Jobs Worker

Planned Python background worker for source ingestion, normalization, validation, deduplication, preference matching, notification outbox processing and Telegram delivery.

The worker is separate from the API. Use bounded batches, idempotent operations and retry/backoff. Fetch remote sources before opening database transactions. Avoid high-frequency database polling and synthetic keepalive queries.

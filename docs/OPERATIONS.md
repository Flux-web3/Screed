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

# SCREED Database Design and Neon Operating Model

## Provider and data model
PostgreSQL is the selected database model for the initial implementation. Neon is the initial provider target; keep provider selection isolated from product and data-access code.

Use one shared multi-tenant database. All users share the canonical job catalogue. User-specific preferences, saved searches, saved jobs and applications are scoped to the authenticated user.

## Proposed entities
| Entity | Purpose |
|---|---|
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
- Use migrations checked into database/migrations/.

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

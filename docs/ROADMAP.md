# SCREED Roadmap and Acceptance Gates

## Build 0 — Repository and engineering foundation
- [x] Create public GitHub repository.
- [ ] Add project docs, layout, environment example and secret-safe ignore rules.
- [ ] Add baseline repository checks.
- [ ] Verify clean repository and document local setup.

Acceptance: Repository is understandable from a clean checkout; no secrets are present; required project documents and service boundaries are defined.

## Build 1 — API and database foundation
- FastAPI project skeleton.
- Database access layer and migration tooling.
- Neon pooled runtime connection and direct migration configuration.
- First migrations for sources, companies, jobs and source listings.
- Stateless liveness/readiness behavior.
- Local test database and fixture path.

Acceptance: Fresh migration succeeds; API connects using pooled URL; liveness does not wake Neon; integration tests cover constraints and idempotency.

## Build 2 — First source connector
- Connector interface and source-run telemetry.
- One approved source.
- Normalization, URL validation, rate limiting and retries.
- Batch upsert and idempotency.

Acceptance: Reprocessing the same fixture creates no duplicates; invalid rows have reason codes; source errors are observable.

## Build 3 — Search API and website catalogue
- Public list/detail API.
- Filters, sorting and pagination.
- Responsive catalogue and job details.
- Attribution and freshness labels.

Acceptance: Filters combine correctly; pagination is deterministic; undisclosed fields remain unknown; query plans use intended indexes.

## Build 4 — Accounts and preferences
- Authentication provider and account model.
- User preferences, saved searches and saved jobs.
- Cross-user authorization tests.

Acceptance: A user cannot access another user's private records; searches persist and can be paused/edited.

## Build 5 — Telegram bot and Mini App
- Bot onboarding and account linking.
- Secure Mini App init-data validation.
- Deep links and alert templates.
- Notification outbox, retries and delivery logs.

Acceptance: Telegram identity is verified server-side; duplicate alerts are prevented; paused users receive no alerts; delivery failures are recoverable.

## Build 6 — Intelligence and product hardening
- Explainable deterministic match scoring.
- Optional AI-assisted classification/CV matching after core quality is established.
- Application tracker improvements.
- Monitoring, backups, privacy controls and production readiness.
- Monetization research after product usage and value are validated.

## Definition of done
Every item needs acceptance criteria, appropriate tests, documented migration/configuration impact, defined error/recovery behavior, no committed secrets, recorded test evidence and updated documentation when behavior changes.

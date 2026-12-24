# SCREED

Automated job discovery with a searchable website, Telegram bot and Telegram Mini App.

SCREED collects vacancies from supported public and authorized sources, normalizes and deduplicates listings, lets candidates search and save opportunities, and delivers preference-based alerts through Telegram.

> Repository status: Builds 0–1 and Batches 1–10 (API, ingestion, job intelligence and search, accounts and matching, notifications and Telegram bot, website and Mini App, live-source connectors, production hardening, recovery tooling, source-coverage readiness and the release candidate) are **merged to `main`** in merge commit [`4e16c63`](https://github.com/Flux-web3/Screed/commit/4e16c6320965cd1586f0d2356c6245ba42146015) (PR #14), with all required CI checks passing. **Nothing is deployed**: the hosting is being set up (Neon created; Vercel replaces Render, D-066). No live job source is approved (`APPROVED_SOURCES` is empty) and production refuses synthetic fixture sources, so a production deployment would currently have **no real job catalogue**. No real Telegram bot, email delivery, worker hosting or billing is configured. Synthetic fixture jobs exist only in local development and tests, labelled as such. This repository is public by owner choice.

## Product surfaces
- Website: Full responsive job-search platform.
- Telegram Mini App: The same web application running inside Telegram.
- Telegram bot: Onboarding, saved-search controls, alerts and digests.
- Backend and worker: Shared API, source ingestion, matching and notification services.

## Architecture baseline
- Web: Next.js + React.
- API: Python + FastAPI.
- Ingestion and notifications: Separate Python worker.
- Database: PostgreSQL, initially targeting Neon.
- Hosting: Vercel (website and API, Frankfurt) and Neon PostgreSQL (D-066).
- Search: PostgreSQL full-text search and indexed filters.
- Automation: SCREED-owned application code and scheduled jobs; no n8n/Zapier dependency.

The production database plan must be selected from measured workload, capacity and recovery requirements.

## Repository map
- apps/web — Website and Telegram Mini App.
- apps/api — FastAPI backend.
- workers/jobs — Worker notes; the worker itself is `screed-worker` in `apps/api` (D-008).
- packages/contracts — Shared API/data contracts.
- database/migrations — Version-controlled PostgreSQL migrations.
- database/seeds — Safe local development fixtures.
- docs — Product and engineering documentation.
- infra/render — Deployment notes.
- .github/workflows — Repository checks.

## Documentation
- [Product requirements](docs/PRODUCT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Database and Neon operating model](docs/DATABASE.md)
- [Source integration policy](docs/SOURCES.md), [inventory](docs/SOURCE_INVENTORY.md), [permissions](docs/SOURCE_PERMISSIONS.md), [adding a source](docs/SOURCE_INTEGRATION.md) and [rollout of further sources](docs/GLOBAL_DISCOVERY.md)
- [Security requirements](docs/SECURITY.md)
- [Operations and observability](docs/OPERATIONS.md)
- [Deployment (historical Render notes; current steps in PRODUCTION_LAUNCH.md)](docs/DEPLOYMENT.md)
- [Production launch procedure](docs/PRODUCTION_LAUNCH.md)
- [Recovery](docs/RECOVERY.md)
- [Infrastructure readiness (R2)](docs/INFRASTRUCTURE_READINESS.md)
- [Private staging runbook (R2)](docs/PRIVATE_STAGING_RUNBOOK.md)
- [Launch readiness checklist](docs/LAUNCH_READINESS.md)
- [Roadmap and acceptance gates](docs/ROADMAP.md)
- [Decision log](docs/DECISIONS.md)

## Current build status
See [docs/ROADMAP.md](docs/ROADMAP.md) for the full batch table.

| Milestone | Status |
|---|---|
| Build 0 — Repository and engineering foundation | Integrated on `main` |
| Build 1 — API and database foundation | Integrated on `main` (`4e16c63`) |
| Build 2 — Source connector framework (fixtures only) | Integrated on `main` |
| Batch 2 — Job intelligence, search API, worker | Integrated on `main` |
| Batch 3 — Accounts, auth, preferences, saved jobs, matching engine (API only) | Integrated on `main` |
| Batch 4 — Notifications and Telegram bot | Integrated on `main`; tested against a mocked Telegram API only; **not verified with a real bot** |
| Batch 5 — Website and Telegram Mini App (Next.js) | Integrated on `main`; tested against a mock API and real web⇄API⇄PostgreSQL integration tests; **not deployed; not verified inside Telegram** |
| Batch 6 — Live source connectors (Greenhouse, Lever, Adzuna, Jobicy), source kill switch | Integrated on `main`; tested against recorded fixtures; **no source approved, enabled or run live** ([docs/SOURCES.md](docs/SOURCES.md)) |
| Batch 7 — Production hardening and launch readiness | Integrated on `main`; **not deployed** ([docs/LAUNCH_READINESS.md](docs/LAUNCH_READINESS.md)) |
| Batch 8 — Data recovery and operational resilience | Integrated on `main`; recovery tested on disposable PostgreSQL in CI; **no drill on Neon** ([docs/RECOVERY.md](docs/RECOVERY.md)) |
| Batch 9 — Source coverage and quality readiness | Integrated on `main`; coverage not measurable until a source is approved ([docs/SOURCE_COVERAGE.md](docs/SOURCE_COVERAGE.md)) |
| Batch 10 — Release candidate and production launch readiness | Integrated on `main`; deploy workflow prepared and manual-only; **never run** ([docs/PRODUCTION_LAUNCH.md](docs/PRODUCTION_LAUNCH.md)) |
| R2 — Infrastructure and private staging readiness | Planned; nothing provisioned ([docs/INFRASTRUCTURE_READINESS.md](docs/INFRASTRUCTURE_READINESS.md), [docs/PRIVATE_STAGING_RUNBOOK.md](docs/PRIVATE_STAGING_RUNBOOK.md)) |

## Security and source policy
Never commit secrets, database URLs, bot tokens, private user data or production exports. Integrate only sources whose APIs, feeds or page access permit the intended use. Preserve source attribution and original application URLs. Do not bypass access controls or anti-bot protections.

## License
No open-source license has been selected. Public visibility does not by itself grant permission to reuse, modify or redistribute this code. All rights reserved unless a license is added.

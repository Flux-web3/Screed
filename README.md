# SCREED

Automated job discovery with a searchable website, Telegram bot and Telegram Mini App.

SCREED collects vacancies from supported public and authorized sources, normalizes and deduplicates listings, lets candidates search and save opportunities, and delivers preference-based alerts through Telegram.

> Status: in production on Vercel and Neon, with daily imports. Not complete. What works, what is tested and what is left is in the [completion register](docs/COMPLETION.md).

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
- [Completion register: status and what is left](docs/COMPLETION.md)
- [Roadmap of the first builds (historical)](docs/ROADMAP.md)
- [Decision log](docs/DECISIONS.md)

## Current status
See the [completion register](docs/COMPLETION.md).

## Security and source policy
Never commit secrets, database URLs, bot tokens, private user data or production exports. Integrate only sources whose APIs, feeds or page access permit the intended use. Preserve source attribution and original application URLs. Do not bypass access controls or anti-bot protections.

## License
No open-source license has been selected. Public visibility does not by itself grant permission to reuse, modify or redistribute this code. All rights reserved unless a license is added.

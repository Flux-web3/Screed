# SCREED

Automated job discovery with a searchable website, Telegram bot and Telegram Mini App.

SCREED collects vacancies from supported public and authorized sources, normalizes and deduplicates listings, lets candidates search and save opportunities, and delivers preference-based alerts through Telegram.

> Repository status: Foundation scaffold. This repository is public by owner choice.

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
- Hosting: Render is the proposed initial platform.
- Search: PostgreSQL full-text search and indexed filters.
- Automation: SCREED-owned application code and scheduled jobs; no n8n/Zapier dependency.

The production database plan must be selected from measured workload, capacity and recovery requirements.

## Repository map
- apps/web — Website and Telegram Mini App.
- apps/api — FastAPI backend.
- workers/jobs — Ingestion, matching and notifications.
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
- [Source integration policy](docs/SOURCES.md)
- [Security requirements](docs/SECURITY.md)
- [Operations and observability](docs/OPERATIONS.md)
- [Roadmap and acceptance gates](docs/ROADMAP.md)
- [Decision log](docs/DECISIONS.md)

## Current build status
| Milestone | Status |
|---|---|
| Build 0 — Repository and engineering foundation | In progress |
| Build 1 — API and database foundation | Not started |
| Build 2 — First source connector | Not started |
| Build 3 — Search API and website catalogue | Not started |
| Build 4 — Accounts and preferences | Not started |
| Build 5 — Telegram bot and Mini App | Not started |

## Security and source policy
Never commit secrets, database URLs, bot tokens, private user data or production exports. Integrate only sources whose APIs, feeds or page access permit the intended use. Preserve source attribution and original application URLs. Do not bypass access controls or anti-bot protections.

## License
No open-source license has been selected. Public visibility does not by itself grant permission to reuse, modify or redistribute this code. All rights reserved unless a license is added.

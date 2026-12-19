# SCREED

Automated job discovery with a searchable website, Telegram bot and Telegram Mini App.

SCREED collects vacancies from supported public and authorized sources, normalizes and deduplicates listings, lets candidates search and save opportunities, and delivers preference-based alerts through Telegram.

> Repository status: API/database foundation (Build 1, PR #2, unmerged), ingestion framework with synthetic fixture sources (Build 2, PR #4) and job intelligence, public search API and background worker (Batch 2, PR #5) the accounts/preferences/matching backend (Batch 3, PR #6), notifications and the Telegram bot (Batch 4, PR #7, mocked Telegram only) the website and Telegram Mini App (Batch 5, stacked draft PR), live-source connectors that remain disabled (Batch 6, draft PR #9) and production hardening with deployment preparation (Batch 7, draft PR #10). No live job sources or deployments yet; no email delivery or real bot is configured; all listed jobs are synthetic fixtures and are labelled as such. This repository is public by owner choice.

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
- [Source integration policy](docs/SOURCES.md)
- [Security requirements](docs/SECURITY.md)
- [Operations and observability](docs/OPERATIONS.md)
- [Deployment (Render + Neon, prepared, not applied)](docs/DEPLOYMENT.md)
- [Launch readiness checklist](docs/LAUNCH_READINESS.md)
- [Roadmap and acceptance gates](docs/ROADMAP.md)
- [Decision log](docs/DECISIONS.md)

## Current build status
See [docs/ROADMAP.md](docs/ROADMAP.md) for the full batch table.

| Milestone | Status |
|---|---|
| Build 0 — Repository and engineering foundation | Integrated on `main` |
| Build 1 — API and database foundation | CI verified in PR #2; not merged |
| Build 2 — Source connector framework (fixtures only) | Implemented and tested; stacked on Build 1 |
| Batch 2 — Job intelligence, search API, worker | CI verified; draft PR #5, stacked on Build 2 |
| Batch 3 — Accounts, auth, preferences, saved jobs, matching engine (API only) | CI verified; draft PR #6, stacked on PR #5; not merged |
| Batch 4 — Notifications and Telegram bot | Implemented and tested against a mocked Telegram API; draft PR stacked on PR #6; **not verified with a real bot**; not merged |
| Batch 5 — Website and Telegram Mini App (Next.js) | Implemented and tested against a mock API; draft PR stacked on PR #7; not deployed; **not verified inside Telegram** |
| Batch 6 — Live source connectors (Greenhouse, Lever, Adzuna, Jobicy), source kill switch | Implemented and tested against recorded fixtures; draft PR #9 stacked on PR #8; **no source approved, enabled or run live** ([docs/SOURCES.md](docs/SOURCES.md)) |
| Batch 7 — Production hardening and launch readiness | Covers shared PostgreSQL rate limits, the email interface, health and request IDs, the startup guard, real web⇄API⇄PostgreSQL integration tests and a Render Blueprint. Implemented and tested; draft PR #10 stacked on PR #9. **Not deployed** ([docs/LAUNCH_READINESS.md](docs/LAUNCH_READINESS.md)) |

## Security and source policy
Never commit secrets, database URLs, bot tokens, private user data or production exports. Integrate only sources whose APIs, feeds or page access permit the intended use. Preserve source attribution and original application URLs. Do not bypass access controls or anti-bot protections.

## License
No open-source license has been selected. Public visibility does not by itself grant permission to reuse, modify or redistribute this code. All rights reserved unless a license is added.

# SCREED

Automated job discovery with a searchable website, Telegram bot and Telegram Mini App.

SCREED collects vacancies from reviewed sources, normalizes and deduplicates them, and lets candidates search, compare them with their own profile, and keep track of their applications, documents and interviews. Nigerian jobs come first, then jobs abroad or remote that are open to Nigerians. It never applies for anybody.

> **Status, 1 January 2027.** In production on Vercel and Neon: `main` at `1e26c8cd`, database schema `0018_job_retention`. 35 job sources are imported on a schedule. Alerts, reminders and the deletion of old jobs are built and switched off. **Not complete.**
>
> **Not released:** the completion candidate, draft [#95](https://github.com/Flux-web3/Screed/pull/95) with migrations 0019 to 0021. CI passed on its head `835e62b0`. What is in it is not in production.
>
> Requirements, evidence and what is left: [completion register](docs/COMPLETION.md). Taking over the project: [handoff](docs/HANDOFF.md).

## Product surfaces
- Telegram Mini App, the main surface: the web application running inside Telegram.
- Telegram bot `@ScreedAi_bot`: sign-in, search, matches, settings and links into the Mini App. Alerts and digests are built and off.
- Website: the same application in a browser, <https://screed-flux-build.vercel.app>.
- Backend and worker: Shared API, source ingestion, matching and notification services.

## Architecture baseline
- Web: Next.js + React.
- API: Python + FastAPI.
- Ingestion and notifications: Python worker, started by GitHub Actions every two hours.
- Database: PostgreSQL 16 on Neon.
- Hosting: Vercel (website and API, Frankfurt) and Neon PostgreSQL (D-066).
- Search: PostgreSQL full-text search and indexed filters.
- Automation: SCREED-owned application code and scheduled jobs; no n8n/Zapier dependency.

## Workstreams
1. Core job discovery and intelligence.
2. Job and career management.
3. User experience and platform experience.
4. Infrastructure, automation and reliability.
5. Security and production readiness.

Status of each: [roadmap](docs/ROADMAP.md).

## Repository map
- apps/web — Website and Telegram Mini App.
- apps/api — FastAPI backend.
- workers/jobs — Worker notes; the worker itself is `screed-worker` in `apps/api` (D-008).
- packages/contracts — Shared API/data contracts.
- apps/api/migrations — Version-controlled PostgreSQL migrations (`database/migrations` holds only notes).
- database/seeds — Safe local development fixtures.
- docs — Product and engineering documentation.
- infra/render — Historical notes on the first hosting plan.
- ops/backup-repository — Template of the private backup repository.
- .github/workflows — Checks, deployment, worker and monitor.

## Documentation
- [Handoff: state, approvals, open pull requests, next steps](docs/HANDOFF.md)
- [Completion register: status and what is left](docs/COMPLETION.md)
- [Roadmap by workstream](docs/ROADMAP.md)
- [Product requirements](docs/PRODUCT.md)
- [Architecture](docs/ARCHITECTURE.md), [Telegram-first design](docs/TELEGRAM_FIRST.md), [design system](docs/DESIGN_SYSTEM.md)
- [Job function, seniority and matching](docs/CLASSIFICATION.md)
- [Database and Neon operating model](docs/DATABASE.md)
- [Source integration policy](docs/SOURCES.md), [inventory](docs/SOURCE_INVENTORY.md), [permissions](docs/SOURCE_PERMISSIONS.md), [adding a source](docs/SOURCE_INTEGRATION.md) and [rollout of further sources](docs/GLOBAL_DISCOVERY.md)
- [Security requirements](docs/SECURITY.md)
- [Operations and observability](docs/OPERATIONS.md), [worker schedule](docs/WORKER_SCHEDULING.md)
- [Release procedure](docs/PRODUCTION_LAUNCH.md)
- [Recovery and backups](docs/RECOVERY.md)
- Historical: [deployment on Render](docs/DEPLOYMENT.md), [infrastructure readiness](docs/INFRASTRUCTURE_READINESS.md), [staging](docs/PRIVATE_STAGING_RUNBOOK.md), [launch checklist](docs/LAUNCH_READINESS.md)
- [Decision log](docs/DECISIONS.md)

## Security and source policy
Never commit secrets, database URLs, bot tokens, private user data or production exports. A source is integrated only after its terms were read and the owner decided; [which kind of permission each one has](docs/SOURCE_PERMISSIONS.md) is recorded, also where the publisher has not answered. Preserve source attribution and original application URLs. Do not bypass access controls or anti-bot protections.

## License
No open-source license has been selected. Public visibility does not by itself grant permission to reuse, modify or redistribute this code. All rights reserved unless a license is added.

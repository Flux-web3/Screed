# SCREED Decision Log

This log separates current direction from proposals and open decisions.

## Accepted direction

### D-001 — Product identity
SCREED is the product name.

### D-002 — Product surfaces
SCREED has a standalone responsive website, a Telegram Mini App using that same website, and a Telegram bot for onboarding and notifications.

### D-003 — One backend and canonical data model
The website, Mini App and bot share one backend and central job catalogue.

### D-004 — No workflow automation platform dependency
Core scheduling, ingestion, matching and notifications will be implemented in SCREED-owned application code. n8n, Zapier and Make are not required runtime dependencies.

### D-005 — Public source repository
The owner intentionally created Flux-web3/Screed as a public GitHub repository.

### D-006 — PostgreSQL and Neon initial target
PostgreSQL is the initial database model and Neon is the initial provider target. Production plan/capacity is not approved and must be based on measured workload.

### D-007 — Modular monolith
Use one web application, one API and a separately deployed worker initially. Do not introduce microservices without evidence.

## Proposed, not yet accepted
- Next.js + React frontend.
- Python + FastAPI backend.
- Python background workers.
- Render hosting.
- Greenhouse, Lever and Adzuna as candidate source integrations.
- 30–60 minute initial ingestion cadence for development/beta.

## Open decisions
- Launch geography and first job categories.
- Approved initial source list and legal/contractual use rights.
- Authentication and account-linking model.
- Salary normalization and currencies.
- First public release scope for application tracking.
- Domain, bot username and visual identity.
- Public launch capacity, backup/restore and support operations.
- Monetization and pricing.

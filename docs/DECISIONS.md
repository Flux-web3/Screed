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

### D-008 — Ingestion lives in the backend package; the worker is a separate process
Implemented in Build 2. The ingestion framework is a module of `screed_api` (`screed_api.ingestion`) so the API and the worker share models and business logic (modular monolith, D-007). The worker is a separate *process/deployment* that imports it; it is not a separate codebase. Trade-off: one Python package to version; avoids duplicating models across services.

### D-009 — Conservative deduplication
Implemented in Build 2. Within a source: external ID, else canonical URL. Across sources: only equal job-specific canonical URLs with the same resolved company. No title/fuzzy matching. Company names keep legal suffixes. Trade-off: some true duplicates remain separate; false merges (worse for users and provenance) are avoided. Fuzzy evidence can be added later as an explicit, tested rule.

### D-010 — Run exclusivity and recovery without advisory locks
Implemented in Build 2. A partial unique index allows one `running` run per source; runs heartbeat per page and are reclaimed as `failed/abandoned` after `INGESTION_STALE_RUN_AFTER_SECONDS`. Session-level advisory locks were rejected because they do not survive Neon's transaction-mode pooler.

### D-011 — Source authorization declared in code, enabled by operators
Implemented in Build 2. Approval status is part of the connector (reviewed change); `sources.is_enabled` is the operational kill switch; live sources register disabled. Fixture sources are refused when `ENVIRONMENT=production` unless explicitly allowed.

### D-012 — Primary source owns canonical job content
Implemented in Build 2. The listing that created a job owns its content fields; other sources keep their own listing snapshots. Field-level merging across sources (with provenance per field) is deferred to the job-intelligence batch.

### D-013 — Stacked delivery while Build 1 is unmerged
Build 2 is developed on a branch stacked on the verified Build 1 head (`9d8a2ea`, PR #2) and its PR targets `build/1-api-neon-foundation`, so its diff contains only Build 2. When PR #2 merges, the Build 2 PR is retargeted to `main`. Nothing is merged without owner authorization.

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

# SCREED Roadmap

State of 1 January 2027. Every requirement with its evidence is in [COMPLETION.md](COMPLETION.md); this page only groups it. "Release" means the release of draft [#95](https://github.com/Flux-web3/Screed/pull/95) (head `835e62b0`, migrations 0019 to 0021): built, tested in CI, **not merged and not deployed**.

| Workstream | Requirements | Implementation | In production now | In #95, not released | Left after the release |
|---|---|---|---|---|---|
| 1. Core job discovery and intelligence | D-01 to D-32; [SOURCES.md](SOURCES.md), [CLASSIFICATION.md](CLASSIFICATION.md) | `ingestion/`, `intelligence/`, `matching/`, `catalogue/`, `api/search.py` | 35 sources, search, filters, matches, duplicates, the 30-day rule | Several roles and places (D-167), search by role (D-168, D-184), facts from the whole advert (D-177), education shown (D-180), further functions (D-181) | More Nigerian sources (D-02, D-03); sources with a key (D-05); acceptance |
| 2. Job and career management | C-01 to C-26; the Notion career PRD | `applications/`, `documents/`, `prep/`, `api/candidate.py` | Saved, viewed, hidden; applications, interviews, documents, interview preparation, profile | "To apply" and the question after applying (D-169), screening, archive, contacts, offers (D-179), "Not interested" (D-178), calendar | Reminders switched on (C-18); reading an application from a link or file (C-12); acceptance |
| 3. User experience and platform experience | U-01 to U-21; [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md), [TELEGRAM_FIRST.md](TELEGRAM_FIRST.md) | `apps/web`, `telegram/` | Website, Mini App, bot, seven workspaces | Sign-in that survives the switch to Telegram (D-171), bot buttons, share, page progress | Alerts switched on (U-20); acceptance on real phones |
| 4. Infrastructure, automation and reliability | I-01 to I-15; [OPERATIONS.md](OPERATIONS.md), [WORKER_SCHEDULING.md](WORKER_SCHEDULING.md) | `worker/`, `.github/workflows`, migrations | Worker, health, deploy gate | The worker does first what users wait for (D-182) | [#85](https://github.com/Flux-web3/Screed/pull/85), punctual imports ([#74](https://github.com/Flux-web3/Screed/pull/74)), retention (I-08), usage review (I-13), an outside check (I-15) |
| 5. Security and production readiness | S-01 to S-12; [SECURITY.md](SECURITY.md), [RECOVERY.md](RECOVERY.md) | `auth/`, `ratelimit/`, `recovery.py`, `after_restore.py` | Sign-in, sessions, limits, export, deletion | Privacy notice corrected | Verified backup and a rehearsed restore (S-09), acceptance (S-11), legal texts (S-07, S-12), credentials (S-08, last) |

An item is accepted when it was seen working in production on the released version and nothing is left in its row. Releasing is part of every workstream, not one of its own (D-186).

**Order:** verified backup, release of #95, acceptance, #85, sources, alerts and retention, credentials. Details and approvals: [HANDOFF.md](HANDOFF.md).

---

# History: builds up to 20 December 2026

> **Historical.** This describes the builds before the first deployment. Its statements about what is deployed, approved or verified no longer hold.

## Delivery batches and status
Status vocabulary: *implemented* (code exists), *locally tested*, *CI verified*, *integrated* (merged to `main`), *deployed*, *production verified*. These are never used interchangeably.

| Batch | Scope | Branch / PR | Status |
|---|---|---|---|
| Build 0 | Repository, docs, baseline checks | `main` | Integrated |
| Build 1 | FastAPI + Neon/PostgreSQL foundation | `build/1-api-neon-foundation`, PR #2 — superseded by PR #14 | CI verified; **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 1 / Build 2 | Ingestion engine + fixture pipeline (Issue #3) | `claude/optimistic-albattani-m2zkc3`, PR #4 — superseded by PR #14 | CI verified ([run 50409879667](https://github.com/Flux-web3/Screed/actions/runs/50409879667)); **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 2 | Job intelligence, lifecycle, search API, worker + scheduling | `build/3-job-intelligence-search-worker`, PR #5 — superseded by PR #14 | CI verified ([run 50413662893](https://github.com/Flux-web3/Screed/actions/runs/50413662893)); **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 3 | Identity, auth, profiles, preferences, saved jobs, matching engine | `build/4-auth-preferences-matching`, PR #6 — superseded by PR #14 | CI verified ([run 50441582022](https://github.com/Flux-web3/Screed/actions/runs/50441582022)); **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 4 | Notifications + Telegram bot | `build/5-notifications-telegram`, PR #7 — superseded by PR #14 | CI verified with a mocked Telegram API ([run 50470493150](https://github.com/Flux-web3/Screed/actions/runs/50470493150)); follow-up (owner-confirmed alert defaults, minimum score 50, update alerts for material job changes, migration 0006) CI verified ([run 50472294263](https://github.com/Flux-web3/Screed/actions/runs/50472294263)); **no live Telegram verification** (no bot configured); **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 5 | Public website + Telegram Mini App (Next.js, BFF sessions, Mini App init-data sign-in) | `build/6-web-miniapp`, PR #8 — superseded by PR #14 | Implemented; tested against a mock API (unit, contract, Playwright e2e, axe) and API PostgreSQL tests; CI verified ([run 50497891130](https://github.com/Flux-web3/Screed/actions/runs/50497891130): API 457 passed, web 47 unit + 33 e2e); **not deployed; not verified inside Telegram**; **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 6 | Live job sources: source due diligence, Greenhouse/Lever/Adzuna/Jobicy connectors, source kill switch (migration 0007), admin source visibility | `build/7-live-job-sources`, PR #9 — superseded by PR #14 | Implemented and tested against recorded, sanitized fixtures; CI verified. Code commit `7dcb2d6`: successful [run 50505418001](https://github.com/Flux-web3/Screed/actions/runs/50505418001) (API 499 passed, migration 0007 probe and round trip, web 48 unit + 33 e2e). Final documentation commit `c1f49c1`: successful [run 50505803834](https://github.com/Flux-web3/Screed/actions/runs/50505803834). **No live source approved, enabled or run**; **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 7 | Production hardening, PostgreSQL-shared rate limits (migration 0008), email interface, health/readiness/request IDs, production startup guard, client-address relay, real web⇄API⇄PostgreSQL integration tests, Render/Neon deployment preparation, draft privacy/terms, launch checklist | `build/8-production-readiness`, PR #10 — superseded by PR #14 | Implemented; CI verified ([run 50536609981](https://github.com/Flux-web3/Screed/actions/runs/50536609981) on `5a7a64a`: API 568 passed with PostgreSQL, deploy-config 8 passed, migration 0008 probe and round trip, HTTP smoke incl. readiness/ops health; web 51 unit + 33 mock e2e; **8 real web⇄API⇄PostgreSQL integration tests**). **Nothing deployed; no paid service, provider, source or bot activated**. See `docs/LAUNCH_READINESS.md`. **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 8 | Data recovery and operational resilience: backup/restore/verify tooling, migration advisory lock, worker schema gate and outage loop, heartbeat retention, admin diagnostics, `docs/RECOVERY.md` | `build/9-operational-resilience`, PR #11 — superseded by PR #14 | Implemented; CI verified ([run 50587688715](https://github.com/Flux-web3/Screed/actions/runs/50587688715) on `f11e9cb`: API 598 passed with PostgreSQL and pg_dump 16, recovery drill job, web 51 unit + 33 mock e2e, 8 real integration tests). **Nothing run against Neon or Render**; **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 9 | Source coverage and quality readiness: per-source readiness matrix, coverage and ingestion-quality analytics over real listings only, read-only operator console (`/admin`, off by default), `docs/SOURCE_COVERAGE.md` | `build/10-source-coverage-readiness`, PR #12 — superseded by PR #14 | Implemented; CI verified ([run 50590419290](https://github.com/Flux-web3/Screed/actions/runs/50590419290) on `49582a8`: API 614 passed with PostgreSQL, deploy-config 8, recovery drill, web 58 unit + 42 mock e2e, 10 real web⇄API⇄PostgreSQL integration tests). Query plans checked on 20k generated listings; no index added. **No source approved, enabled or run; coverage not yet measurable**; **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Batch 10 | Release candidate and production launch readiness: release audit; pinned and audited dependencies; website health check that never wakes the API; release CLI (config check, migration preflight and gated migrate, post-deploy verify, monitor); source-authorization, growth and API-error detection; gated manual deploy workflow and free scheduled monitor; release acceptance tests; `docs/PRODUCTION_LAUNCH.md` | `build/11-release-candidate`, PR #13 — superseded by PR #14 | Implemented; CI verified ([run 50611201615](https://github.com/Flux-web3/Screed/actions/runs/50611201615) on `2501bbb`: API 638 passed with PostgreSQL, deploy-config 14, locked dependency set installs and imports alone, `pip-audit --strict` and `npm audit` clean, recovery drill, web 58 unit + 42 mock e2e, 15 real web⇄API⇄PostgreSQL integration tests). **Nothing deployed, provisioned or activated; no source approved; not production-ready for a public launch** (assessment in `docs/PRODUCTION_LAUNCH.md`); **integrated** (merged to `main` in `4e16c63` via PR #14) |
| Release consolidation | Single cumulative merge of the chain; monitor workflow moved to the reviewer-free `production-monitor` environment | `claude/friendly-darwin-rwknzv`, PR #14 (merged) | CI verified ([run 50619871655](https://github.com/Flux-web3/Screed/actions/runs/50619871655)); **integrated** as merge commit `4e16c63`; `main` CI [run 50623329776](https://github.com/Flux-web3/Screed/actions/runs/50623329776) passed |
| Product completion 1 | Registration limit (A-1), password denylist (A-6), least-privilege runtime role (G-4), connection recovery (G-6), Telegram-first onboarding (website requires a linked Telegram account; email adapter removed, Telegram is the only alert channel), saved searches with Telegram alerts and a web page, job reports with admin review, admin abuse statistics, bot `/searches` and menu/Mini App button configuration (migration 0009) | `claude/friendly-darwin-rwknzv`, PR #18 (draft) | Implemented and tested locally (API 686 passed on PostgreSQL 16; web 59 unit, 42 mock e2e, 16 real web⇄API⇄PostgreSQL integration). **No provider, bot, email or database connected; not merged** |

**Release consolidation (2026-12-20).** Build 1 and Batches 1–10 were merged to `main` in a single merge commit, `4e16c6320965cd1586f0d2356c6245ba42146015`, through PR #14 (which carried the full stacked chain plus a monitor-workflow fix). All 73 original commits are preserved; all five required CI checks passed on that commit ([run 50623329776](https://github.com/Flux-web3/Screed/actions/runs/50623329776)). PRs #2 and #4–#13 were closed as superseded. `main` is protected (five required checks, no force pushes or deletions).

**What is complete and what is not.** The engineering work in the table is *integrated*. Nothing is *deployed* or *production verified*: no Neon or Render resource exists, no production migration has run, and no backup has been taken on real infrastructure. `APPROVED_SOURCES` is empty and production refuses fixture sources, so a production deployment today would serve an **empty job catalogue**, not a working job-discovery service. Remaining gates are infrastructure (R2/R3: `docs/INFRASTRUCTURE_READINESS.md`, `docs/PRIVATE_STAGING_RUNBOOK.md`) and owner approvals (sources, worker hosting, Telegram, email, legal review, billing: `docs/PRODUCTION_LAUNCH.md`).

The older milestone list below is retained for its acceptance criteria; the batch table above is the current plan.

## Build 0 — Repository and engineering foundation
- [x] Create public GitHub repository.
- [x] Add project docs, layout, environment example and secret-safe ignore rules.
- [x] Add baseline repository checks.
- [x] Verify clean repository and document local setup.

Acceptance: Repository is understandable from a clean checkout; no secrets are present; required project documents and service boundaries are defined.

## Build 1 — API and database foundation
- FastAPI project skeleton.
- Database access layer and migration tooling.
- Neon pooled runtime connection and direct migration configuration.
- First migrations for sources, companies, jobs and source listings.
- Stateless liveness/readiness behavior.
- Local test database and fixture path.

Acceptance: Fresh migration succeeds; API connects using pooled URL; liveness does not wake Neon; integration tests cover constraints and idempotency.

## Build 2 — Source connector framework (Issue #3)
- [x] Connector interface and source-run telemetry.
- [x] Deterministic fixture connectors (synthetic data).
- [ ] One approved live source — moved to Batch 6; blocked on source review.
- [x] Normalization, URL validation, rate limiting and retries.
- [x] Batch upsert and idempotency.

Acceptance: Reprocessing the same fixture creates no duplicates; invalid rows have reason codes; source errors are observable. (Met for fixture sources; see PR evidence.)

## Build 3 — Search API and website catalogue
- [x] Public list/detail API (Batch 2).
- [x] Filters, sorting and pagination (Batch 2).
- [x] Responsive catalogue and job details (Batch 5).
- [x] Attribution and freshness labels (Batch 5; source publication date only).

Acceptance: Filters combine correctly; pagination is deterministic; undisclosed fields remain unknown; query plans use intended indexes. (API side met in Batch 2 with PostgreSQL tests, including EXPLAIN checks; the website met in Batch 5 against a mock API.)

## Build 4 — Accounts and preferences
- [x] Account model, built-in email/password auth, sessions, reset and verification architecture (Batch 3; provider choice still open, email delivery not configured).
- [x] Profile, preference profiles and saved jobs (Batch 3).
- [x] Deterministic matching engine with stored, versioned recommendations (Batch 3).
- [x] Cross-user authorization tests (Batch 3).
- [x] Preference profiles act as alert rules (Batch 4: per-profile opt-in, threshold and job-function filter; account-level pause/edit).

Acceptance: A user cannot access another user's private records; searches persist and can be paused/edited.

## Build 5 — Telegram bot and Mini App
- [x] Bot onboarding and account linking (Batch 4; mocked Telegram API only).
- [x] Secure Mini App init-data validation and sign-in for linked accounts (Batch 5; synthetic signed data in tests).
- [x] Mini App mode of the website: theme, safe areas, Back button, deep links, browser fallback (Batch 5; not yet opened in a real Telegram client).
- [x] Deep links and alert templates (Batch 4).
- [x] Notification outbox, retries and delivery logs (Batch 4).
- [x] Update alerts for material job changes with a 24 h cooldown and coalescing (Batch 4 follow-up, D-033).
- [ ] Live smoke test with an owner-authorized bot and registered webhook (needs credentials and approval).

Acceptance: Telegram identity is verified server-side; duplicate alerts are prevented; paused users receive no alerts; delivery failures are recoverable. (Met in Batch 4 against a mocked Bot API with PostgreSQL tests; real delivery is unverified until a live smoke test.)

## Build 6 — Intelligence and product hardening
- Explainable deterministic match scoring.
- Optional AI-assisted classification/CV matching after core quality is established.
- Application tracker improvements.
- Monitoring, backups, privacy controls and production readiness. Batch 7: health, readiness, operational health and request IDs are implemented; privacy and terms are drafts. Batch 8: backup/restore tooling and recovery procedures are tested on disposable PostgreSQL (`docs/RECOVERY.md`); no drill on Neon. Status per item: `docs/LAUNCH_READINESS.md`.
- Monetization research after product usage and value are validated.

## Definition of done
Every item needs acceptance criteria, appropriate tests, documented migration/configuration impact, defined error/recovery behavior, no committed secrets, recorded test evidence and updated documentation when behavior changes.

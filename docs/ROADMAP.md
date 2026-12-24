# SCREED Roadmap and Acceptance Gates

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
| Career management CM-01, CM-02 | Audit of applications, reminders, prep and documents; follow-ups and applications worked from the bot; stages before applying, archive and repeat attempts (migration 0017) | `claude/career-workspace-cm01`, PR #38 (draft) | Implemented and locally tested. CI result: see the pull request. Not merged or deployed; no real-bot test yet. Next batches: `docs/CAREER_MANAGEMENT.md` |

**Release consolidation (2026-12-20).** Build 1 and Batches 1–10 were merged to `main` in a single merge commit, `4e16c6320965cd1586f0d2356c6245ba42146015`, through PR #14 (which carried the full stacked chain plus a monitor-workflow fix). All 73 original commits are preserved; all five required CI checks passed on that commit ([run 50623329776](https://github.com/Flux-web3/Screed/actions/runs/50623329776)). PRs #2 and #4–#13 were closed as superseded. `main` is protected (five required checks, no force pushes or deletions).

**Where production stands (2026-12-24).** The API and website run on Vercel and the database on Neon, all on free plans, at commit `f23847e` with migration 0016. The Telegram bot is live. The worker runs from GitHub Actions. Jobicy is the only source that has imported jobs. Nothing below this line that is marked "draft" is in production.

| Open work | Pull request | State |
|---|---|---|
| Release A: alert and reminder safety, reliable worker schedule | #52 (holds #37, #45, #50, #51) | Draft, tested, frozen by the owner |
| First four further sources | #53 | Draft; every source stays off until an operator enables it |
| Career release: capture, stages, activity, reminders, calendar, offers, community posts, analytics, opened links | `claude/career-release` (replaces #38, #40, #49; holds #46) | Draft; migrations 0017 to 0020; needs a proven restore point first |
| Further job boards and employer feeds | `claude/more-job-sources` (replaces the source work of #35, #47, #48) | Draft, on top of #53; all off |

Candidates cannot yet add vacancies from a link, screenshot or message: that is in the career release. The order and the checks: [RELEASE_PLAN.md](RELEASE_PLAN.md).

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
- Career management (CM-01 to CM-08): audit, status and order of work in `docs/CAREER_MANAGEMENT.md`.
- Monitoring, backups, privacy controls and production readiness. Batch 7: health, readiness, operational health and request IDs are implemented; privacy and terms are drafts. Batch 8: backup/restore tooling and recovery procedures are tested on disposable PostgreSQL (`docs/RECOVERY.md`); no drill on Neon. Status per item: `docs/LAUNCH_READINESS.md`.
- Monetization research after product usage and value are validated.

## Definition of done
Every item needs acceptance criteria, appropriate tests, documented migration/configuration impact, defined error/recovery behavior, no committed secrets, recorded test evidence and updated documentation when behavior changes.

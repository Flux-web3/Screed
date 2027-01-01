# Launch readiness checklist (Batch 7, updated in Batches 8–10)

> **Historical.** State before the first deployment. SCREED has been in production since December 2026, so "nothing is deployed" no longer holds. Migrations end at 0008 here; production is at 0018. Render was never used. Current status and order of work: [COMPLETION.md](COMPLETION.md); takeover: [HANDOFF.md](HANDOFF.md).

The launch runbook and the overall readiness assessment are in
[`PRODUCTION_LAUNCH.md`](PRODUCTION_LAUNCH.md) (Batch 10). It separates technical
readiness from source-authorization, commercial and legal readiness, and lists
every owner approval gate (G1–G14).

Every item has exactly one category:

1. **Implemented and verified.** Code exists and an automated test proves it in CI, against a real PostgreSQL database where relevant. This is *not* production verification: nothing is deployed.
2. **Prepared, awaiting credentials or configuration.** Code, configuration or procedure is ready; it needs a secret, an account or a deployment to be completed or verified.
3. **Awaiting owner decision.**
4. **Blocked externally.** It depends on a third party (provider permission, licence, Telegram).

"Mocked" means a test double stood in for the external service. A mocked result is never production verification.
**No item below is production verified**, because nothing has been deployed.

## Infrastructure and domain
| Item | Category | Evidence and next step |
|---|---|---|
| Domain name and DNS | 3 | Not chosen. Needed for `APP_BASE_URL`, `NEXT_PUBLIC_SITE_URL`, HTTPS, the Mini App URL and the webhook. |
| Render services (API, web) | 2 | `render.yaml` uses free web services and is validated in CI (`test_deploy_config_unit.py`). It needs the owner's Render account and deploy authorization. |
| Background worker hosting | 3 | Options A–D in `docs/DEPLOYMENT.md` and `PRODUCTION_LAUNCH.md` section 5. Render workers are paid; the free option has trade-offs. Recommended now: D (no worker) until a live source is approved. |
| Web ⇄ API client-address chain on Render | 2 | The relay is implemented and tested: a unit test, plus a PostgreSQL test where two visitors behind one web server get separate budgets. Render's real `X-Forwarded-For` chain must be checked on a staging deploy (smoke test 7). |

## Neon (PostgreSQL)
| Item | Category | Evidence and next step |
|---|---|---|
| Schema and migrations 0001–0008 | 1 | CI: `alembic upgrade`/`check`, full downgrade round trip, data-preservation probes 0004–0008. Batch 8: upgrade from base and from every revision converges to the fresh-install schema with data kept; a killed or failing upgrade rolls back completely; concurrent upgrades are serialised by an advisory lock. |
| Worker refuses a schema behind the code | 1 | Batch 8: `screed-worker` exits 3 (`schema_not_ready`) on a pending or unmigrated database (PostgreSQL test and CI recovery job). |
| Neon project, branch, pooled and direct URLs | 2 | Needs the owner's Neon account. URLs go only into Render's environment settings. |
| Migration procedure | 2 | Documented: `docs/DEPLOYMENT.md`. Never run against Neon. |
| Backup and restore tooling | 1 | Batch 8: `python -m screed_api.recovery` backup, restore, verify. Real `pg_dump`/`pg_restore` round trips on disposable PostgreSQL with synthetic data in CI (pytest and the `recovery` job): exact checksum match, 69 keys checked, sign-in and leases work after restore. Procedures: `docs/RECOVERY.md`. |
| Backups and restore on Neon | 2 | **Not rehearsed on Neon.** Neon Free keeps 6 hours of history (audited in `docs/RECOVERY.md`). A drill against a Neon branch needs the owner's project. |
| Backup schedule, storage location, backup retention, history window | 3 | Built, not set up: `ops/backup-repository/README.md` (private repository, daily, user data only (D-098), 14 kept, 35 days, 90 while backups fail). The owner sets it up. |

## Deploys
| Item | Category | Evidence and next step |
|---|---|---|
| Production deploy authorization | 3 | Not given. Nothing is deployed. |
| Deploy-config validation | 1 | CI checks: no committed secrets, free plans only, variables known to the code, production values pass the guard. |
| Production smoke tests | 2 | Batch 10: automated as `release verify` (read-only HTTP checks of both services, including cold-start wait, commit, headers, admin and webhook refusal, the proxy's admin block). CI-tested against mocked endpoints and against the real web and API in the integration job. **Never run against production.** |
| Rollback | 2 | Documented (code, configuration, data, sources). Batch 10: the deploy workflow handles a code rollback (schema `ahead`: migration skipped, `verify --rollback`); unit-tested. Not exercised on a deployment. |
| Reproducible builds and dependency audit | 1 | Batch 10: `apps/api/requirements.lock` pins every runtime dependency; Render and CI install it; CI imports the app from the lock alone and runs `pip-audit --strict` and `npm audit` on every commit. |
| Gated deploy workflow | 2 | Batch 10: `.github/workflows/deploy.yml`. Manual only, typed confirmation, `production` environment approval; requires the commit on `main` with all five CI jobs green, then preflight, migrate with a restore point, deploy hooks, commit-confirmed health, verify. Its gates are asserted by a CI test. **Never run**; needs the owner's environment, secrets and G1. |
| Migration gate | 1 | Batch 10: `release preflight` and `release migrate --restore-point` (PostgreSQL tests: not migrated, pending, missing restore point, ahead refused, unreachable database prints no URL). |

## HTTPS and security
| Item | Category | Evidence and next step |
|---|---|---|
| Production startup guard (API, worker, CLIs, web) | 1 | Unit tests: unsafe settings are refused, and only variable names (never values) are shown. |
| Session cookies `Secure`/`HttpOnly`/`SameSite` | 1 | Unit and e2e tests. Real `Secure` behaviour requires HTTPS on a deployment (2). |
| HSTS header | 2 | Added in `next.config.ts` when the site URL is https. Not observable without a real HTTPS deployment. |
| CSRF (origin + custom header) and allowed origins | 1 | Unit tests; e2e (mock) and integration (real API) tests refuse cross-origin and header-less mutations. |
| Admin not reachable through the website | 1 | Unit tests and e2e (`/api/proxy/admin/*` returns 404). |
| Errors do not expose internals | 1 | Unhandled errors return `{"code":"internal_error","request_id":…}` (unit test). Integration test: API validation errors are shown without internals. |
| Secrets redacted from logs | 1 | Redaction tests cover bot tokens, SCREED tokens, URL passwords and `token=`/`key=` query values, in both the JSON and text formatters. The CI smoke tests grep the logs for tokens. |
| Shared rate limiting (PostgreSQL) | 1 | Tests: concurrency (24 threads, exactly 10 allowed), expiry, multiple app instances, no raw IPs stored, pruning, fails open on database outage. |

## Accounts and email
| Item | Category | Evidence and next step |
|---|---|---|
| Registration, sign in and out, session expiry, revocation, account deletion, export | 1 | API PostgreSQL tests, plus the **real** web⇄API⇄PostgreSQL integration suite (8 tests). |
| Email delivery interface (none / memory / file / smtp) | 1 | Unit tests, including STARTTLS and implicit TLS against a fake SMTP server. **No real email has ever been sent.** |
| Email unavailable is reported honestly | 1 | API, website and integration tests: "no email was sent", and `/v1/capabilities` returns `unavailable`. |
| Email provider and sender domain | 3 | Not chosen. A free-plan SMTP restriction may apply on Render (`docs/DEPLOYMENT.md`). |
| Require verified email | 3 | Stays off until a provider exists; the guard refuses it without SMTP. |

## Telegram
| Item | Category | Evidence and next step |
|---|---|---|
| Bot logic, linking, alerts, webhook secret, duplicate updates | 1 (mocked) | PostgreSQL tests with a mocked Bot API. The integration suite links an account through the real webhook endpoint with a local stand-in for the Bot API. **Not verified with Telegram.** |
| Bot token, username and ownership | 3 | Real bot activation is an owner decision. |
| Webhook registration (`screed-telegram set-webhook`) | 2 | Needs the token, a public https API URL and authorization. Never run. |
| Mini App URL in BotFather; verification in a real Telegram client | 4 | Needs a deployed https site, the owner's bot and a real Telegram client. Init-data validation is tested only with synthetic signed data. |

## Monitoring and operations
| Item | Category | Evidence and next step |
|---|---|---|
| Liveness, readiness, operational health | 1 | Tests: readiness 200/503 and a pending-migration state; admin health is ok/degraded/failing depending on worker heartbeat. CI smoke tests check `/health/ready` and `/v1/admin/health`. |
| Request IDs and structured JSON logs | 1 | Unit tests; the integration run shows request IDs flowing from the web to the API. |
| External uptime monitor and alerting channel | 2 | Batch 10: the free **Production monitor** workflow (hourly `release monitor`, failure emails from GitHub). Off until the owner sets `SCREED_MONITOR_ENABLED` (3: who receives alerts). |
| Detection of source-authorization violations, database growth, API error rate | 1 | Batch 10: `/v1/admin/health` reasons `source_enabled_without_approval`, `unapproved_source_ran`, `fixture_source_ran_in_production`, `database_size_high`, `api_server_errors`. PostgreSQL tests. Runbooks in `docs/OPERATIONS.md`. |
| Website health check does not wake the API | 1 | Batch 10: Render checks `/healthz`, which makes no API call (test). Previously `/`, which queried the API and Neon on every check. |
| Worker crash recovery | 1 | Batch 8: graceful stop, a real SIGKILL followed by lease reclaim, overlapping `once` runs, a poison task, a database outage during `run`, and a restart after an interrupted delivery (each alert sent exactly once) are all tested on PostgreSQL. A hard kill delays the claimed task by up to `WORKER_LEASE_SECONDS` (2 h). |
| Operational diagnostics | 1 | Batch 8: `/v1/admin/health` adds the oldest lease age, unclean worker stops, disabled sources, revisions, and database and table sizes (test). |
| Recovery runbook | 2 | `docs/RECOVERY.md` covers 8 procedures. The parts that touch Neon or Render have not been exercised. |

## Sources and data
| Item | Category | Evidence and next step |
|---|---|---|
| Live connectors disabled; `APPROVED_SOURCES` empty | 1 | Batch 6 tests; unchanged in Batches 7–9 (Batch 9 asserts it in the readiness tests). |
| Which sources to activate; Nigeria-first vs remote-first | 3 | Owner decisions (`docs/SOURCES.md`). |
| Adzuna commercial licence | 4 | Needs an agreement with Adzuna. |
| Jobicy structured-data permission | 4 | Needs Jobicy's written permission. |
| Nigerian partnerships | 3 | Owner decision. |
| Source readiness matrix: blockers, unknown requirements, evidence still required | 1 | Batch 9: `/v1/admin/sources/readiness` + operator console; PostgreSQL tests (unknown stays unknown, approval never enables). |
| Coverage analytics over real listings only | 1 | Batch 9: `/v1/admin/coverage` and `/coverage/quality`. Tests: fixtures and synthetic jobs excluded; job vs listing counts; unknown country never inferred; failed and partial runs; query plans on 20k rows. `docs/SOURCE_COVERAGE.md`. |
| Real market coverage measured | 4 | Not measurable: no live source approved or run. Needs an approved source and a supervised first run. |
| Operator console (`/admin`) | 2 | Off by default (`SCREED_ADMIN_UI_ENABLED`); e2e (mock) and real web⇄API⇄PostgreSQL tests. Shared-token operator identity is an owner decision (3, D-060). |
| Alerts never sent for synthetic listings | 1 | Integration test: the real worker computes matches on fixture data and creates no alert. |

## Privacy and legal
| Item | Category | Evidence and next step |
|---|---|---|
| Privacy notice and terms pages | 2 | Factual drafts at `/privacy` and `/terms`, marked "Draft" and `noindex`, with "Pending owner/legal decision" markers. |
| Final legal wording, controller identity, governing law, retention commitments | 3 | Owner and legal review (`docs/SECURITY.md` "Privacy review"). |
| Data export completeness | 1 | It now includes alert settings, channels and alert history (PostgreSQL test). |
| Retention jobs (sessions, audit, notifications, rate-limit counters, worker heartbeats) | 1 | The prune task is tested. Batch 8 audit: `docs/RECOVERY.md` "Retention" separates safe defaults from periods needing owner or legal approval (3). `source_runs` is never pruned: an owner decision. |

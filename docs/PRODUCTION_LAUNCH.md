# Production launch runbook (Batch 10 release candidate)

Status: **release candidate, not deployed.** Nothing here has been run against
Neon, Vercel, Telegram or a real domain. No production resource exists. Every
step that creates a resource, spends money, changes production data, registers
a webhook or enables a source is an **owner approval gate** (marked 🔒) and must
not be done without the owner's explicit, written go-ahead.

A green CI run does not make SCREED production-ready. It shows that the code
behaves as tested against PostgreSQL 16, synthetic data and mocked external
services. The [readiness assessment](#readiness-assessment) at the end says
what is ready and what is not.

Related documents: [`DEPLOYMENT.md`](DEPLOYMENT.md) (topology, free-plan
limits, environment contract), [`OPERATIONS.md`](OPERATIONS.md) (monitoring and
runbooks), [`RECOVERY.md`](RECOVERY.md) (restore, failed migration, bad
release), [`LAUNCH_READINESS.md`](LAUNCH_READINESS.md) (item-by-item status),
[`SOURCES.md`](SOURCES.md) and [`SOURCE_COVERAGE.md`](SOURCE_COVERAGE.md).

## Contents
1. [Infrastructure prerequisites](#1-infrastructure-prerequisites)
2. [Required environment variables](#2-required-environment-variables)
3. [Deployment sequence](#3-deployment-sequence)
4. [Database migration procedure](#4-database-migration-procedure)
5. [Worker deployment procedure](#5-worker-deployment-procedure)
6. [Telegram setup and verification](#6-telegram-setup-and-verification)
7. [DNS and HTTPS checks](#7-dns-and-https-checks)
8. [Smoke-test procedure](#8-smoke-test-procedure)
9. [Rollback and recovery](#9-rollback-and-recovery)
10. [Security checklist](#10-security-checklist)
11. [Post-launch monitoring](#11-post-launch-monitoring)
12. [Owner approval gates](#12-owner-approval-gates)
13. [Release acceptance evidence](#13-release-acceptance-evidence)
14. [Readiness assessment](#readiness-assessment)

## 1. Infrastructure prerequisites

Hosting changed from Render to **Vercel** in December 2026 (D-066). The
owner's only Render workspace was suspended by another project's bandwidth use,
a second free workspace needs a card, and Koyeb no longer offers a free plan.

| Need | Lowest-cost choice prepared | Who | Notes |
|---|---|---|---|
| PostgreSQL | Neon free project `screed-production` (Frankfurt, PG 16), branch `production` | owner account (created) | Pooled `screed_app` URL for the API and worker, direct `screed_owner` URL for migrations and backups. |
| API host | Vercel Hobby project **`screed-api`**, Root Directory `apps/api` (`apps/api/vercel.json`, `index.py`) | 🔒 owner account | One Python function in `fra1`. Starts per request (about 1–3 s when cold); there is no always-on process. Git never deploys it. |
| Website and Mini App host | Vercel Hobby project **`screed`**, Root Directory `apps/web` (`apps/web/vercel.json`) | 🔒 owner account | Next.js in `fra1`. Pull requests get previews; `main` never deploys by itself. `/healthz` never calls the API. |
| Background worker | GitHub Actions `worker.yml` (free, scheduled twice an hour, often started later by GitHub, off until `SCREED_WORKER_ENABLED=true`) | 🔒 owner enables | Unchanged by the hosting move. |
| Domain and HTTPS | `*.vercel.app` names work; a custom domain is optional | 🔒 owner decision | Vercel provides certificates. **Deployment Protection must be off for production** on both projects, or visitors and Telegram get a Vercel login page. |
| Telegram bot | Created by the owner | owner | Webhook `https://<api>/v1/telegram/webhook`, registered only with approval. |
| Email provider | None (`EMAIL_BACKEND=none`) | 🔒 owner decision | Unchanged. |
| Monitoring | GitHub Actions `Production monitor` (free) | 🔒 owner enables | Off until `SCREED_MONITOR_ENABLED=true`. |
| Deploy automation | GitHub Actions `Deploy to production (manual)` (free) | 🔒 owner configures | Deploys this exact commit with the Vercel CLI. |

**Vercel Hobby: what it means.** It is free and suitable for a soft launch,
with three limits:
- **Non-commercial use only.** Once SCREED earns money, the projects need Vercel Pro (about US$20 a month per member at the time of writing) or another host.
- No long-running process: the API is a function with a 60 s limit per request. Nothing in the API runs in the background; the worker is the scheduled GitHub workflow.
- Usage caps (function invocations, CPU time, bandwidth) per month; check the Vercel usage page after launch.

## 2. Required environment variables

Names only. Values go into each Vercel project's **Settings → Environment
Variables** (scope: Production) or GitHub environment secrets, never into the
repository. `.env.example` documents every variable, and CI checks that the
lists below and `.env.example` agree with the code
(`apps/api/tests/test_deploy_config_unit.py`). The API, worker and CLIs refuse
to start in production with unsafe values.

**API (Vercel project `screed-api`)**

| Variable | Kind | Value |
|---|---|---|
| `ENVIRONMENT` | fixed | `production` |
| `LOG_FORMAT` | fixed | `json` |
| `DATABASE_URL` | secret | Neon **pooled** `screed_app` URL, `sslmode=require` |
| `APP_BASE_URL` | secret | Public https URL of the website |
| `CORS_ALLOWED_ORIGINS` | fixed | `[]`: the browser never calls the API directly |
| `API_TRUST_PROXY_HEADERS` | fixed | `true` (Vercel sets `X-Forwarded-For` itself) |
| `API_CLIENT_IP_RELAY_SECRET` | secret | Random, 32+ characters; same value as the website's `SCREED_CLIENT_IP_RELAY_SECRET` |
| `RATE_LIMIT_BACKEND` | fixed | `postgres` |
| `RATE_LIMIT_HASH_SECRET` | secret | Random, 32+ characters; same value as the worker's GitHub secret |
| `ADMIN_API_TOKEN` | secret | Random, 32+ characters; same value as the monitor's `SCREED_ADMIN_TOKEN` |
| `EMAIL_BACKEND` | fixed | `none` |
| `INGESTION_ALLOW_FIXTURE_SOURCES`, `WORKER_SCHEDULE_FIXTURE_SOURCES`, `AUTH_REQUIRE_VERIFIED_EMAIL` | fixed | `false` |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `TELEGRAM_BOT_USERNAME`, `PUBLIC_WEB_URL` | secret / fixed | The webhook secret must be 32+ characters (letters, digits, `-`, `_`). |
| `APPROVED_SOURCES` | **code constant** | Changing it is a reviewed code change (🔒). |

**Website (Vercel project `screed`)**: `NEXT_PUBLIC_SITE_URL`,
`SCREED_API_URL`, `SCREED_CLIENT_IP_RELAY_SECRET`, `SCREED_COOKIE_SECURE=true`,
`SCREED_TRUST_PROXY_HEADERS=true`, `SCREED_PASSWORD_MIN_LENGTH=12`.
`SCREED_ADMIN_UI_ENABLED` stays unset unless the owner enables the console.

`SCREED_RELEASE_COMMIT` is set by the deploy workflow on each deploy; do not
set it by hand.

**GitHub environment `production`** (deploy workflow, required reviewer: owner):

| Name | Kind | Used by |
|---|---|---|
| `DATABASE_DIRECT_URL` | secret | Preflight and migration |
| `VERCEL_TOKEN` | secret | Vercel CLI (create at vercel.com → Account Settings → Tokens, scoped to the team, with an expiry) |
| `VERCEL_ORG_ID` | variable | Vercel team id (`team_…`) |
| `VERCEL_PROJECT_ID_API`, `VERCEL_PROJECT_ID_WEB` | variable | Project ids (`prj_…`), from each project's Settings → General |
| `SCREED_API_URL`, `SCREED_WEB_URL` | variable | Health polling and verification |
| `SCREED_ADMIN_UI_ENABLED` | variable | `false` unless the console is on |

`production-worker` and `production-monitor`: see the workflow headers and
`OPERATIONS.md`. Restrict all three environments to `main`. Backups run in a
separate private repository with its own secrets
(`ops/backup-repository/README.md`), so `production-backup` is not used.

**Changing an environment variable safely.** Change it in the Vercel project,
then re-run the deploy workflow for the current commit (Vercel applies
variables only to new deployments). Rotating `ADMIN_API_TOKEN` or
`RATE_LIMIT_HASH_SECRET` also means updating the matching GitHub secret.

## 3. Deployment sequence

1. **Choose the commit.** On `main`, green in CI.
2. **Create the Vercel projects** (🔒): keep the existing `screed` project for the website (Root Directory `apps/web`); import the repository again as `screed-api` (Root Directory `apps/api`, framework preset FastAPI or Other). Set the variables above. Turn **Deployment Protection off** for production.
3. **Configure GitHub** (section 2).
4. **Take a restore point** (section 4, step 1).
5. **Run** *Deploy to production (manual)* with the SHA, the restore point and `deploy production`, and approve it. In order, stopping at the first failure: configuration present; commit on `main` with every CI job green; `release preflight`; `release migrate --restore-point …`; `vercel deploy --prod` of the API from this checkout, then wait until `/health/live` reports the commit; the same for the website and `/healthz`; `release verify --expect-commit …`.
   The API always goes first, because the website may use fields that only the new API sends. If the API step fails, the website is not deployed and the old one keeps working with either API. Do not deploy the website on its own from the Vercel dashboard ahead of the API.
6. **Manual smoke tests** (section 8, part B).
7. **Turn on monitoring** (section 11).

## 4. Database migration procedure

Migrations are additive and run under an advisory lock, in one transaction.
An interrupted upgrade leaves the previous revision intact. The previous code
release keeps working against the new schema.

1. **Restore point** (🔒, owner's Neon account): a verified run of the private backup (its run id is the name), or a manual snapshot, or a Neon branch named after the deploy. Neon Free allows 10 branches in all; when none is free, use one of the other two instead of deleting a restore point (`RECOVERY.md`, "Restore points and the branch limit").
2. **Preflight** (read-only), in `apps/api`:
   ```bash
   (
     set +x
     printf 'Direct URL (hidden): '; IFS= read -rs DATABASE_DIRECT_URL; echo
     case "$DATABASE_DIRECT_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
     export DATABASE_DIRECT_URL
     python -m screed_api.release preflight
     echo "exit $?"
   )
   ```
   - Exit 0, state `ok` (or `ahead`): nothing to apply.
   - Exit 2, state `pending` or `not_migrated`: migrations will be applied.
   - Exit 1: the database is unreachable or its revision is unknown. **Stop.** Output shows only the error type, never the URL.
3. **Migrate:** the same block with `python -m screed_api.release migrate --restore-point NAME` instead of `preflight`. It refuses without a restore point name, and refuses `ahead` (the database is newer than this code) or `unknown`. It prints the state before and after, and fails unless the state after is `ok`.
4. **Confirm** that `GET /health/ready` shows `checks.migrations: ok` after the API deploy.

**If a migration fails:** the transaction rolls back, so the database stays at
the previous revision. The previous release still works. Do not deploy the new
code. Read the error, fix the migration in a new commit (never edit an applied
migration), and rerun. `RECOVERY.md` section 2 has the full procedure. A
downgrade or a restore from the restore point is destructive and needs owner
approval (🔒).

**Worker and schema compatibility:** a worker started on code newer than the
schema exits with code 3 (`schema_not_ready`) instead of running against it.
Migrate first, then start the worker.

## 5. Worker deployment procedure

The worker (`screed-worker run`, or one pass with `screed-worker once`) runs
ingestion, job lifecycle, match refresh, alert generation and delivery, and
retention pruning. **The free Render plan cannot run it.** This is an owner
decision (🔒) between the options in `DEPLOYMENT.md` "Worker options":

| Option | Cost | Reliability |
|---|---|---|
| A. Render background worker, `screed-worker run` | Paid instance | Continuous. Required before alerts are promised to users. |
| B. Render cron job, `screed-worker once` every 5–15 min | Paid, per run | Alerts delayed by up to one interval. |
| C. GitHub Actions schedule, `screed-worker once` | Free (public repository) | Schedules can be delayed or skipped; the production database URL and, later, the bot token become Actions secrets. Not implemented. |
| D. No worker until a live source is approved | Free | No ingestion, alerts or pruning. Matches today's state: no source is approved. |

**Recommended now: D.** No live source is approved, so the worker has nothing
to ingest, and no user can have alerts for real jobs. Move to A before
launching alerts.

When a worker is deployed:
1. Migrate first (section 4). A worker on a pending schema exits with code 3 and must be restarted after the migration.
2. Use the same environment as the API (database URL, Telegram variables; `APPROVED_SOURCES` comes from the same commit), with `ENVIRONMENT=production`.
3. Start it. Within a minute, `GET /v1/admin/health` should drop the `worker_not_running` reason.
4. SIGTERM stops it gracefully: the current task finishes or its lease is released. A hard kill delays the task it held by up to `WORKER_LEASE_SECONDS`.

## 6. Telegram setup and verification

Only when the owner launches Telegram (🔒). Nothing here has been done; the bot
logic is tested only against a mocked Bot API.

1. Create the bot with BotFather (🔒, owner's Telegram account). Record the token in a password manager.
2. Set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME`, `TELEGRAM_WEBHOOK_SECRET` (32+ random characters) and `PUBLIC_WEB_URL` on the API (and the worker). Redeploy. A token alone sends no alert: the worker also needs `SCREED_ALERTS_ENABLED=true` (step 7).
3. Verify the token without exposing it: `screed-telegram me`. The output redacts the token.
4. Register the webhook (🔒, makes the API receive real updates): `screed-telegram set-webhook https://<api>/v1/telegram/webhook`. Confirm with `screed-telegram webhook-info`: correct URL, no recent error.
5. Set the Mini App URL in BotFather (🔒) to `https://<site>/miniapp`. Set the menu button to the same URL.
6. **Verify with a real client** (never done so far): open the bot, `/start`, link an account from the website, open the Mini App from the menu button, sign in, confirm the theme and the Back button.
7. **Real notifications** (🔒): sending alerts needs a worker (section 5) with `SCREED_ALERTS_ENABLED=true` and at least one approved live source. An alert is marked sent only after Telegram confirms delivery.

To stop Telegram: `screed-telegram delete-webhook`, then remove the token.

## 7. DNS and HTTPS checks

For each public host (API and website, `*.onrender.com` or a custom domain):
- `dig +short <host>` resolves (custom domain: the CNAME points at Render).
- `curl -sSI https://<host>/` succeeds with a valid certificate. `curl -sSI http://<host>/` redirects to https.
- The website sends `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy` and `frame-ancestors` in its CSP. `release verify` checks these.
- `APP_BASE_URL`, `NEXT_PUBLIC_SITE_URL`, `SCREED_API_URL` and `PUBLIC_WEB_URL` use the final https hosts. Changing a host later means changing these and, for Telegram, re-registering the webhook and the Mini App URL.

## 8. Smoke-test procedure

**A. Automated, read-only:**

```bash
cd apps/api
python -m screed_api.release verify --api https://screed-api.vercel.app \
  --web https://screed-flux-build.vercel.app --expect-commit COMMIT_SHA
```

Add `--expect-admin-ui` if the operator console is switched on.

It waits up to 120 s for a cold start, then checks:
- both use https;
- API liveness, the deployed commit, request IDs and no `Server` header;
- readiness with migrations `ok`, and capabilities;
- the admin API refuses requests without a token;
- the webhook refuses requests without a secret;
- website liveness and the home page;
- security headers, including HSTS;
- `robots.txt` hides `/admin` and `/api/`;
- the website reaches the API, and its proxy blocks admin paths;
- the operator console is on or off as expected;
- private pages redirect to sign-in and are not cached.

It prints one JSON line with every check and exits non-zero if any fails. It
creates no data.

Then, still in `apps/api`:
```bash
(
  set +x
  printf 'Admin token (hidden): '; IFS= read -rs SCREED_ADMIN_TOKEN; echo
  if [ "${#SCREED_ADMIN_TOKEN}" -lt 32 ]; then echo 'Too short, nothing was sent'; exit 1; fi
  export SCREED_ADMIN_TOKEN
  python -m screed_api.release monitor --api https://screed-api.vercel.app
)
```
It reports `ok`, `degraded` or `failing` with reason codes. While no worker
runs it will say `failing` / `worker_not_running` (option D).

**B. Manual, in a browser (writes a throwaway account):**
1. Register an account, sign in, set a preference, save a job if any are listed, export the data, delete the account.
2. Check that the session cookie is `Secure` and `HttpOnly`.
3. Repeated wrong passwords get `429` from one network but not from another (verifies the client-address relay through Render's proxies).
4. Open `/jobs`. With no approved source **the catalogue is empty**, which is correct. Never load fixture or synthetic jobs into production to fill it.

If any check fails, roll back (section 9).

## 9. Rollback and recovery

| Situation | Action |
|---|---|
| Deploy workflow failed **before** migration | No production change was made. Fix and rerun. |
| Failed **during** migration | The transaction rolled back; the database is at the previous revision. The old release keeps running. See section 4. |
| New release is bad, schema already migrated | Run the deploy workflow with the **previous** commit (it reports `ahead` at preflight and skips migration), or promote the previous deployment in Vercel: **website first, then API**. Never promote one from before a credential rotation: it brings the old values back. The workflow rolls the API back first, so for the few minutes before the website follows, account deletion is refused with an error (nothing is deleted; D-084). Additive migrations keep the old code working, **except for the career release (0017 to 0020) once people use it**: then fix forward ([RELEASE_PLAN.md](RELEASE_PLAN.md)). |
| Data damaged | Restore from the restore point (🔒, destructive). `RECOVERY.md` section 1. |
| Bad environment variable | Revert it in the Vercel project, redeploy that service, `release verify`. |
| A source misbehaves | Kill switch: `POST /v1/admin/sources/{key}/status`. `RECOVERY.md` section 6. |
| Credential leaked | Rotate it. `RECOVERY.md` section 7. |

Nothing is rolled back automatically. The deploy workflow's summary states the
next step on failure.

### Website-only release and rollback

When the API and the schema are unchanged, run *Deploy website to production
(manual)* from `main` with the SHA and `deploy production website`, and approve
it. It uses the same CI gate and the same `production` approval, has no database
credential, and stops unless the running API was built from the same API source
as the commit. It then deploys the website, waits for `/healthz` to report the
commit, and checks that the API is still the release it was.

To roll the website back, in order of speed:

1. **Vercel:** project `screed` → *Instant Rollback* → the previous production
   deployment. **Never one from before a credential rotation:** it brings the old
   values back; use 2. On the Hobby plan only the immediately previous one is offered.
   Nothing is rebuilt. Vercel then stops giving new production deployments the
   public address, so **undo the rollback before the next deploy**; otherwise
   the workflow waits 15 minutes for the new commit and fails.
2. **GitHub:** run the same workflow with the previous commit.

The API, the database and the worker stay as they are. Confirm with `/healthz`
that the previous commit is served.

## 10. Security checklist

Before launch, confirm each item. ✅ means tested in CI; 🔍 means it must be
checked on the deployment.
- ✅ Production guard refuses unsafe settings (debug, fixture sources, short secrets, http URLs, missing webhook secret with a bot token).
- ✅ No secret in the repository; secrets only in Render and GitHub environment settings. 🔍 Confirm Render's "secret files" and logs contain no values.
- ✅ Session cookies `HttpOnly`, `SameSite`; `Secure` in production. 🔍 Confirm `Secure` over https.
- ✅ CSRF: origin check plus custom header on every mutation.
- ✅ Admin API behind a 32+ character token; unreachable through the website proxy; 404 when unconfigured.
- ✅ Telegram webhook requires the secret header; Mini App init data is HMAC-validated with a maximum age.
- ✅ Cross-user isolation: another user's saved jobs, preferences, alerts and export are refused (PostgreSQL and real integration tests).
- ✅ Logs redact tokens, passwords and URL credentials; the CI smoke test greps logs for tokens.
- ✅ Dependencies pinned (`apps/api/requirements.lock`, `apps/web/package-lock.json`) and audited in every CI run (`pip-audit --strict`, `npm audit`). Workflows with production secrets install by file hash, and every Action is pinned to a commit (D-100).
- ✅ `APPROVED_SOURCES` empty; live connectors cannot run without approval. The monitor flags an enabled unapproved source and any unapproved run.
- 🔍 HSTS and certificate on the real domain (`release verify`).
- 🔍 Client-address relay and Render's `X-Forwarded-For` chain (section 8 B3).
- 🔍 Admin token stored only in a password manager and the two settings that need it.
- Owner: privacy notice and terms are drafts (🔒 legal review before public launch).

## 11. Post-launch monitoring

Free and built in. No paid monitoring service.

| Detects | How | Signal |
|---|---|---|
| API down | Monitor workflow: `/health/live` with a 120 s cold-start allowance | `api_unreachable`, run fails |
| Elevated server errors | Admin health: 5xx responses in the last 15 min ≥ `OPS_API_ERROR_THRESHOLD` (per API process) | `api_server_errors` (degraded) |
| Database connection failure | Readiness and the monitor | `/health/ready` returns 503; the monitor reports `database_unavailable` (failing) |
| Migration mismatch | Admin health, readiness, `release preflight` | `migrations_pending`, `migrations_not_migrated`, `migrations_ahead`, `migrations_unknown` (failing) |
| Worker down | Admin health: no finished batch within 12 h (scheduled), or no heartbeat for 10 min (continuous) | `worker_runs_missing`, `worker_not_running` (failing) |
| Telegram webhook missing, moved or failing | Monitor, through the API: `getWebhookInfo` | `telegram_webhook_*` |
| The monitor or the backup itself stopped | Heartbeat service | Its own e-mail or Telegram message |
| Stuck or repeatedly failing tasks | Admin health | `tasks_overdue`, `task_leases_expired`, `tasks_failing` (degraded) |
| Ingestion failures | Admin health | `no_live_source`, `source_blocked`, `source_waiting`, `source_import_failed` the first time; `sources_failing` after 3 in a row (degraded) |
| Notification backlog | Admin health | `notification_backlog`, `notification_leases_expired`, and `reminder_backlog`, `reminder_leases_expired`, `reminders_failed_24h`, `reminders_delivery_unknown_24h` (degraded) |
| Alerts not delivered | Admin health, worker exit code 6 | `alerts_misconfigured`, `alerts_switched_off`, `alerts_rejected`, `alerts_delayed`, `alerts_unconfirmed` (degraded) |
| Source authorization violation | Admin health | `source_enabled_without_approval`, `unapproved_source_ran`, `fixture_source_ran_in_production` (all failing) |
| Abnormal database growth | Admin health: database size > `OPS_DATABASE_SIZE_WARN_MB` | `database_size_high` (degraded) |

The **Production monitor** workflow runs `release monitor --fail-on-degraded`
hourly once `SCREED_MONITOR_ENABLED=true`. A failed run emails the repository's
watchers (GitHub's notification settings). Its output holds only the status and
reason codes. The runbook for each reason is in `OPERATIONS.md` "Alert
runbooks". Hourly checks wake sleeping services; that is the cost of measuring
availability on the free plan.

Limits:
- The error count is per API process and resets on restart. A free service that sleeps loses its counts.
- GitHub may delay scheduled runs.
- Alerts go to the owner's Telegram chat; the heartbeat service and GitHub's e-mail are the second channel.

## 12. Owner approval gates

Nothing below has been approved. Each needs the owner's explicit decision.

| # | Decision | Blocks |
|---|---|---|
| G1 | Merge PRs #2–#13 into `main` | Every deploy (the deploy gate requires `main`) |
| G2 | Create the Neon project and Render services (accounts, region, free vs paid) | Deployment |
| G3 | Domain name (or accept `*.onrender.com`) | Final URLs, Telegram Mini App |
| G4 | Run the first production deploy and migration | Launch |
| G5 | Worker hosting option A/B/C/D (section 5) | Ingestion, alerts, retention pruning |
| G6 | Which live sources to approve (`APPROVED_SOURCES`), after due diligence and permissions (Adzuna licence, Jobicy permission) | Any real job in the catalogue |
| G7 | Telegram bot creation, webhook registration, Mini App URL | Telegram launch |
| G8 | Email provider and sender domain | Password reset and verification by email |
| G9 | Backup schedule, storage location and retention; Neon history window | Recovery beyond 6 h |
| G10 | Privacy notice, terms, controller identity, retention commitments (legal review) | Public launch |
| G11 | Enable the monitor and who receives its alerts | Post-launch monitoring |
| G12 | Operator console on or off; shared admin token vs per-operator accounts (D-060) | Operator access |
| G13 | Commercial policy: pricing, ads, partnerships, Nigeria-first vs remote-first | Business launch |
| G14 | Any paid upgrade (Render instance, Neon plan) | Reliability beyond the free plan |

## 13. Release acceptance evidence

The 13-step release journey, with the automated tests that cover it. All run
in CI on every commit, against PostgreSQL 16 with synthetic data and mocked
external services. "Real integration" means the real Next.js website, the real
FastAPI API and a real PostgreSQL database (`apps/web/tests/integration`).

| # | Journey step | Covered by |
|---|---|---|
| 1 | User opens the website | Real integration `release.spec.ts` "post-deploy verification…" (`release verify` against the running web and API); mock e2e `apps/web/tests/e2e` |
| 2 | Registers and authenticates | Real integration `app.spec.ts` "registration, sign in, sign out…"; `tests/test_accounts_postgres.py` |
| 3 | Configures preferences | `app.spec.ts` "preferences drive real recommendations…"; `tests/test_matching_postgres.py` |
| 4 | Ingestion produces valid listings | `tests/test_ingestion_postgres.py`; `release.spec.ts` "re-ingestion is idempotent…" (real ingestion CLI) |
| 5 | Duplicates handled correctly | `release.spec.ts`: same URL and company merge into one job; same URL with a different company, and same title with a different URL, stay separate. `tests/test_intelligence_unit.py` |
| 6 | Search and filtering | `app.spec.ts` "search lists real API results, filters, paginates…"; `tests/test_search_api_postgres.py` |
| 7 | Matching returns relevant jobs | `app.spec.ts` "preferences drive real recommendations…"; `tests/test_matching_postgres.py` |
| 8 | Saves and revisits jobs | `app.spec.ts` "…jobs can be saved and unsaved" |
| 9 | Notification preferences respected | `app.spec.ts` "alert settings, Telegram linking, and no alerts for synthetic listings"; `tests/test_notifications_postgres.py` (paused users, thresholds, cooldowns) |
| 10 | Telegram in a mocked environment | `app.spec.ts` (link through the real webhook endpoint, local Bot API stand-in); `tests/test_notifications_postgres.py`, `tests/test_miniapp_auth_postgres.py` |
| 11 | Admin inspects sources, coverage, runs | `admin.spec.ts`; `tests/test_source_coverage_postgres.py`; `release.spec.ts` "monitoring reports a missing worker…" |
| 12 | Worker restarts and database interruptions | `release.spec.ts` "a worker pass after a restart…"; `tests/test_worker_resilience_postgres.py` (SIGKILL, database outage, overlapping passes, poison task); `tests/test_migration_resilience_postgres.py`; CI recovery job |
| 13 | Account export and deletion | `app.spec.ts` "account export contains the account's data; deletion needs the password" |
| — | Security boundaries, cross-user isolation | `app.spec.ts` "expired sessions and other users' data are refused"; `admin.spec.ts` "…admin diagnostics behind the admin token"; `tests/test_accounts_postgres.py`; `tests/test_production_readiness_unit.py` |
| — | Release tooling | `tests/test_release_unit.py` (verify catches each regression; monitor exit codes; no token in output); `tests/test_release_postgres.py` (migration gate, restore point, unreachable database, authorization violations, growth and error alerts); `release.spec.ts` |
| — | Deployment configuration | `tests/test_deploy_config_unit.py` (Blueprint, lock file, `/healthz`, deploy and monitor workflows) |

**What this evidence does not show:** behaviour on Neon, on Render, behind a
real domain, with a real Telegram client or bot, with real email, or with any
real job source. None of those has been exercised.

## Readiness assessment

Categories: **Ready** (implemented and verified in CI; needs nothing but a
deploy) · **Ready after owner configuration** (prepared; needs an account,
secret or approval) · **Blocked** (needs an outside party or an unmade owner
decision that changes scope) · **Not verified** (cannot be known until it runs
on real infrastructure).

### Technical readiness

| Requirement | Status |
|---|---|
| API, database schema and migrations 0001–0008 | Ready |
| Accounts, sessions, CSRF, cross-user isolation | Ready |
| Search, filters, matching, saved jobs, export, deletion | Ready |
| Deduplication and ingestion pipeline (fixture-proven) | Ready |
| Website and Mini App (browser) | Ready |
| Operator console | Ready after owner configuration (off by default) |
| Pinned and audited dependencies | Ready |
| Gated deploy workflow, migration gate, post-deploy verification | Ready after owner configuration |
| Monitoring and alert runbooks | Ready after owner configuration |
| Backup and restore tooling | Ready (tested on PostgreSQL 16); not set up, never run on Neon |
| Neon and Render infrastructure | Ready after owner configuration |
| Background worker in production | Blocked (owner decision G5; not possible on the free plan) |
| Render cold starts, proxy chain, HSTS, `Secure` cookies on the real domain | Not verified |
| Telegram bot, webhook, Mini App in a real client | Ready after owner configuration; Not verified |
| Email delivery | Blocked (no provider chosen, G8) |

### Source-authorization readiness

| Requirement | Status |
|---|---|
| Any real job in the catalogue | Blocked: no source approved (G6). Adzuna needs a commercial licence; Jobicy needs written permission. |
| Market coverage | Not verified (not measurable without a live source) |

### Commercial and legal readiness

| Requirement | Status |
|---|---|
| Privacy notice and terms | Blocked (drafts; legal review G10) |
| Commercial policy | Blocked (owner, G13) |

**Assessment.** The release candidate is technically ready to deploy for a
**private or soft launch on the free plan**, after the owner configures the
accounts and secrets. That launch would have an empty catalogue, no worker, no
email and no Telegram. It is **not ready for a public launch.** The blockers are:
no approved job source, so there are no real jobs; no worker hosting; draft
legal pages; and no verification on real infrastructure.

# Deployment: Render + Neon (prepared, not applied)

Status: **prepared, not deployed.** Nothing in this document has been carried
out. No Render service, Neon project, domain, webhook or secret exists for
SCREED. Applying any of it needs the owner's explicit authorization. It creates
resources on the owner's accounts and may incur cost.

The Blueprint is [`render.yaml`](../render.yaml).
`apps/api/tests/test_deploy_config_unit.py` validates it in CI. The tests check that:
- no secret values are committed;
- only free web services are declared;
- every variable is one the code reads and `.env.example` documents;
- the declared production values pass the API's own startup guard.

## Topology (lowest viable cost)

| Component | Where | Plan in the Blueprint | Notes |
|---|---|---|---|
| API (`screed-api`) | Render web service, Python | Free | `uvicorn screed_api.main:app` |
| Website + Mini App (`screed-web`) | Render web service, Node | Free | `next start` on the production build |
| Background worker | **Not in the Blueprint** | — | Render background workers are paid. See [Worker options](#worker-options): an owner decision. |
| PostgreSQL | Neon (external) | Neon free plan (owner's account) | Pooled URL for runtime, direct URL for migrations |
| Email | None | — | `EMAIL_BACKEND=none`. The product says email is unavailable (D-048). |
| Telegram | Not activated | — | Token, webhook and Mini App URL are owner actions (see below) |

No Redis, queue, workflow platform or other paid service is required (D-047).

## Free-tier limitations (verify before relying on them)

These describe the providers' published free plans as understood when this was written.
Pricing and limits change, so confirm them on Render's and Neon's pricing pages before launch.

**Render free web services**
- They **spin down after about 15 minutes without inbound traffic**. The first request afterwards waits for a cold start, which can take up to about a minute.
  - Telegram webhook calls during a cold start may time out; Telegram retries them, and duplicates are dropped by `update_id` dedupe.
- They have a monthly cap on free instance hours, shared across the workspace. Two always-on services would exceed it, so free services must be allowed to sleep.
- They **cannot receive private-network traffic**. The website therefore calls the API's public `https://` URL.
  - This puts a second proxy between the web server and the API, which the client-IP relay handles (D-051).
- **Pre-deploy commands** are a paid feature. Migrations are run as a separate step instead (below).
- **No background workers and no cron jobs** on the free plan.
- Outbound SMTP may be restricted on free instances. Check this before choosing an SMTP email provider; an HTTPS API provider would not be affected.
- No persistent disk. SCREED keeps no state on disk; `EMAIL_BACKEND=file` is refused in production.

**Neon free plan**
- Compute **scales to zero after a few minutes idle**; the first query after that pays a short resume delay.
  - For this reason Render's health check uses `/health/live`, which does not touch the database. Anything polling `/health/ready` more often than the suspend interval keeps the compute awake and spends compute hours.
- Storage and monthly compute are limited per project.
- History, which is used for point-in-time restore and branching, is kept for 6 hours on the free plan (capped at 1 GB; audited in Batch 8, `docs/RECOVERY.md`). A mistake found later can only be repaired from a dump or a manual snapshot.

**Compatible alternatives if a limit is hit.** None of these has been adopted; each is an owner decision.
- Render paid instances (always on, private network, pre-deploy command, background worker).
- A Neon paid plan (longer history, more compute).
- Any host that runs a Python ASGI app and a Node server against PostgreSQL.

The code has no Render-specific dependency.

## Environment contract

Secrets are set only in Render's environment settings: `sync: false` asks for them when the Blueprint is applied, or `generateValue` creates them. Never commit them. Generate random values with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### API (`screed-api`)
| Variable | Value | Secret |
|---|---|---|
| `ENVIRONMENT` | `production` (turns on the startup guard, D-049) | no |
| `DATABASE_URL` | Neon **pooled** URL, `postgresql+psycopg://…?sslmode=require` | **yes** |
| `APP_BASE_URL` | Public `https://` website origin (used in account links) | no |
| `CORS_ALLOWED_ORIGINS` | `[]`: the browser never calls the API directly (BFF) | no |
| `API_TRUST_PROXY_HEADERS` | `true` (Render's proxy is in front) | no |
| `API_CLIENT_IP_RELAY_SECRET` | Same value as the web's `SCREED_CLIENT_IP_RELAY_SECRET` | **yes** |
| `RATE_LIMIT_BACKEND` | `postgres` | no |
| `RATE_LIMIT_HASH_SECRET` | 32+ random characters (`generateValue`) | **yes** |
| `ADMIN_API_TOKEN` | 32+ random characters; operators only | **yes** |
| `EMAIL_BACKEND` | `none` until a provider is chosen (owner decision) | no |
| `LOG_FORMAT` | `json` | no |
| `INGESTION_ALLOW_FIXTURE_SOURCES`, `WORKER_SCHEDULE_FIXTURE_SOURCES` | `false` | no |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `TELEGRAM_BOT_USERNAME`, `PUBLIC_WEB_URL` | Not set until the owner activates the bot | token and secret: **yes** |

With `ENVIRONMENT=production` the API, worker and ingestion CLI **refuse to start** if:
- any of these is unsafe or missing;
- the rate-limit backend is `memory`;
- email is `file`/`memory`;
- fixture sources are allowed;
- logs are not JSON.

The error names only the variables, never their values.

### Website (`screed-web`)
| Variable | Value | Secret |
|---|---|---|
| `NEXT_PUBLIC_SITE_URL` | Public `https://` website origin (same as `APP_BASE_URL`) | no |
| `SCREED_API_URL` | The API's public `https://` URL (free plan; private address only on paid plans) | no |
| `SCREED_CLIENT_IP_RELAY_SECRET` | Same value as the API's `API_CLIENT_IP_RELAY_SECRET` | **yes** |
| `SCREED_COOKIE_SECURE` | `true` | no |
| `SCREED_TRUST_PROXY_HEADERS` | `true` (Render's proxy is in front) | no |
| `SCREED_PASSWORD_MIN_LENGTH` | Same as the API's `AUTH_PASSWORD_MIN_LENGTH` | no |

In production the web server refuses to start without `SCREED_API_URL` or with:
- a non-https site URL;
- `SCREED_COOKIE_SECURE=false`;
- a short relay secret.

The check is in `src/instrumentation.ts`. Never set `SCREED_LOCAL_TEST_MODE` in a deployment.

### Worker
The worker needs the API's database and Telegram variables. It needs no web or CORS settings.
It refuses unsafe production configuration in the same way as the API.

## Internal communication
- The browser talks only to the website. The website's server (BFF) calls the API with the session token taken from an HttpOnly cookie.
  - The admin and Telegram webhook paths are not reachable through the BFF proxy (tested).
- On the free plan the website calls the API over its public URL. The website's server forwards the visitor's address in `X-Screed-Client-IP` together with `X-Screed-Relay-Secret`, and the API trusts that address only when the secret matches (D-051).
  - Without the relay, every visitor would share one rate-limit budget.
  - The exact `X-Forwarded-For` chain on Render must be **verified on a staging deploy** before launch (see `docs/LAUNCH_READINESS.md`).
- The worker never calls the API over HTTP; it shares the database.

## Migration procedure
Run migrations as a separate, reviewed step before deploying code that needs them.

1. Take a restore point: create a Neon branch (or snapshot) of the production branch, named after the commit. For an off-platform copy, run `python -m screed_api.recovery backup FILE` over the direct URL (`docs/RECOVERY.md`).
2. From a trusted machine with the repository at the commit to deploy, run:
   ```bash
   cd apps/api
   export DATABASE_URL='<pooled url>' DATABASE_DIRECT_URL='<direct url>'   # never commit these
   alembic current          # expect the previous head
   alembic upgrade head
   alembic current          # expect the new head (0008_shared_rate_limits)
   ```
3. Deploy the services (below), then check `GET /health/ready` on the API. The `migrations` field must be `ok`.

Migrations are additive (`docs/DATABASE.md`), so the previous release keeps working against the new schema.
The upgrade runs in one transaction under an advisory lock. If it fails or the process dies, the database stays at the previous revision and the command can simply be rerun. A worker started before the migration exits with code 3 until it is applied (`docs/RECOVERY.md` section 2).
A downgrade is a destructive operation and needs owner approval.

## Deploy procedure (when authorized)
1. Neon: create the project and the production branch. Record the pooled and direct URLs in a password manager, not in the repository.
2. Render: apply the Blueprint from the repository and enter the `sync: false` values when prompted. `autoDeploy` is off, so deploys happen only when triggered.
3. Run the migration procedure above.
4. Deploy `screed-api`, then `screed-web`.
5. Run the smoke tests below. If any fails, roll back.

## Worker options
The worker runs ingestion, lifecycle, match refresh, alert generation and delivery, and pruning. Without it, the catalogue does not refresh and no alerts are delivered.

These are the options; none has been chosen. The choice is an owner decision.

| Option | Cost | Trade-offs |
|---|---|---|
| A. Render background worker running `screed-worker run` | Paid instance | Simplest and most reliable. Recommended once alerts are offered. |
| B. Render cron job running `screed-worker once` every 5–15 minutes | Paid; billed per run | Alerts are delayed by up to one interval. |
| C. GitHub Actions scheduled workflow running `screed-worker once` | Free minutes for a public repository | The production `DATABASE_URL` (and later the bot token) would be stored as Actions secrets. Schedules may be delayed or skipped under load. Not implemented. |
| D. Run nothing until launch | Free | No ingestion or alerts. Acceptable only while no live source is approved, which is the case today. |

`screed-worker once` is already CI-tested: it syncs schedules, runs everything due, then exits; a second pass finds nothing due. Worker leases make overlapping runs safe.

## Health checks
| Endpoint | Purpose | Database | Used by |
|---|---|---|---|
| `GET /health/live` | Process is up | No | Render's health check (continuous) |
| `GET /health/ready` | Database reachable and schema at the expected migration head; 503 otherwise | Yes | Post-deploy smoke test; an uptime monitor at a low frequency |
| `GET /v1/admin/health` (admin token) | Operational state: worker heartbeat, overdue/failing tasks, source failures, notification backlog and failures, email mode, database and migrations, count of configuration problems | Yes | Operators |

All three return no secrets and no personal data. Requests carry an `X-Request-ID`, which is echoed back and included in every log line.

## Smoke tests after a deploy (production verification)
These have **never been run**, because nothing is deployed. Each is a real check against production, and none can be replaced by a CI result.

1. `curl -fsS https://<api>/health/live` and `curl -fsS https://<api>/health/ready`: `status` is `ready`, `checks.migrations` is `ok`.
2. `curl -fsS https://<api>/v1/capabilities`: `email_delivery` is `unavailable` until a provider is set.
3. `curl -s -o /dev/null -w '%{http_code}' https://<api>/v1/admin/overview` returns `401` without a token.
4. Website: open the home page and `/jobs`, register a throwaway account, sign in, save a job, export the data, delete the account.
5. Confirm the session cookie is `Secure` and `HttpOnly`, and that the response has `Strict-Transport-Security`.
6. `GET /v1/admin/health` with the admin token: check its status and reasons, and that the log lines carry request IDs and no secrets.
7. Rate limits: repeated failed logins from one browser get `429`, while another network is unaffected. This verifies the relay and the `X-Forwarded-For` chain.

## Rollback
- **Code:** redeploy the previous commit from Render's deploy history. The schema stays compatible because migrations are additive.
- **Configuration:** revert the environment variable and redeploy.
- **Data:** restore from the Neon branch or snapshot taken before the migration. This is destructive: it needs owner approval and a record of what will be lost. The procedures are in `docs/RECOVERY.md`.
- **Sources:** each source has a kill switch, `POST /v1/admin/sources/{source_key}/status` (Batch 6).

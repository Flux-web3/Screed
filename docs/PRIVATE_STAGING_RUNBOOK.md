# Private staging runbook (R2 plan, R3/R4 execution)

> **Hosting update (2026-12-22, D-066):** Render has been replaced by Vercel and
> `render.yaml` removed. Render-specific steps below are historical; the current
> procedure is `PRODUCTION_LAUNCH.md` sections 1–3.

Status: **plan only. Nothing in this runbook has been executed.** Each step marked 🔒 needs
the owner's explicit authorization at the time it is run. Provider facts and gaps (G-1…G-7)
are in `INFRASTRUCTURE_READINESS.md`; variable names in `PRODUCTION_LAUNCH.md` §2; deploy
mechanics in `DEPLOYMENT.md`; recovery in `RECOVERY.md`.

## Scope and shape

**Recommended shape: one private, production-configured environment**, deployed through the
gated `deploy.yml`, plus a Neon **branch** for rehearsing migrations and restores.

Why not a separate always-available staging stack: Render's 750 free hours are shared by the
whole workspace, `deploy.yml` targets only the `production` GitHub environment, and a second
stack doubles secrets to manage. The private environment _is_ the staging stage: no live
sources, no worker, no email, no billing, URL not published. Telegram is off for steps 1–12 and
switched on in step 13; see "Telegram and the website gate" below. A separate staging
stack (second Neon project + second pair of Render services, deployed manually per
`PRODUCTION_LAUNCH.md` §3 "without GitHub Actions") remains possible at $0 if the owner prefers.

**Expected result of the whole runbook:** the API and website serve the deployed commit over
HTTPS against an empty, migrated Neon database; registration, login, saved jobs, account export
and deletion work; a backup has been restored and verified; monitoring runs hourly. The
catalogue is **empty by design** and must be described as such.

**Telegram and the website gate (reconciled with PR #18, merged `9c780a2`).** The website
requires a linked Telegram account for every product page (dashboard, saved jobs, saved
searches, preferences, notifications). Until step 13 configures the bot, signed-in users see
"Telegram is temporarily unavailable" and can only reach account management (export, delete,
sign out). That is the correct state for steps 1–12, not a failure. Linking itself is
synchronous in the API (webhook → link), so it does **not** need the worker. Alert _delivery_
needs the worker and live (non-synthetic) jobs, so it cannot be demonstrated until a source is
approved.

**Total cost: $0** (Neon Free, Render Hobby workspace with free instances, GitHub Actions on a
public repository). Paid items appear only as alternatives and are labelled.

## Ordered checklist

Checked against `main` at `9c780a2` (PR #18) on 2026-12-20. Legend: **A** your explicit approval
at the time · **C** your credentials or account · **$** could become paid (none does if no payment
method is added). Provider facts last checked on 2026-12-20; recheck them at creation time.

| #   | Action                                                                                                           | Who / gate         | Paid?                     |
| --- | ---------------------------------------------------------------------------------------------------------------- | ------------------ | ------------------------- |
| 1   | Neon and Render accounts; connect Render to GitHub (`Flux-web3/Screed` only); **no payment method**              | You · C            | No                        |
| 2   | Neon project `screed-production`, PG 16, `aws-eu-central-1`; role `screed_app` + `db.roles grants` SQL           | A · C              | No (Free: 100 CU-h, 1 GB) |
| 3   | Generate secrets locally (relay, admin token); store in a password manager                                       | You                | No                        |
| 4   | Render Blueprint from `render.yaml` (2 free web services, Frankfurt, auto-deploy off); enter `sync:false` values | A · C              | No (750 h/workspace)      |
| 5   | GitHub environments `production` (reviewer: you) and `production-monitor` with secrets/variables (step 4 table)  | A · C              | No                        |
| 6   | `release check-config` locally; redeploy API; `/health/ready` shows DB ok, migrations pending                    | Me + you           | No                        |
| 7   | Neon restore branch, then the **Deploy to production** workflow (migrates 0001→0009, deploys, verifies)          | A                  | No                        |
| 8   | Checks 9–10: admin health, HTTPS, register/login, Telegram gate shown, export and delete                         | Me + you           | No                        |
| 9   | Backup → encrypted store → restore to scratch branch → verify                                                    | A · C              | No                        |
| 10  | Enable hourly monitor (`SCREED_MONITOR_ENABLED=true`)                                                            | A                  | No                        |
| 11  | Telegram: BotFather bot, secrets in Render, webhook, menu, Mini App domain, link test (step 13)                  | A · C              | No                        |
| —   | Not in this plan: worker (needs a paid Render worker or the documented free alternative), sources, email         | Separate decisions | Worker may be paid        |

Exact values the services need (all already declared in `render.yaml` or the step 4 table):

- **API start:** `uvicorn screed_api.main:app --host 0.0.0.0 --port $PORT --no-server-header`. Health check: `/health/live` (polled), `/health/ready` (after each deploy). Build: `pip install -r requirements.lock && pip install --no-deps . && pip check`. Python 3.12.8.
- **Web start:** `npx next start -p $PORT`. Health check: `/healthz`. Build: `npm ci && npm run build`. Node 22.
- **Database:** pooled URL as `screed_app` → `DATABASE_URL` (Render). Direct URL as `neondb_owner` → `DATABASE_DIRECT_URL` (GitHub `production` only). Migration head is `0009_saved_searches_job_reports`.
- **Fixed by `render.yaml`:** `ENVIRONMENT=production`, `EMAIL_BACKEND=none`, `AUTH_REQUIRE_VERIFIED_EMAIL=false`, `RATE_LIMIT_BACKEND=postgres`, fixture sources off, `LOG_FORMAT=json`, `SCREED_COOKIE_SECURE=true`.
- `AUTH_REGISTER_LIMIT_PER_HOUR` defaults to 5 per IP; production refuses 0. Registration stays open.

Free-plan constraints to expect:

- **Render Free:** about 1 minute cold start after 15 minutes idle. 750 instance hours per month per workspace. No free background workers. Local disk is lost on spin-down. Region cannot be changed after creation.
- **Neon Free:** 100 CU-hours per project per month, 1 GB storage per project, 5 GB egress, compute suspends when idle. Exceeding a limit suspends or blocks writes; it is not billed.
- **Region:** both providers list Frankfurt. Neither page restricts the Free plan by region, so confirm the Free option is offered in the creation dialog.

## Steps

### 1. Provider account prerequisites 🔒

- **Owner action:** create or confirm a Neon account and a Render account (Hobby workspace); connect Render to GitHub with access to `Flux-web3/Screed` only. Do not add a payment method unless a paid item is approved (without one, exhausting free limits suspends services instead of billing).
- **Technical:** the region pair is decided (G-7): Render `frankfurt` (already set in `render.yaml`) and Neon `aws-eu-central-1`. Both are permanent; confirm the free plan is offered in each during creation.
- **Depends on:** nothing. **Expected:** both dashboards accessible. **Verify:** owner confirms; Render shows the repository.
- **Failure/rollback:** none needed; accounts can be closed. **Cost:** $0.

### 2. Neon database 🔒

- **Owner action:** create project `screed-production` (Postgres 16, region **AWS Europe (Frankfurt) `aws-eu-central-1`**). Keep the default database or create `screed`.
- **Least-privilege runtime role (G-4):** in _Roles_, create `screed_app` (Neon generates the password). Then run the output of `python -m screed_api.db.roles grants --app-role screed_app --owner-role neondb_owner` in the SQL editor, connected as `neondb_owner`. Default privileges cover the tables that migrations create later, so this runs once, before step 6.
- **Technical:** from _Connect_, copy two strings:
  - **pooled** (host contains `-pooler`), **as `screed_app`** → `DATABASE_URL` (Render API service);
  - **direct**, **as `neondb_owner`** → `DATABASE_DIRECT_URL` (GitHub `production` environment only, used for migrations and backups).

  Keep `sslmode=require&channel_binding=require`. Store both strings only in a password manager.

- **Depends on:** 1. **Expected:** project with branch `main`, compute that scales to zero after 5 min (fixed on Free).
- **Verify (trusted machine):** the *preflight* block of `PRODUCTION_LAUNCH.md` section 4, step 2 → exit 2, state `not_migrated`. This is read-only.
- **Failure/rollback:** delete the project (no data yet). **Cost:** $0 (100 CU-h, 1 GB, 5 GB egress per month).

### 3. Render services 🔒

- **Prerequisite:** the G-1 fix (`autoDeployTrigger: "off"`) must be on `main` before the Blueprint is applied, so new services do not deploy on every push.
- **Owner action:** _New → Blueprint_, select the repository and `render.yaml` on `main`. Render prompts for each `sync: false` value (step 4). Confirm two services, both _Free_, region as chosen.
- **Technical:** the Blueprint triggers an initial build. Because `DATABASE_URL` points at an unmigrated database, the API's `/health/live` still passes (no DB access) but `/health/ready` will report migrations pending until step 6. That is expected; do not use the site before step 6.
- **Depends on:** 1, 2, G-1. **Expected:** `screed-api` and `screed-web` exist with `onrender.com` URLs.
- **Verify:** Render dashboard shows both _Free_, auto-deploy off; `curl https://<api>/health/live` returns `{"status":"ok","commit":"<sha>"}`.
- **Failure/rollback:** delete the Blueprint instance and both services. **Cost:** $0 (counts against 750 h/month while awake).

### 4. Environment and secrets 🔒

Let the password manager generate every secret (48 letters and digits), never in chat or the repository. How to enter one in a command: [Entering a secret in a shell](RECOVERY.md#entering-a-secret-in-a-shell).

| Where                                                                  | Name                                                                                                                                                                 | Value                                 |
| ---------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------- |
| Render `screed-api`                                                    | `DATABASE_URL`                                                                                                                                                       | Neon pooled URL                       |
|                                                                        | `APP_BASE_URL`                                                                                                                                                       | `https://<web>.onrender.com`          |
|                                                                        | `API_CLIENT_IP_RELAY_SECRET`                                                                                                                                         | random ≥32 chars (shared with web)    |
|                                                                        | `ADMIN_API_TOKEN`                                                                                                                                                    | random ≥32 chars                      |
|                                                                        | `RATE_LIMIT_HASH_SECRET`                                                                                                                                             | generated by Render (`generateValue`) |
| Render `screed-web`                                                    | `NEXT_PUBLIC_SITE_URL`                                                                                                                                               | `https://<web>.onrender.com`          |
|                                                                        | `SCREED_API_URL`                                                                                                                                                     | `https://<api>.onrender.com`          |
|                                                                        | `SCREED_CLIENT_IP_RELAY_SECRET`                                                                                                                                      | same as the API relay secret          |
| GitHub env `production` (required reviewer: owner; branch `main` only) | secrets `DATABASE_DIRECT_URL`, `RENDER_DEPLOY_HOOK_API`, `RENDER_DEPLOY_HOOK_WEB`; variables `SCREED_API_URL`, `SCREED_WEB_URL`, `SCREED_ADMIN_UI_ENABLED` (`false`) |                                       |
| GitHub env `production-monitor` (no reviewers; branch `main` only)     | secret `SCREED_ADMIN_TOKEN` (= `ADMIN_API_TOKEN`); variable `SCREED_API_URL`                                                                                         |                                       |

Do not set until step 13: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `TELEGRAM_BOT_USERNAME`, `PUBLIC_WEB_URL`. Never set: `EMAIL_SMTP_*`, `ADZUNA_*`, `INGESTION_GREENHOUSE_BOARDS`, `INGESTION_LEVER_SITES`, `SCREED_MONITOR_ENABLED` (until step 12). `APPROVED_SOURCES` is a code constant and stays empty.

- **Verify:** the service starts. The API runs the same check as `release check-config` at start-up and refuses to start with unsafe settings; its log names them, never their values. Do not copy the production values to a local shell for this. Render's _Environment_ tab shows every key.
- **Failure/rollback:** correct the value and redeploy the service. Rotating a secret: `PRODUCTION_LAUNCH.md` §2. **Cost:** $0.

### 5. Database connectivity

- **Technical:** after step 4, redeploy `screed-api` from the dashboard once (manual, current `main`), then `curl https://<api>/health/ready`.
- **Expected:** database check `ok`, migrations check _pending/not migrated_ (non-200 is expected here).
- **Verify:** Render logs show JSON log lines and no connection errors. Neon _Monitoring_ shows a connection.
- **Failure:** `DATABASE_URL` wrong or not pooled → fix in Render; TLS errors → confirm `sslmode=require`. **Cost:** $0.

### 6. Migration execution and verification 🔒

- **Owner action:** in Neon, create branch `pre-deploy-<short-sha>` from `main` (restore point). Optionally take an encrypted dump (step 11 commands).
- **Technical:** run GitHub Actions **Deploy to production (manual)** with the full `main` SHA, the restore-point name and `deploy production`; approve in the `production` environment. The workflow checks CI on the SHA, runs preflight, applies `0001`→`0009` over the direct URL, deploys both services with `&ref=<sha>`, and runs `release verify`.
- **Expected:** preflight `not_migrated` → migrate → state `ok` at `0009_saved_searches_job_reports`.
- **Verify:** workflow log; the *preflight* block of `PRODUCTION_LAUNCH.md` section 4, step 2 → exit 0, state `ok`.
- **Failure/rollback:** a failed migration rolls back its transaction; the database stays at the previous revision. Fix forward in a new commit (`RECOVERY.md` §2). Destructive restore from the branch needs owner approval. **Cost:** $0.

### 7. API deployment (performed by step 6)

- **Expected:** `/health/live` returns the deployed SHA; `/health/ready` returns 200 with database and migrations `ok`.
- **Verify:** `python -m screed_api.release verify --api https://<api> --web https://<web> --expect-commit <sha>`.
- **Failure/rollback:** rerun the workflow with the previous SHA (schema is additive; preflight reports `ahead`, migration skipped, verify runs with `--rollback`). **Cost:** $0.

### 8. Website deployment (performed by step 6)

- **Expected:** `/healthz` returns the deployed SHA; `/` and `/jobs` render with an **empty catalogue** message.
- **Verify:** browser plus `release verify`. Confirm no fixture or sample jobs are shown.
- **Failure/rollback:** as step 7. **Cost:** $0.

### 9. Admin access

- **Technical:** the block with the admin token in `RECOVERY.md`, "Safe diagnostics".
- **Expected:** status `ok` or `degraded` with reason codes (e.g. no sources, no worker heartbeat), no personal data.
- **Optional 🔒:** enable the console (`SCREED_ADMIN_UI_ENABLED=true` on the web service and GitHub variable), redeploy, sign in at `/admin`.
- **Failure:** 401 → token mismatch; rotate per `PRODUCTION_LAUNCH.md` §2. **Cost:** $0.

### 10. HTTPS and authentication checks

- `http://` URLs redirect to `https://`; certificate valid (Render-managed).
- Register a test account and log in. You should land on the "Telegram is temporarily unavailable" gate. `/dashboard`, `/saved`, `/searches`, `/preferences` and `/notifications` must all redirect to it. Then export the account and delete it from `/account`.
- Saving jobs, preference profiles and saved searches are checked in step 13.6, after linking.
- Session cookie flags in browser dev tools: `HttpOnly`, `Secure`, `SameSite`; admin cookie scoped to `/admin`.
- Second test account cannot read the first account's data (`PRODUCTION_LAUNCH.md` §8 part B).
- Rate limiting: repeated failed logins lock out per `AUTH_MAX_FAILED_LOGINS`.
- **Expected:** all pass. **Failure:** stop, record, fix forward through a normal PR. **Cost:** $0.
- Note: password reset and email verification **cannot work** on free Render (G-2); confirm the UI handles `EMAIL_BACKEND=none` gracefully.

### 11. Backup and recovery validation 🔒

- **Owner action:** choose an encrypted storage location (outside this public repository and outside GitHub artifacts).
- **Technical (trusted machine, PostgreSQL 16 client):**
  1. Write the dump and its manifest:
     ```bash
     (
       set +x
       printf 'Direct URL (hidden): '; IFS= read -rs DATABASE_DIRECT_URL; echo
       case "$DATABASE_DIRECT_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
       export DATABASE_DIRECT_URL
       python -m screed_api.recovery backup screed-DATE.dump
     )
     ```
  2. Encrypt both files before storing them (e.g. `age -r <recipient>`).
  3. In Neon, create a scratch branch and in it an **empty** database (e.g. `restore_check`); `recovery restore` refuses a non-empty target.
  4. Restore into it and compare: the block of `RECOVERY.md` section 1, step 4, path B, with the names of these files.
- **Expected:** verify reports matching row counts and migration head; restore time recorded (RTO evidence).
- **Failure:** keep the original branch untouched; investigate (`RECOVERY.md` §1). Delete scratch branches afterwards (10-branch limit). **Cost:** $0 (watch the 5 GB egress).

### 12. Monitoring and operational acceptance 🔒

- **Owner action:** set repository variable `SCREED_MONITOR_ENABLED=true`; choose who watches the repository for failure emails.
- **Technical:** run _Production monitor_ once manually; then hourly.
- **Expected:** green run; Render and Neon usage visible in their dashboards (hours, CU-hours, egress).
- **Acceptance:** steps 2–12 green, evidence recorded in a private soft-launch report (R4), catalogue reported as empty, no source/worker/Telegram/email/billing enabled. Then step 13 (Telegram) completes the user journey.
- **Failure:** monitor red → `OPERATIONS.md` runbook for the reason code. Disable by unsetting the variable. **Cost:** $0 (each run wakes the API; ~24 short wakes/day fits the 750 h and 100 CU-h budgets).

### 13. Telegram activation 🔒 (after steps 1–12 are green; owner approval required)

Telegram is SCREED's only notification channel, and the website requires a linked Telegram account for product pages. Until this step is done, signed-in users who are not linked see "Telegram is temporarily unavailable" and can only reach account management (export, delete, sign out). Nothing in this step has been run yet.

**13.1 Create the bot and secrets (owner).**

- In Telegram, ask @BotFather `/newbot` for a staging bot (for example `screed_staging_bot`). Keep the token only in a password manager.
- Let the password manager generate the webhook secret: 48 letters and digits. Telegram allows only `A-Z a-z 0-9 _ -`, 1–256 characters.
- Never paste either value into chat, issues, commits, logs or a command. A block that needs one asks for it ([Entering a secret in a shell](RECOVERY.md#entering-a-secret-in-a-shell)).

**13.2 Supply them to the API (Render dashboard → `screed-api` → Environment, as secret values).**

| Variable                  | Value                                               |
| ------------------------- | --------------------------------------------------- |
| `TELEGRAM_BOT_TOKEN`      | BotFather token                                     |
| `TELEGRAM_WEBHOOK_SECRET` | value from 13.1                                     |
| `TELEGRAM_BOT_USERNAME`   | bot username without `@`                            |
| `PUBLIC_WEB_URL`          | `https://<web-host>` (for "View on SCREED" buttons) |

Save and redeploy. Expected: the API starts (the production guard refuses a token without a webhook secret). `GET /v1/admin/notifications/health` ("Safe diagnostics" in `RECOVERY.md`) reports `telegram_configured: true` and `webhook_secret_configured: true`.

**13.3 Check the bot.** The production bot is changed only with the *Telegram bot operator* workflow in GitHub Actions, where nobody has to enter a value. For a separate staging bot, run these blocks in `apps/api` with its virtual environment active:

```bash
(
  set +x
  printf 'Bot token (hidden): '; IFS= read -rs TELEGRAM_BOT_TOKEN; echo
  if [ "${#TELEGRAM_BOT_TOKEN}" -lt 32 ]; then echo 'Bot token too short, nothing was run'; exit 1; fi
  export TELEGRAM_BOT_TOKEN
  screed-telegram me
)
```

Expect the bot's `id`, `username` and `can_join_groups`.

Command output never prints the token or the secret.

**13.4 Register the webhook.**

`--drop-pending` discards messages that are waiting. Replace `API_HOST`:

```bash
(
  set +x
  printf 'Bot token (hidden): '; IFS= read -rs TELEGRAM_BOT_TOKEN; echo
  printf 'Webhook secret (hidden): '; IFS= read -rs TELEGRAM_WEBHOOK_SECRET; echo
  if [ "${#TELEGRAM_WEBHOOK_SECRET}" -lt 32 ]; then echo 'Webhook secret too short, nothing was run'; exit 1; fi
  export TELEGRAM_WEBHOOK_SECRET
  if [ "${#TELEGRAM_BOT_TOKEN}" -lt 32 ]; then echo 'Bot token too short, nothing was run'; exit 1; fi
  export TELEGRAM_BOT_TOKEN
  screed-telegram set-webhook https://API_HOST/v1/telegram/webhook --drop-pending
  screed-telegram webhook-info
)
```

Expect the same `url`, `pending_update_count` 0 and no `last_error_message`.

Check: `curl -s -o /dev/null -w '%{http_code}' -X POST https://<api-host>/v1/telegram/webhook -H 'Content-Type: application/json' -d '{}'` returns `401` (no secret header).

**13.5 Command menu and Mini App.**

- In @BotFather, `/setdomain` for the bot → `<web-host>` (needed for the Mini App to receive valid init data).
- Then run:

```bash
(
  set +x
  printf 'Bot token (hidden): '; IFS= read -rs TELEGRAM_BOT_TOKEN; echo
  if [ "${#TELEGRAM_BOT_TOKEN}" -lt 32 ]; then echo 'Bot token too short, nothing was run'; exit 1; fi
  export TELEGRAM_BOT_TOKEN
  screed-telegram configure-menu --web-app-url https://WEB_HOST/miniapp
)
```

Expect the commands `recommendations`, `top`, `saved`, `searches`, `settings`, `alerts`, `history` and `help`, and the menu button with the address you gave.

- In Telegram, open the bot. The menu shows the commands, and the menu button opens the Mini App. `/help` lists the commands.

**13.6 Verify account linking (owner test account).**

1. Register on the website, then sign in. You land on "Connect Telegram to continue".
2. Create the linking link, open it in Telegram and press Start. The bot confirms, and within a few seconds the website moves on to the dashboard.
3. Open the Mini App from the menu button. It signs into the **same** account (the same saved searches appear).
4. On the website, set a preference profile and create a saved search, then confirm alert settings can be switched on. With an empty catalogue no alert follows.
5. Negative checks: open the same link again (the bot says it was already used); wait out `TELEGRAM_LINK_TTL_MINUTES` on a fresh link (the website shows "expired" and offers a new one).

**13.7 Verify real notification delivery.**

- Alerts need `SCREED_ALERTS_ENABLED=true` on the worker (empty means off, D-106), the worker running (`screed-worker run`, or `screed-worker once` from the operator shell) and **non-synthetic** jobs. With no approved sources the catalogue is empty and **no alert can be produced**; this check therefore waits for source activation (a separate owner decision, `docs/SOURCES.md`).
- Once a source is live:
  1. Turn alerts on under Notifications, and create a saved search that matches live jobs.
  2. Run `screed-worker once`.
  3. Expect one Telegram message per job (one job is not alerted twice across profile and saved search).
  4. `/v1/me/notifications` lists it as `sent`, and `GET /v1/admin/notifications/health` shows no permanent failures.
- Blocking the bot marks the channel blocked, and the next attempt fails permanently without retries.

**13.8 Roll back safely.**

1. `screed-telegram delete-webhook` stops inbound updates immediately. `webhook-info` should then show an empty `url`.
2. Stop the worker (or leave it, since no messages are sent without an active channel and eligible jobs). To stop all outbound alerts while keeping linking, remove `SCREED_ALERTS_ENABLED` from the worker and restart it, or stop the worker.
3. Full disable: remove `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` and `TELEGRAM_BOT_USERNAME` from Render and redeploy. Linked users keep access. Unlinked users see the explained "temporarily unavailable" gate and can still export or delete their account. No data is deleted.
4. Token leaked: @BotFather `/revoke`, set the new token (13.2), then repeat 13.4.
5. Record what was done and when in the soft-launch report.

- **Cost:** $0 (Telegram Bot API is free).

## Paid alternatives (not part of this plan)

| Need                                           | Option                              | Indicative cost                                                    |
| ---------------------------------------------- | ----------------------------------- | ------------------------------------------------------------------ |
| Always-on API, SMTP email, pre-deploy command  | Render Starter instance             | $7/month per service                                               |
| Worker                                         | Render background worker / cron job | $7/month / ≥$1/month + usage                                       |
| 7-day point-in-time restore, scheduled backups | Neon Launch                         | usage-based (≈$0.106/CU-h, $0.35/GB-month, history $0.20/GB-month) |
| Custom domain beyond 2                         | Render                              | $0.25/month each                                                   |

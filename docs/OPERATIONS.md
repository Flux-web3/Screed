# SCREED Operations and Observability

## Processes

- Web (Next.js, `apps/web`): serves the website and Mini App and holds no state. `npm ci && npm run build && npm run start`. It needs `SCREED_API_URL`, `NEXT_PUBLIC_SITE_URL` and, behind Render's proxy, `SCREED_TRUST_PROXY_HEADERS=true`. See apps/web/README.md.
- API: interactive requests only; keep request work bounded.
- Worker: scheduled ingestion, matching, verification and Telegram notifications.
- Database: shared Neon PostgreSQL.
- Telegram: Bot API webhook or controlled polling according to deployment configuration.

## Website and Mini App (Batch 5)

Launch dependencies (owner actions; none done):

1. Host the web service on HTTPS at the public origin. Set:
   - `NEXT_PUBLIC_SITE_URL` to that origin, and the API's `APP_BASE_URL` to the same value (email links);
   - the API's `PUBLIC_WEB_URL` to the same value ("View on SCREED" buttons).
2. Point `SCREED_API_URL` at the API's private-network address on paid plans, or at its public https URL on Render's free plan. Set:
   - `SCREED_TRUST_PROXY_HEADERS=true` on the web service;
   - `API_TRUST_PROXY_HEADERS=true` on the API;
   - the same random `SCREED_CLIENT_IP_RELAY_SECRET` / `API_CLIENT_IP_RELAY_SECRET` on both (Batch 7, D-051).

   Together these make rate limits apply per visitor. See `docs/DEPLOYMENT.md`.

3. In BotFather, set the bot's Mini App / menu button URL to `<origin>/miniapp`. Deep links use `startapp=<param>`, where param is `job_<uuid>`, `dashboard`, `jobs`, `saved`, `alerts`, `preferences` or `telegram`.
4. Smoke test in a real Telegram client:
   - a linked account opens signed in;
   - an unlinked one sees the linking steps;
   - reopening after `TELEGRAM_INIT_DATA_MAX_AGE_SECONDS` still works, because Telegram re-signs on each launch.
5. Privacy notice and terms: drafts exist at `/privacy` and `/terms` (Batch 7). They are marked "Draft" and `noindex`, and their wording needs owner/legal approval before launch.

Troubleshooting: Mini App sign-in failures are audited as `miniapp_login_failed` with a reason code (`bad_signature`, `expired`, `malformed`, …). The client only ever sees a generic message.

## Neon operations

- Autosuspend enabled.
- No synthetic database pings.
- Runtime uses pooled connections where supported.
- Migration/admin path uses direct connection only when required.
- External source fetches happen before database transactions.
- Use batch writes and bounded connection pools.
- Watch compute-hours, storage, egress, active time and compute scaling.
- Define a paid-plan or controlled-degradation response before Free quota exhaustion.

## Running ingestion (Build 2)

From `apps/api` with `DATABASE_URL` set:

```bash
screed-ingest list
screed-ingest run fixture_board_a
```

`list` shows the registered connectors and their authorization state. `run` starts one run now and prints a JSON report.

Exit codes: `0` succeeded, `1` partial/failed run, `2` source not runnable (disabled, not approved, or fixture in production), `3` another run for the source is in progress, `4` too soon: the source allows no import start yet (`earliest_start_at` in the error says when; only Jobicy has such limits, D-093), `5` blocked: an earlier import ended before Jobicy's answer was recorded ([recovery](#jobicys-answer-was-not-recorded)). Scheduled runs are executed by the worker (below).

A run whose connector returns a cursor it already returned ends as `partial` with `error_code = cursor_loop` instead of looping. Only connectors that declare `full_snapshot=True` (every successful run returns the complete current set) mark absent listings `missing_since`, and only after a `succeeded` run.

### Run statuses

| Status      | Meaning                                                                                               |
| ----------- | ----------------------------------------------------------------------------------------------------- |
| `running`   | In progress; heartbeat updated after every committed page. At most one per source.                    |
| `succeeded` | Every page fetched and committed. Rejected records do not fail a run. Sync state advances.            |
| `partial`   | Some pages committed, then a failure (`error_code`), or `page_limit_reached`. Committed work is kept. |
| `failed`    | Nothing committed (failure on the first page), or reclaimed as `abandoned`.                           |

Source health: `healthy` after a success; `degraded` after 1–2 consecutive failures/partials; `failing` after 3 or more. A run whose heartbeat is older than `INGESTION_STALE_RUN_AFTER_SECONDS` (default 1800) is marked `failed/abandoned` when the next run starts.

### When a failed import is reported

Admin health decides by what the problem needs, not only by how often it happened (D-096). All of these are `degraded`.

| What happened | Reported | Reason |
|---|---|---|
| Jobicy's answer was lost, or a restored backup is on hold: no import can start until someone acts | first time | `source_blocked` |
| Jobicy asked for a wait of more than 2 hours, and it is not over | first time | `source_waiting` |
| The last import ended with an error that will not end by itself: access refused, address gone, answer unreadable or too large, a limit of ours reached, a bug | first time | `source_import_failed` |
| Timeout, network error, server error, a 429 with a shorter wait, a worker that was cut off | third time in a row | `sources_failing`, `tasks_failing` |
| No successful import for 36 hours, whatever the reason | then | `ingestion_stale` |
| No source that may run is switched on, so no job will ever come | first time | `no_live_source` (D-101) |

- **A passing fault stays quiet.** An import already tries a request up to four times, and only the state when the monitor looks counts. An error code that SCREED does not know is reported the first time.
- **Three failures alone were not enough.** A refused import is not a failure, so during a long wait the count stops at one: a wait of a week showed only after 36 hours. With GitHub's late starts, three failures can also take most of a day.
- **The worker run** turns red on the first failed import, whatever the error, and GitHub e-mails about it, whether or not the monitor is on. An import that broke off after saving some pages (`partial`) leaves the run green; the table above applies to it all the same.
- "First time" means the first time the monitor looks after it: GitHub starts it 4 to 8 hours apart. The monitor is off until the owner turns it on, and these reasons need the API release that contains them.

### Jobicy's answer was not recorded

Jobicy may answer a request with a wait (HTTP 429, or 503 with `Retry-After`). So that such a wait is never lost, SCREED marks every Jobicy request in the database before sending it (`unanswered_run` in `sources.sync_state`) and removes the mark in the transaction that records the answer. If the mark cannot be written, the request is not sent. If the answer cannot be written, the import tries again for about five minutes.

If the database stays unavailable for longer, or the process is killed while a request is under way, the mark stays. **Every Jobicy import is then refused, however much time passes**: the worker task `ingest:jobicy` fails with `answer_unknown` (the workflow run turns red), the command line exits `5` and "run now" returns 409. Nothing clears it automatically, because SCREED cannot know what Jobicy asked for. Other sources are not affected.

To recover:

1. Find the import that was cut off. It is the `abandoned` or `interrupted` run in `source_runs`; its `started_at` gives the time. Open the worker run of that time in GitHub Actions (or the terminal it ran in).
2. Search its log for `jobicy wants no request before`. The last such line gives the time to record, in UTC. SCREED writes it before it tries the database.
3. No such line means that Jobicy's answer is unknown. Record a day after the import started, or the time Jobicy gives you if you ask. Do not assume there was no wait.
4. As the database owner (Neon SQL editor), put that time in the first line and run:

```sql
WITH answer AS (SELECT timestamptz '2000-01-01 00:00:00+00' AS wait_until)
UPDATE sources
SET sync_state = (sync_state - 'unanswered_run') || jsonb_build_object(
      'not_before',
      to_char(
        greatest(answer.wait_until, (sync_state ->> 'not_before')::timestamptz) AT TIME ZONE 'UTC',
        'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'
      )
    )
FROM answer
WHERE source_key = 'jobicy'
  AND sync_state ? 'unanswered_run'
  AND answer.wait_until > timestamptz '2020-01-01 00:00:00+00'
  AND NOT EXISTS (
    SELECT 1 FROM source_runs WHERE source_id = sources.id AND status = 'running'
  )
RETURNING sync_state;
```

One row means it is settled: imports start again by themselves once both that time and the 61 minutes have passed. No row means that the date was not filled in, that nothing is blocked, or that the import still counts as running; in the last case wait for the next worker run, which closes it after 30 minutes. The statement never shortens a wait that is already saved.

### Useful queries

```sql
SELECT source_key, is_enabled, authorization_status, health_status, consecutive_failures,
       last_success_at, last_error_summary FROM sources ORDER BY source_key;
SELECT status, error_code, fetched_count, accepted_count, rejected_count, inserted_count,
       merged_count, retry_count, rate_limit_wait_ms, started_at, finished_at
  FROM source_runs ORDER BY started_at DESC LIMIT 20;
SELECT reason_code, count(*) FROM source_run_rejections GROUP BY 1 ORDER BY 2 DESC;
```

### Disable a source (kill switch)

Preferred: `POST /v1/admin/sources/{source_key}/status` with `{"enabled": false, "reason": "provider incident"}` (reason required, 3–500 characters, stored in `sources.disabled_reason` with `enabled_changed_at`; logged at WARNING). Re-enable with `{"enabled": true}`; enabling a live source that is not approved in code returns 409. The flag is preserved across re-registration. Direct SQL (`UPDATE sources SET is_enabled = false …`) still works in an emergency.

### Live sources (Batch 6)

Only `jobicy` is approved (D-068), and it stays disabled until an operator enables it. Activation follows `docs/SOURCES.md` → "Activation procedure" (owner approval → `APPROVED_SOURCES` code change → configuration → deploy → verify in `/v1/admin/sources` → enable). Check before and after enabling:

- `GET /v1/admin/sources`: `not_runnable_reason` (`source_not_approved`, `credentials_missing`, `source_disabled`, `fixture_not_allowed`, `not_registered` for a row whose connector is no longer configured), `credentials_configured` (presence only, never values), `full_snapshot`, `min_run_interval_seconds`, listing counts (`present`, `missing`, `stale_jobs`, `closed_jobs`) and the latest run with its rejection reasons.
- Alerting in admin health: see "When a failed import is reported" below. In the log, three consecutive failed runs set `health_status=failing` and log one ERROR record `source is failing` with `alert=source_failing` and the `source_key`; route that log field to the on-call channel. A run refused by a gate creates no run row and no failure.
- Rate limits: each connector declares a per-minute limit (Greenhouse/Lever 30, Adzuna 20, Jobicy 30) and waits for `Retry-After` up to `INGESTION_RETRY_MAX_DELAY_SECONDS` (30 s); `sources.rate_limit_per_minute` can only tighten it.
- Time between imports: Jobicy allows one import start an hour. SCREED refuses a start within 61 minutes of the last one, whatever started either and however the last one ended (D-093). Nothing is recorded in `source_runs` for a refused start; the worker task ends `skipped` with `too_soon` and runs at the first permitted time.
- Waits Jobicy asks for (HTTP 429 or any `Retry-After`) are kept in full and saved as `not_before` in `sources.sync_state`, so restarts, the command line and "run now" keep them too. The import's error summary says "no request before …". There is no override: ending a wait early would break Jobicy's instructions. If Jobicy confirms that a wait was sent by mistake, the owner can remove that one key from the row.

## Running the worker (Batch 2)

From `apps/api` with `DATABASE_URL` set:

```bash
screed-worker status
screed-worker once
screed-worker run
```

`status` prints schedules, last outcomes and heartbeats as JSON. `once` runs every task due now, prints a JSON report and exits (cron-style, CI). `run` is the long-running process, for a separate background worker.

`run` handles SIGTERM/SIGINT gracefully: it finishes the current task, records a stopped heartbeat and exits. Several workers may run at once; each task is leased with `FOR UPDATE SKIP LOCKED`, and a lease that outlives `WORKER_LEASE_SECONDS` (default 7200) is reclaimed by another worker, whose claim closes the orphaned `task_runs` row as `failed`.

### Schedules

| Task key                    | Default interval              | Setting                                                                 | Does                                                                                                                                                                                                     |
| --------------------------- | ----------------------------- | ----------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ingest:<source_key>`       | 60 min                        | `WORKER_INGESTION_INTERVAL_MINUTES`                                     | One ingestion run. Fixture sources only where fixtures are allowed and `WORKER_SCHEDULE_FIXTURE_SOURCES=true`; live sources only when approved in code (they still need `sources.is_enabled`).           |
| `maintenance:lifecycle`     | 60 min                        | `WORKER_LIFECYCLE_INTERVAL_MINUTES`                                     | Expire/stale/close/reopen jobs (`LIFECYCLE_STALE_AFTER_HOURS`=72, `LIFECYCLE_CLOSE_AFTER_DAYS`=21).                                                                                                      |
| `maintenance:reclassify`    | 6 h                           | `WORKER_RECLASSIFY_INTERVAL_MINUTES`                                    | Re-enrich jobs whose `classifier_version` is missing or outdated, in batches of 500.                                                                                                                     |
| `maintenance:recover_runs`  | max(1 h, stale-run threshold) | —                                                                       | Mark ingestion runs without a recent heartbeat `failed/abandoned`.                                                                                                                                       |
| `maintenance:prune`         | 24 h                          | `WORKER_HISTORY_RETENTION_DAYS`=30, `SECURITY_AUDIT_RETENTION_DAYS`=365 | Delete expired opened application links, old `task_runs`, old runs' rejection samples, expired/used auth sessions and tokens, and old audit events. Never catalogue rows.                                                                  |
| `maintenance:matching`      | 60 min                        | `MATCH_REFRESH_INTERVAL_MINUTES`                                        | Recalculate stored matches for due preference profiles (Batch 3).                                                                                                                                        |
| `notifications:maintenance` | 60 min                        | `NOTIFY_HISTORY_RETENTION_DAYS`=180                                     | Expire overdue alerts, recover expired delivery leases, prune Telegram updates (7 d), link challenges (30 d), transitions (90 d) and finished notifications; queue health in the task details (Batch 4). |
| `notifications:generate`    | 15 min                        | `NOTIFY_GENERATE_INTERVAL_MINUTES`                                      | Queue alerts for new eligible matches. **Only with `SCREED_ALERTS_ENABLED=true`; empty means off, also with a token.**                                                                                                              |
| `notifications:deliver`     | 5 min                         | `NOTIFY_DELIVERY_INTERVAL_MINUTES`                                      | Send due alerts (≤ `NOTIFY_DELIVERY_MAX_PER_RUN` 500, ≤ `NOTIFY_DELIVERY_TIME_BUDGET_SECONDS` 240). **Only with `SCREED_ALERTS_ENABLED=true`; empty means off, also with a token.**                                                 |
| `applications:reminders`    | 5 min                         | `NOTIFY_DELIVERY_INTERVAL_MINUTES`                                      | Send due application reminders (follow-up, interview, preparation, closing date, offer, custom). **Only with `SCREED_ALERTS_ENABLED=true` and `APPLICATION_REMINDERS_ENABLED=true` (both off by default).** `worker.yml` does not pass the second one, so the scheduled worker sends no reminders.                                    |

Outcomes: `succeeded`; `skipped` (source disabled/not runnable or busy — not counted as a failure); `failed` (retried after `min(retry max, interval, base × 2^(n−1))` + jitter, `WORKER_RETRY_BASE_SECONDS`=60, `WORKER_RETRY_MAX_SECONDS`=3600; a failed Jobicy import waits at least 61 minutes). A `partial` ingestion run counts as a succeeded task (committed work is kept and the run is visible in `source_runs`). Schedules removed from the plan (for example fixture sources in production) are disabled, not deleted.

`maintenance:matching` (every `MATCH_REFRESH_INTERVAL_MINUTES`, default 60) recalculates up to `MATCH_MAX_PROFILES_PER_RUN` (200) due preference profiles, one short transaction each: incremental (only jobs changed since the last run) unless the criteria or scoring model changed, it was never calculated, or the last full run is over 24 h old. A failing profile is counted in the task details and retried next run without blocking others. `maintenance:prune` also deletes expired/revoked sessions and used tokens (7-day grace) and audit events older than `SECURITY_AUDIT_RETENTION_DAYS`.

### Neon idle behaviour

With a bot token configured, `notifications:deliver` wakes the database every 5 minutes (and generation every 15), which keeps Neon compute from suspending for long; raise `NOTIFY_DELIVERY_INTERVAL_MINUTES` to trade alert latency for compute. Without a token neither task is scheduled.

The worker never polls on a fixed short interval. After each pass it sleeps until the next due task (at most `WORKER_MAX_SLEEP_SECONDS`, default 3600) and closes its pooled connections before sleeping, so with hourly schedules Neon can suspend between passes. Shorter intervals keep compute awake longer — measure before tightening.

## Operator API (Batch 2)

Set `ADMIN_API_TOKEN` (a long random value, server-side only) to enable; unset means 404. Send `Authorization: Bearer <token>`.

| Endpoint                                        | Returns                                                                                                                                                                                                                                                                    |
| ----------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /v1/admin/overview`                        | Catalogue (jobs by status, synthetic jobs, listings, missing listings, companies, freshness), ingestion (sources, running runs) and worker (overdue/failing tasks, last activity) summaries.                                                                               |
| `GET /v1/admin/sources`                         | Every source with kind, authorization, enabled flag and disable reason, health, failure streak, last success/failure and error summary, source policy, why it would not run now, credentials presence, listing freshness counts and the latest run with rejection reasons. |
| `POST /v1/admin/sources/{source_key}/status`    | Kill switch: `{"enabled": false, "reason": "…"}` / `{"enabled": true}` (409 for unapproved live sources).                                                                                                                                                                  |
| `GET /v1/admin/runs?source_key=&status=&limit=` | Recent ingestion runs with all counters.                                                                                                                                                                                                                                   |
| `GET /v1/admin/runs/{id}/rejections`            | Recorded rejection samples with reason codes.                                                                                                                                                                                                                              |
| `GET /v1/admin/worker`                          | Schedules, recent task runs and worker heartbeats.                                                                                                                                                                                                                         |
| `GET /v1/admin/jobs/quality`                    | Quality-score buckets, quality-flag counts and the number of jobs not yet classified by the current version.                                                                                                                                                               |

### Accounts (Batch 3)

- Disable or re-enable an account (revokes its sessions on disable). Replace `USER_ID`; use `active` to enable it again ([how to enter the token](RECOVERY.md#entering-a-secret-in-a-shell)):
  ```bash
  (
    set +x
    API=https://screed-api.vercel.app
    printf 'Admin token (hidden): '; IFS= read -rs T; echo
    if [ "${#T}" -lt 32 ]; then echo 'Too short, nothing was sent'; exit 1; fi
    printf 'Authorization: Bearer %s\n' "$T" |
      curl -q -sS -H @- -H 'Content-Type: application/json' -d '{"status":"disabled"}' "$API/v1/admin/users/USER_ID/status"
  )
  ```
- No email provider is configured: verification and reset emails are **not sent** (the `NullMailer` logs only the message kind). Keep `AUTH_REQUIRE_VERIFIED_EMAIL=false` until a provider is approved and wired.
- Security events: `SELECT event_type, count(*) FROM security_audit_events WHERE created_at > now() - interval '1 day' GROUP BY 1;` — a spike in `login_failed`/`login_blocked` indicates credential stuffing.
- Match freshness: `SELECT count(*) FILTER (WHERE matches_computed_at IS NULL) AS never, count(*) FILTER (WHERE matches_fingerprint IS DISTINCT FROM fingerprint) AS stale FROM preference_profiles WHERE is_active;`

### Duplicate review and reprocessing

- Exact matches (the same job-specific URL from two providers for one company)
  merge automatically at ingestion.
- Everything else is evidence only. The `maintenance:duplicates` task queues pairs
  of open jobs that meet all of these conditions:
  - they come from different sources at the same company;
  - they have the same normalized title;
  - no fact conflicts between them: country, city, work mode, employment type,
    seniority or disclosed salary.

  Each queued pair gets a 0–100 confidence score and the evidence behind it.

- Review the pairs at `/admin/duplicates`, or with `GET /v1/admin/duplicates` and
  `POST /v1/admin/duplicates/{id}/decision` (`merge` or `distinct`, plus the
  operator's name).
- A merge does the following:
  - moves the duplicate's listings onto the canonical job, so both providers stay
    attributed;
  - closes the duplicate with `closed_reason=duplicate`;
  - moves the duplicate's saved jobs over to the canonical job.

  A user who was already alerted about either job is not alerted again.

- A pair marked `distinct` is never suggested again. Pending pairs whose job closed
  are marked `superseded`.
- `POST /v1/admin/tasks/{task_key}/run-now` brings an idempotent task forward. It
  covers `ingest:*`, reclassify, duplicates, lifecycle and matching. Ingestion still
  requires an approved, enabled source. If the source may not start an import yet
  (Jobicy, D-093), `earliest_start_at` says when it may and the task is queued for then;
  otherwise it is `null`. 409 when Jobicy's last answer was not recorded
  ([recovery](#jobicys-answer-was-not-recorded)).
- `INGESTION_MAX_REQUESTS_PER_RUN` caps fetch attempts per run, retries included. A
  run that reaches the cap ends `partial` with `request_budget_exhausted`.

## Telegram bot and alerts (Batch 4)

Nothing below has been run against a real bot: no token has been provided, no webhook is registered, and delivery is verified only against a mocked Bot API. Each step changes a live external service and needs owner authorization.

1. Create the bot with @BotFather (owner), then set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME`, a random `TELEGRAM_WEBHOOK_SECRET` (1–256 of `A-Z a-z 0-9 _ -`) and `PUBLIC_WEB_URL` on the API **and** worker services. Never commit them. The worker sends nothing until `SCREED_ALERTS_ENABLED=true` is set for it too (D-106).
2. Deploy the API over HTTPS, then register the webhook. For the production bot use the *Telegram bot operator* workflow in GitHub Actions. For any other bot, in `apps/api`, with `API_HOST` replaced:
   ```bash
   (
     set +x
     printf 'Bot token (hidden): '; IFS= read -rs TELEGRAM_BOT_TOKEN; echo
     printf 'Webhook secret (hidden): '; IFS= read -rs TELEGRAM_WEBHOOK_SECRET; echo
     if [ "${#TELEGRAM_WEBHOOK_SECRET}" -lt 32 ]; then echo 'Webhook secret too short, nothing was run'; exit 1; fi
     export TELEGRAM_WEBHOOK_SECRET
     if [ "${#TELEGRAM_BOT_TOKEN}" -lt 32 ]; then echo 'Bot token too short, nothing was run'; exit 1; fi
     export TELEGRAM_BOT_TOKEN
     screed-telegram me &&
       screed-telegram set-webhook https://API_HOST/v1/telegram/webhook &&
       screed-telegram webhook-info
   )
   ```
   `me` verifies the token and prints the id and username only; `webhook-info` prints the address, waiting updates and last error, never the token. To undo it, run the block with `delete-webhook` instead.
   `set-webhook` sends the secret token and restricts updates to `message` and `callback_query`.
3. Live smoke test: link a test account (`POST /v1/me/telegram/link`, open the deep link), send `/settings`, enable alerts, let `notifications:deliver` run, and confirm the message arrives and the row is `sent` with a `provider_message_id`.

Linking: `POST /v1/me/telegram/link` → `https://t.me/<bot>?start=<code>` (10 minutes, single use). Unlinking: `DELETE /v1/me/telegram` or `/unlink` in the bot.

Alert lifecycle: `pending` (due) or `scheduled` (digest, quiet hours, pause) → `processing` (leased, 5 min) → `sent` | `retrying` (backoff 60 s ×2 up to 1 h, `retry_after` wins) | `failed` (permanent error, 6 attempts, or `delivery_unknown`) | `cancelled` (alerts off, unlinked, account disabled, job closed; for update alerts also `change_reverted` and `no_longer_matching`) | `expired` (not deliverable before `expires_at`). Every change is in `notification_transitions`.

Defaults (owner-confirmed, D-029; users can change each): `NOTIFY_DEFAULT_FREQUENCY=immediate`, `NOTIFY_DEFAULT_MIN_SCORE=50`, `NOTIFY_DEFAULT_TIMEZONE=UTC`, `NOTIFY_DIGEST_LOCAL_TIME=09:00`, `NOTIFY_MAX_JOB_AGE_DAYS=7`, `NOTIFY_NEW_JOB_HOURS=24` (no backlog, D-089), `NOTIFY_EXPIRY_HOURS=72`. Update alerts (D-033): `NOTIFY_UPDATE_COOLDOWN_HOURS=24`, `NOTIFY_UPDATE_LOOKBACK_DAYS=30`, `NOTIFY_UPDATE_RESCORE_WAIT_MINUTES=15`. Rate limits: `TELEGRAM_GLOBAL_MESSAGES_PER_SECOND=20` per worker process, `TELEGRAM_PER_CHAT_INTERVAL_SECONDS=1`.

Operator endpoints:

| Endpoint                                    | Returns / does                                                                                                  |
| ------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `GET /v1/admin/notifications/health`        | Counts by status, oldest due backlog (s), stale leases, sent and failed (by error) in 24 h, channels by status. |
| `GET /v1/admin/notifications/failed?limit=` | Recent failed notifications: ids, error code and sanitized description, attempts (no message text or chat ids). |
| `POST /v1/admin/notifications/{id}/retry`   | Requeue a **failed** notification (attempts reset, new expiry window, logged as `admin_retry`).                 |

Useful queries:

```sql
SELECT status, count(*) FROM notifications GROUP BY 1;
SELECT last_error_code, count(*) FROM notifications WHERE status = 'failed'
  AND updated_at > now() - interval '1 day' GROUP BY 1;
SELECT status, status_reason, count(*) FROM notification_channels GROUP BY 1, 2;
SELECT outcome, count(*) FROM telegram_updates WHERE received_at > now() - interval '1 day' GROUP BY 1;
```

Lost answers (D-097): Telegram has no idempotency key, so exactly-once delivery is impossible. If the answer to a message is lost (timeout, disconnect, 5xx, or a worker that died while sending), the alert becomes `failed` with the reason `delivery_unknown` and is **not** sent again; the user still sees it in the app. The admin retry endpoint refuses such rows with 409. A row left as `processing` / `sending` is one whose worker stopped mid-send; it becomes unknown when its lease (`NOTIFY_LEASE_SECONDS`, 300) ends. A row that was only claimed is sent normally, with `lease_expired` in its transitions. The log line `telegram confirmed a message that could not be saved` names the rows and the Telegram message id: that message did arrive. Many `delivery_unknown` rows, or a run that stops with `telegram_unavailable`, mean Telegram or the network is failing.

A token rejected by Telegram (401/404) fails `notifications:deliver` with "telegram rejected the bot token" and leaves alerts queued; fix the token and the next run continues.

### Useful worker queries

```sql
SELECT task_key, enabled, next_run_at, last_status, consecutive_failures, lease_owner, last_error
  FROM scheduled_tasks ORDER BY next_run_at;
SELECT task_key, status, attempt, started_at, duration_ms, error FROM task_runs
  ORDER BY started_at DESC LIMIT 20;
SELECT worker_id, last_seen_at, current_task, tasks_succeeded, tasks_failed, stopped_at
  FROM worker_heartbeats ORDER BY last_seen_at DESC;
```

Logs: set `LOG_FORMAT=json` in deployed environments for one JSON object per line with structured fields (`task_key`, `status`, `attempt`, `duration_s`, `source_key`, …).

## Initial ingestion cadence

Start with configurable 30–60 minute batches during development and beta. Tune per-source cadence to source rules, freshness needs and measured Neon consumption. Do not hard-code a universal 15-minute fetch cadence before measuring.

## Health and observability (Batch 7)

- `GET /health/live`: the process is up; no database access. Use it for platform health checks.
- `GET /health/ready`: the database answers `SELECT 1`, and `alembic_version` equals the code's migration head.
  - It returns 200 with `"status": "ready"`, or 503 with `"status": "not_ready"` and `checks.database` set to `unavailable` or `checks.migrations` set to `pending`, `ahead`, `not_migrated` or `unknown`.
  - Statement timeout 2 s; errors are logged by class name only.
  - Poll it sparingly on Neon: every query resumes a suspended compute.
- `GET /v1/admin/health` (admin token) returns `ok`, `degraded` or `failing` with reasons:
  - `worker_not_running` (continuous worker silent for 10 min); `worker_runs_missing` (no finished batch in 12 h); `tasks_overdue`; `task_leases_expired`; `tasks_failing` (3+ consecutive failures);
  - `sources_failing` (3+ in a row); `source_blocked`, `source_waiting`, `source_import_failed` (the first time, D-096); `no_live_source` (D-101); `notification_backlog`; `notification_leases_expired`; `alerts_switched_off`, `alerts_misconfigured`, `alerts_rejected`, `alerts_delayed`, `alerts_unconfirmed` (D-106);
  - `reminder_backlog` and `reminder_leases_expired` (only while `APPLICATION_REMINDERS_ENABLED` is on); `reminders_failed_24h`; `reminders_delivery_unknown_24h`;
  - `migrations_*`.

  It also reports the email delivery mode and the _number_ of production configuration problems, never their values.

- **Request IDs.** Every response carries `X-Request-ID`. The API accepts an incoming value matching `[A-Za-z0-9._-]{8,64}` and otherwise generates one. The website sends `web-<uuid>` on each API call, so web and API logs correlate.
- **Logs.** With `LOG_FORMAT=json`, one JSON object per line includes `request_id`.
  - Access lines (`screed.access`) record method, path without query string, status and duration.
  - Redaction runs on the whole formatted line (`docs/SECURITY.md`).
- **Email delivery (Batch 7, D-048).** `EMAIL_BACKEND=none` is the default and the current state.
  - Every account email is logged as `account email not delivered: no email provider configured` with only the message kind and outcome.
  - `GET /v1/capabilities` and the auth responses report `email_delivery: unavailable`, and the website shows that reset by email is unavailable.
  - With `smtp`, failures log `account email delivery failed` with the error class and the recipient's domain, never the address, link or token.
- **Rate-limit counters (D-047).** Table `rate_limit_counters`. Expired rows are deleted by the worker's prune task (`rate_limit_counters_deleted` in its result).
  - Size check: `SELECT scope, count(*) FROM rate_limit_counters GROUP BY scope;`

## Monitoring and alert runbooks (Batch 10)

Batch 10 adds:

- **Source-authorization detection.** These reasons make `/v1/admin/health` `failing`:
  - `source_enabled_without_approval`: a live source is enabled but not in `APPROVED_SOURCES` or not reviewed;
  - `unapproved_source_ran`: a live source not approved now has a run in the last 24 h;
  - `fixture_source_ran_in_production`: a fixture run in the last 24 h, with `ENVIRONMENT=production`.
- **Growth and error detection** (degraded):
  - `database_size_high`: all databases together are larger than `OPS_DATABASE_SIZE_WARN_MB` (default 750; Neon Free allows 1 GB per project). This includes Neon's own `postgres` and templates, which count too;
  - `large_objects_found`: somebody stored a PostgreSQL large object, in any database. SCREED never does (`SECURITY.md`, "The backup role");
  - `database_capacity_low`: at the measured growth, storage would run out (within 21 days without job retention, or ever with it). See `storage.forecast` (D-072);
  - `api_server_errors`: at least `OPS_API_ERROR_THRESHOLD` (default 10) 5xx responses in the last 15 minutes in the API process that answered. This is per process and resets on restart. Counts are in the response's `api` block.
- **The deployed commit** in `/health/live` and the website's `/healthz`.
- **`python -m screed_api.release monitor`** and the hourly **Production monitor** workflow. Setup: `PRODUCTION_LAUNCH.md` section 11. The output carries only status and reason codes.

Free-plan caveat: on Render Free the hourly check wakes the API, and with it Neon on the admin-health queries. That is roughly 24 short Neon wake-ups a day. Lower the schedule if compute hours run short.

| Reason                                                                              | Severity | First response                                                                                                                                                                                                                                                                                    |
| ----------------------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `api_unreachable` (monitor)                                                         | failing  | Open the Render dashboard: is the service live, crashed or deploying? Check its logs by request ID. A cold start longer than 120 s on the free plan also shows here; repeated occurrences mean the free plan is not adequate (owner decision).                                                    |
| `admin_token_missing` / `admin_token_rejected` (monitor) | failing | The monitor secret is missing or wrong (rotated `ADMIN_API_TOKEN`?), or the API has none. |
| `database_unavailable` (monitor) | failing | The API answers but cannot reach the database. Neon console: is the project suspended (compute hours or transfer used up)? Then `RECOVERY.md` section 1. |
| `admin_health_unavailable` (monitor) | failing | The API answered with an error or without a status. Check `/health/ready` and the API's runtime logs. |
| `telegram_webhook_missing` / `telegram_webhook_wrong_url` (monitor) | failing | The bot receives nothing. Run **Telegram bot operator** with `webhook-info`, then `set-webhook` (needs approval). |
| `telegram_webhook_failing` (monitor) | failing | Telegram gets errors from the API and updates are waiting. `webhook-info` shows the last error; check the API logs. Telegram retries by itself once the API recovers. |
| `telegram_token_rejected` (monitor) | failing | The API's `TELEGRAM_BOT_TOKEN` was revoked. `RECOVERY.md` section 7. |
| `telegram_webhook_recent_errors` / `telegram_webhook_backlog` / `telegram_webhook_updates_missing` (monitor) | degraded | An error in the last hour with nothing waiting; more than 25 updates waiting; or messages or button presses are not subscribed to (register the webhook again). |
| `telegram_unreachable` / `telegram_webhook_unchecked` / `telegram_not_configured` (monitor) | degraded | The webhook could **not** be checked after three tries: Telegram did not answer the API, the API is older than this check, or it has no bot token. |
| `worker_not_running` | failing | A long-running worker has been silent for 10 minutes, or no worker ever ran. Restart it; if it exits with 3, migrate first (`RECOVERY.md` sections 2 and 4). For a scheduled worker, see `worker.mode` below. |
| `migrations_pending` / `migrations_not_migrated`                                    | failing  | Code is newer than the schema: run `release preflight` and then `release migrate` (`PRODUCTION_LAUNCH.md` section 4).                                                                                                                                                                             |
| `migrations_ahead`                                                                  | failing  | Schema newer than the running code (a rollback). Safe while migrations are additive; redeploy the newer release when fixed.                                                                                                                                                                       |
| `migrations_unknown`                                                                | failing  | The code's migrations are missing from the build. Redeploy from a clean commit.                                                                                                                                                                                                                   |
| `source_enabled_without_approval` / `unapproved_source_ran`                         | failing  | **Kill switch now**: `POST /v1/admin/sources/{key}/status` to disable it. Then follow `RECOVERY.md` section 6 (accidental source activation).                                                                                                                                                     |
| `fixture_source_ran_in_production`                                                  | failing  | Fixture data may be in the production catalogue. Set `INGESTION_ALLOW_FIXTURE_SOURCES=false` and `WORKER_SCHEDULE_FIXTURE_SOURCES=false` (the startup guard already refuses `true`, so check how it ran), disable the fixture source, then follow `RECOVERY.md` section 6 to remove its listings. |
| `tasks_overdue` / `task_leases_expired` / `tasks_failing`                           | degraded | `RECOVERY.md` section 4 (worker outage). Inspect `/v1/admin/worker` for the failing task and its last error.                                                                                                                                                                                      |
| `source_blocked` | degraded | No Jobicy import starts until someone acts. After a restore: `RECOVERY.md` section 1, "Jobicy after a restore", steps 4 and 5. Otherwise: "Jobicy's answer was not recorded" above. |
| `source_waiting` | degraded | Nothing to repair: Jobicy asked for a long wait and SCREED keeps it. `/v1/admin/sources` shows until when. If it happens again, ask Jobicy why. Never shorten it. |
| `source_import_failed` | degraded | `/v1/admin/sources`: error summary of the last run. Access refused: disable the source and contact the provider; never work around a refusal. Unreadable answer or a bug: fix the connector. It clears with the next successful import. |
| `no_live_source` | degraded | Every live source is off, or none of those that are on is approved. `ingestion.disabled_sources` names them; `/v1/admin/sources` has the reason. Switched off on purpose: the reminders go on until a source is on again, because the catalogue is ageing. After a restore: `RECOVERY.md` section 1, step 10. Never switch a source on just to end the message. |
| `sources_failing`                                                                   | degraded | `/v1/admin/sources`: last run status and error class. Disable the source if the provider changed or refused access; never work around a refusal.                                                                                                                                                  |
| `alerts_misconfigured` | degraded | No alert can be sent. `alerts.problems[].cause`: `telegram_not_configured` = the worker has no `TELEGRAM_BOT_TOKEN` (also exit code 6); `telegram_token_rejected` = Telegram refuses it, `RECOVERY.md` section 7. Queued alerts wait. A corrected missing token clears with the next run, a rejected one with the next alert that arrives. |
| `alerts_switched_off` | degraded | Users have alerts on, but the worker's alert tasks are off (`alerts.delivery` is `switched_off`): set `SCREED_ALERTS_ENABLED` to `true` for the worker, or accept it if that is intended. |
| `alerts_rejected` | degraded | Telegram refused alerts for good; they are not sent again. `blocked` / `invalid_chat`: the user has to write to the bot again, nothing to repair. `invalid_format` / `bad_request`: a bug in the message. |
| `alerts_delayed` | degraded | Flood limits, an outage or an interrupted run. Retries go on; `alerts_lost` counts those that ran out of attempts or time. `task_failed`: see `/v1/admin/worker`. It clears once alerts arrive again. |
| `alerts_unconfirmed` | degraded | Telegram did not confirm these alerts (a timeout, a lost answer, a run that stopped while sending). They may have arrived, so they are not sent again and cannot be requeued; the user still sees them in the app (D-097). Several at once: check the network and Telegram's status. It clears with the user's next alert that arrives, or after 24 hours. |
| `notification_backlog` / `notification_leases_expired` | degraded | `RECOVERY.md` section 5 (notification backlog).                                                                                                                                                                                                                                                   |
| `reminder_backlog` / `reminder_leases_expired` / `reminders_failed_24h`             | degraded | `RECOVERY.md` section 5; the reasons are in the `reminders` section of `/v1/admin/notifications/health`.                                                                                                                                                                                          |
| `reminders_delivery_unknown_24h`                                                    | degraded | Telegram did not confirm a reminder, so it may have arrived. `reminders.possible_repeats_queued` counts those SCREED still repeats, once, marked as a possible repeat. `reminders.failed_last_24h_by_reason.delivery_unknown` counts those whose repeat was not confirmed either: they are **not** sent again and stay visible on the application. Do not send either by hand. Several at once: check the network and Telegram's status. |
| `database_size_high`                                                                | degraded | Check `storage.largest_tables` in admin health. Confirm the prune task runs. Unexpected growth from one source: disable it. Capacity increase is an owner decision.                                                                                                                               |
| `large_objects_found` | degraded | Treat the backup password as stolen: `RECOVERY.md` section 7, "The backup password was changed or stolen". Its query names the owner; another role as owner means that role's password. |
| `web_unreachable` (monitor)                                                         | failing  | The website's `/healthz` did not answer 200 within the wait. Check the `screed-web` service on Render; a cold start longer than 120 s also shows here.                                                                                                                                            |
| `worker_runs_missing` | failing | Scheduled worker: no batch **finished** within `OPS_WORKER_MAX_GAP_MINUTES` (default 720: GitHub starts free schedules hours late). Open the **Scheduled worker** workflow: disabled (`SCREED_WORKER_ENABLED`), failing (exit codes below), killed mid-run, or skipped by GitHub. Run it manually to recover. |
| `ingestion_stale`                                                                   | degraded | An enabled live source has no successful ingestion for `OPS_INGESTION_STALE_HOURS` (default 36). `ingestion.stale_enabled_sources` names it; check `/v1/admin/sources` and the worker's ingestion task.                                                                                           |
| `api_server_errors`                                                                 | degraded | Search the logs for `"status": 5` around the time; use request IDs. A new release causing it: roll back (`PRODUCTION_LAUNCH.md` section 9).                                                                                                                                                       |

## Operations automation (GitHub Actions, free)

The worker and the monitor run only for `main`, only after the owner opts in with a repository variable, and each uses its own GitHub environment (deployment branch `main` only, no required reviewers, so scheduled runs are not held). None runs from a pull request. The backup runs in its own private repository.

| Workflow                                | Opt-in variable          | Environment          | Schedule        | What it does                                                                                                                            |
| --------------------------------------- | ------------------------ | -------------------- | --------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Scheduled worker (`worker.yml`)         | `SCREED_WORKER_ENABLED`  | `production-worker`  | twice an hour   | `screed-worker batch --max-seconds 780` with the restricted `screed_app` pooled URL (`WORKER_DATABASE_URL`)                             |
| Encrypted backup (`ops/backup-repository`, in a separate **private** repository) | `SCREED_BACKUP_ENABLED` | none (repository secrets) | daily 03:41 UTC | One-snapshot dump, encrypt, store, reopen, restore on the runner, compare, retention. Set-up: `ops/backup-repository/README.md` |
| Production monitor (`monitor.yml`) | `SCREED_MONITOR_ENABLED` | `production-monitor` | hourly | API, website, admin health and Telegram webhook; deduplicated Telegram alert to `TELEGRAM_OPS_CHAT_ID`; heartbeat |

**How health judges the worker (D-094).** `OPS_WORKER_MODE=auto`, the default, takes the mode from the worker's own latest heartbeat (`worker.mode` in admin health), so no setting on the API has to match.
- *Scheduled* batches: silence between runs is normal. A batch does everything due when it starts, so a task or alert is overdue if it was due before the last **finished** batch started and still is, or has waited longer than the allowed gap.
- *Continuous* worker: a heartbeat every 10 minutes, tasks at most 15 minutes late, alerts at most 30.
- Heartbeats written before this release carry no mark and count as continuous. Expect `worker_not_running` until the first batch of the new release has run.
- Set the mode by hand only if both kinds run against one database.

A Vercel schedule can also start the scheduled worker, every two hours (off until set up): see [WORKER_SCHEDULING.md](WORKER_SCHEDULING.md).

At the end of a batch, matching and the alert tasks run once more if jobs were imported after they
ran (D-092), so the same task can appear twice in one run's summary.

**`screed-worker batch` exit codes**

| Code | Meaning                                                                                      | Response                                                                        |
| ---- | -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| 0    | All due tasks ran, or the deadline or a stop came first (the rest stay due for the next run) | None                                                                            |
| 1    | At least one task failed, or the worker stopped with an error of its own (the log ends with it, not with a summary) | A failed task retries with backoff on later runs; `tasks_failing` appears after 3 failures. For an import, see "When a failed import is reported" |
| 3    | Schema behind the code                                                                       | The run fails and no task starts. Apply the migrations (`PRODUCTION_LAUNCH.md` section 4, owner approval); the worker never does. The next run then works |
| 4    | Owner-level database credentials                                                             | Replace `WORKER_DATABASE_URL` with the `screed_app` pooled URL (`db.roles`)     |
| 5    | Database unavailable after 4 backoff retries                                                 | Neon status and compute limits; the next run retries                            |
| 6    | Alerts are switched on, but the worker has no `TELEGRAM_BOT_TOKEN`, so no alert is sent. Tasks that do not send alerts are not held back; the summary lists any that failed, because 6 replaces 1. It never replaces 3, 4 or 5, which stopped the run itself | Store the token as a secret of the `production-worker` environment, or set `SCREED_ALERTS_ENABLED` to `false`. Queued alerts are sent once by the next run |

Every code except 0 fails the scheduled run, and the run's page says why.

A run killed mid-task (timeout or cancel) leaves a task lease. The lease expires after `WORKER_LEASE_SECONDS`, and a later run claims the task again. The worker's tasks are idempotent.

**Turning the monitor on.** Environment `production-monitor` (branch `main` only, no reviewers), all required; a run names what is missing and fails:

| Name | Kind | Value |
|---|---|---|
| `SCREED_API_URL`, `SCREED_WEB_URL` | variable | The two https addresses. The API address must be the one the webhook uses |
| `TELEGRAM_OPS_CHAT_ID` | variable | The owner's numeric chat id. Open the bot and send `/start` first |
| `SCREED_ADMIN_TOKEN` | secret | Same value as `ADMIN_API_TOKEN` on the API |
| `TELEGRAM_OPS_BOT_TOKEN` | secret | The bot that sends alerts. A second bot, used only for this, still works when the product bot's token is revoked |
| `MONITOR_HEARTBEAT_URL` | secret | Ping URL of a Healthchecks.io check: period 12 hours, grace 2 hours |

Order: deploy the API that has `/v1/admin/telegram/webhook`; let one worker batch run; add the settings; set the repository variable `SCREED_MONITOR_ENABLED=true`; run the workflow by hand and check that the heartbeat arrived.

**Operations alerts on Telegram.** The monitor sends one message when problems start or change, a reminder every 6 hours while they persist, and one when everything recovers.

**Who watches the watchers.** A job that never starts cannot report itself, so the monitor and the backup both report to an outside heartbeat service, which alerts the owner when a report is late.
- The monitor's heartbeat means "the check ran and any alert was delivered", not "production is healthy". If Telegram refuses the alert, it reports a failure, so the news arrives by the second channel.
- The backup's heartbeat arrives only after the stored file was restored and compared.
- GitHub also e-mails about failed runs, and disables schedules in a public repository after 60 days without activity. The heartbeat notices that too.

**What this does not catch quickly.** GitHub starts the hourly schedule 4 to 8 hours apart. For outages within minutes, add two free UptimeRobot checks (every 5 minutes) on `/health/live` and the website's `/healthz`. Do not point them at `/health/ready` or admin health: each request would keep the database awake and use up Neon's compute hours. Vercel may challenge an outside checker; if it does, leave its protection on and rely on the monitor.

**How soon a misuse of the backup password is noticed.** The backup runs daily and its heartbeat alerts after 12 hours' grace. The monitor checks storage each time it runs, which GitHub starts 4 to 8 hours apart. Neither is on yet: turn the monitor on before or together with the backups.

**Backups.** A red run with "over half of a transfer limit" has made a good backup: `ops/backup-repository/README.md`, "When backups grow". Set-up, settings, access and limits: `ops/backup-repository/README.md`. Restoring: `RECOVERY.md` section 1. Backups never run in, or upload to, the public repository; the tool refuses.

## Metrics

- Source fetch success, duration and freshness.
- Jobs fetched, accepted, rejected, updated and deduplicated.
- Median discovery delay and stale-listing rate.
- Invalid application-link rate.
- Database compute-hours, storage, egress and query latency.
- Connection pool saturation and slow-query count.
- Notification outbox depth, retries and Telegram delivery success.
- API latency and error rate.

## Suggested Free-tier guardrails

- 60 CU-hours/month: warning.
- 80 CU-hours/month: high warning.
- Before 90 CU-hours: execute the agreed mitigation or capacity plan.

These are internal guardrails, not Neon limits or guarantees.

## Recovery

- Source failures: exponential backoff, source disable switch and visible run status.
- Worker restart: tasks are idempotent; an interrupted task's lease expires and another worker (or the restarted one) re-runs it; its orphaned `task_runs` row is closed as failed. Notifications a dead worker had claimed but not started to send are retried after their lease; one it was sending has an unknown outcome (D-097; see Telegram bot and alerts).
- Stuck task: inspect `scheduled_tasks.lease_owner/lease_expires_at`; it is reclaimed automatically after the lease. To pause a task, `UPDATE scheduled_tasks SET enabled = false WHERE task_key = '...'` (the next worker start re-enables tasks that are still planned — remove the source's approval or disable the source instead for a durable stop).
- Telegram failure: transient errors and 429s retry with backoff; a blocked bot or missing chat marks the channel `blocked` and cancels its queued alerts until the user writes to the bot again; invalid formatting fails the notification permanently; a rejected token stops delivery runs. Failed alerts can be requeued through the admin API.
- Database exhaustion: alert, stop nonessential ingestion, preserve collected work and follow the capacity decision. Do not silently drop notifications.
- Worker resilience (Batch 8): SIGTERM finishes the current task and records a clean stop; a database outage makes `run` wait and retry (5 s doubling to 300 s) instead of exiting; the worker exits 3 if the schema is behind the code. `/v1/admin/health` reports the oldest lease, unclean stops, disabled sources, revisions and storage.
- Data recovery: the runbook is `docs/RECOVERY.md` (database restore, migration failure, bad release, worker outage, notification backlog, accidental source activation, credential compromise, account-data requests). Backup, restore and verify are CI-tested on disposable PostgreSQL; nothing has been rehearsed on Neon.
- Deployment, rollback and the launch checklist: `docs/PRODUCTION_LAUNCH.md`, `docs/DEPLOYMENT.md` and `docs/LAUNCH_READINESS.md`.

## Application reminders

The application workspace (`/v1/me/applications`, web `/applications`) stores
follow-up, interview and custom reminders in `application_reminders`. They are
delivered by the existing worker task `applications:reminders` through the same
Telegram client, throttle, quiet hours, pause, time zone and retry rules as job
alerts. There is no second scheduler.

- Off by default: set `APPLICATION_REMINDERS_ENABLED=true` only after production
  Telegram delivery has been verified. Until then reminders are recorded but
  not sent, and the UI says so.
- Off for each user too, until that user turns them on in alert settings
  (`reminders_enabled`). No settings row means off, and job alerts do not turn
  them on (D-097). A `true` written by older code does not count either: the
  user's choice must be on record (audit event `application_reminders_chosen`).
  Deploy the API before setting `APPLICATION_REMINDERS_ENABLED`; choices made
  through the older API have to be made again.
- Each reminder is claimed under a lease (`FOR UPDATE SKIP LOCKED`); a lease
  left by a worker that had not started sending is retried after
  `NOTIFY_LEASE_SECONDS`.
- If Telegram's answer is lost, the reminder is sent **once** more, with a line
  saying that it may be a repeat. If that answer is lost too, it is `failed` with
  the reason `delivery_unknown` and stays visible on the application.
- A reminder is cancelled, never sent, when the application was deleted,
  archived, rejected or withdrawn, the follow-up or interview was moved or cleared, the
  interview is no longer upcoming, the user has not turned reminders on, the
  account is not active or no Telegram channel is active. All of this, and pause
  and quiet hours, is checked when it is claimed and again just before sending.
  Reminders more than 48 hours late expire; time spent in a pause does not count.
- Each run first puts back reminders whose reason for stopping has passed, such as
  a bot the user has unblocked, if they are at most 48 hours late (`restored` in
  the task details).
- After three unknown outcomes in a row the worker stops sending alerts and
  reminders for `NOTIFY_RETRY_MAX_SECONDS` (`stopped: telegram_unavailable`).
  The next scheduled run continues from the `breaker` entry in the task details.
- `/v1/admin/notifications/health` and `/v1/admin/health` have a `reminders`
  section: counts by status, the oldest one due, stale leases, possible repeats
  waiting, and for the last 24 hours what was created, sent, retried, expired, not
  confirmed, and failed or cancelled by reason. Counts and reason codes only.
- Each follow-up time and each interview time is reminded once. An unrelated
  edit, archiving and restoring, or turning reminders off and on, never sends it
  again; a new time does.
- Kinds: follow-up, interview, preparation, closing date, offer and the user's own.
  What is due together for one user goes out as one message, split only at
  Telegram's length limit. There is no daily limit.
- A reminder that failed or expired is listed as not delivered on the
  application and the dashboard. The user can send it again there; nothing is
  marked as sent before Telegram accepted it. Sending again needs reminders to
  be on. If the outcome was unknown, the message says that it may be a repeat.
- Suggested follow-up dates are computed when read and are never sent. Only a
  date the user accepted becomes a reminder. Defaults:
  `FOLLOW_UP_AFTER_APPLICATION_DAYS`=10, `FOLLOW_UP_AFTER_CONTACT_DAYS`=7,
  `FOLLOW_UP_MAX_UNANSWERED`=2 (D-086).
- Buttons open the application in the Mini App. On a follow-up reminder the user
  can also record it as sent or move it by three days from the chat.
- Messages contain the job title, company, time and the user's short reminder
  note, never private application notes, pay or reviews. Application notes are not shown in any
  admin view or log.

## Candidate profile and resume import

The candidate profile (`/v1/me/profile/*`, `/v1/me/skills`, `/v1/me/resumes`,
web `/profile`) is private to its owner: no public profile, no recruiter or
admin view. Other users' records answer 404.

- **Processing.** PDF (pypdf) and DOCX (zip + XML, DTD/entities refused,
  8 MB uncompressed and 100:1 ratio caps) are parsed in the API process by
  deterministic rules (`resume-rules-1`). Nothing is sent to an external AI or
  parsing service. Type is checked by magic bytes, size against
  `RESUME_MAX_BYTES` (2 MiB), pages ≤ 12, text ≤ 60k characters; uploads are
  throttled per user (`RESUME_UPLOADS_PER_HOUR`). The web BFF route
  `/api/resume` enforces the same size cap and same-origin check.
- **Retention.** The file and its full text are never stored. A
  `resume_documents` row keeps file name, type, size, hashes (duplicate
  detection), page count and status. Detected fields wait in
  `resume_extractions` (with confidence, rule and a ≤300-character excerpt)
  until the user accepts, edits or rejects them; finishing the review deletes
  all remaining extractions. Email addresses and phone numbers are never
  extracted.
- **Limits.** Scanned (image-only) PDFs have no text and are rejected
  (`no_text`); OCR is not offered. Unusual layouts (columns, tables, text in
  images) reduce detection. Proficiency and years are never inferred from the
  document; only the candidate sets them. Every detected item is shown for
  review before it enters the profile.
- **Career fit.** `/v1/me/career-fit*` and `/v1/me/skill-gaps` are a read-only
  layer over the unchanged matching engine. A missing skill means the profile
  does not show it, not that the candidate is unqualified; market gaps under 10
  comparable jobs are reported as insufficient data.
- **Privacy.** `/v1/me/export` includes the profile, skills, resume metadata,
  pending items and change log (field names only). Account deletion cascades to
  all of it; a resume can be deleted alone, optionally with the records it
  added. Telegram `/profile` shows completeness counts only.

## Interview preparation

- API: `/v1/me/prep` (plans, checklist, questions, STAR answers, practice). Tables from
  migration `0013_interview_prep`; all rows are owned by one user and cascade on account deletion.
- Questions and coaching are deterministic rules (`prep/questions.py` `prep-rules-1`,
  `prep/coach.py` `coach-rules-1`), not AI. A future provider plugs in through
  `QuestionProvider` in `prep/questions.py`; none is configured and no key is needed.
- Practice scores are the user's own ratings against the fixed rubric (`GET /v1/me/prep/rubric`).
  The system never scores answers.
- Reminders: no new scheduler. Interview reminders (existing `application_reminders` flow) add the
  linked plan's checklist count and a link to the plan; quiet hours, time zones and Telegram
  linking apply as before.
- Telegram: `/prep` lists plan titles, interview times and counts only, with Mini App buttons
  (`start=prep_<id>`, `prep`). It never sends answers, notes or resume content.
- Audit: `prep_events` records action, entity and field names, never content.
- Staging activation: run the bot's `configure-menu` step again so `/prep` appears in the menu;
  Mini App buttons need `PUBLIC_WEB_URL` on HTTPS and the Mini App domain set in BotFather.

## Career documents

- API: `/v1/me/documents` (resumes and cover letters, immutable versions, job comparison,
  PDF/DOCX export, submitted version per application). Tables from migration
  `0014_career_documents`; owned by one user, removed on account deletion, included in the
  account export.
- Builders are deterministic rules (`documents/builder.py`, `documents-rules-1`), not AI. Every
  generated line carries its profile source; user edits and new lines are labelled; new figures,
  skills not in the profile and unfilled placeholders are flagged before export.
- The job comparison reuses the career-fit and matching functions unchanged.
- Export uses only the standard library (no paid service). PDF uses the built-in Helvetica font,
  so characters outside Latin-1 print as "?"; DOCX keeps them.
- Telegram: `/documents` sends counts only, plus a Mini App button (`start=documents`,
  `doc_<id>`). A PDF goes to the user's own chat only when they press "Send PDF to my chat"
  (`POST .../versions/{id}/send`, 20 an hour), from the API with `TELEGRAM_BOT_TOKEN`.
- Length: generated documents are fitted to two pages (`documents/fit.py`), and longer versions
  cannot be exported or sent (`too_long`).
- Audit: `document_events` records action, entity and export format, never content.
- Staging activation: run `configure-menu` again so `/documents` appears in the menu.

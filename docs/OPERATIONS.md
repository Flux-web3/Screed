# SCREED Operations and Observability

## Production today

Read on 1 January 2027, 01:28 to 01:35 UTC, without changing anything.

| | |
|---|---|
| Website, API | `1e26c8cd` on Vercel Hobby, projects `screed` and `screed-api`. `main` never deploys by itself: `deploy.yml` and `deploy-website.yml` are started by hand and wait for the owner |
| Database | Neon Free, PostgreSQL 16, schema `0018_job_retention`, 411 MB of 1 GB |
| Worker | `worker.yml`, 12 starts a day at minute 34 of every odd hour UTC; GitHub starts them late and skips some: 8 runs between 13:25 UTC on 31 December and 01:00 UTC, all successful, 3 to 7 minutes each. It checks out `main`, not the deployed release |
| Sources | 35 on, all healthy: 15 approved, 7 of them on the owner's decision alone, and 20 whose publisher has not answered ([SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md)) |
| Alerts | Off (`SCREED_ALERTS_ENABLED`): the worker gets no bot token, so the two sending tasks are not scheduled. None was ever sent |
| Job retention | Off (`SCREED_JOB_RETENTION_ENABLED`) |
| Application reminders | Off: the workflow does not pass `APPLICATION_REMINDERS_ENABLED` on |
| Monitor, Vercel schedule | Not switched on |
| Free-plan limits that matter | Neon: 1 GB storage, 100 compute hours and 5 GB transfer a month, 10 branches, 1 manual snapshot, 6 hours of history. Vercel Hobby: non-commercial use, 60 seconds a request, monthly caps. How much of Vercel's caps is used was **not verified** |

The owner decides each time about switching any of these, and about running or pausing the worker: [HANDOFF.md](HANDOFF.md#what-needs-the-owners-approval-each-time).

## Processes

- Web (Next.js, `apps/web`): serves the website and Mini App and holds no state. `npm ci && npm run build && npm run start`. It needs `SCREED_API_URL`, `NEXT_PUBLIC_SITE_URL` and, behind a proxy such as Vercel's, `SCREED_TRUST_PROXY_HEADERS=true`. See apps/web/README.md.
- API: interactive requests only; keep request work bounded.
- Worker: scheduled ingestion, matching, verification and Telegram notifications.
- Database: shared Neon PostgreSQL.
- Telegram: Bot API webhook or controlled polling according to deployment configuration.

## Website and Mini App (Batch 5)

What a new installation needs (production has it, on Vercel):

1. Host the web service on HTTPS at the public origin. Set:
   - `NEXT_PUBLIC_SITE_URL` to that origin, and the API's `APP_BASE_URL` to the same value (email links);
   - the API's `PUBLIC_WEB_URL` to the same value ("View on SCREED" buttons).
2. Point `SCREED_API_URL` at the API's public https address. Set:
   - `SCREED_TRUST_PROXY_HEADERS=true` on the web service;
   - `API_TRUST_PROXY_HEADERS=true` on the API;
   - the same random `SCREED_CLIENT_IP_RELAY_SECRET` / `API_CLIENT_IP_RELAY_SECRET` on both (Batch 7, D-051).

   Together these make rate limits apply per visitor. See `docs/PRODUCTION_LAUNCH.md`, section 2.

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
screed-ingest list                    # registered connectors and authorization state
screed-ingest run fixture_board_a     # one run now; prints a JSON run report
```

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

Preferred: `POST /v1/admin/sources/{source_key}/status` with `{"enabled": false, "reason": "provider incident"}` (reason required, 3–500 characters, stored in `sources.disabled_reason` with `enabled_changed_at`; logged at WARNING). Re-enable with `{"enabled": true}`; enabling a live source that is not approved in code returns 409. **When a publisher or employer objects,** add `"take_down": true` to the disabling request: every listing of the source loses its text and link at once, jobs that no other source lists are closed, and the answer says how many (`listings_taken_down`, `jobs_closed`). Users who saved such a job keep its title. Switching the source on again brings back what it still lists. The flag is preserved across re-registration. Direct SQL (`UPDATE sources SET is_enabled = false …`) still works in an emergency.

### An import failed with `storage_limit`
No import starts while the server's databases hold `INGESTION_STORAGE_STOP_MB` (900 MB) or more: Neon Free stops at 1 GB, and a full database would also stop sign-ins and applications. Everything except imports keeps working. `GET /v1/admin/health` shows the size under `storage`. Room comes from job retention (`SCREED_JOB_RETENTION_ENABLED`, off), which is the owner's decision. Do not raise the limit on the Free plan.

### Job retention (off)

`GET /v1/admin/job-retention` shows what retention would remove now, by source and age, and how many jobs user records hold. It changes nothing; `?days=60` and `?undated_days=14` try other periods. The daily `maintenance:prune` task runs the removal, in batches of 500 and at most 10,000 jobs a day, only while `SCREED_JOB_RETENTION_ENABLED` is `true`.

- **Before switching it on** (owner's decision): read the dry run, and take a restore point. Removed jobs come back only from one.
- **Freed space is reused, not returned.** The database stops growing; its size does not drop.
- **Going back to a release before `0018_job_retention`:** imports run the code on `main`, not the deployed one.
  - The API or website alone can go back at any time. The worker still reads `removed_listings`.
  - Before `main` itself goes back, set `SCREED_JOB_RETENTION_ENABLED` to `false`. The older code reads the same switch, but it knows neither the 30-day rule nor the marks of hidden and viewed jobs, and would delete such jobs once they are closed.
  - Older code on `main` stores removed listings again if their source still lists them. One without a date, or with its old one, is not offered; one its source has dated anew is offered as new.
  - Never downgrade the migration: `removed_listings` would be lost.

### Live sources (Batch 6)

35 sources are on in production; the list is in [SOURCES.md](SOURCES.md#current-status-1-january-2027). Jobicy and nine more, and the Nigerian sources but MyJobNigeria on the owner's decision (D-140), are approved in code. So are the sources of D-157. A source that is built but not approved, or withheld (`WITHHELD_SOURCES`: `myjobnigeria`, D-183), is refused on every path, the switch with 409 also when the request carries `"acknowledge_open_permission": true`. Each refused request is logged as `source enable refused`, with the source and the reason. If its row is switched on in the data, for example by a restore, `/v1/admin/health` fails with `source_enabled_without_approval` and it still does not run. Of the sources in `OPEN_PERMISSIONS` (23 keys), 20 are on; the switch asks for the acknowledgement, and `/v1/admin/health` lists one that is on under `enabled_with_open_permission`. An approved source stays off until an operator enables it; a release or a worker start never does (D-107). Order and checks: [GLOBAL_DISCOVERY.md](GLOBAL_DISCOVERY.md). Activation follows `docs/SOURCES.md` → "Activation procedure" (owner approval → `APPROVED_SOURCES` code change → configuration → deploy → verify in `/v1/admin/sources` → enable). Check before and after enabling:

- `GET /v1/admin/sources`: `not_runnable_reason` (`source_not_approved`, `credentials_missing`, `source_disabled`, `fixture_not_allowed`, `not_registered` for a row whose connector is no longer configured), `credentials_configured` (presence only, never values), `full_snapshot`, `min_run_interval_seconds`, listing counts (`present`, `missing`, `stale_jobs`, `closed_jobs`) and the latest run with its rejection reasons.
- Alerting in admin health: see "When a failed import is reported" below. In the log, three consecutive failed runs set `health_status=failing` and log one ERROR record `source is failing` with `alert=source_failing` and the `source_key`; route that log field to the on-call channel. A run refused by a gate creates no run row and no failure.
- Rate limits: each connector declares a per-minute limit (Greenhouse/Lever 30, Adzuna 20, Jobicy 30) and waits for `Retry-After` up to `INGESTION_RETRY_MAX_DELAY_SECONDS` (30 s); `sources.rate_limit_per_minute` can only tighten it.
- Time between imports: Jobicy allows one import start an hour. SCREED refuses a start within 61 minutes of the last one, whatever started either and however the last one ended (D-093). Nothing is recorded in `source_runs` for a refused start; the worker task ends `skipped` with `too_soon` and runs at the first permitted time.
- Waits Jobicy asks for (HTTP 429 or any `Retry-After`) are kept in full and saved as `not_before` in `sources.sync_state`, so restarts, the command line and "run now" keep them too. The import's error summary says "no request before …". There is no override: ending a wait early would break Jobicy's instructions. If Jobicy confirms that a wait was sent by mistake, the owner can remove that one key from the row.

### Remove personal addresses from stored jobs
New imports are cleaned (`ingestion/contacts.py`). This is for jobs stored before that and no longer in Jobicy's feed. **Needs the owner's approval; not run so far.** Do it between two scheduled imports, after the release has imported Jobicy once, and with alert delivery off.

It runs from a checkout of the released commit, in `apps/api`, with `DATABASE_URL` set to the database owner's direct connection for this one command (the application's role cannot create a table). It applies the same rules as an import: e-mail addresses, phone numbers, and WhatsApp and Telegram contacts.

1. **Look.** `python -m screed_api.ingestion.contact_cleanup check jobicy` only reads. It prints how many jobs are affected and a checksum of all jobs. Keep both.
2. **Clean.** `python -m screed_api.ingestion.contact_cleanup apply jobicy --expect <that number>`. One transaction, which commits only if the number is still right, no contact is left and every other job has the same checksum as before. Otherwise nothing changes and it says why. Imports wait while it runs.
3. **Compare.** `checksum_before` must be the checksum from step 1, unless an import ran in between. Check a few jobs on the website.
4. **To undo:** `... contact_cleanup undo jobicy`. It puts the old text back, and its checksum is then the one from step 1. A job that was imported again since keeps its newer text and is counted in `imported_again_or_gone`. If the worker has run since, its other changes make the checksum differ.
5. **After seven days at most:** `... contact_cleanup forget jobicy`. Until then the table `contact_cleanup_undo` still holds the addresses, and so do the restore points until they expire.

The search index follows by itself (a generated column). Nothing else changes: not the job, its link, its credit, its closing date or its matches. Where a detail had also reached a field taken from the text, the worker works that field out again. That can count as a changed job for someone who was already alerted to it, which is why delivery stays off meanwhile.

Rehearsed on 24 December on a copy of 13,685 really imported jobs, with made-up contacts added to 85 of them. 80 changed; in the other five the made-up number followed a line about accommodation requests, where numbers are kept on purpose. Every other job was unchanged, and after the undo the checksum of all jobs was the original one. `apply` took 24 seconds there; production holds about a seventh of that.

## Running the worker (Batch 2)

From `apps/api` with `DATABASE_URL` set:

```bash
screed-worker run      # long-running process (deploy as a separate background worker)
screed-worker once     # run every task due now, print a JSON report, exit (cron-style / CI)
screed-worker status   # schedules, last outcomes and worker heartbeats as JSON
```

`run` handles SIGTERM/SIGINT gracefully: it finishes the current task, records a stopped heartbeat and exits. Several workers may run at once; each task is leased with `FOR UPDATE SKIP LOCKED`, and a lease that outlives `WORKER_LEASE_SECONDS` (default 7200) is reclaimed by another worker, whose claim closes the orphaned `task_runs` row as `failed`.

### Schedules

| Task key                    | Default interval              | Setting                                                                 | Does                                                                                                                                                                                                     |
| --------------------------- | ----------------------------- | ----------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ingest:<source_key>`       | 60 min                        | `WORKER_INGESTION_INTERVAL_MINUTES`                                     | One ingestion run. Fixture sources only where fixtures are allowed and `WORKER_SCHEDULE_FIXTURE_SOURCES=true`; live sources only when approved in code (they still need `sources.is_enabled`).           |
| `maintenance:lifecycle`     | 60 min                        | `WORKER_LIFECYCLE_INTERVAL_MINUTES`                                     | Expire/stale/close/reopen jobs (`LIFECYCLE_STALE_AFTER_HOURS`=72, `LIFECYCLE_CLOSE_AFTER_DAYS`=21). Also takes away dates that are not publication dates, and dates unchanged reposts by their first advert (D-165).                                                                                                      |
| `maintenance:reclassify`    | 6 h                           | `WORKER_RECLASSIFY_INTERVAL_MINUTES`                                    | Re-enrich jobs whose `classifier_version` is missing or outdated, in batches of 500. Matches are worked out again only for jobs whose facts changed (D-176). See "New classification rules" below. |
| `maintenance:recover_runs`  | max(1 h, stale-run threshold) | —                                                                       | Mark ingestion runs without a recent heartbeat `failed/abandoned`.                                                                                                                                       |
| `maintenance:prune`         | 24 h                          | `WORKER_HISTORY_RETENTION_DAYS`=30, `SECURITY_AUDIT_RETENTION_DAYS`=365 | Delete old `task_runs`, old runs' rejection samples, expired/used auth sessions and tokens, and old audit events. Never catalogue rows.                                                                  |
| `maintenance:matching`      | 60 min                        | `MATCH_REFRESH_INTERVAL_MINUTES`                                        | Recalculate stored matches for due preference profiles (Batch 3).                                                                                                                                        |
| `notifications:maintenance` | 60 min                        | `NOTIFY_HISTORY_RETENTION_DAYS`=180                                     | Expire overdue alerts, recover expired delivery leases, prune Telegram updates (7 d), link challenges (30 d), transitions (90 d) and finished notifications; queue health in the task details (Batch 4). |
| `notifications:generate`    | 15 min                        | `NOTIFY_GENERATE_INTERVAL_MINUTES`                                      | Queue alerts for new eligible matches. **Only scheduled when `TELEGRAM_BOT_TOKEN` is set.**                                                                                                              |
| `notifications:deliver`     | 5 min                         | `NOTIFY_DELIVERY_INTERVAL_MINUTES`                                      | Send due alerts (≤ `NOTIFY_DELIVERY_MAX_PER_RUN` 500, ≤ `NOTIFY_DELIVERY_TIME_BUDGET_SECONDS` 240). **Only scheduled when `TELEGRAM_BOT_TOKEN` is set.**                                                 |
| `applications:reminders`    | 5 min                         | `NOTIFY_DELIVERY_INTERVAL_MINUTES`                                      | Send due application follow-up and interview reminders. **Only scheduled when `TELEGRAM_BOT_TOKEN` is set and `APPLICATION_REMINDERS_ENABLED=true` (default false).**                                    |
| `applications:review` | 15 min | `APPLICATION_REVIEW_REMINDERS_ENABLED` | Ask users who did not look at their applications all day to review them: 19:00-23:00 and 08:00-12:00 in their time zone (D-170). **Only scheduled when `applications:reminders` is and this is `true` (default false).** |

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
| `POST /v1/admin/jobs/{job_id}/withdraw` | Take one job down with all its listings: `{"operator": "…", "note": "…"}`. No import brings it back, and its open reports are settled. 409 when there is nothing to take down. It cannot be undone from the console. |
| `GET /v1/admin/runs?source_key=&status=&limit=` | Recent ingestion runs with all counters.                                                                                                                                                                                                                                   |
| `GET /v1/admin/runs/{id}/rejections`            | Recorded rejection samples with reason codes.                                                                                                                                                                                                                              |
| `GET /v1/admin/worker`                          | Schedules, recent task runs and worker heartbeats.                                                                                                                                                                                                                         |
| `GET /v1/admin/jobs/quality`                    | Quality-score buckets, quality-flag counts and the number of jobs not yet classified by the current version.                                                                                                                                                               |

### An older job is still open (D-165)
A job leaves search and alerts 30 days after its original publication. Only what the **employer** says about that one vacancy keeps it or brings it back:

1. Find the statement: in writing to SCREED, on the employer's own careers page, or in the employer's own announcement. A board that still lists the job, a newer "updated" date, the same advert posted again, or the advert itself do not count and are refused where the API can tell.
2. `POST /v1/admin/jobs/{job_id}/recruitment-evidence` with `kind` (`applications_open` or `new_round`), `basis` (`employer_statement`, `employer_careers_page` or `employer_announcement`), `source` (who said it), `reference` (the https address, or where the written statement is kept), `statement` (the words), `verified_at` and `operator`. A `new_round` also needs `round_label` and `round_started_at`.
3. `GET` on the same address shows the job's dates and every record.

`applications_open` keeps the job for 30 days from `verified_at`. `new_round` has a start date of its own, `round_started_at`: the job is offered for 30 days from it, shows "Recruiting again since" and can bring an alert about a match within 7 days of it. Saved searches have the same limit. To correct a round, withdraw the record and record it again with the same name or the same start day: nobody is alerted twice, and a waiting alert about a round that stays withdrawn is not sent (D-175). If both the name and the start day change, it counts as another round and can alert again. Neither makes the advert new (D-174): the original publication date, the freshness of a match, the "Date posted" filter and the order by date posted stay as they were. An advert without a publication date does not get one: it comes after all dated ones and brings no alert about a match. While the record stands, matching evaluates the job for every profile beside the newest `MATCH_MAX_CANDIDATES`. No limit is enforced on such jobs, so record only what was checked. The API cannot check that the words are true: the operator answers for that. A mistake is withdrawn, never deleted: `POST /v1/admin/recruitment-evidence/{evidence_id}/withdraw` with `operator` and `reason`.

### Accounts (Batch 3)

- Disable or re-enable an account (revokes its sessions on disable):
  `curl -X POST -H "Authorization: Bearer $ADMIN_API_TOKEN" -H 'Content-Type: application/json' -d '{"status":"disabled"}' $API/v1/admin/users/<user_id>/status`
- Give an account the owner's role, which opens the owner's dashboard (`/owner`). The account must have confirmed the e-mail address, or be the one linked to the Telegram id:
  `curl -X POST -H "Authorization: Bearer $ADMIN_API_TOKEN" -H 'Content-Type: application/json' -d '{"provider":"telegram","subject":"<telegram id>"}' $API/v1/admin/owners`
  `GET /v1/admin/owners` lists the owners and `DELETE /v1/admin/owners/<user_id>` takes the role away. It ends at once, in open sessions too.
- No email provider is configured: verification and reset emails are **not sent** (the `NullMailer` logs only the message kind). Keep `AUTH_REQUIRE_VERIFIED_EMAIL=false` until a provider is approved and wired.
- Security events: `SELECT event_type, count(*) FROM security_audit_events WHERE created_at > now() - interval '1 day' GROUP BY 1;` — a spike in `login_failed`/`login_blocked` indicates credential stuffing.
- Match freshness: `SELECT count(*) FILTER (WHERE matches_computed_at IS NULL) AS never, count(*) FILTER (WHERE matches_fingerprint IS DISTINCT FROM fingerprint) AS stale FROM preference_profiles WHERE is_active;`

### Duplicate review and reprocessing

- Exact matches (the same job-specific URL from two providers for one company)
  merge automatically at ingestion.
- The `maintenance:duplicates` task, which also runs before every alert generation,
  merges near-certain copies itself (`decided_by` = `system:dup-v2`; the rule is D-107).
- Everything else is evidence only. The task queues pairs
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


### New classification rules
A release with another `CLASSIFIER_VERSION` or matching version needs no command.

- **Jobs** are classified again by `maintenance:reclassify` (up to 10,000 every 6 hours by default, in batches of 500) or, sooner, when their source is imported again. Until then a job keeps its former labels. `GET /v1/admin/jobs/quality` counts only jobs with no version at all, so count progress with `SELECT classifier_version, count(*) FROM jobs GROUP BY 1`.
- **Matches** of every profile are worked out again in full, because the matching version is part of each stored match.
- **To measure the rules:** `python scripts/evaluate_classification.py [file] --errors` in `apps/api` with `PYTHONPATH=src`. It reads files only.
- **Going back** to the version before needs no change to the database. It classifies the jobs again by its own rules. It does not know `source_value`, so for a job whose title overruled the label that label is lost until the source sends a changed advert.

## Telegram bot and alerts (Batch 4)

The bot `@ScreedAi_bot` is live, with its webhook and Mini App. **Delivery of alerts has never run against Telegram:** it is off and tested only against a mocked Bot API. The steps are for a new bot or a changed address. Each changes a live service and needs the owner's approval.

1. Create the bot with @BotFather (owner), then set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME`, a random `TELEGRAM_WEBHOOK_SECRET` (1–256 of `A-Z a-z 0-9 _ -`) and `PUBLIC_WEB_URL` on the API **and** worker services. Never commit them.
2. Deploy the API over HTTPS, then from `apps/api` with the same environment:
   ```bash
   screed-telegram me                 # verifies the token (prints id and username only)
   screed-telegram set-webhook https://<api-host>/v1/telegram/webhook
   screed-telegram webhook-info       # url, pending updates, last error (never the token)
   screed-telegram delete-webhook     # rollback
   ```
   `set-webhook` sends the secret token and restricts updates to `message` and `callback_query`.
3. Live smoke test: link a test account (`POST /v1/me/telegram/link`, open the deep link), send `/settings`, enable alerts, let `notifications:deliver` run, and confirm the message arrives and the row is `sent` with a `provider_message_id`.

Linking: `POST /v1/me/telegram/link` → `https://t.me/<bot>?start=<code>` (10 minutes, single use). Unlinking: `DELETE /v1/me/telegram` or `/unlink` in the bot.

Alert lifecycle: `pending` (due) or `scheduled` (digest, quiet hours, pause) → `processing` (leased, 5 min) → `sent` | `retrying` (backoff 60 s ×2 up to 1 h, `retry_after` wins) | `failed` (permanent error or 6 attempts) | `cancelled` (alerts off, unlinked, account disabled, job closed; for update alerts also `change_reverted` and `no_longer_matching`) | `expired` (not deliverable before `expires_at`). Every change is in `notification_transitions`.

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

Duplicate risk: delivery is at-least-once. If a worker dies between Telegram accepting a message and the outcome commit, the lease (`NOTIFY_LEASE_SECONDS`, 300) expires and the alert is sent again; such rows show `lease_expired` in their transitions.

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

*Written before the launch. Production runs in batches, 12 starts a day; see "Production today".* Start with configurable 30–60 minute batches during development and beta. Tune per-source cadence to source rules, freshness needs and measured Neon consumption. Do not hard-code a universal 15-minute fetch cadence before measuring.

## Health and observability (Batch 7)

- `GET /health/live`: the process is up; no database access. Use it for platform health checks.
- `GET /health/ready`: the database answers `SELECT 1`, and `alembic_version` equals the code's migration head.
  - It returns 200 with `"status": "ready"`, or 503 with `"status": "not_ready"` and `checks.database` set to `unavailable` or `checks.migrations` set to `pending`, `ahead`, `not_migrated` or `unknown`.
  - Statement timeout 2 s; errors are logged by class name only.
  - Poll it sparingly on Neon: every query resumes a suspended compute.
- `GET /v1/admin/health` (admin token) returns `ok`, `degraded` or `failing` with reasons:
  - `worker_not_running` (continuous worker silent for 10 min); `worker_runs_missing` (no finished batch in 12 h); `tasks_overdue`; `task_leases_expired`; `tasks_failing` (3+ consecutive failures);
  - `sources_failing` (3+ in a row); `source_blocked`, `source_waiting`, `source_import_failed` (the first time, D-096); `no_live_source` (D-101); `notification_backlog`; `notification_leases_expired`; `notifications_failed_24h`;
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

Free-plan caveat: the hourly check wakes Neon with its admin-health queries. That is roughly 24 short Neon wake-ups a day. Lower the schedule if compute hours run short.

| Reason                                                                              | Severity | First response                                                                                                                                                                                                                                                                                    |
| ----------------------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `api_unreachable` (monitor)                                                         | failing  | Open the Vercel project `screed-api`: is the latest production deployment ready, or the project paused? Check its runtime logs by request ID.                                                    |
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
| `notification_backlog` / `notification_leases_expired` / `notifications_failed_24h` | degraded | `RECOVERY.md` section 5 (notification backlog).                                                                                                                                                                                                                                                   |
| `database_size_high`                                                                | degraded | Check `storage.largest_tables` in admin health. Confirm the prune task runs. Unexpected growth from one source: disable it. Capacity increase is an owner decision.                                                                                                                               |
| `large_objects_found` | degraded | Treat the backup password as stolen: `RECOVERY.md` section 7, "The backup password was changed or stolen". Its query names the owner; another role as owner means that role's password. |
| `web_unreachable` (monitor)                                                         | failing  | The website's `/healthz` did not answer 200 within the wait. Check the Vercel project `screed`.                                                                                                                                            |
| `worker_runs_missing` | failing | Scheduled worker: no batch **finished** within `OPS_WORKER_MAX_GAP_MINUTES` (default 720: GitHub starts free schedules hours late). Open the **Scheduled worker** workflow: disabled (`SCREED_WORKER_ENABLED`), failing (exit codes below), killed mid-run, or skipped by GitHub. Run it manually to recover. |
| `ingestion_stale`                                                                   | degraded | An enabled live source has no successful ingestion for `OPS_INGESTION_STALE_HOURS` (default 36). `ingestion.stale_enabled_sources` names it; check `/v1/admin/sources` and the worker's ingestion task.                                                                                           |
| `api_server_errors`                                                                 | degraded | Search the logs for `"status": 5` around the time; use request IDs. A new release causing it: roll back (`PRODUCTION_LAUNCH.md` section 9).                                                                                                                                                       |

## Operations automation (GitHub Actions, free)

The worker and the monitor run only for `main`, only after the owner opts in with a repository variable, and each uses its own GitHub environment (deployment branch `main` only, no required reviewers, so scheduled runs are not held). None runs from a pull request. The backup runs in its own private repository.

| Workflow                                | Opt-in variable          | Environment          | Schedule        | What it does                                                                                                                            |
| --------------------------------------- | ------------------------ | -------------------- | --------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Scheduled worker (`worker.yml`)         | `SCREED_WORKER_ENABLED`  | `production-worker`  | every two hours | `screed-worker batch --max-seconds 780` with the restricted `screed_app` pooled URL (`WORKER_DATABASE_URL`)                             |
| Daily encrypted backup of user data, not set up (`ops/backup-repository`, in a separate **private** repository; the full backup before a release is another workflow: [RECOVERY.md](RECOVERY.md#full-encrypted-backup-before-a-release)) | `SCREED_BACKUP_ENABLED` | none (repository secrets) | daily 03:41 UTC | One-snapshot dump, encrypt, store, reopen, restore on the runner, compare, retention. Set-up: `ops/backup-repository/README.md` |
| Production monitor (`monitor.yml`) | `SCREED_MONITOR_ENABLED` | `production-monitor` | hourly | API, website, admin health and Telegram webhook; deduplicated Telegram alert to `TELEGRAM_OPS_CHAT_ID`; heartbeat |

**How health judges the worker (D-094).** `OPS_WORKER_MODE=auto`, the default, takes the mode from the worker's own latest heartbeat (`worker.mode` in admin health), so no setting on the API has to match.
- *Scheduled* batches: silence between runs is normal. A batch does everything due when it starts, so a task or alert is overdue if it was due before the last **finished** batch started and still is, or has waited longer than the allowed gap.
- *Continuous* worker: a heartbeat every 10 minutes, tasks at most 15 minutes late, alerts at most 30.
- Heartbeats written before this release carry no mark and count as continuous. Expect `worker_not_running` until the first batch of the new release has run.
- Set the mode by hand only if both kinds run against one database.

A Vercel schedule can also start the scheduled worker, every two hours (off until set up): see [WORKER_SCHEDULING.md](WORKER_SCHEDULING.md). The same page says how to be told when the worker stops ("Missed runs").
**Imports in a batch.** A batch starts with the imports that are due and runs up to
`WORKER_IMPORT_CONCURRENCY` (default 4, at most 5) of them side by side; everything else follows, one
after another (D-149).

- The Nigerian sources go first (`IMPORT_FIRST` in `worker/tasks.py`), then the longest overdue.
- Two sources of the same provider (`provider_family`, for example the four MyJobMag sites) never run together, so its rate limit holds.
- An import makes no further request after `INGESTION_MAX_SECONDS_PER_RUN` (default 300) and ends as
  `partial` with `time_limit_reached`. What it stored stays.
- Imports start only while a slow one could still end before the deadline. The rest stay due.
- A source that was switched on since its task last ran is due at the next worker start. Its own
  minimum interval still applies.
- The batch uses one database connection per import and one more.

At the end of a batch, matching and the alert tasks run once more if jobs were imported after they
ran (D-092), so the same task can appear twice in one run's summary.

**`screed-worker batch` exit codes**

| Code | Meaning                                                                                      | Response                                                                        |
| ---- | -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| 0    | All due tasks ran, or the deadline or a stop came first (the rest stay due for the next run) | None                                                                            |
| 1    | At least one task failed                                                                     | It retries with backoff on later runs; `tasks_failing` appears after 3 failures. For an import, see "When a failed import is reported" |
| 3    | Schema behind the code                                                                       | The run fails: nothing was imported. Run the deploy workflow (migrations)       |
| 4    | Owner-level database credentials                                                             | Replace `WORKER_DATABASE_URL` with the `screed_app` pooled URL (`db.roles`)     |
| 5    | Database unavailable after 4 backoff retries                                                 | Neon status and compute limits; the next run retries                            |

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
- Worker restart: tasks are idempotent; an interrupted task's lease expires and another worker (or the restarted one) re-runs it; its orphaned `task_runs` row is closed as failed. Notifications leased by a dead worker are retried after their lease (at-least-once; see Telegram bot and alerts).
- Stuck task: inspect `scheduled_tasks.lease_owner/lease_expires_at`; it is reclaimed automatically after the lease. To pause a task, `UPDATE scheduled_tasks SET enabled = false WHERE task_key = '...'` (the next worker start re-enables tasks that are still planned — remove the source's approval or disable the source instead for a durable stop).
- Telegram failure: transient errors and 429s retry with backoff; a blocked bot or missing chat marks the channel `blocked` and cancels its queued alerts until the user writes to the bot again; invalid formatting fails the notification permanently; a rejected token stops delivery runs. Failed alerts can be requeued through the admin API.
- Database exhaustion: alert, stop nonessential ingestion, preserve collected work and follow the capacity decision. Do not silently drop notifications.
- Worker resilience (Batch 8): SIGTERM finishes the current task and records a clean stop; a database outage makes `run` wait and retry (5 s doubling to 300 s) instead of exiting; the worker exits 3 if the schema is behind the code. `/v1/admin/health` reports the oldest lease, unclean stops, disabled sources, revisions and storage.
- Data recovery: the runbook is `docs/RECOVERY.md` (database restore, migration failure, bad release, worker outage, notification backlog, accidental source activation, credential compromise, account-data requests). Backup, restore and verify are CI-tested on disposable PostgreSQL; nothing has been rehearsed on Neon.
- Deployment and rollback: `docs/PRODUCTION_LAUNCH.md`.

## Application reminders

The application workspace (`/v1/me/applications`, web `/applications`) stores
follow-up, interview and custom reminders in `application_reminders`. They are
delivered by the existing worker task `applications:reminders` through the same
Telegram client, throttle, quiet hours, pause, time zone and retry rules as job
alerts. There is no second scheduler.

- Off by default: set `APPLICATION_REMINDERS_ENABLED=true` only after production
  Telegram delivery has been verified. Until then reminders are recorded but
  not sent, and the UI says so.
- Each reminder is claimed under a lease (`FOR UPDATE SKIP LOCKED`); a lease
  left by a crashed worker is retried after `NOTIFY_LEASE_SECONDS`.
- At claim time a reminder is cancelled, never sent, when the application was
  deleted, rejected or withdrawn, the interview is no longer upcoming, the user
  turned reminders off (`reminders_enabled` in alert settings), the account is
  not active or no Telegram channel is active. Reminders more than 48 hours late
  expire.
- Messages contain the job title, company, time and the user's short reminder
  note, never private application notes. Application notes are not shown in any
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

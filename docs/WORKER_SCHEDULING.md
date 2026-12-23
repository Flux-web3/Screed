# Worker scheduling runbook

How the background worker is started, and how to set up, watch, repair and switch off the Vercel schedule. Decision: D-079.

**Status: built, not active.** Nothing dispatches until the owner completes "Setup".

## How it works

| | Vercel schedule (main) | GitHub schedule (fallback) |
|---|---|---|
| Defined in | `apps/web/vercel.json`, `schedules.production-worker` | `.github/workflows/worker.yml`, `on.schedule` |
| Expression | `10 */2 * * *` UTC; Vercel starts it up to 15 minutes later on Hobby | `4,34 * * * *`; GitHub starts it hours late or not at all under load |
| Run name | `Scheduled worker (Vercel schedule <execution ID>)` | `Scheduled worker (GitHub schedule)` |
| GitHub event | `workflow_dispatch` | `schedule` |
| Recorded origin | `vercel_schedule` | `github_schedule` |

A run started by hand is named `Scheduled worker (manual)` and recorded as `manual`.

1. Vercel invokes the private function `internal/dispatch-worker` of the website project. Its only trigger is the scheduler, so it has no public URL. Outside Vercel production it answers 404.
2. The function asks GitHub to start `worker.yml` on `main`. Repository, workflow and branch are fixed in the code. It does nothing else: no ingestion, no database, no Telegram.
3. The workflow runs `screed-worker batch` exactly as before: restricted `screed_app` role, 13-minute limit, source intervals, retries, and alerts only with `SCREED_ALERTS_ENABLED`.

**No overlap.** All origins share the concurrency group `production-worker`: one run at a time, and at most one waiting. When another arrives, GitHub cancels the older *waiting* run (shown as cancelled); that is harmless, because the newer one does the same work. If two runs ever did overlap, task leases in the database let only one take each task.

## Environment variables

Vercel → website project (`screed`) → Settings → Environment Variables. **Production** only.

| Name | Value | Type |
|---|---|---|
| `SCREED_WORKER_DISPATCH_TOKEN` | Fine-grained GitHub token (below) | **Secret** (write-only; older screens call it Sensitive) |
| `SCREED_WORKER_TRIGGER_ENABLED` | `true` to switch on; anything else is off | Config |

Vercel's own `VERCEL_ENV` must be available: Environment Variables → "Enable access to System Environment Variables". Without it the function answers 404 and starts nothing.

No new GitHub secret or variable is needed. `SCREED_WORKER_ENABLED` must stay `true`; otherwise GitHub creates the run and skips its job.

## Setup (owner)

1. **Create the token.** GitHub → Settings → Developer settings → Fine-grained tokens → Generate new token.
   - Resource owner: `Flux-web3`. Repository access: *Only select repositories* → `Screed`.
   - Repository permissions: **Actions: Read and write**. Leave everything else at "No access" (GitHub adds Metadata: read-only).
   - Expiry: 90 days or less. Put the renewal date in your calendar.
2. **Store both variables** as above. Never paste the token into chat, an issue or a file.
3. **Merge** the pull request, then run **Deploy production** and approve it. New variables reach only a new deployment, and a new production schedule is active as soon as it is deployed. The switch decides whether it does anything.
4. **Test once.** Vercel → website project → Observability → Schedules → `production-worker` → *Run Schedule*. Then check the items under "Monitoring".
5. **Wait for one automatic run** and check it the same way. A manual test does not prove the schedule.

**What the token can do.** GitHub has no permission for "start this one workflow". `Actions: write` on this repository also allows cancelling, re-running and deleting runs, disabling workflows, starting other workflows, and **deleting stored artifacts, which is where `backup.yml` keeps the encrypted database backups once it is switched on**. It can also re-run a workflow from the last 30 days with its old code. Treat a leak as a risk to backups: revoke the token, then check that the backups are still there (`docs/RECOVERY.md`). It cannot read secrets, decrypt a backup or change code. `deploy.yml` and `telegram.yml` still wait for approval in the `production` environment, and giving that approval needs the separate Deployments permission, which this token does not have. The function refuses classic tokens (`ghp_…`), which cannot be limited to one repository.

**Alternatives considered.** Starting a workflow always needs `Actions: write`, whatever kind of token is used:

| Credential | Reach if misused | Lifetime | Verdict |
|---|---|---|---|
| Fine-grained token (as built) | `Actions: write` on this repository, acting as the owner | Up to 90 days | Works; stored in Vercel, renewed by hand |
| Own GitHub App, key in Vercel | The same, acting as the app | Tokens one hour, but the stored key never expires | No better than the first unless the key is kept elsewhere |
| GitHub App through Vercel Connect | The same, acting as the app | One-hour tokens; nothing stored in the project | Safest of these; needs a small code change and the owner's approval |
| `repository_dispatch` | `Contents: write`: can push code | | Rejected |
| An issue event that starts a relay workflow | `Issues: write` only | | Least reach, but adds a workflow that public activity can trigger, and GitHub never confirms the run to the caller |

## Monitoring

- **Vercel**, Schedules → `production-worker`: each run and its status. 200 means GitHub confirmed a workflow run; anything else means none was confirmed. While the switch is off, every run shows as failed (503, `disabled`).
- **Vercel logs** (kept one hour on Hobby): one `worker_trigger` line with outcome, execution ID, scheduled and received time, attempts and GitHub run ID.
- **GitHub → Actions → Scheduled worker**: the run name shows the origin, the conclusion shows completion, and the run summary shows the trigger and what each source imported. "No source was due" is a normal result.
- **Database** (kept 30 days): every task run stores its trigger, and `worker_id` starts with `gha-<run ID>-<attempt>`.

```sql
SELECT started_at, task_key, status,
       details->'trigger'->>'origin'        AS origin,
       details->'trigger'->>'scheduled_at'  AS scheduled_at,
       details->'trigger'->>'received_at'   AS received_at,
       details->'trigger'->>'github_run_id' AS github_run_id,
       details->>'inserted' AS inserted, details->>'updated' AS updated
FROM task_runs WHERE task_key LIKE 'ingest:%' ORDER BY started_at DESC LIMIT 20;
```

A run with nothing due leaves no task run; its GitHub summary and its row in `worker_heartbeats` are the record. `worker_runs_missing` in admin health reports when no origin has run for `OPS_WORKER_MAX_GAP_MINUTES` (default 720). Once this schedule has proved itself, 300 is a sensible value.

**Nothing notifies you by default.** Vercel's alerts need a paid plan, and Vercel does not retry a failed run. To be told when the worker stops, switch on the existing `monitor.yml` (`SCREED_MONITOR_ENABLED`, `docs/OPERATIONS.md`). It runs on GitHub's schedule, so a warning can be hours late. Until then, check the Schedules page.

| Outcome | Meaning | Action |
|---|---|---|
| `dispatched` | GitHub named the run it created | None |
| `already_dispatched` | Vercel delivered the same occurrence twice | None |
| `disabled` | The switch is not `true` | Expected while it is off; otherwise switch on and redeploy |
| `stale` | Delivered over two hours late; the next occurrence covers it | None unless it repeats |
| `not_configured` | Token missing, malformed or classic | Fix the token, redeploy |
| `rejected` | GitHub refused. 401: expired or revoked. 403/404: wrong permission or repository. 422: workflow disabled, or its inputs do not match. 429: rate limit | Fix the cause; the next occurrence tries again |
| `unconfirmed` | No confirmation. After a timeout or 5xx it looked for the run and asked once more; an acceptance without a run ID is never repeated | Check GitHub Actions and githubstatus.com |

## Import interval

**The worker is triggered every two hours; Jobicy is imported about every 3.5 hours, roughly seven times a day.** Both are intended.

An import becomes due two hours after the previous one *finished*. The next trigger comes about two hours after the previous *start*, so it is often a few minutes early, finds nothing due, and the import waits for the one after. Simulated over 3,000 days with this schedule alone: 3.5 hours apart on average, 4.3 at most. If Vercel always picked the same start within its 15-minute window it would be 4.0 hours. Runs from GitHub's schedule shorten this a little.

This is enough. Jobicy publishes jobs three hours after posting and lists them for seven days, so nothing is missed. Its fair-use terms say that "a few synchronization passes per day are usually enough", at most one pass an hour, "away from minute 00 of each hour". That is why the schedule fires at minute 10: Vercel starts it between :10 and :25.

Options if fresher data is ever wanted (none is applied; each is an owner decision):

| Change | Average | Longest | Vercel runs a month |
|---|---|---|---|
| None (as built) | 3.5 h | 4.3 h | 372 |
| Schedule hourly | 2.7 h | 3.3 h | 744 |
| Schedule half-hourly | 2.4 h | 2.8 h | 1,488 |
| Lower Jobicy's `min_run_interval_seconds` to 100 minutes | 2.0 h | 2.3 h | 372 |

**Cost.** 12 runs a day is about 370 a month of Hobby's 5,000, a limit shared by every project in the Vercel team; beyond it Vercel skips runs until the next billing period. If each run keeps Neon awake for seven minutes, that is about 11 of the 100 free compute hours a month, on top of the fallback.

## Recovery

- **A run is missing or failed:** GitHub → Actions → Scheduled worker → *Run workflow* on `main`, leaving the inputs empty. Repeating a run is safe.
- **Vercel is down or skipped an occurrence:** the GitHub schedule continues. Vercel delivers late runs itself or drops them; there is nothing to replay.
- **GitHub disabled the workflow** (60 days without repository activity): enable it on its Actions page.
- **The website was rolled back:** a deployment from before this change removes the schedule. The next deployment recreates it, active; the switch still applies.

## Rotating the token

1. Create a new token with the same settings.
2. Replace `SCREED_WORKER_DISPATCH_TOKEN` in Vercel and redeploy.
3. Use *Run Schedule* and confirm `dispatched`.
4. Revoke the old token on GitHub.

If a token may have leaked, revoke it **first**, then check Actions for runs you did not start and confirm that the backups still exist. The fallback keeps the worker running.

## Switching it off

- **At once, without a deployment:** Vercel → Schedules → `production-worker` → *Disable* (or `vercel schedules disable production-worker`). This lasts across deployments.
- **Emergency:** revoke the token.
- **By configuration:** set `SCREED_WORKER_TRIGGER_ENABLED=false` and redeploy.
- **For good:** also remove `schedules` and the function entry from `apps/web/vercel.json`, and the token from Vercel.

None of these stops the GitHub schedule. To stop the worker itself, set the repository variable `SCREED_WORKER_ENABLED` to `false`.

## Tests

- `apps/web/tests/unit/worker-dispatch.test.ts`: who may trigger, dispatch, duplicates, timeouts, failures, secret-free logs, schedule configuration.
- `apps/api/tests/test_worker_trigger_unit.py`: origin, input validation, summary, workflow safeguards.
- `apps/api/tests/test_operations_postgres.py`: recorded triggers, and simultaneous triggers importing each source once.

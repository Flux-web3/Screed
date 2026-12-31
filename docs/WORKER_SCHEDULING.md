# Worker scheduling runbook

How the background worker is started, and how to set up, watch, repair and switch off the Vercel schedule. Decision: D-155.

**Status.** GitHub's schedule is what runs, and stays so (owner, 28 December). The Vercel schedule is built but not active: nothing dispatches until the owner completes "Setup". On 24 December 2026 the Vercel team had no connector and the project neither of the two variables. No run has ever been started by Vercel's schedule, so this route is not proven.

**Does the free plan allow it?** Yes, by Vercel's documentation of 24 December 2026:

| | Hobby | Here |
|---|---|---|
| [Availability](https://vercel.com/docs/schedules) | Beta, on all plans | The limits "may change during the beta" |
| [Shortest interval](https://vercel.com/docs/schedules/limits) | 15 minutes | 2 hours |
| Start | Up to 15 minutes late, fixed | Minute 10 to 25 of every even hour, UTC |
| Runs | 5,000 a month for the team; beyond that they are skipped | About 370 |
| [Vercel Connect](https://vercel.com/docs/connect) tokens | 500 a month for the team | About 370, one for each start |
| [Duplicates and overlap](https://vercel.com/docs/schedules/concepts) | Possible | Same execution ID: found and not repeated. Otherwise: one run at a time |
| Failed function run | Not retried | One retry inside the function, then the next occurrence |
| First production deployment | Active | The switch keeps it from doing anything |
| Preview deployments | Inactive | The function also answers 404 there |

A legacy Vercel Cron Job would not do: on Hobby it runs once a day. If Vercel withdraws the beta, GitHub's own schedule below remains, free and without setup.

## Targets

| | Target | Why |
|---|---|---|
| Start of a run | At least every 2 hours | Reminders and imports both depend on it |
| Late | More than 3 hours since the last finished run | The run says so (see "Monitoring") |
| Failure | More than 5 hours | Suggested `OPS_WORKER_MAX_GAP_MINUTES=300` once the schedule has proved itself |
| Follow-up reminder | Usually within 2 hours of its time | A follow-up is a task for the day, not the minute |
| Interview reminder | At least 21 hours before the interview | It is due 24 hours before. An interview booked later than that gets it at the next run, and one that starts before the next run gets none |

This is not a minute-exact reminder service, and neither schedule guarantees a start. See "If two hours is not enough".

## Why GitHub's schedule ran 4 to 10 hours apart

Measured from 20 to 24 December 2026:

| Workflow | Asked for | Started | Gaps |
|---|---|---|---|
| `worker.yml` | 48 a day, on one cron line | 3.6 a day | 4.6 to 9.8 h |
| `monitor.yml` | 24 a day, on one line | 3.8 a day | 3.6 to 10.1 h |
| `backup.yml` | 1 a day, 03:41 | 1 a day, 10:44 to 11:10 | about 24 h |

- **It is GitHub, not SCREED.** Every run started the second its event was created, took one to two minutes, and none was queued, cancelled or failed. Concurrency and job duration play no part.
- **Asking more often did not help.** Twice the slots gave no more runs, yet the daily event was never lost, only seven hours late. That fits GitHub keeping one late event per cron line and planning the next only after it has started. A model of exactly that gives 3.5, 3.5 and 1 runs a day. GitHub does not document this; it is an inference from three days.
- **So the schedule now has twelve lines**, one for every odd hour, each asking for one start a day: the only shape seen to arrive every day (`backup.yml`). Vercel has the even hours. Late starts of different lines overlap, so with GitHub alone about 12 starts a day are expected instead of 4.
- **If the inference is wrong,** nothing is lost: the workflow asks for fewer starts than before, shares one concurrency group, and tasks run only when due. **Check it after two days on `main`:** about 10 or more scheduled runs a day confirm it; about 4 refute it.

## How it works

| | Vercel schedule (main) | GitHub schedule (fallback) |
|---|---|---|
| Defined in | `apps/web/vercel.json`, `schedules.production-worker` | `.github/workflows/worker.yml`, `on.schedule` |
| Expression | `10 */2 * * *` UTC; Vercel starts it up to 15 minutes later on Hobby | Twelve lines, `34 1 * * *` to `34 23 * * *`: one start every odd hour. GitHub starts each hours late |
| Run name | `Scheduled worker (Vercel schedule <execution ID>)` | `Scheduled worker (GitHub schedule)` |
| GitHub event | `workflow_dispatch` | `schedule` |
| Recorded origin | `vercel_schedule` | `github_schedule` |

A run started by hand is named `Scheduled worker (manual)` and recorded as `manual`.

1. Vercel invokes the private function `internal/dispatch-worker` of the website project. Its only trigger is the scheduler, so it has no public URL. Outside Vercel production it answers 404.
2. The function gets a GitHub token that lives at most an hour from Vercel Connect, proving itself with the deployment's own Vercel identity. No GitHub credential is stored in the project.
3. With it, the function asks GitHub to start `worker.yml` on `main`. Repository, workflow and branch are fixed in the code. It does nothing else: no ingestion, no database, no Telegram.
4. The workflow runs `screed-worker batch` exactly as before: restricted `screed_app` role, 13-minute limit, source intervals, parallel imports (D-149), retries, and alerts only with `SCREED_ALERTS_ENABLED`.

**No overlap.** All origins share the concurrency group `production-worker`: one run at a time, and at most one waiting. When another arrives, GitHub cancels the older *waiting* run (shown as cancelled); that is harmless, because the newer one does the same work. If two runs ever did overlap, task leases in the database let only one take each task, and every message is claimed by one worker (both tested with simultaneous runs). Jobicy's 61 minutes between starts and any wait it asked for are stored in the database (D-093), so more frequent runs cannot import sooner.

**What a run does, in order** (D-182, not released). Imports; classification of jobs by new rules; matches; then whatever else is due, most overdue first; at the end matches and alerts once more, if something changed under them. No task starts after 13 minutes, and GitHub ends the run after 20. In the release of 30 December the most overdue task went first whatever it was: that night 35 imports, 10,000 classifications and nine minutes of merging duplicates used up the time, and matching ran only in the next run. Such a run ends as a success with `"outcome": "deadline_reached"`.

## Environment variables

Vercel → website project (`screed`) → Settings → Environment Variables. **Production** only.

| Name | Value | Type |
|---|---|---|
| `SCREED_WORKER_GITHUB_CONNECTOR` | The connector's name in Vercel Connect, for example `github/screed-worker` | Config: a name, not a secret |
| `SCREED_WORKER_TRIGGER_ENABLED` | `true` to switch on; anything else is off | Config |

**Never store a GitHub token or a GitHub App key here.** The function would not use one.

Vercel's own `VERCEL_ENV` must be available: Environment Variables → "Enable access to System Environment Variables". Without it the function answers 404 and starts nothing.

No new GitHub secret or variable is needed. `SCREED_WORKER_ENABLED` must stay `true`; otherwise GitHub creates the run and skips its job.

## Setup (owner)

Only the owner can do this: it needs a Vercel and a GitHub sign-in. It is free on Hobby.

1. **Create the connector.** Vercel → Connect → Create → GitHub, named `screed-worker`. Or, in a folder linked to the website project: `vercel connect create github --name screed-worker`. Triggers (webhooks) are not needed: leave them off.
2. **Install its GitHub App** on `Flux-web3`. Before accepting, check two things on GitHub's screen:
   - Repository access: **Only select repositories → `Screed`**. Never "All repositories".
   - Permissions: **Actions: Read and write**, and Metadata: read-only, which GitHub always adds. Nothing else is needed. If Actions is missing, add it to the app's permissions and accept the change on GitHub. If the app insists on more, such as Contents or Workflows write, stop and use "If the app asks for too much" below.
3. **Link it to one place.** Connector → Projects: the website project `screed`, environment **Production only**. Creating a connector can also link Preview and Development; remove them. With the CLI: `vercel connect attach github/screed-worker --project screed --environment production`.
4. **Set both variables** above, copying the connector name exactly as Vercel shows it.
5. **Merge** the pull request, then run **Deploy production** and approve it. New variables reach only a new deployment, and a new production schedule is active as soon as it is deployed. The switch decides whether it does anything.
6. **Test once.** Vercel → website project → Observability → Schedules → `production-worker` → *Run Schedule*. Expect `dispatched`, then check the items under "Monitoring".
7. **Wait for one automatic run** and check it the same way. A manual test does not prove the schedule.

**If the app asks for too much.** Register your own GitHub App (Settings → Developer settings → GitHub Apps) with only Actions: Read and write, no webhook, installable only on your account; install it on `Screed` only; then create the connector from it. Its private key then goes into Vercel Connect, which stores it encrypted. Never put it in environment variables, chat or a file in the repository. The function works the same with either app.

## GitHub access

| Layer | Limit |
|---|---|
| Who can get a token | Production deployments of the website project, by the connector's project link |
| Repository | `Flux-web3/Screed`: in the app's installation, and again in every token request |
| Permission | `Actions: write` (plus Metadata: read, which GitHub always adds), again in every request, even if the app was granted more |
| Lifetime | One hour at most. The function keeps a token only in memory, for one trigger, and accepts only app installation tokens (`ghs_…`) |

**What a token can do.** GitHub has no permission for "start this one workflow". `Actions: write` also allows cancelling, re-running and deleting runs, disabling workflows, starting other workflows, and deleting the artifacts stored in this repository. Database backups are not among them: they belong in a separate private repository (`ops/backup-repository`), which this app must not be given access to. It can also re-run a workflow from the last 30 days with its old code. It cannot read secrets, decrypt a backup or change code. `deploy.yml` and `telegram.yml` still wait for approval in the `production` environment, and giving that approval needs the separate Deployments permission.

**Limits.** Every trigger uses one token, so about 370 a month of the 500 that Hobby includes for the whole Vercel team, plus one for each retry. Do not use Connect for anything frequent without recounting. If the allowance runs out, triggers fail and the GitHub schedule carries on.

**Alternatives considered.** Starting a workflow always needs `Actions: write`, whatever kind of token is used:

| Credential | Verdict |
|---|---|
| GitHub App through Vercel Connect (as built) | One-hour tokens; nothing stored in the project |
| Fine-grained personal token in Vercel | Rejected: valid for up to 90 days, acts as the owner, renewed by hand |
| Own GitHub App, key in Vercel's environment variables | Rejected: the stored key never expires |
| `repository_dispatch` | Rejected: needs `Contents: write`, which can push code |
| An issue event that starts a relay workflow | Least reach (`Issues: write`), but adds a workflow that public activity can trigger, and GitHub never confirms the run to the caller |

## Monitoring

| Problem | How it shows |
|---|---|
| **Delayed** | The run summary has "Minutes since the last finished run". Over 3 hours it is marked **late** and the run gets a warning. A run that was killed does not count as finished |
| **Failed** | The run is red and names the cause (`docs/OPERATIONS.md`, exit codes), and GitHub notifies the person who last changed the schedule |
| **Missed altogether** | See "Missed runs" |

- **Vercel**, Schedules → `production-worker`: each run and its status. 200 means GitHub confirmed a workflow run; anything else means none was confirmed. While the switch is off, every run shows as failed (503, `disabled`).
- **Vercel logs** (kept one hour on Hobby): one `worker_trigger` line with outcome, execution ID, scheduled and received time, attempts and GitHub run ID. When there was no token, `connect_status` and `connect_error` say why. No token, identity or error text is ever logged.
- **Vercel → Connect → the connector → Observability**: each token request, and which project made it.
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

A run with nothing due leaves no task run; its GitHub summary and its row in `worker_heartbeats` are the record.

### Missed runs

A run that never starts cannot report itself. Two watchers can, and **both are off until the owner sets them up**. Until then nobody is told; look at the Schedules page.

1. **An outside check on the worker itself** (new, simplest). Every run ends by reporting to `WORKER_HEARTBEAT_URL`. The service behind it, for example Healthchecks.io (free for 20 checks), writes to the owner by email when a report is missing. It depends on neither GitHub's schedule, Vercel nor the API.
   - Create a check with period 4 hours and grace 2 hours. Tighten it to 2 and 1.5 hours once the Vercel schedule has run for a few days.
   - Save its ping URL as the secret `WORKER_HEARTBEAT_URL` in the GitHub environment `production-worker`. It is a secret: who has it can silence the check.
   - A run that finished counts as good even if one source failed in it, because that source retries by itself. A run that was killed, found no database or an outdated schema reports a failure at once.
2. **The production monitor** (`monitor.yml`, `docs/OPERATIONS.md`): `worker_runs_missing` in admin health after `OPS_WORKER_MAX_GAP_MINUTES` (default 720), and also failing sources, stale imports and the website. All its scheduled runs are skipped while the repository variable `SCREED_MONITOR_ENABLED` is not `true`. Once the Vercel schedule has proved itself, 300 is a sensible gap.

| Outcome | Meaning | Action |
|---|---|---|
| `dispatched` | GitHub named the run it created | None |
| `already_dispatched` | Vercel delivered the same occurrence twice | None |
| `disabled` | The switch is not `true` | Expected while it is off; otherwise switch on and redeploy |
| `stale` | Delivered over two hours late; the next occurrence covers it | None unless it repeats |
| `not_configured` | The connector name is missing or not `github/<name>` | Fix it, redeploy |
| `credential_refused` | Vercel Connect will not issue a token. `no_token` or `…installation_required`: access was revoked or the app removed. `forbidden`: the connector is not linked to this project's Production. `not_found`: wrong name, or deleted. `no_vercel_identity`: the deployment had no Vercel identity. Anything else is most often a permission the app was not granted | Repair the connection ("Setup", steps 1 to 3); no redeployment unless the name changes |
| `credential_unavailable` | Vercel Connect did not answer, had an error or limited requests, twice | Check vercel-status.com and the month's token count; the next occurrence tries again |
| `rejected` | GitHub refused. 401: the token, even after a new one. 403/404: wrong permission or repository. 422: workflow disabled, or its inputs do not match | Fix the cause; the next occurrence tries again |
| `rate_limited` | GitHub asked to slow down | None unless it repeats |
| `unconfirmed` | No confirmation. After a timeout or 5xx it looked for the run and asked once more; an acceptance without a run ID is never repeated | Check GitHub Actions and githubstatus.com |

### Proposed: the run checks itself (not approved, nothing built)

After the release of 30 December the runs were watched from outside, by a temporary program that had to prove within 140 seconds that a run was safe and cancelled it otherwise. It has ended. It is not a good permanent answer: it depends on another machine, can itself fail, and could cancel a healthy import. The proposal moves every check into the run, before the first task:

| Check | Where | If it fails |
|---|---|---|
| Started by the schedule (or, once approved, by the Vercel schedule), on `main` | First step of `worker.yml`, from GitHub's own event | Ends before the database address is read |
| The commit is the one in production | The same step compares it with the version the API reports (#85 has this) | Ends, imports nothing |
| Retention is off and no bot token is present, unless a reviewed file in the repository says that the owner approved it. A repository variable alone is then not enough | The same step | Ends, imports nothing |
| Schema, privileges of the database role | Exists: exit codes 3 and 4 | Ends, imports nothing |
| Database size under the storage limit | Exists: imports stop, nothing is deleted | Imports stop, the rest goes on |

- **Long runs may finish.** No limit is shorter than the two that exist: no new task after 13 minutes, the job is killed at 20. What is left stays due, and a killed run's lease expires after 25 minutes.
- **Failure is noticed** by `WORKER_HEARTBEAT_URL` (below 6 hours, also when no run starts at all) and by GitHub's e-mail for a failed run.
- **Recovery:** the next run repeats what was left. After two failed runs in a row somebody looks before anything is switched. Switching the workflow off remains the emergency stop.

It needs the owner's approval for the change of `worker.yml`, the merge of #85 and the address of a free heartbeat check.

## Database use

- **When a source is imported.** A due source is read at the next start, whatever starts it. Its own interval, the provider's minimum between starts and any wait the provider asked for are kept in the database, so more starts never mean more requests than allowed.
- **Switching a source on** makes its import due at that moment, or as early as the provider allows. The next start reads it: within about two hours with both schedules, at once with *Run workflow*.
- **Compute.** Neon Free has 100 compute-unit hours a month and sleeps after 5 minutes without work. With 24 starts a day at 0.25 units: a run of 2 minutes costs about 21 hours a month, and even if every run took its full 13 minutes, about 54. A start with nothing due is about 80 short statements for 20 sources (tested limit: 100).
- **A run that was killed** releases nothing. Its tasks are free again 25 minutes after they began (`WORKER_LEASE_SECONDS` in the workflow; a job lives 20 at most) instead of two hours, so the next start takes them over.
- **Money.** Nothing here is paid: GitHub Actions is free for a public repository, and Vercel and Neon stay inside their free limits above.

## If two hours is not enough

Each option needs an owner decision; none is applied.

| Option | Delay | What it costs |
|---|---|---|
| Vercel schedule every 90 minutes | about 1.75 h at most | 480 of Connect's 500 free tokens a month: almost no room for retries |
| A Vercel schedule that runs reminder delivery itself, in the API project | 15 to 30 min | A second place that sends messages, and new design and security work |
| A paid scheduler that starts on time (for example a Render cron job) | A few minutes | From 1 USD a month, on the price list of December 2026 |
| An always-on worker | Under 5 min | A paid host, and Neon awake all day needs more than its free hours |

## Recovery

- **A run is missing or failed:** GitHub → Actions → Scheduled worker → *Run workflow* on `main`, leaving the inputs empty. Repeating a run is safe.
- **Vercel is down or skipped an occurrence:** the GitHub schedule continues. Vercel delivers late runs itself or drops them; there is nothing to replay.
- **GitHub disabled the workflow** (60 days without repository activity): enable it on its Actions page.
- **The website was rolled back:** a deployment from before this change removes the schedule. The next deployment recreates it, active; the switch still applies.

## Revoking access

There is nothing to rotate: tokens expire by themselves within the hour.

If you suspect misuse, do this **first**: GitHub → Settings → Applications → the app → *Suspend* or *Uninstall*. That ends its access at GitHub, including tokens already issued. Then delete the connector in Vercel, check Actions for runs you did not start, and confirm that the backups still exist (`docs/RECOVERY.md`). The GitHub schedule keeps the worker running. To restore access, repeat "Setup" steps 1 to 4.

## Switching it off

- **At once, without a deployment:** Vercel → Schedules → `production-worker` → *Disable* (or `vercel schedules disable production-worker`). This lasts across deployments.
- **Emergency:** uninstall the GitHub App ("Revoking access").
- **By configuration:** set `SCREED_WORKER_TRIGGER_ENABLED=false` and redeploy.
- **For good:** also remove `schedules` and the function entry from `apps/web/vercel.json`, delete the connector and uninstall the GitHub App.

None of these stops the GitHub schedule. To stop the worker itself, set the repository variable `SCREED_WORKER_ENABLED` to `false`.

## Tests

- `apps/web/tests/unit/worker-dispatch.test.ts`: who may trigger, the exact token request, expired, revoked and insufficient access, dispatch, duplicates, timeouts, rate limits, failures, secret-free logs and replies, schedule configuration.
- `apps/api/tests/test_worker_trigger_unit.py`: origin, input validation, summary, workflow safeguards.
- `apps/api/tests/test_operations_postgres.py`: recorded triggers, and simultaneous triggers importing each source once.
- `apps/api/tests/test_parallel_imports_postgres.py`: three starts in the same second, a failing source retried alone, the cost of a start with nothing due.
- `apps/api/tests/test_more_sources_postgres.py`: a source that is switched on is due at once.

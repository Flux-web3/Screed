# Release plan

The order for the open pull requests, what must be true before each step, and how to recover. Written on 24 December 2026 from the live repository, Vercel and Neon. The commands and checks themselves are in [PRODUCTION_LAUNCH.md](PRODUCTION_LAUNCH.md) and [RECOVERY.md](RECOVERY.md). 🔒 marks a step only the owner may start.

## Starting point
| | |
|---|---|
| Production API and website | `f23847e` |
| Production database | revision `0016_remote_eligibility`, 0 applications, 1,842 jobs, 57.9 MB (09:30 UTC) |
| Snapshots | one, taken 24 December, 09:47 UTC; restored to a separate branch and found identical. **Most accounts that exist now were created after it** (checked 12:54 UTC) |
| Neon branches | 9 of 10 used. A `pre-deploy-…` name says when a branch was made; their contents were compared by schema only, on 24 December: `pre-deploy-cbca873` has **no tables at all**; only `pre-deploy-2d3d9ec` and `pre-deploy-f23847e` have today's schema |
| Scheduled worker | last run 24 December, 08:27 UTC, the first on today's `main` (`163e54e`): Jobicy imported, 1,558 read, 69 new, none refused. The run before it was almost seven hours earlier. The worker runs `main`, so **a merge changes the worker before any deployment** |

## Which change needs which
| Release | Pull requests | Migration | Needs |
|---|---|---|---|
| A | **#52**, which contains #45 notification safety, #37 worker schedule, #50 reports about alerts that cannot be sent and #51 reasons for a failed run | none | **"Before anything" below, finished.** The scheduled worker runs `main`, so this merge changes production before any deployment. The four belong together: #37 makes the worker run more often, #45 makes that safe, #50 and #51 say what went wrong |
| Runbooks | **#54**, this document, the recovery runbook and the tests of their commands | none | A. It is built on A's branch and needs no deployment |
| S1 | **#53** Himalayas, Remote OK, jobs.ly, Platsbanken | none | A. Every source stays off until an operator enables it |
| B | **`claude/career-release`**, which replaces #38, #40 and #49 and contains #46 and the career analytics | 0017 to 0020 | A and the runbooks, which it contains; a restore that has been rehearsed |
| S2 | **`claude/more-job-sources`**, which replaces the source work of #35, #47 and #48 | none | S1 verified in production |

S1 and B are independent. One release at a time, each verified before the next. Do not merge #35, #37, #38, #40, #45, #47, #48, #49, #50 or #51 on their own: their useful work is in the pull requests above. The production migration order is 0017, 0018, 0019, 0020; #46 carries the last one under the number 0017, so it must not be merged by itself either.

**Order: credentials, A, runbooks, S1, B, S2.** S1 may also come after B, but S2 always comes after S1.

Where these meet, conflicts are additions in the same place: keep both sides. **One exception:** S1 and B each add `catalogue/links.py`. Keep the one from S1, because it takes the link and the source credit from the same listing, and let `api/application_links.py` read the link from it. Two implementations could send someone to one site and credit another. Write `apps/web/openapi.json` and the TypeScript types again with the scripts instead of merging them by hand.

## Before anything
1. 🔒 **Rotate any credential that has been seen outside its store** (RECOVERY.md section 7, "Rotating several at once").
2. 🔒 **Confirm that alerts are off** (Release A, step B). In the log of the next worker run, `TELEGRAM_BOT_TOKEN:` must be empty. It was in the run of 24 December, 08:27 UTC, so that run could not send. **It was not empty in the next run, 15:51 UTC:** the token was there again and both alert tasks ran. They sent nothing, because nobody has alerts on. Read the log of a run that started after the last change of the switch. The runs of 23 December, 21:08 and 24 December, 01:43 did have the token and ran the alert tasks; nobody had turned alerts on, so nothing was sent. An empty line cannot tell "off" from "token missing"; from Release A on, the log names the switch itself, and a missing switch means off.
3. 🔒 **Have a restore point that holds the current accounts.** The restore has been rehearsed once, but the snapshot of 09:47 UTC is older than most accounts. Make a new one just before Release A (next section), and again before Release B.

## A restore point that works
**Done on 24 December 2026, with the owner's approval.** The snapshot `screed-production-20261224-main-163e54e-rev0016` holds production as of 09:47:09 UTC. It was restored to a separate branch and found identical; RECOVERY.md, "Evidence", has the details. The oldest branch, `pre-deploy-a377f8f`, was deleted to make room, so 9 of 10 branches are used and the 6-hour history can be restored as well.

What it does not cover:
- **It ages.** Everything entered after 09:47 UTC is missing from it. By 12:54 UTC that was already most accounts, with their sign-ins and Telegram links. No job had been added or changed since. Do not use it to undo a release.
- **Neon Free keeps one manual snapshot.** 🔒 A new one means deleting this one first; the owner decides. Until the new one has been restored once, the 6-hour history is the only cover.
- **It lives in the same Neon account.** The encrypted backup in a private repository (`ops/backup-repository/README.md`) is the independent route. It is built and tested, and not switched on.
- **Swapping a restored copy into production has not been tried.** Only the restore to a separate branch has.

**For Release A, use the free branch place.** 🔒 Just before the merge (after step B), with alerts off and no worker run active, create a branch of `production` from its current data, for example `pre-release-a-1a8c247`. It holds every account of that moment, needs no deletion and keeps the snapshot. Check it with `fingerprint` and `verify` as below. All 10 branches are then in use, so an instant restore may be refused until one is deleted (RECOVERY.md, "Restore points and the branch limit").

To repeat the snapshot test: take the snapshot, restore it **to a new branch, never onto `production`**, compare with `python -m screed_api.recovery fingerprint` on both and `verify` on the copy, then delete the copy.

## Release A
**Sole candidate: #52 at `1a8c247689811e0f6ae870433e19ce8f655157f1`** (branch `claude/integration-37-45-50-51`), by the owner's decision of 24 December 2026. It contains #45 (`2a6d38e`), #37 (`2cb930f`), #50 (`1eed5eb`) and #51 (`0ea1e43`). Its five required checks passed on that commit ([run 51582456710](https://github.com/Flux-web3/Screed/actions/runs/51582456710): 1,545 API and 21 migration tests, 186 website unit tests, 129 browser tests, 21 website-to-API tests and the recovery drill, none skipped). Merged into today's `main` (`163e54e`) it gives exactly the files that were tested.

The two commits after `e0ed9f6` close two gaps in the alert switch. Before, a missing `SCREED_ALERTS_ENABLED` plus a token meant "on", and a task that was already scheduled did not look at the switch. Now only an explicit `true` sends, and each sending task checks that itself.

**#37 must stay unmerged.** Since `0d627b1` it holds a second combination of the same four, kept for reference only. #45, #50 and #51 are not merged on their own either.

> **Correction, 24 December 2026:** earlier versions of this plan named #50 and then #37 as the release. Neither is.

**The release is not authorized yet.** The steps below prepare it; they are not permission to start.

**The owner's sequence, 24 December 2026:** first the credentials (step A), then the release (steps B to H). These are two operations with separate approvals, and so is each action inside them. Job imports go on throughout, except while the database password changes. Alerts, reminders and operator notifications stay off. #52 stays frozen until the owner lifts the freeze.

**Vercel's limit.** The free plan allows 100 deployments in 24 hours for the whole account, previews of every project included. On 24 December it refused some between 09:57 and 10:46 UTC and accepted previews again at 11:37 and 11:48. Its messages said "24 hours" and that was not when it recovered, so **do not rely on a reset time**. Vercel's own list cannot show the room either: it held 83 deployments of the last 24 hours when Vercel was refusing them, and 83 again at 12:55. One accepted preview does not prove room for the four or more deployments this needs either. The first deployment of step A is the real test, and it is safe to fail there. Push nothing from then until step E is done: every push uses up a deployment.

Every step below is the owner's. Commands need the GitHub CLI signed in as the owner; the same is possible in the browser. Set `R=Flux-web3/Screed` first, in the same terminal. No command here needs a secret.

### A. Rotate exposed credentials
RECOVERY.md section 7, "Rotating several at once". It ends with the worker on again and an import that worked. Only then does the release begin.
**Stop if** its first deployment fails: nothing has been lost at that point.

### B. Alerts off, imports on
| Setting | Where | Must be |
|---|---|---|
| `SCREED_WORKER_ENABLED` | **Repository** variable. GitHub decides whether to start the job before it reads the environment, so one in `production-worker` does nothing | `true`: imports go on. #52 has no migration, so its worker and the old API can share the database until step D. `false` is the emergency stop |
| `SCREED_ALERTS_ENABLED` | Repository variable, **and** in `production-worker` if it exists there, because that one wins | `false` |
| `TELEGRAM_BOT_TOKEN` | Secret in `production-worker`. The workflow hands it over only while alerts are on. Deleting it there is an extra lock; the API has its own copy in Vercel | absent, or kept unused. A token alone sends nothing |
| `APPLICATION_REMINDERS_ENABLED` | Vercel `screed-api`; not passed by `worker.yml` | absent |

GitHub → Settings → Secrets and variables → Actions → *Variables*, and Settings → Environments → `production-worker`. Or:
```bash
gh variable set SCREED_ALERTS_ENABLED -R $R --body false
gh variable list -R $R; gh variable list -R $R --env production-worker; gh secret list -R $R --env production-worker
gh run list -R $R --workflow worker.yml --limit 5
```
**Go on when** alerts are `false` in every place and no run is `queued`, `waiting` or `in_progress`; a run that already started keeps the settings it started with. Then make the restore point ("A restore point that works") and merge.

### C. Review and merge
1. The owner has authorized the release. #52 is still at `1a8c247…` and its five required checks are green. If it or `main` has moved, stop: the new commit needs its own five checks and a new look.
2. Mark it ready (*Ready for review*) and use **Create a merge commit**, or `gh pr merge 52 -R $R --merge --match-head-commit 1a8c247689811e0f6ae870433e19ce8f655157f1`, which refuses any other commit. Not squash or rebase: only a merge commit marks #45, #50 and #51 as merged too. #37 stays open, because its later commits are not in #52; do not merge it.
3. Wait for the five checks on the merge commit on `main`; the deployment refuses to start without them.

**Stop if** #45, #50 or #51 received a new commit. It would not be in the release, and that pull request would stay open.

### D. Deploy
Actions → *Deploy to production (manual)* → Run workflow, branch `main`; then *Review deployments* → `production` → Approve.
Look at the commit first. It must be the merge commit:
```bash
SHA=$(gh api "repos/$R/commits/main" --jq .sha); echo "$SHA"
```
Then start the deployment. `restore_point` is the name of the new restore point:
```bash
gh workflow run deploy.yml -R "$R" --ref main -f commit="$SHA" \
  -f restore_point=pre-release-a-1a8c247 -f confirm="deploy production"
```
**Expected:** the migration step changes nothing, the API and then the website serve the commit, and the verification passes.
**If it fails:** before the API step nothing has changed. "Deployment rate limited" means Vercel's daily limit: wait, then run it again. If the API is new and the website old, correct the cause and run it again, or go back (below).

### E. Check production
```bash
curl -s https://screed-api.vercel.app/health/live; curl -s https://screed-api.vercel.app/health/ready
curl -s https://screed-flux-build.vercel.app/healthz
```
```bash
(
  set +x
  printf 'New admin token (hidden): '; read -rs V; echo
  if [ "${#V}" -lt 32 ]; then echo 'Too short, nothing was sent'; exit; fi
  printf 'Authorization: Bearer %s\n' "$V" | curl -q -s -H @- https://screed-api.vercel.app/v1/admin/health |
    jq '{status, reasons, alerts, reminders: .notifications.reminders, database, configuration_problems}'
)
```
| Check | Expected |
|---|---|
| `/health/live`, `/healthz` | `commit` is the merge commit |
| `/health/ready` | `ready`; database, migrations and configuration `ok` |
| `database` | current and expected revision `0016_remote_eligibility` |
| `alerts` | `status: "ok"`, `delivery: "switched_off"`, no problems. `delivery` is what the last worker run left behind, so the settings of step B and the summary of the next run (step G) are the proof |
| `reminders` | `enabled: false`; nothing due, sent or being sent |
| Neon SQL Editor: `SELECT (SELECT count(*) FROM notifications), (SELECT count(*) FROM application_reminders)` | `0, 0`, as before the release, unless users created reminders since |

**Go back if** `/health/ready` is not 200 for ten minutes, sign-in fails, or any message was sent.

### F. Imports go on, alerts still off
The worker was never stopped, and it follows `main`: a run between the merge and the deployment already uses the new code. Leave `SCREED_ALERTS_ENABLED` at `false`. Do not start a run by hand; the next one starts by itself within hours.

### G. The next run
Actions → *Scheduled worker* → the newest run that is not skipped.

| Look at | Expected |
|---|---|
| Event and commit | `schedule`, the merge commit |
| Log of "Run due tasks", its `env` list | `SCREED_ALERTS_ENABLED: false`; nothing after `TELEGRAM_BOT_TOKEN:` |
| Summary | `completed`, exit code 0, "Alerts: switched off", no `notifications:generate`, `notifications:deliver` or `applications:reminders` |
| `ingest:jobicy` | `succeeded`, if its last import was more than 61 minutes ago; `/v1/admin/sources` shows the counts. A run without it proves the worker, not the import |

**Stop** (`SCREED_WORKER_ENABLED=false`) **if** the log shows `***` after `TELEGRAM_BOT_TOKEN:`, the switch says `true`, or an alert task ran. **If the run is red with exit code 3,** the database is behind the code: no task ran and nothing was changed or sent. The worker never migrates by itself. It cannot happen in Release A unless something else is wrong, because there is no migration; turn the worker off and look at `/health/ready`. Other codes: `OPERATIONS.md`.

### H. A full day
```bash
gh run list -R $R --workflow worker.yml --event schedule --limit 40 --json createdAt,conclusion \
  --jq '[.[]|select(.conclusion!="skipped")]|map([.createdAt,.conclusion]|@tsv)|.[]'
```
Count the runs of 24 hours after step F, and the longest gap. Before the release there were four a day, up to eight hours apart. **20 or more, none over 3 hours apart:** the schedule works. **5 to 19:** better, not reliable. **4 or fewer:** it did not help; Vercel's schedule (I) is then needed, not optional. Also look at the compute used in Neon: the free plan has 100 hours a month.

### I. Vercel's schedule, later and separately
`WORKER_SCHEDULING.md`, "Setup". It needs another deployment. It counts as working only after a run named "Scheduled worker (Vercel schedule …)" that nobody started by hand.

### J. Real phones, before any decision about alerts
On an iPhone and an Android phone, in the Telegram app: open the bot and the Mini App; sign in; search and filter; open a job and its original listing; save it; add an application; change the settings; close the app and open it again; use the back button, the keyboard, and light and dark mode. Write down device, Telegram version and result.

Turning alerts on is a separate decision after steps E to J. Reminders cannot be turned on by a setting alone: `worker.yml` does not pass one.

### Going back from Release A
Four different things. Usually only the first is needed.

| What | How | Limits |
|---|---|---|
| **Code** | 1. `SCREED_WORKER_ENABLED=false`, wait for the run. 2. Step D with `commit=f23847e77162f3c7bf22a43888b62f9e309532a8`. 3. *Revert* on #52 and merge that, because the worker follows `main`; wait for the checks. 4. Worker on | Safe also after people used the release: no migration, no new status or stage. Checked on 24 December: the API of `f23847e` answered 200 on every page tried over applications, notifications and admin data written by an earlier combination of #45, #37 and #50 (`7a11684`). #52 has the same schema; it was not tried itself. **The HTTP 500 described under Release B does not apply here.** To release A again later, revert the revert first |
| **Worker and notifications** | The two variables of step B. Works within one run and needs no deployment | **Keep alerts off on the old code.** Its worker puts an alert whose delivery Telegram never confirmed back in the queue, so it could arrive twice |
| **Credentials** | None. Never return to an old value; replace it with another new one | After a rotation, Vercel's *Instant Rollback* and *Promote* bring back the old variables with the old deployment. Use the workflow |
| **Database** | Not part of going back. `f23847e` uses the same revision 0016 | Restoring the snapshot erases every account, application and job added after 24 December, 09:47 UTC, and returns the import times of that moment (RECOVERY.md section 1). Only for lost or damaged data, and the owner decides |

## Releases S1 and S2 (sources)
Merging and deploying start no import. That is one step, and switching on each source is another.
1. 🔒 Merge, then deploy the API and website with the same commit.
2. Check that every new source is listed and off, and that Jobicy still imports.
3. 🔒 Switch on one source. Look at its first run before the next: records read, refused, stored, last error, one job opened on the website with the right credit and link. For S1 the order and the checks are in the global discovery document that #53 adds to `docs/`. Remote OK is not one of the approved sources: its publisher has not confirmed this use, and switching it on needs an extra, explicit acknowledgement.
4. Watch the database size: about 22 KB for each job, and Neon Free ends at 1 GB.

**To go back:** switch the source off with a reason. The code can be rolled back too; stored jobs stay valid.

## Release B
**Migrations and code are not separable once people use the release.** 0017 to 0020 only add to the schema. But as soon as someone saves an application they have not sent yet, which is the point of the feature, the old code fails with HTTP 500 on that person's application list, detail page and analytics. The migrations refuse to downgrade while such rows exist, rather than delete them.

1. Release A is live and stable, and the restore rehearsal has passed.
2. Update `claude/career-release` from `main` and run every check on the exact result.
3. 🔒 Turn the worker off. A worker from newer code than the schema does nothing and fails its run with exit code 3.
4. 🔒 Take a new restore point.
5. 🔒 Merge it and deploy once: one migration window and one point of no return. The website page that lists opened application links waits for the design approval described in `APPLICATION_LINKS.md` of that pull request; nothing else depends on it.
6. **Check before opening the feature to real use**, with the owner's own account: add an application that is not sent, move it through its stages, archive it, delete it.
7. 🔒 Turn the worker on. Run *Telegram bot operator* → `configure-menu`, because `/add` and `/calendar` are new commands.

### If Release B goes wrong
| When | What to do |
|---|---|
| The migration fails | It is one transaction and leaves 0016. The old release keeps running. Fix it in a new commit |
| Deployed, and nobody has used the new features | Roll the code back. Leave the schema at 0020. First check that this returns 0: `SELECT count(*) FROM applications WHERE applied_on IS NULL OR status IN ('interested','preparing') OR archived_at IS NOT NULL` |
| Deployed and used | **Fix forward.** Do not roll the API back and do not downgrade |

Fixing forward:
1. **Contain.** Roll back only the website if the fault is there; the new API serves the old website, including its former contact fields, which become contacts. For a fault in the worker, turn it off. For a fault that damages data, pause the API project in Vercel.
2. **Fix** on a branch from the released commit, with a test that shows the fault, and through the same five checks. Never edit a migration that has run; add the next one.
3. **Deploy** with the normal workflow.
4. **If only the old API will do**, the unsent applications must first be exported and converted, person by person. That changes users' records and needs the owner's decision. It has not been scripted, because no wrong conversion could be undone.
5. **Restore** only for lost or damaged data. It loses everything entered since the restore point.

## What is not proven
- A restored copy has not been swapped into production, and the application has not been run against one.
- No scheduled run started by Vercel has been seen.
- The Mini App has not been tested on real iOS and Android devices for these releases.
- web3.career and USAJOBS have never answered a request from SCREED.

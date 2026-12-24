# Release plan

The order for the open pull requests, what must be true before each step, and how to recover. Written on 24 December 2026 from the live repository, Vercel and Neon. The commands and checks themselves are in [PRODUCTION_LAUNCH.md](PRODUCTION_LAUNCH.md) and [RECOVERY.md](RECOVERY.md). 🔒 marks a step only the owner may start.

## Starting point
| | |
|---|---|
| Production API and website | `f23847e` |
| Production database | revision `0016_remote_eligibility`, 0 applications, 1,842 jobs, 57.9 MB (09:30 UTC) |
| Snapshots | one, taken 24 December, 09:47 UTC; restored to a separate branch and found identical |
| Neon branches | 9 of 10 used. A `pre-deploy-…` name says when a branch was made; none of those eight has been checked |
| Scheduled worker | last run 24 December, 08:27 UTC, the first on today's `main` (`163e54e`): Jobicy imported, 1,558 read, 69 new, none refused. The run before it was almost seven hours earlier. The worker runs `main`, so **a merge changes the worker before any deployment** |

## Which change needs which
| Release | Pull requests | Migration | Needs |
|---|---|---|---|
| A | #50, which contains #45 notification safety, #37 worker schedule and its own reports about alerts that cannot be sent | none | Nothing. The three belong together: #37 makes the worker run more often, #45 makes that safe, #50 says when alerts do not arrive |
| S | #35 sources, then #47 job boards, then #48 employer feeds | none | A. More imports need a reliable schedule |
| B | #38 career workspace, then #40 career lifecycle, then #49 community posts | 0017 and 0018, then 0019 | A, and a restore that has been rehearsed. #40 is built on #38, #49 on #40 |

S and B are independent. All of them were merged together in a trial on 24 December. Nothing contradicted; every conflict was two additions in the same place:

| Meets | File | Keep |
|---|---|---|
| #45 or #48 with #37 | `docs/DECISIONS.md` | both entries |
| #48 with #37 | `.github/workflows/worker.yml` | both groups of `env` lines |
| S with B | `ci.yml`, `docs/DECISIONS.md` | both sides |
| S with B | `catalogue/duplicates.py`, `worker/tasks.py` | all imported names |
| S with B | `docs/DATABASE.md` | the heading with 0019, and both groups of rows |
| S with B | `docs/RECOVERY.md` section 7 | the version from #35, which is the longer one |

After S meets B, write `apps/web/openapi.json` and the TypeScript types again with the scripts instead of merging them by hand.

#50 was not part of that trial. S and B now meet it too, in `api/admin.py`, `worker/tasks.py`, `config.py` and the operations documents: keep both sides, but not the reason `notifications_failed_24h`, which #50 replaces.

## Before anything
1. 🔒 **Rotate any credential that has been seen outside its store** (RECOVERY.md section 7, "Rotating several at once").
2. 🔒 **Confirm that alerts are off:** `SCREED_ALERTS_ENABLED` is not `true`, both as a repository variable and in the `production-worker` environment, which overrides it. In the log of the next worker run, `TELEGRAM_BOT_TOKEN:` must be empty. It was in the run of 24 December, 08:27 UTC, so that run could not send. The runs of 23 December, 21:08 and 24 December, 01:43 did have the token and ran the alert tasks; nobody had turned alerts on, so nothing was sent. So the switch was on until then, and the token is stored. An empty line cannot tell "off" from "token missing"; from Release A on, the log names the switch itself.
3. ✅ **Have one restore point that has been restored once** (next section). Before Release B it must be renewed.

## A restore point that works
**Done on 24 December 2026, with the owner's approval.** The snapshot `screed-production-20261224-main-163e54e-rev0016` holds production as of 09:47:09 UTC. It was restored to a separate branch and found identical; RECOVERY.md, "Evidence", has the details. The oldest branch, `pre-deploy-a377f8f`, was deleted to make room, so 9 of 10 branches are used and the 6-hour history can be restored as well.

What it does not cover:
- **It ages.** Everything entered after 09:47 UTC is missing from it. Before Release B, take a new one and restore it once.
- **Neon Free keeps one manual snapshot.** 🔒 A new one means deleting this one first; the owner decides. Until the new one has been restored once, the 6-hour history is the only cover.
- **It lives in the same Neon account.** The encrypted backup in a private repository (`ops/backup-repository/README.md`) is the independent route. It is built and tested, and not switched on.
- **Swapping a restored copy into production has not been tried.** Only the restore to a separate branch has.

To repeat it: take the snapshot, restore it **to a new branch, never onto `production`**, compare with `python -m screed_api.recovery fingerprint` on both and `verify` on the copy, then delete the copy.

## Release A
**One merge: #50.** It contains #45 and #37 with their conflicts resolved, and its checks ran on exactly the code that will be on `main`. Use *Create a merge commit*; GitHub then marks #45 and #37 as merged too. Merging the three one by one means resolving the same conflicts again.

1. 🔒 Set `SCREED_WORKER_ENABLED=false` and wait until no worker run is active. Set `SCREED_ALERTS_ENABLED=false`, as a repository variable and, if it exists there, in the `production-worker` environment.
2. If `main` has moved since #50's last checks, update #50 from it and wait for all five.
3. 🔒 Mark #50 ready and merge it.
4. 🔒 Run *Deploy to production (manual)* with the merge commit. There is no migration: it must report revision `0016_remote_eligibility` before and after.
5. Check `/health/live` (the new commit), `/health/ready` (`ok`), `/healthz` on the website, and `/v1/admin/health`: it has an `alerts` and a `reminders` block.
6. 🔒 Set `SCREED_WORKER_ENABLED=true`. In the next scheduled run: `SCREED_ALERTS_ENABLED: false`, an empty `TELEGRAM_BOT_TOKEN:`, "Alerts: switched off" in the summary, and a completed Jobicy import when one was due.
7. After a full day, count the runs. About 20 confirm the new schedule; about 4 mean it did not help (`WORKER_SCHEDULING.md`).
8. 🔒 Set up the Vercel schedule (`WORKER_SCHEDULING.md`, "Setup"). It counts as working only after a run that Vercel itself started.

Turning alerts on is a separate decision, after steps 1 to 7 and a test on a real phone. Reminders cannot be turned on by a setting alone: `worker.yml` does not pass one.

**To go back:** deploy `f23847e` again and revert the merge on `main`, because the worker follows `main`. No data format changes.

## Release S (sources)
1. 🔒 Merge #35, then the pull requests on top of it, one at a time. After each merge the next worker run switches on the newly approved sources.
2. 🔒 Deploy the API and website with the same commit, straight after the merge. Until then the old website shows jobs from new sources without the rule that one source supplies text, credit and link.
   To avoid that gap, keep the worker off (`SCREED_WORKER_ENABLED=false`) from before the merge until the deployment is verified.
3. After the first runs, look at `/admin/sources`: last success, rejected records, last error. Then `/admin/catalogue`.
4. Watch the database size. A job takes about 22 KB, so imports stop near 38,000 stored jobs (900 MB).

**To go back:** switch a source off in the operator console. The code can be rolled back too; stored jobs stay valid.

## Release B
**Migrations and code are not separable once people use the release.** 0017 to 0019 are additive, and the release before B passes its tests on the new schema. But as soon as someone saves an application they have not sent yet, which is the point of the feature, the old code fails with HTTP 500 on that person's application list, detail page and analytics. The migrations refuse to downgrade while such rows exist, rather than delete them.

1. Release A is live and stable, and the restore rehearsal has passed.
2. Update #38 from `main`, resolve the conflicts, run all checks; then update #40 from #38. Run the full test suite on the exact result.
3. 🔒 Turn the worker off. A worker from newer code than the schema stops safely with exit code 3, but does nothing.
4. 🔒 Take a new restore point.
5. 🔒 Merge #38 and #40 and deploy once. Deploying them together means one migration window and one point of no return, instead of two.
6. **Check before opening the feature to real use**, with the owner's own account: add an application that is not sent, move it through its stages, archive it, delete it.
7. 🔒 Turn the worker on. Run *Telegram operator* → `configure-menu`, because `/add` and `/calendar` are new commands.

### If Release B goes wrong
| When | What to do |
|---|---|
| The migration fails | It is one transaction and leaves 0016. The old release keeps running. Fix it in a new commit |
| Deployed, and nobody has used the new features | Roll the code back. Leave the schema at 0019. First check that this returns 0: `SELECT count(*) FROM applications WHERE applied_on IS NULL OR status IN ('interested','preparing') OR archived_at IS NOT NULL` |
| Deployed and used | **Fix forward.** Do not roll the API back and do not downgrade |

Fixing forward:
1. **Contain.** Roll back only the website if the fault is there; the new API serves the old website. For a fault in the worker, turn it off. For a fault that damages data, pause the API project in Vercel.
2. **Fix** on a branch from the released commit, with a test that shows the fault, and through the same five checks. Never edit a migration that has run; add the next one.
3. **Deploy** with the normal workflow.
4. **If only the old API will do**, the unsent applications must first be exported and converted, person by person. That changes users' records and needs the owner's decision. It has not been scripted, because no wrong conversion could be undone.
5. **Restore** only for lost or damaged data. It loses everything entered since the restore point.

## What is not proven
- A restored copy has not been swapped into production, and the application has not been run against one.
- No scheduled run started by Vercel has been seen.
- The Mini App has not been tested on real iOS and Android devices for these releases.
- web3.career and USAJOBS have never answered a request from SCREED.

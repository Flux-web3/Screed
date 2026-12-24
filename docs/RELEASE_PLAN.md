# Release plan

The order for the open pull requests, what must be true before each step, and how to recover. Written on 24 December 2026 from the live repository, Vercel and Neon. The commands and checks themselves are in [PRODUCTION_LAUNCH.md](PRODUCTION_LAUNCH.md) and [RECOVERY.md](RECOVERY.md). 🔒 marks a step only the owner may start.

## Starting point
| | |
|---|---|
| Production API and website | `f23847e` |
| Production database | revision `0016_remote_eligibility`, 0 applications, 1,842 jobs, 57.9 MB (09:30 UTC) |
| Snapshots | none |
| Neon branches | 10 of 10 used. A `pre-deploy-…` name says when a branch was made; none has been restored or checked |
| Scheduled worker | last run 24 December, 08:27 UTC, the first on today's `main` (`163e54e`): Jobicy imported, 1,558 read, 69 new, none refused. The run before it was almost seven hours earlier. The worker runs `main`, so **a merge changes the worker before any deployment** |

## Which change needs which
| Release | Pull requests | Migration | Needs |
|---|---|---|---|
| A | #45 notification safety, then #37 worker schedule | none | #37 is independent of #45 in code; #45 goes first because #37 makes the worker, and so alerts, run more often |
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

#50 (alerts that cannot be sent are reported) was opened after the trial and is not part of it. It touches the same worker files as #37, #45 and S, and its worker part starts with the merge. Release it after A.

## Before anything
1. 🔒 **Rotate any credential that has been seen outside its store** (RECOVERY.md section 7, "Rotating several at once").
2. 🔒 **Confirm that alerts are off:** `SCREED_ALERTS_ENABLED` is not `true`, both as a repository variable and in the `production-worker` environment, which overrides it. In the log of the next worker run, `TELEGRAM_BOT_TOKEN:` must be empty. It was in the run of 24 December, 08:27 UTC, so that run could not send. This shows that run only: the setting can change, and an empty line cannot tell "off" from "token missing".
3. 🔒 **Have one restore point that has been restored once** (next section).

## A restore point that works
Neon Free allows 10 branches, one manual snapshot and 6 hours of history. A restore needs a free branch, so today even the 6-hour history may be unusable.

1. 🔒 Delete the oldest branch, `pre-deploy-a377f8f` (22 December, 31 MB). It holds the database as it was before the first real import, so it is the least useful of the ten. Once deleted it may not be recoverable.
2. 🔒 Take the one free snapshot of `production`.
3. 🔒 Restore it **to a new branch, never onto `production`**, and compare: `python -m screed_api.recovery fingerprint` on both, and `verify` on the copy. Then delete the copy.
4. Record the date and result in RECOVERY.md, "Evidence".

If the restore asks for a second free slot, the next oldest branch is `pre-deploy-cbca873`. The encrypted backup in a private repository (`ops/backup-repository/README.md`) is the second, independent route. It is built and tested, and not switched on.

## Release A
1. 🔒 Set `SCREED_WORKER_ENABLED=false` and wait until no worker run is active.
2. 🔒 Mark #45 ready and merge it. Update #37 from `main`, wait for all five checks, and merge it.
3. 🔒 Run *Deploy to production (manual)* with the merge commit. There is no migration.
4. 🔒 Set `SCREED_WORKER_ENABLED=true`. The next run must finish green, with a completed Jobicy import and an empty `TELEGRAM_BOT_TOKEN:`.
5. 🔒 Set up the Vercel schedule as #37 describes. It counts as working only after a run that Vercel itself started.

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
- No restore has been carried out on production's data.
- No scheduled run started by Vercel has been seen.
- The Mini App has not been tested on real iOS and Android devices for these releases.
- web3.career and USAJOBS have never answered a request from SCREED.

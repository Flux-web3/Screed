# SCREED backups: the private repository

Neon's free plan can undo mistakes for 6 hours and holds everything in one account. This template makes the independent copy: a daily encrypted backup, kept in a separate **private** GitHub repository and proven by restoring it.

**What it holds.** Everything users entered: accounts, profiles, saved jobs, applications, documents, settings. Every table is copied whole unless the tool names it, so a new one is not forgotten. **Left out:** the job catalogue, except for the jobs that user data refers to, and matches and the history of sent alerts. The catalogue grows by about 230 jobs a day whoever uses SCREED, and it is imported again after a restore. Copying it daily would pass the transfer limit within a month ("Limits" below).

**Nothing here runs from the public repository.** Its artifacts can be downloaded by anyone signed in to GitHub. The tool asks GitHub and refuses unless the repository it runs in is private.

## What a run does

**Job 1, backup.** It has no permission to delete anything.

1. Checks the settings and that `SCREED_TOOL_REF` is a full commit id. Without one the run stops here: nothing is downloaded and the database is not contacted.
2. Gets exactly that commit, and stops if it is not on SCREED's `main`.
3. Checks that this repository is private, adds up what the last 31 days transferred, and checks that the database role cannot change anything.
4. Takes the dump and a checksum of every table from **one** database snapshot, so writes made meanwhile cannot make them disagree. A transfer limit is applied before the dump. Only one backup can run at a time, wherever it was started.
5. Encrypts the three files (dump, kept job rows, manifest) to your public key (and to a key that exists only for this run), then deletes the plaintext.
6. **Stores the encrypted files.**
7. Downloads what was stored, opens it with the run's key, restores it into a throwaway PostgreSQL on the runner and compares every row and key. That step is given neither production's address nor any secret.
8. Marks the stored backup as verified, and records what the run transferred.

**Job 2, retention.** Starts only if job 1 passed completely. It alone can delete.

**Job 3, report.** Always runs, on its own machine. It tells the heartbeat service "ok" only if both others passed, and "failed" otherwise. If even that does not arrive, the service alerts you.

**If the restore fails**, you get an alert and nothing is deleted: the new file stays, unverified, and so does every older backup. Unverified backups do not count towards the 14 that are kept, so a run of failures cannot push out the ones that work. GitHub deletes every file after 90 days. If you ignored the alerts for that long, the last good backup would be gone too, so each failure message says how old the newest verified one is. Do not delete workflow runs: their files go with them.

## Who can see what

| Item | Where | Who can read it |
|---|---|---|
| Encrypted dump, job rows and manifest | Artifacts of the private repository, 35 days while backups work, never more than 90 | You. Useless without the private key |
| Private key | Offline, two places. **Never on GitHub** | You |
| Public key | Repository variable | Not secret: it can only encrypt |
| Database URL of `screed_backup` | Repository secret | Workflows of the private repository. The role reads everything and cannot change SCREED's data; it is not strictly read-only |
| Logs | Private repository | Totals only: no table counts, rows, host names or keys |
| Manifest (row counts, checksums) | Inside the encrypted file | You |

Anyone who can push to the private repository can read its secrets, so keep it to yourself: no collaborators, two-factor sign-in on. GitHub Free has no environments with approval for private repositories.

What the role `screed_backup` can and cannot do, and what a stolen password could still cause: `docs/SECURITY.md`, "The backup role". Changing the password, and what to do if it was stolen: `docs/RECOVERY.md`, section 7.

## The pinned tool

The tool sees your whole database, so it runs only from a commit you chose. `SCREED_TOOL_REF` has no default. A branch, a tag or a short id is refused, because each can point somewhere else tomorrow. A merge to SCREED's `main` therefore changes nothing here until you move the pin.

The Actions are pinned to commits, PostgreSQL's image to its digest and the Python packages to file hashes. PostgreSQL's client and `age` come from Ubuntu's signed archive.

**First pin:** the merge commit that brought this folder to `main`.

**Moving the pin.** Only needed when the tool itself changed: a backup needs no newer tool because the schema changed.

1. See what changed between the old and the new commit:
   ```bash
   git fetch origin main
   git log --oneline OLD..NEW -- apps/api/src/screed_api apps/api/requirements.backup.lock ops/backup-repository
   git diff OLD..NEW -- apps/api/src/screed_api/{backup_drill,backup_scope,recovery}.py \
     apps/api/src/screed_api/config.py apps/api/src/screed_api/db/{session,migration_state,roles}.py \
     apps/api/requirements.backup.lock ops/backup-repository
   ```
   Nothing listed: keep the pin.
2. Read it with one question in mind: could this send data anywhere, or write to the database? Check that the CI of that commit passed.
3. If `ops/backup-repository/.github/workflows/backup.yml` changed, copy it here as well.
4. Set the variable to the output of `git rev-parse NEW` (40 characters).
5. Run the workflow by hand and wait for all three jobs. If one fails, put the old id back.

## Set-up (owner, about 30 minutes)

Each step is yours: they create accounts, keys and a database role, which nobody else should do for you. Do them in this order; nothing runs on its own until step 6.

0. **Clean up the old set-up.** The backup workflow that used to be in the public repository had its own environment. Look at *Settings → Environments* there: if `production-backup` exists, delete it with its secrets (`DATABASE_DIRECT_URL`, `NEON_API_KEY`). Nothing uses them any more.
1. **Heartbeat.** At healthchecks.io (free, 20 checks) create the check *SCREED backup*: period 1 day, grace 12 hours. GitHub started this schedule up to 7 hours late in December 2026. Turn on e-mail and, if you like, Telegram. Keep the ping URL.
2. **Key pair**, on your own computer with [age](https://github.com/FiloSottile/age):
   ```bash
   age-keygen -o screed-backup.key
   ```
   It prints only the public key, `age1…`. Keep `screed-backup.key` offline in **two** places, such as a password manager and a USB stick. Without it no backup can ever be opened.
3. **Database role**, in Neon's SQL Editor on `production`, database `screed`, as `screed_owner`. This changes production (a new login role; no table or row).
   ```sql
   CREATE ROLE screed_backup NOLOGIN PASSWORD '<any long throwaway password>';
   ```
   On Neon's *Roles* page choose *Reset password* for it, so the real password is never in the editor's history. Then run `ALTER ROLE screed_backup LOGIN;` and the statements printed by `python -m screed_api.db.roles backup-grants`. They give read access and take away what every PostgreSQL role gets by default; `screed_app` keeps exactly what it had. Run them again whenever the backup says that the role can do too much. Do not *create* the role on the *Roles* page: roles made there can write to every table, and the backup refuses them.
4. **Private repository.** Create `screed-backups` with visibility **Private** and copy `.github/workflows/backup.yml` from this folder into it, at the same path. In *Settings → Billing → Budgets*, make sure the Actions budget is $0.
5. **Secrets and variables** (*Settings → Secrets and variables → Actions*, repository level):

   | Name | Kind | Value |
   |---|---|---|
   | `BACKUP_DATABASE_URL` | secret | Neon's **direct** URL for `screed_backup` (the host has no `-pooler`), ending in `?sslmode=require` |
   | `BACKUP_HEARTBEAT_URL` | secret | The ping URL from step 1 |
   | `BACKUP_AGE_RECIPIENTS` | variable | The **public** key from step 2 |
   | `SCREED_TOOL_REF` | variable | **Full** commit id of the reviewed tool ("The pinned tool" above) |
   | `SCREED_BACKUP_KEEP` | variable, optional | Verified backups to keep: 14 (at most 35) |
   | `SCREED_BACKUP_MAX_TRANSFER_MB` | variable, optional | Largest single backup: 100 |
   | `SCREED_BACKUP_MONTHLY_TRANSFER_MB` | variable, optional | All backups of any 31 days: 2500 (at most 3500) |

6. **Prove it once by hand.** Set the variable `SCREED_BACKUP_ENABLED` to `true`, open *Actions → SCREED backup → Run workflow*, and wait for every step to pass. Then restore that file yourself with your own key, on your own computer (`docs/RECOVERY.md`, section 1, step 4, path B), and delete the restored copy afterwards. Until you have done this, you do not have a backup you can rely on.
   *Optional, recommended once this works:* back up from a **read replica**, so that the stored URL cannot be used to write at all. Neon Console → *Branches* → `production` → *Add Read Replica*, smallest size. Put the replica's direct host into `BACKUP_DATABASE_URL` and run the workflow again. Neon Free allows 3; it sleeps when unused and adds a few minutes of compute a day. The same password still works on the main address, so keep it just as safe. This was tested on plain PostgreSQL, not on Neon: go back to the main host if the run fails.
7. **Leave it on.** The daily schedule has been active since step 6. To stop it, set `SCREED_BACKUP_ENABLED` to `false` and pause the heartbeat check.

Every three months, and after changing the key, repeat the restore with your own key and change the database password. The daily check proves everything except that *you* still have it.

## Limits

| Plan limit | What a daily backup uses (24 December 2026) | Guard |
|---|---|---|
| Neon Free: 5 GB transfer a month, shared with the API and worker. Passing it suspends the database | Priced at about 11 MB a run, 341 MB in 31 days: 7% | Warns at half, refuses at the limit: 100 MB a dump, 2.5 GB in 31 days |
| Neon Free: 100 compute hours a month | A few minutes a day | A killed run's connection ends after 30 minutes |
| GitHub Free: 500 MB of private artifacts | Under 2 MB a backup | One backup at most 100 MB, all together at most 300 MB |
| GitHub Free: $12 of private Actions minutes a month (about 2,000) | About 8 minutes a day over three jobs | The jobs stop at 30, 10 and 5 minutes |

**How a run is priced.** Neon counts the bytes its proxy sends to the client; compression happens only after that.

- The price is an **upper bound**, calculated inside the database before the dump: every row as `COPY` sends it (escaped characters, NULLs, message headers), 5% for encryption, and 5 MB for all other queries (1.5 MB measured). Tests count the real bytes for seven kinds of data and fail if the price is ever lower.
- Each attempt records its price, also when it fails later. An attempt without a record counts as the largest backup allowed. Repeated runs count separately.
- The sum covers any 31 days, so it holds whichever day Neon's month starts.
- It cannot see what the API, the worker or you transfer. That is why the limit is half of Neon's 5 GB. Neon's project page shows the total.
- Use this repository only for the backup: runs of other workflows would be counted too.

**How it grows.** Calculated by the tests in `test_operations_unit.py` from production's row sizes on 24 December 2026 and D-072 (227 new jobs a day, 22.5 KB each):

| Case | Most in 31 days | Of Neon's 5 GB |
|---|---|---|
| Today | 341 MB | 7% |
| 50 very active users, 20 different jobs each, after a year | at most 1,250 MB | 25% |
| *The earlier design (whole database), after one month* | *refused at 2,500 MB before the month was over* | *–* |

The rest stays for the API and the worker. In the week of 24 December they had used 15.6 MB of that month's allowance.

## When backups grow

A backup that is refused is a day without a copy, so the warning comes first. Once a daily backup this size would use half of the 31-day or single-file limit, the run **succeeds, stores and verifies the backup, and still ends red** with "over half of a transfer limit". The heartbeat stays "ok", because there is a good backup. In a model that keeps growing, the refusal follows more than 120 days later.

1. Look at the size of the largest tables: `/v1/admin/health`, `storage.largest_tables`. Unexpected growth is a fault to fix, not a reason for more transfer.
2. If it is real growth, the owner chooses: raise the two limits (up to their ceilings, after a look at Neon's project page), run every second day, leave out more of what can be rebuilt (a change to `backup_scope.py`), or a paid plan. Nothing here upgrades or pays for anything.

**If a backup is refused anyway,** the run fails, the heartbeat alerts, and the message names the limit and the age of the newest verified backup. Nothing is deleted while backups fail. Act within days: a restore would lose everything since that backup.

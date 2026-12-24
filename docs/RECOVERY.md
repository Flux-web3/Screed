# Recovery runbook (Batch 8)

How to recover SCREED from database loss, failed migrations, bad releases, worker outages, a notification backlog, accidental source activation, compromised credentials, and account-data requests.

**Status.** The procedures marked *CI-tested* run in CI against disposable PostgreSQL 16 with synthetic data (see [Evidence](#evidence)).
- None has been rehearsed on production data or on Neon.
- Steps that touch a real Neon project are written from Neon's documentation (audited on 2026-12-19, [Neon facts](#neon-facts-audited)) and have **not** been rehearsed.

**Approval rule.** Anything listed under *Requires owner approval* must not be done without the owner's explicit go-ahead for that specific incident. Previous approval does not carry over. Record the approval, the time and what will be lost in the incident log before acting.

Conventions:
- `$API` is the API base URL.
- Secrets are entered as described in [Entering a secret in a shell](#entering-a-secret-in-a-shell). `DATABASE_URL` is the pooled URL, `DATABASE_DIRECT_URL` the direct one.
- Commands that start with `python -m screed_api`, `alembic` or `screed-` run in `apps/api`, with its virtual environment active.
- All times are UTC.

## Contents
1. [Database restoration](#1-database-restoration)
2. [Migration failure](#2-migration-failure)
3. [Bad release](#3-bad-release)
4. [Worker outage](#4-worker-outage)
5. [Notification backlog](#5-notification-backlog)
6. [Accidental source activation](#6-accidental-source-activation)
7. [Credential compromise](#7-credential-compromise)
8. [Account-data recovery requests](#8-account-data-recovery-requests)

Also in this document: [Destructive operations](#destructive-operations), [Retention](#retention), [Tooling reference](#tooling-reference), [Neon facts](#neon-facts-audited), [Evidence](#evidence), [Limitations and owner decisions](#limitations-and-owner-decisions).

---

## Entering a secret in a shell

Every command in these documents that needs a token, a password or a database URL is a block in round brackets that asks for it. This holds for macOS (zsh, and its Bash 3.2), Linux Bash and zsh.

- **Paste the whole block, from `(` to `)`, press Enter, then enter the value when it asks.** Nothing is shown while you paste it. Paste the next block only when this one has finished.
- **No `(hidden)` prompt, no value.** If the block shows an error or a normal prompt instead of asking, enter nothing: the terminal would show it and keep it. Open a new terminal window and paste the block again.
- The brackets matter. The shell reads the block to the end before it asks, so no line of it can be taken for the value. The value also disappears when the block ends. Never add a line after `)`.
- Change the words in capitals first, such as `INCIDENT_ID`. Never write a value into the command: it would stay in the shell history. A space in front of a command does not reliably keep it out of the history; that depends on the shell's settings.
- A value reaches the program through its environment or through a pipe, never as an argument, which every program on the computer can read. `python -m screed_api.recovery` has the options `--url` and `--target-url` for disposable test databases: do not use them with a real password.
- There are no comments behind commands. zsh, the shell of macOS, does not ignore a `#` typed at the prompt: it hands the words after it to the command. `curl` then takes them for more addresses and sends the token there too, over plain HTTP. Whoever pasted the older "Safe diagnostics" commands into zsh must treat that admin token as exposed. Whether it left the computer depends on whether the network resolves names such as `revisions`, or uses an HTTP proxy.
- Do not use `set -x`, `curl -v`, `--trace` or `-L`. `curl -q` ignores a personal `.curlrc`, which could switch on tracing.
- Keep `sslmode=require&channel_binding=require` in every Neon URL. Never switch off certificate checks.
- Use your own computer. Never use a shared or recorded terminal, a GitHub Actions log or an AI assistant's session. Afterwards clear the clipboard, and the clipboard history if there is one.

*Tested on 24 December 2026* with made-up values, on Linux: every block was pasted into Bash 3.2.57 (the version macOS has), Bash 5.2 and zsh. No value reached the screen, the history or an argument. The database blocks ran against a local PostgreSQL 16 over TLS; a server that asked for the password in plain text was refused. Not tested on a real Mac or against Neon. `test_docs_commands_unit.py` keeps the unsafe forms out of these documents.

**Making a new secret:** let the password manager generate it (48 letters and digits), so that it is never on the screen. Without that, this copies a new one to the clipboard on macOS; on Linux, use `xclip -selection clipboard` or `wl-copy` instead of `pbcopy`:
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48), end='')" | pbcopy
```

---

## Safe diagnostics (read-only, usable in every procedure)

Without a secret: whether the process is up (never touches the database), then the state of the database, migrations and configuration:
```bash
curl -q -sS https://screed-api.vercel.app/health/live
curl -q -sS https://screed-api.vercel.app/health/ready
```
With the admin token: `health` (worker, leases, failures, backlog, sources, storage, revisions), `worker` (schedules, recent runs, heartbeats), `sources` (authorization, enabled state, health) and `notifications/health`:
```bash
(
  set +x
  API=https://screed-api.vercel.app
  printf 'Admin token (hidden): '; IFS= read -rs T; echo
  if [ "${#T}" -lt 32 ]; then echo 'Too short, nothing was sent'; exit 1; fi
  for P in health worker sources notifications/health; do
    echo "== $P"
    printf 'Authorization: Bearer %s\n' "$T" | curl -q -sS -H @- "$API/v1/admin/$P"
    echo
  done
)
```
With the direct database URL: schedules and heartbeats, the database revision, and the integrity report. All of it only reads:
```bash
(
  set +x
  printf 'Direct URL (hidden): '; IFS= read -rs DATABASE_DIRECT_URL; echo
  case "$DATABASE_DIRECT_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
  export DATABASE_DIRECT_URL
  export DATABASE_URL="$DATABASE_DIRECT_URL"
  screed-worker status
  alembic current
  python -m screed_api.recovery verify
)
```

`/v1/admin/health` reports the following (counts, ages, keys and sizes only; no personal data, tokens, URLs or error text):

| Section | Fields |
|---|---|
| `worker` | `last_seen_seconds_ago`, `overdue_tasks`, `expired_task_leases`, `oldest_task_lease_seconds`, `unclean_stops_7d` (workers that went silent without recording a stop), `failing_tasks` (3 or more consecutive failures) |
| `ingestion` | `failing_enabled_sources`, `blocked_sources`, `waiting_sources`, `import_failed_sources`, `disabled_sources` |
| `notifications` | queue by status, `due_backlog_oldest_seconds`, `stale_leases`, sent and failed in the last 24 h |
| `database` | `database`, `migrations` (`ok`, `pending`, `ahead`, `not_migrated`, `unknown`), `current_revision`, `expected_revision` |
| `storage` | `database_bytes` (all databases of the server), `large_objects` (SCREED has none), the 8 largest tables (bytes and estimated rows), the exact `source_runs` count (that table is never pruned) |

`verify` reads every row of every table. On a large production database, run it on a restored copy or a Neon branch, not on the primary during peak use.

---

## 1. Database restoration

There are two restore paths:
- **A. Neon instant restore** (point in time, within the history window: 6 hours on the Free plan). The whole database comes back. Not rehearsed.
- **B. Backup file** from the private repository. It holds everything users entered, but not the job catalogue (D-098). CI-tested on disposable PostgreSQL.

Prefer A for recent mistakes. Use B when the history window has passed, the project is lost, or the data must move to another project or provider.

**A backup is the past, and the past is unsafe to open.** It brings back sessions that were signed out, old passwords, alerts that were turned off, sources that were switched off, and accounts that were deleted. So nothing may use a restored database until `after_restore secure` has run on it (D-099).

**Symptoms**
- Data deleted or corrupted by an operator, a bug or a bad migration.
- `/health/ready` reports `database: unavailable` for a long time while Neon reports a project problem.
- `verify` reports orphans, duplicate keys or constraints that are not validated.

**Safe diagnostic commands**
- The safe diagnostics above.
- `python -m screed_api.recovery fingerprint` gives per-table counts and checksums, which you can compare against a full backup's manifest.
- Neon Console: Branches, and the branch's history window and snapshots. Use Time Travel Assist for read-only queries at a past timestamp before choosing a restore point.

**Recovery steps.** Do them in this order, on a trusted computer, from a checkout of the commit that production runs. If that commit has no `after_restore`, use `main`.

#### Close

1. **Stop every import.** Set the repository variable `SCREED_WORKER_ENABLED` to `false`. Wait until no *Scheduled worker* run is queued or in progress, and start no `screed-worker` or `screed-ingest` by hand. Note the time.
2. **Stop the API.** Vercel → project `screed-api` → *Settings → General → Pause Project*. It answers 503 until step 9. Telegram keeps messages to the bot and sends them again later.
3. **Stop the backups:** set `SCREED_BACKUP_ENABLED` to `false` in the private repository, so that a damaged database is not copied.

#### Restore

4. Restore by path A **or** path B.

   *Path A.*
   1. **Check the number of branches first.** Neon keeps the state from before the restore as a new branch, `production_old_<time>`, and the Free plan allows 10 branches. On 24 December 2026, 9 were in use. If all 10 are, Neon may refuse the restore. Deleting a restore point to make room needs the owner's approval ("Restore points and the branch limit" below). If the 6 hours are running out, that decision is urgent.
   2. Find the last good moment with Time Travel Assist and confirm that it is inside the history window.
   3. Console → `production` → *Backup & Restore* → *Restore from history*. The address stays the same, which is why step 2 comes first.
   4. The `_old_` branch has no compute. Add one (*Branches* → the branch → *Computes*), then copy its **direct** address: it is `SCREED_PREVIOUS_URL` in step 6.
   5. Passwords of database roles are part of the database, so they went back too. Set the present ones again, or change them (section 7).

   *Path B.*
   1. In the private repository, find the newest *SCREED backup* run that has a `screed-verified-…` artifact. The run itself may be red: a warning about size or a failed clean-up does not make its backup worse. Download the `screed-backup-…` artifact of the same number and unzip it. A backup without a `verified` artifact was never restored; use one only if there is no other.
   2. Decrypt all three files with your offline key, under these names:
      ```bash
      umask 077
      age -d -i screed-backup.key -o screed.dump               screed-*.dump.age
      age -d -i screed-backup.key -o screed.dump.rows.gz       screed-*.dump.rows.gz.age
      age -d -i screed-backup.key -o screed.dump.manifest.json screed-*.dump.manifest.json.age
      ```
   3. Create an **empty** database in a new Neon project, so that the damaged one stays as it is. The tool refuses a database that already has tables. To rehearse, use PostgreSQL 16 on your own computer instead.
   4. Restore and compare every row with the backup:
      ```bash
      (
        set +x
        printf 'Direct URL of the EMPTY database, as its owner (hidden): '; IFS= read -rs SCREED_RESTORE_TARGET_URL; echo
        case "$SCREED_RESTORE_TARGET_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
        export SCREED_RESTORE_TARGET_URL
        python -m screed_api.recovery restore /secure/screed.dump &&
          DATABASE_DIRECT_URL="$SCREED_RESTORE_TARGET_URL" \
          python -m screed_api.recovery verify --manifest /secure/screed.dump.manifest.json
      )
      ```
      A damaged or incomplete file leaves the database empty, never half-loaded. After `restore` the database refuses every write until step 6, whoever connects.
5. **Bring the schema up to date.** This does nothing if it already is. For path A the URL is production's:
   ```bash
   (
     set +x
     printf 'Direct URL of the restored database (hidden): '; IFS= read -rs DATABASE_DIRECT_URL; echo
     case "$DATABASE_DIRECT_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
     export DATABASE_DIRECT_URL
     alembic upgrade head
   )
   ```

#### Make it safe

6. **End all old access.** Give it the database from before the restore: path A, the `_old_` branch; path B, the damaged project. It is only read.
   ```bash
   (
     set +x
     printf 'Direct URL of the restored database (hidden): '; IFS= read -rs SCREED_RESTORE_TARGET_URL; echo
     case "$SCREED_RESTORE_TARGET_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
     export SCREED_RESTORE_TARGET_URL
     printf 'Direct URL of the database before the restore (hidden): '; IFS= read -rs SCREED_PREVIOUS_URL; echo
     case "$SCREED_PREVIOUS_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
     export SCREED_PREVIOUS_URL
     python -m screed_api.after_restore secure > after-restore.json
   )
   ```
   If that database cannot be read, **or you do not trust it** (somebody changed accounts or passwords in it), leave out the three lines about `SCREED_PREVIOUS_URL` and run `secure --previous-lost`. That is safe but hard on users: see the table. A project that Neon suspended for its limits is not damaged; ask first whether waiting or a paid month is better than a restore.

   Everything happens in one transaction. If the command fails, nothing changed and the database stays closed. Keep the output: steps 7 and 10 need it. It has account ids, no addresses.

   | After `secure` | With the previous database | `--previous-lost` |
   |---|---|---|
   | Sessions, reset links, open Telegram requests | All ended. Everybody signs in again | The same |
   | Passwords and sign-in methods | As just before the restore. An old password does not work | Every password removed |
   | Accounts deleted since the backup | Deleted again, if that database's log accounts for all of them. Otherwise disabled, for you to decide | Unknown, so **every** account is disabled |
   | Disabled accounts | As just before the restore | Disabled |
   | Alerts and reminders | Off for everybody; what was queued is cancelled | The same |
   | Sources | All off, with a report. Jobicy is on hold as well | The same |

7. **Decide about the accounts in `accounts_to_decide`.** They are disabled: nobody can sign in and nothing is sent. Do not open one because it is on the list. Wait until the person writes, find the account by its address, and send the link **only to the address the account is registered with**, never to another one, not even the one they write from.
   ```bash
   (
     set +x
     printf 'Direct URL of the restored database (hidden): '; IFS= read -rs SCREED_RESTORE_TARGET_URL; echo
     case "$SCREED_RESTORE_TARGET_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
     export SCREED_RESTORE_TARGET_URL
     export APP_BASE_URL='https://WEBSITE'
     python -m screed_api.after_restore account ACCOUNT_ID --open
   )
   ```
   `--open` is for a person who wants to keep the account. Use `--erase` instead for one who had deleted it.

   `--open` removes the old password and any Telegram link and prints a link, valid for 30 minutes, with which the person sets a new password. It works once the website is back (step 9). Accounts in `of_these_disabled_before_backup` had been disabled by an operator: find out why first. An account that nobody asks for stays disabled; when to erase it is the owner's decision.

#### Connect

8. *Path B only.* The new project has no roles or grants. Create `screed_app` and `screed_backup` and run `python -m screed_api.db.roles grants` and `backup-grants`. Then change the addresses: `DATABASE_URL` on the Vercel project, `DATABASE_DIRECT_URL` and `WORKER_DATABASE_URL` in GitHub, `BACKUP_DATABASE_URL` in the private repository.
9. **Open the API again:** unpause the project; for path B also redeploy it, so that it uses the new address. Check that `/health/ready` is 200 and that a known test account can sign in with its present password. `/v1/admin/health` stays `degraded` with `no_live_source` until step 10, which is right.
10. **Confirm the sources one at a time.** In the report of step 6, look at each source's `on_before_restore`. Switch one on only if **all** of this is true; if anything is unknown (`null`), ask the owner:
    - it was on just before the restore (`true`), and no `reason_before_restore` says otherwise;
    - it is still in `APPROVED_SOURCES`, and no incident or message from the provider since the backup says stop;
    - the owner agrees. For **Jobicy**: also finish "Jobicy after a restore" below first.
    ```bash
    (
      set +x
      API=https://screed-api.vercel.app
      SOURCE=source_key
      BODY='{"enabled": true, "reason": "confirmed after restore INCIDENT_ID"}'
      printf 'Admin token (hidden): '; IFS= read -rs T; echo
      if [ "${#T}" -lt 32 ]; then echo 'Too short, nothing was sent'; exit 1; fi
      printf 'Authorization: Bearer %s\n' "$T" |
        curl -q -sS -H @- -H 'Content-Type: application/json' -d "$BODY" "$API/v1/admin/sources/$SOURCE/status"
    )
    ```
11. **Start the worker:** `SCREED_WORKER_ENABLED=true`. Wait for one run with a successful import. After path B the catalogue starts with the jobs people saved or applied to; Jobicy shows about seven days, so the rest fills up from there. Matches are calculated again.

#### Reopen

12. **Alerts, last.** Only after the first successful imports:
    ```bash
    (
      set +x
      printf 'Direct URL of the restored database (hidden): '; IFS= read -rs SCREED_RESTORE_TARGET_URL; echo
      case "$SCREED_RESTORE_TARGET_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
      export SCREED_RESTORE_TARGET_URL
      printf 'Direct URL of the database before the restore (hidden): '; IFS= read -rs SCREED_PREVIOUS_URL; echo
      case "$SCREED_PREVIOUS_URL" in (postgres*://*:*@*/*) ;; (*) echo 'Not a complete database URL, nothing was run'; exit 1 ;; esac
      export SCREED_PREVIOUS_URL
      python -m screed_api.after_restore alerts
    )
    ```
    It turns alerts and reminders on again only for people who had them on just before the restore and have not changed the setting since. Alerts cover jobs found from now on, so nothing old is sent. Without the previous database there is no such list: everybody turns them on again in the settings. Never turn them on for all.
13. **Tell the users** what was lost and that they must sign in again. Things they deleted one by one since the backup, such as a document or a saved search, are back: say so, and ask them to delete them again.
14. **Tidy up.** Delete the decrypted files and `after-restore.json`. Turn the backups on again, run one by hand and wait for it to pass. Keep the previous database until all accounts are decided and the owner approves deleting it: it holds personal data too.

#### Jobicy after a restore

SCREED keeps its limits towards Jobicy in the database (D-093), so a restore takes them back too: when the last import started (`last_run_started_at`), a wait Jobicy asked for (`not_before`) and the mark of an unrecorded answer (`unanswered_run`). The checks still run, but on old values: an import could start within the hour, or in the middle of a wait. SCREED cannot tell that it was restored. These steps apply to every restore, a deploy's restore point included, and again after each one.

1. **Before the restore, every import was stopped** (step 1 above). You need the time you noted.
2. **Hold Jobicy**, before anything else uses the restored database. `after_restore secure` has done this. Only if it could not be used, run it by hand, as the database's owner (Neon SQL editor). After path B, type `SET default_transaction_read_only = off;` first:

   ```sql
   UPDATE sources
   SET sync_state = sync_state || jsonb_build_object(
         'unanswered_run', 'restored-backup',
         'not_before',
         to_char(
           greatest(now() + interval '61 minutes', (sync_state ->> 'not_before')::timestamptz)
             AT TIME ZONE 'UTC',
           'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'
         )
       )
   WHERE source_key = 'jobicy'
   RETURNING sync_state;
   ```

   One row means that every Jobicy import is now refused, whatever starts it and however much time passes, until step 5. The 61 minutes count from now, which is later than any import step 1 let finish. Nothing is shortened. No row means that the backup is older than Jobicy's set-up. SCREED then registers Jobicy switched off; before you switch it on, wait until the 61 minutes and any wait found in step 4 are over.
3. The worker may run meanwhile. While Jobicy is switched off its import is skipped. If it is switched on before step 5, its import fails with `answer_unknown`, the workflow run turns red and admin health reports `source_blocked`. That is the hold working.
4. **Find the last wait Jobicy asked for.** Use the first of these that is possible:
   - *The database from before the restore can still be read, and you trust this row* (path A: the `_old_` branch; path B: the damaged project):
     ```sql
     SELECT last_run_started_at, sync_state FROM sources WHERE source_key = 'jobicy';
     ```
     The time is its `not_before`. If it has none, no wait was asked for: use the present time. If it has `unanswered_run`, that answer was lost: find the time as in `OPERATIONS.md`, "Jobicy's answer was not recorded", steps 1 to 3.
   - *Otherwise, the logs* of every worker run since the backup, and of any import started by hand: search for `jobicy wants no request before`. The time is the latest one found. If every log is there, every import in them finished, and none has that line, use the present time.
   - *Otherwise it is unknown.* Use a day after the time from step 1, or the time Jobicy gives you if you ask. Do not assume there was no wait.
5. **Release Jobicy** with the statement in `OPERATIONS.md`, "Jobicy's answer was not recorded", step 4, and the time from step 4 here. It keeps the later of that time and the 61 minutes from step 2, so it cannot allow an import too early by itself. The next import then starts on its own when that time is over.

Never remove the mark or `not_before` by hand to save time. Never start a worker against the old database or a rehearsal copy: each database counts for itself, so together they would import too often.


*Taking backups.* Use `python -m screed_api.recovery backup FILE` with `DATABASE_DIRECT_URL` set to the **direct (unpooled)** URL, as Neon advises for `pg_dump`. Use `pg_dump` version 16 or later, matching the server.
- It copies the whole database. The daily job adds `--user-data`: everything users entered, but only those jobs that user data refers to, and no matches or history of sent alerts (`backup_scope.py`). Those rows are in a third file, `FILE.rows.gz`, and all three belong together.
- It writes a custom-format dump plus `FILE.manifest.json` (revision, per-table counts and md5 checksums, constraints, indexes; hashes only, no row data). Both come from one exported snapshot, so the application can keep writing.
- Only one backup of a database runs at a time; a second one stops with "another backup of this database is still running".
- The checksums do not depend on the server's language or time zone (version 2, D-095). `verify` refuses a manifest of another version.
- It never overwrites an existing file.
- The dump **contains personal data and password hashes**. Store it encrypted with restricted access, and delete it according to the retention decision (owner).

**Data-loss risks**
- A: every write after the restore point is discarded, across **all databases on the branch**. It is recoverable only from the `_old_` backup branch until that branch is deleted.
- B: every write after the dump was taken is lost.
- Both:
  - users who registered since the restore point have to register again; saved jobs, applications and documents since then are gone;
  - single things users deleted since then are back (step 13). Only whole accounts are deleted again;
  - everybody has to sign in again, and alerts stop until step 12. Matches found in between are visible in SCREED but not sent.
- B as well: the job catalogue, matches and the history of sent alerts. The first two come back by themselves.
- **Skipping `secure`** lets revoked sessions and old passwords work again and sends queued alerts a second time.
- The worker's leases and rate-limit windows are restored as they were. Leases expire on their own (CI-tested), and rate-limit windows age out.
- Jobicy's limits and every source's switch go back too and do **not** correct themselves; `secure` stops both.

**Verification**
- `verify` returns `ok: true`, `migration_state: ok`, no problems; with a manifest, also `matches_backup: true`.
- `/health/ready` returns 200, and `/v1/admin/health` has no `migrations_*` reason.
- A known test account can sign in, and its saved jobs and export are present. A session from before the restore gets 401.
- An account that was deleted since the backup cannot sign in (check one from `accounts_deleted_again` by count only).
- `/v1/admin/sources` shows exactly the sources confirmed in step 10 as enabled.
- `screed-worker status` shows schedules, and leases clear within `WORKER_LEASE_SECONDS`.
- `/v1/admin/health` has no `source_blocked` once Jobicy is released, and the next `ingest:jobicy` run succeeds.

**Requires owner approval**
- Any restore that replaces or redirects production data (A, or B followed by switching the services' database URLs).
- Deleting the `_old_` backup branch.
- Changing the Neon history window or snapshot schedule (affects cost).
- Restoring a dump outside Neon (moves personal data).
- Switching any source on again, erasing accounts in step 7, and turning alerts on (step 12).

---

## 2. Migration failure

**Symptoms**
- `alembic upgrade head` exits non-zero.
- The deploy process died during a migration.
- `/health/ready` returns 503 with `migrations: pending`.
- The worker exits with code 3 and `{"error": "schema_not_ready", ...}`.

**Safe diagnostic commands**
- `alembic current` and `alembic history --indicate-current`.
- `/health/ready`, and `/v1/admin/health` (`database.current_revision`, `database.expected_revision`).
- Look for a stuck session:
  ```sql
  SELECT pid, state, wait_event_type, now() - xact_start AS age, left(query, 80)
  FROM pg_stat_activity
  WHERE datname = current_database();
  ```
- Held migration locks: `SELECT * FROM pg_locks WHERE locktype = 'advisory'`.

**Recovery steps (CI-tested)**
1. The whole `alembic upgrade` runs in **one transaction**. A failed or killed upgrade rolls back every migration in that run, and the database stays at the revision it had before. There is nothing to repair by hand: no partial columns and no half-created tables (CI-tested by killing the process with SIGKILL mid-migration, and by forcing a conflict in 0008 after 0007 ran).
2. If the process was killed, PostgreSQL rolls back once it notices the dead connection. Wait until no other session of the deployer is listed in `pg_stat_activity`.
3. Upgrades take a transaction-scoped PostgreSQL advisory lock (`migrations/env.py`). A second concurrent `alembic upgrade` waits, then finds nothing to do (CI-tested). The lock is released automatically on commit, rollback or disconnect, so a crashed run never leaves a lock behind.
4. Fix the cause: the error text names the object; for a lock timeout, retry outside peak hours. Then rerun `alembic upgrade head`, or the gated form `python -m screed_api.release migrate --restore-point NAME` (Batch 10). The gated form refuses to run without a named restore point, refuses a schema that is `ahead` or `unknown`, and fails unless the state afterwards is `ok`. The deploy workflow stops at a failed migration before any code is deployed (`PRODUCTION_LAUNCH.md` sections 3–4).
5. Keep the previous release running. It is compatible with the old schema, and the worker refuses to run against a schema that is behind the code.

**Data-loss risks**
- None from the rollback itself.
- Manual "fixes" (dropping a conflicting object, editing `alembic_version`) can lose data and need approval.
- Never edit an applied migration.

**Verification**
- `alembic current` shows the head.
- `alembic check` reports no new operations.
- `/health/ready` reports `migrations: ok`.
- `screed-worker once` exits 0.

**Requires owner approval**
- Running migrations against production at all (a deploy step).
- `alembic downgrade` (drops columns or tables and their data).
- Manually dropping or altering objects.
- Editing `alembic_version`.

---

## 3. Bad release

**Symptoms**
- Error rates rise after a deploy, or smoke tests fail (`docs/DEPLOYMENT.md`).
- `/v1/admin/health` turns `degraded` or `failing` after a deploy.

**Safe diagnostic commands**
- Render deploy history and logs: search by `X-Request-ID`; logs carry no secrets.
- `/health/ready` and `/v1/admin/health`.
- `git log` between the two commits; the list of migrations that the release added.

**Recovery steps**
1. **Code:** run the *Deploy to production (manual)* workflow with the previous commit (Batch 10). Its preflight sees the schema `ahead`, skips migration, and verifies with `release verify --rollback`, which accepts exactly that state and nothing else. Or redeploy the previous commit from Render's deploy history and run `release verify --rollback` by hand.
   - Migrations are additive, so the old code runs against the new schema.
   - A database that is "ahead" of the code is reported as `migrations: ahead`: readiness returns 503 so the mismatch is visible, while the worker logs a warning and keeps running (CI-tested).
2. **Configuration:** revert the environment variable and redeploy.
3. **Data written by the bad release:** decide whether to correct it with a reviewed script (preferred) or with a point-in-time restore (section 1, destructive).
4. Do **not** downgrade the schema to "match" the old code unless a migration itself is broken. Downgrades drop data.

**Data-loss risks**
- A code rollback loses nothing.
- A schema downgrade or a point-in-time restore loses data (see sections 1 and 2).

**Verification**
- The smoke tests in `docs/DEPLOYMENT.md` pass.
- `/v1/admin/health` returns to `ok`, or only the expected `migrations_ahead` remains until the fix is redeployed.

**Requires owner approval**
- Every production deploy and rollback.
- Schema downgrade.
- Data restore.
- Data-correction scripts that touch user data.

---

## 4. Worker outage

**Symptoms**
- `/v1/admin/health` shows `worker_not_running`, `worker_runs_missing`, `tasks_overdue`, `task_leases_expired` or `tasks_failing`, or a rising `unclean_stops_7d`.
- The catalogue stops refreshing.
- Alerts stop being delivered.

**Safe diagnostic commands**
- `screed-worker status`.
- `/v1/admin/worker`: recent runs, with sanitized errors.
- `/v1/admin/health`: `oldest_task_lease_seconds`, `expired_task_leases`, `failing_tasks`.
- To see who holds what:
  ```sql
  SELECT task_key, lease_owner, lease_expires_at, consecutive_failures
  FROM scheduled_tasks
  WHERE lease_owner IS NOT NULL OR consecutive_failures > 0;
  ```

**What the worker already does on its own (CI-tested)**

| Event | Behaviour |
|---|---|
| `SIGTERM` or `SIGINT` | Finishes the current task, records it, releases its lease, records a clean stop and leases nothing more. Unstarted work stays due for the next worker. |
| SIGKILL, OOM or host loss | The claimed task keeps its lease and an open `task_runs` row. After `WORKER_LEASE_SECONDS` (default 7200 s) any worker reclaims it, closes the orphaned run as `failed: lease expired before completion` and runs the task once. Nothing is lost; the cost is a delay of up to one lease period. |
| Database unavailable | The `run` loop does not exit. It logs `database unavailable; worker will retry` with the error class only, drops pooled connections and retries with capped exponential backoff and jitter (5 s doubling to 300 s). It logs `database available again` and resumes. |
| Database lost after a task ran but before its result was stored | The lease stays, and the task reruns after expiry (at-least-once). |
| Overlapping `screed-worker once` runs | Each task runs exactly once across them (`FOR UPDATE SKIP LOCKED`). |
| Poison task (always fails) | Backs off exponentially to `WORKER_RETRY_MAX_SECONDS` and is never disabled silently. Other tasks keep their schedules. It shows in `failing_tasks`. |
| Schema behind the code | `screed-worker run` and `once` exit with code 3 before touching anything. |

**Recovery steps**
1. If no worker is running, start one (or run `screed-worker once`). Overdue work is picked up immediately.
2. If a dead worker holds a long lease and waiting is unacceptable, release that one lease by hand:
   ```sql
   UPDATE scheduled_tasks
   SET lease_expires_at = now()
   WHERE task_key = '<key>' AND lease_owner = '<dead worker id>';
   ```
   **Only after confirming that worker process is gone**, otherwise the task runs twice concurrently.
3. For a poison task, read its sanitized `last_error` and fix the cause in code. For an ingest task, use the source's kill switch to stop it durably (section 6). `UPDATE scheduled_tasks SET enabled = false` is undone by the next worker start.

**Data-loss risks**
- None from waiting.
- Releasing a lease of a live worker runs a task twice. Tasks are idempotent, but a second notification delivery run could resend a message that is in flight.

**Verification**
- `last_seen_seconds_ago` is small.
- `overdue_tasks` and `expired_task_leases` are 0.
- The task's `consecutive_failures` resets to 0 after a success.

**Requires owner approval**
- Changing worker hosting (a cost; `docs/DEPLOYMENT.md` "Worker options").
- Manually releasing a lease in production.
- Disabling a maintenance task.

---

## 5. Notification backlog

**Symptoms**
- `/v1/admin/health` shows `notification_backlog`, `notification_leases_expired`, a reason that starts with `alerts_` (`OPERATIONS.md`, reason table), or one for reminders: `reminder_backlog`, `reminder_leases_expired`, `reminders_failed_24h`, `reminders_delivery_unknown_24h`.
- Users report missing alerts.

**Safe diagnostic commands**
- `/v1/admin/notifications/health`: queue by status, oldest due backlog, stale leases, failures by error code, channels by status.
- `/v1/admin/notifications/failed`: identifiers and sanitized errors only.
- Check that the worker is running and that `notifications:deliver` is not failing (section 4).

**Recovery steps**
1. Restore the worker first; most backlogs are a stopped worker.
2. Delivery leases expire after `NOTIFY_LEASE_SECONDS`. What had not been sent is retried automatically.
   - A notification becomes `sent` **only after Telegram confirms delivery**.
   - A restart after an interrupted batch sends each alert exactly once when Telegram had not confirmed it (CI-tested).
   - A crash while a message is being sent leaves its outcome unknown (D-097): an alert is not sent again and stays in the app; an application reminder is repeated once, marked as a possible repeat.
   - Reminders missed while Telegram was blocked come back by themselves once the user unblocks the bot, if they are at most 48 hours late.
3. Transient Telegram errors and 429s retry with backoff. A rejected bot token stops delivery runs: rotate it (section 7).
4. Alerts past `NOTIFY_EXPIRY_HOURS` expire instead of being delivered late. This is intended; do not requeue them in bulk.
5. Requeue individual permanently failed notifications with `POST /v1/admin/notifications/{id}/retry` once the cause is fixed. It refuses `delivery_unknown`: the user may already have the message.

**Data-loss risks**
- Expired alerts are not delivered; this is by design.
- Bulk requeueing can spam users with stale alerts.

**Verification**
- `due_backlog_oldest_seconds` falls below 30 minutes.
- `stale_leases` is 0.
- `sent_last_24h` rises.

**Requires owner approval**
- Bulk requeue.
- Any change to alert policy (frequency, limits, expiry).
- Messaging users about an outage.

---

## 6. Accidental source activation

**Symptoms**
- A source that is not approved appears enabled, or `ingest:<key>` runs appear in `/v1/admin/worker`.
- `/v1/admin/sources` shows an unexpected `is_enabled`.
- Unknown jobs appear in the catalogue.

**Safe diagnostic commands**
- `/v1/admin/sources`.
- `/v1/admin/health` (`ingestion.disabled_sources`).
- `/v1/admin/runs?source_key=<key>`.
- Check `APPROVED_SOURCES` in `apps/api/src/screed_api/ingestion/approvals.py` at the deployed commit. It is a reviewed code constant, not configuration, and it must list only sources the owner approved (today: `jobicy`, D-068).

**Recovery steps**
1. Kill switch, immediate and durable:
   ```bash
   (
     set +x
     API=https://screed-api.vercel.app
     SOURCE=source_key
     BODY='{"enabled": false, "reason": "accidental activation INCIDENT_ID"}'
     printf 'Admin token (hidden): '; IFS= read -rs T; echo
     if [ "${#T}" -lt 32 ]; then echo 'Too short, nothing was sent'; exit 1; fi
     printf 'Authorization: Bearer %s\n' "$T" |
       curl -q -sS -H @- -H 'Content-Type: application/json' -d "$BODY" "$API/v1/admin/sources/$SOURCE/status"
   )
   ```
   The next ingest task for that source is skipped, not failed.
2. If the source was approved in code by mistake, remove it from `APPROVED_SOURCES` through a reviewed commit and redeploy. The kill switch cannot enable an unapproved live source (409), so an unapproved source can only have been enabled by a direct database write; find out who made it.
3. Decide what to do with the jobs it ingested. They carry source provenance (`job_sources.source_id`, `source_runs`), so they can be identified exactly. Removing them is a data operation (see approval).

**Data-loss risks**
- Disabling loses nothing.
- Deleting ingested jobs also removes users' saved jobs and alerts that reference them (foreign keys), so prefer closing them through the lifecycle.

**Verification**
- The source shows `is_enabled: false` and appears in `disabled_sources`.
- No new `source_runs` rows for it.
- The schedule shows the task skipped.

**Requires owner approval**
- Re-enabling or approving any source.
- Deleting or closing jobs that came from it.
- Notifying the source operator if its terms were breached.

---

## 7. Credential compromise

**Symptoms**
- A secret appears in a log, a commit, a screenshot or a chat.
- Unexpected admin API use.
- Telegram reports the bot token was used elsewhere.
- Neon shows unknown connections.

**Safe diagnostic commands**
- Vercel runtime logs and Neon's activity log.
- `security_audit_events` (sign-ins, password changes, lockouts; no secrets stored).
- `git log -S '<fragment>'` to find a committed secret (never paste the full secret anywhere).

**Recovery steps.** Rotate the exposed secret first, then investigate. Values live only in Vercel, GitHub environments, Neon and the owner's password manager. Vercel applies a changed variable **only to a new deployment**: run *Deploy to production (manual)* again **for the commit that is live now**. The newest commit on `main` may hold code that was never released.

| Secret | Rotate by | Side effects |
|---|---|---|
| Database role `screed_app` (`DATABASE_URL` in Vercel `screed-api`; `WORKER_DATABASE_URL` in GitHub `production-worker`) | Neon Console → *Roles* → *Reset password*. Put the new **pooled** URL in both places and redeploy the API. | The API cannot open new connections from the reset until the redeployment. Open sessions survive: restart the compute to close them (below). |
| Database role `screed_owner` (`DATABASE_DIRECT_URL` in GitHub `production`) | Reset the password; put the new **direct** URL there. | None for visitors. Deployments fail until it is updated. |
| `VERCEL_TOKEN` (GitHub `production`) | Vercel → *Account Settings → Tokens*: create, replace, delete the old one. | Deployments fail until it is updated. |
| `BACKUP_DATABASE_URL` (role `screed_backup`) | Planned: "Changing the backup password" below. Suspicious: "The backup password was changed or stolen" below. | None for SCREED: only backups use it. |
| The backup private key (`screed-backup.key`) | Make a new pair, replace `BACKUP_AGE_RECIPIENTS`, run a backup and restore it, then delete the older backups. | Backups made for the old key open only with the old key. |
| `BACKUP_HEARTBEAT_URL`, `MONITOR_HEARTBEAT_URL` | Delete the check at the heartbeat service, make a new one, update the secret. | Whoever has the URL can hide a failure, nothing more. |
| `ADMIN_API_TOKEN` (Vercel `screed-api`), the same value as `SCREED_ADMIN_TOKEN` (GitHub `production-monitor`) | 32+ random characters in both places; redeploy the API. | The old token works until the redeployment. Operators sign in again. |
| `TELEGRAM_BOT_TOKEN` | BotFather `/revoke`; set the new token in Vercel `screed-api`, GitHub `production` and `production-worker`; redeploy. | Delivery stops until the token is updated. Queued messages wait and expire after 72 hours (`NOTIFY_EXPIRY_HOURS`). |
| `TELEGRAM_WEBHOOK_SECRET` (Vercel `screed-api`, GitHub `production`) | New value in both, redeploy the API, then run *Telegram bot operator* → `set-webhook`. | Updates rejected until both sides match. Re-registering needs approval. |
| `RATE_LIMIT_HASH_SECRET` (Vercel `screed-api`, GitHub `production-worker`) | The same new value in both, redeploy the API. | Current rate-limit windows reset (counters are keyed by the old HMAC). |
| `API_CLIENT_IP_RELAY_SECRET` / `SCREED_CLIENT_IP_RELAY_SECRET` | Change both to the same new value, redeploy the API and website. | Until both match, every visitor shares one rate-limit budget. |
| `EMAIL_SMTP_PASSWORD` (when a provider exists) | Provider console, then Vercel `screed-api`. | Email delivery pauses. |
| User sessions | Sign everyone out: `UPDATE auth_sessions SET revoked_at = now() WHERE revoked_at IS NULL`. Users can sign out individual sessions themselves. | Every user must sign in again. |

Password hashes are Argon2. Session and one-time tokens are stored as digests only, so a database leak does not reveal usable tokens. It does reveal personal data, so treat it as a data breach.

### Rotating several at once

For credentials seen outside their store.

**Decided by the owner on 24 December 2026.** The owner holds the list of what is replaced. The steps below cover the bot token, the password of `screed_app` and the four secrets of step 4, in one sitting, once the build is confirmed working and before the next release. The password of `screed_owner` stays, unless the owner adds it.

**What cannot wait, and what can be coordinated**

| Credential | What it opens | When |
|---|---|---|
| Password of `screed_app` | All user data, directly in the database | **First possible sitting** (step 8.4). Stops working the moment it is reset; the site is down until the next deployment |
| `TELEGRAM_BOT_TOKEN` | Writing to users as the bot, taking over its messages | **First possible sitting** (step 8.2). Dead at once with `/revoke`; the bot and sign-in are down until the next deployment |
| `ADMIN_API_TOKEN` | Operator actions through the API | First deployment of the same sitting (step 6). Works on old deployments until 8.4 |
| `TELEGRAM_WEBHOOK_SECRET` | Pretending to be Telegram towards the API | Second deployment, together with the bot token |
| `RATE_LIMIT_HASH_SECRET`, `API_CLIENT_IP_RELAY_SECRET` | No access; they weaken the request limits | First deployment |

"First possible sitting" means as soon as Vercel accepts deployments, not when a release happens to be planned. **Do not wait for that** if there is any sign of misuse, or if somebody outside may have opened the place where the values were seen: then do step 8 now and accept that the site and the bot stay down until a deployment succeeds.

Every step needs the owner. Plan 40 minutes. There are two deployments on purpose. The first proves that deploying works while nothing is down yet. The second takes the three changes that interrupt something: the bot stops for some minutes, then the site for about five. **Steps 8 to 10 belong together: do not start step 8 without time to finish.**

1. **Contain it first.** The new values live only in a password manager, Vercel, GitHub and Neon, never in a document, a chat or the place where the old ones were seen. Make sure nobody else can open that place.
2. Check that `SCREED_ALERTS_ENABLED` is `false`, as a repository variable and in `production-worker` if it exists there. **The worker stays on until step 8:** it only needs `RATE_LIMIT_HASH_SECRET` to be set, not to match the API's.
3. **Make sure Vercel accepts deployments.** The free plan allows 100 in 24 hours for the whole account, previews of every project included. Each of the two deployments here uses two, one for the API and one for the website; the release after it needs more. Start when at most 70 are listed for the last 24 hours: the list shows fewer than Vercel counts (85 were listed on 24 December when it refused). Stop all pushes in every project of the account until the second deployment is done. Do not rely on the reset time in a "Deployment rate limited" message, or on one preview that worked. Step 6 is the real test, and the site keeps running if it fails. Push nothing until step 12 is done.
4. Generate new values in a password manager: `ADMIN_API_TOKEN`, `RATE_LIMIT_HASH_SECRET`, `API_CLIENT_IP_RELAY_SECRET` and `TELEGRAM_WEBHOOK_SECRET`, each different, 48 letters and digits. Never type them into a chat, an issue or a command line.
5. Store the first three. **Keep the webhook secret for step 8:** stored now, it would stop the bot twice. Nothing changes for visitors yet.
   - Vercel, Production only: all three in project `screed-api`; the visitor-address one also as `SCREED_CLIENT_IP_RELAY_SECRET` in project `screed`.
   - GitHub: `RATE_LIMIT_HASH_SECRET` in `production-worker`, and the admin token as `SCREED_ADMIN_TOKEN` in `production-monitor` if that environment exists.
6. **First deployment.** Run *Deploy to production (manual)* for the commit that is live now, and approve it. `restore_point` needs a name although nothing is migrated: give that of the newest snapshot or branch. If it fails, stop here: nothing is down, and the bot token and the database password still work.
7. Check that the old admin token gets 401 and the new one 200, with the block below. This tests the main address only. **An old deployment keeps its old values** and stays reachable at its own address (`screed-…-flux-build.vercel.app`): the old admin token works there until step 8 takes away its database. *Standard Protection* for `screed-api` (Vercel → *Deployment Protection*, free) closes those addresses earlier; it is a separate decision of the owner.
8. **Replace what interrupts, in this order.**
   1. Pause the worker: set the **repository** variable `SCREED_WORKER_ENABLED` to `false` (one in an environment has no effect on this switch) and wait until no *Scheduled worker* run is queued or in progress.
   2. BotFather → `/revoke` → the SCREED bot. The old token is dead at once. **From here the bot does not answer, and signing in with Telegram and opening the Mini App fail.** Whoever is signed in stays signed in. Do not create another bot: the bot, its name and its chats stay.
   3. Put the new token in `TELEGRAM_BOT_TOKEN` and the new webhook secret in `TELEGRAM_WEBHOOK_SECRET`, both in Vercel `screed-api` (Production only) and in the GitHub environment `production`. The token also goes into `production-worker` if it is stored there.
   4. Neon Console: reset the password of `screed_app` **on the branch `production`**. Wait until *Apply config* has finished under *Monitoring → System operations*. **The outage of the site starts here.** At once put the new **pooled** URL in `DATABASE_URL` of `screed-api`.

   Older branches and the snapshot keep the password they were made with. None of the older branches has a compute, so nobody can connect to them now; before giving one a compute, or restoring from one, reset the password there too.
9. **Second deployment,** the same way. The commit is the one that was live before, so "API serves …" in the log proves nothing: check in Vercel that the *Current* deployment of `screed-api` was created just now. **The outage of the site ends** when the API step is done, and signing in with Telegram works again.
10. **End what is left of the old values.** Do not skip the first part: a new password does not close connections that are already open, and connections through Neon's pooler outlive even `pg_terminate_backend`.
    - Neon Console → branch `production` → *Postgres database → Computes* → the compute's menu → ***Restart compute***. This closes every connection, pooled ones included ([Neon: rotate credentials](https://neon.com/docs/security/security-overview#rotate-credentials)). The site may show errors for some seconds and reconnects by itself.
    - Actions → *Telegram bot operator* → Run workflow: first action `me`, which must name the SCREED bot; then `set-webhook`. Each needs an approval, and `set-webhook` also the confirmation `change production bot`. **Now the bot answers again.** Telegram keeps messages sent meanwhile and delivers them.
11. Put the same pooled URL in `WORKER_DATABASE_URL` in GitHub `production-worker`.
12. **Check that the new values work and the old ones do not.**
    - `/health/ready` is 200, signing in works on the website and in the Mini App, and `webhook-info` shows the right address and no recent error.
    - Admin token: the old one gets 401, the new one 200.
    - Old deployments: in Vercel, open **every** production deployment of `screed-api` made before step 9, each at its own address with `/health/ready`. Checking only the last one is not enough. All must say that the database is `unavailable`, answer 404, or ask for a Vercel login.
    - Database: the `psql` command below ends with "password authentication failed" for the old password and prints `screed_app` for the new one.
    - Bot token: BotFather refuses the old one from the moment of `/revoke`; `me` in step 10 shows that the new one works. The owner sends `/start` to the bot and gets an answer. No other test message is needed.
    - `RATE_LIMIT_HASH_SECRET` and the visitor-address secret are not logins, so nothing can be tried with the old value. Check that both places were changed and both projects deployed after that.

   Then set `SCREED_WORKER_ENABLED` to `true`, and check that the next run is green and imported jobs. `SCREED_ALERTS_ENABLED` stays `false`.
13. **Look for misuse** between the first exposure and step 10: `security_audit_events`, unexpected operator actions, and Neon's connection activity. If personal data may have been read, treat it as a data breach (`SECURITY.md`).

If step 9 fails, do the compute restart of step 10 anyway, so that nobody keeps an old connection. The site stays down until the API has a working `DATABASE_URL`, and the bot until it has the new token: correct it and run the deployment again. Neither old value can be brought back. If only the bot fails after step 9, the site is up; compare the token and the webhook secret in Vercel and GitHub, deploy again if Vercel's was wrong, and repeat `set-webhook`.

*Rehearsed on 24 December 2026* with made-up values on a local PostgreSQL 16 and the live commit `f23847e`. After the first deployment the old admin token got 401 and the new one 200. After the reset an old deployment still answered 200 until its sessions were ended, then 503. The rehearsal had no connection pooler, which is why step 10 follows Neon's documentation instead and restarts the compute. After the second deployment only the new admin token and webhook secret worked. Not covered: Neon, Vercel and BotFather.

**Never go back to an old value.** Fix a rotation that went wrong with another new value. In Vercel, do not use *Instant Rollback* or *Promote* for a deployment from before the rotation: it keeps the variables it was built with, the old database password included.

### Is an exposed value live?

**Exposed and live are two different facts.** Exposed means that a value was seen outside its store. It stays exposed, whatever a test says. Live means that the running system accepts it now. A test only answers the second question.

| Answer | What it proves | What it does not prove |
|---|---|---|
| Accepted | The value is live: replace it first | That nobody used it |
| Refused | The running API or database does not accept exactly what was entered, now | That it was never exposed or never used, or that it is not in use elsewhere (staging, GitHub, an older database branch) |
| Anything else: 404, 429, 5xx, `000`, a timeout | Nothing. Try again later | |

Only the owner does this, on their own computer. Take the value from the password manager, not from the document.
- Never run it in GitHub Actions, a shared or recorded terminal, or an AI assistant's session. Report only the name and the number, never the value.
- Paste a **whole** block, press Enter, and enter the value only when it asks. The round brackets matter: without them a terminal can take the next line of the block for the value, and then show the real value and keep it in its history.
- A value that was copied stays in the clipboard, and in a clipboard history if there is one. Clear both afterwards.

The value then goes over HTTPS to SCREED's own API and nowhere else. It is not shown, not an argument that other programs can see, not in the shell history and not in a file. The API logs the path and the number, not the value. `curl -q` ignores a personal `.curlrc`, which could switch on tracing. Do not add `-v`, `--trace` or `-L`.

**Admin token:** 200 is accepted, 401 is refused. It only reads the worker's status.
```bash
(
  set +x
  printf 'Admin token (hidden): '; read -rs V; echo
  if [ "${#V}" -lt 32 ]; then echo 'Too short, nothing was sent'; exit; fi
  printf 'Authorization: Bearer %s\n' "$V" |
    curl -q -s -o /dev/null -w 'admin token: %{http_code}\n' -H @- https://screed-api.vercel.app/v1/admin/worker
)
```
**Webhook secret:** 400 is accepted (the secret is checked first, then the empty update is turned away before anything is stored), 401 is refused.
```bash
(
  set +x
  printf 'Webhook secret (hidden): '; read -rs V; echo
  if [ "${#V}" -lt 32 ]; then echo 'Too short, nothing was sent'; exit; fi
  printf 'X-Telegram-Bot-Api-Secret-Token: %s\n' "$V" |
    curl -q -s -o /dev/null -w 'webhook secret: %{http_code}\n' -H @- -d '{}' https://screed-api.vercel.app/v1/telegram/webhook
)
```
**Password of `screed_app`:** `psql` asks for it without showing it. Neon Console → *Connect* → branch `production`, role `screed_app`: copy only the host name (the part between `@` and `/`), and leave the password hidden. Replace `HOST`:
```bash
psql -X -W -At -P pager=off -c 'SELECT current_user' "host=HOST dbname=screed user=screed_app sslmode=require channel_binding=require connect_timeout=15"
```
`screed_app` is accepted; `password authentication failed` is refused; anything else proves nothing. Never put the password or the whole connection string into the command. Without `psql`, do not compare it on the screen: treat it as live.

**`RATE_LIMIT_HASH_SECRET` and the visitor-address secret:** cannot be tested, and Vercel does not show them again. Treat them as live.

**What to do with the answer.** Every exposed value that is live, cannot be tested or gave no clear answer is replaced. A refused one is out of use only when the owner has also checked that no other place still has it; if in doubt, replace it. The search for misuse (step 13) is needed in every case.

### Changing the backup password

Every three months, together with the restore rehearsal, and whenever somebody loses access to the private repository.

1. Neon Console → *Roles* → `screed_backup` → *Reset password*. (A password typed into the SQL Editor stays in its history.)
2. Put the new direct URL into the secret `BACKUP_DATABASE_URL` of the private repository.
3. Open sessions survive a new password, and connections through Neon's pooler survive `pg_terminate_backend` too. Close them all: Neon Console → *Postgres database → Computes* → *Restart compute*. The site may show errors for some seconds.
4. Run the backup workflow by hand and wait for all three jobs.

### The backup password was changed or stolen

Signs: the backup fails to connect although nobody changed the password; it refuses because the role "owns a database object" or "is not read-only by default"; the monitor reports `large_objects_found` or `database_size_high`; Neon shows transfer or compute that the API and worker do not explain.

The thief could read everything: **treat it as a data breach**. Records cannot have been changed with this role. The role is removed and made again, because a new password would leave its sessions, settings and objects behind.

1. **Lock it out.** Neon SQL Editor, database `screed`, as `screed_owner`:
   ```sql
   ALTER ROLE screed_backup NOLOGIN;
   GRANT screed_backup TO CURRENT_USER WITH INHERIT TRUE, SET TRUE;
   SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = 'screed_backup';
   ```
   Then restart the compute (Neon Console → *Postgres database → Computes* → *Restart compute*): a connection through Neon's pooler survives the last line.
2. **Look, then remove.** The first query says how many things it owns in which database; note the answer. `DROP OWNED` deletes only what the role itself owns, which should be nothing, and its grants:
   ```sql
   SELECT coalesce(d.datname, 'shared') AS database, s.classid::regclass AS kind, count(*)
     FROM pg_shdepend s LEFT JOIN pg_database d ON d.oid = s.dbid
     WHERE s.refobjid = 'screed_backup'::regrole AND s.deptype = 'o' GROUP BY 1, 2;
   DROP OWNED BY screed_backup;
   DROP ROLE screed_backup;
   ```
   If `DROP ROLE` answers "objects in database postgres" (or `template1`), connect there with `psql` as `screed_owner`, run the `DROP OWNED` line, and repeat `DROP ROLE` here.
3. **Get the space back** if there were large objects. This works even when the storage is full:
   ```sql
   VACUUM pg_largeobject, pg_largeobject_metadata;
   ```
4. **Create the role again:** step 3 of `ops/backup-repository/README.md`. Update the secret and run the backup by hand.
5. **Find the leak** before the schedule goes on again: who can read or push to the private repository, its recent runs and commits, and GitHub's security log. If you cannot find it, set `SCREED_BACKUP_ENABLED` to `false`.
6. If the transfer or compute limit suspended the project, only the next month or a paid plan brings it back.

Earlier backups stay good: they are encrypted to a key this password does not give access to.

### After any rotation

**Data-loss risks**
- No data loss.
- Revoking all sessions signs everyone out.

**Verification**
- The old credential is rejected (for example, an admin call with the old token returns 401).
- `/health/ready` is 200.
- `/v1/admin/health` returns to `ok`.

**Requires owner approval**
- Mass session revocation.
- Re-registering the Telegram webhook.
- Breach notification to users or authorities (legal decision; see `docs/SECURITY.md`).

---

## 8. Account-data recovery requests

There are three kinds of request:
- **Access:** a user wants a copy of their data.
- **Erasure:** a user wants their data deleted.
- **Restore:** a user wants deleted data back.

**Symptoms**
- A support request about an account.

**Safe diagnostic commands**
- `GET /v1/me/export` (by the signed-in user). It returns all personal data held for the account as JSON (fields left out are listed in `account_export.py`).
- Admins must not browse personal data. Use counts or identifiers.

**Recovery steps**
1. **Access:** the user downloads `/v1/me/export` themselves, from the website's account page. There is no admin export endpoint, by design.
2. **Erasure:** the user deletes the account (`DELETE /v1/me`). This removes their personal data permanently, and is tested since Batch 3.
   - Copies remain in backups: Neon history up to the window, and any `pg_dump` files.
   - They age out with the retention decision. Restoring a backup restores the deleted account, so `after_restore secure` deletes it again, or disables it if nobody can tell any more (section 1, steps 6 and 7).
3. **Restore of deleted data:** there is no self-service undo. Recovering a deleted account means extracting one user's rows from a backup or Neon branch into production. This is a manual, owner-approved data operation and is rarely appropriate.
4. **Lost access** (forgotten password, no email provider yet): password reset needs an email provider (not configured). Until then, there is no recovery path that would not hand an account to whoever asks. Do not change passwords on request. The same applies to deletion: the planned resolution is D-085 in `DECISIONS.md`.

**Data-loss risks**
- Erasure is permanent by design.
- A restore can bring erased data back. Whole accounts are handled in section 1; single items a user deleted since the backup are not.

**Verification**
- After erasure: the user's sign-in fails and the user ID has no rows (check with counts only).
- After a restore: `accounts_to_decide` is empty, or every account left in it is disabled.

**Requires owner approval**
- Any manual extraction from backups.
- Response timelines and wording (legal).
- Backup retention length.

---

## Destructive operations

Never run these without owner approval for the specific incident:

| Operation | Why it is destructive |
|---|---|
| Neon instant restore of a production branch | Overwrites every database on the branch with the past state. Later writes survive only in the `_old_` backup branch. |
| Pointing services at a restored database | Writes since the backup are abandoned. |
| Deleting a Neon branch, snapshot or backup file | Removes a recovery point. |
| `alembic downgrade` | Drops the columns and tables a migration added, with their data (CI shows 0007's `disabled_reason` values are lost). |
| Editing `alembic_version` or dropping objects by hand | Can desynchronise the schema from the code. |
| `pg_restore` with `--clean`, or into a non-empty database | Our tool refuses both. Replacing a live database is done with Neon restore or a URL switch instead. |
| Releasing a lease held by a possibly live worker | A task may run twice concurrently. |
| Deleting jobs, users, saved jobs or notifications in bulk | Permanent loss. Foreign keys cascade or block. |
| Mass session revocation | Signs out every user. |
| Changing retention periods | Deletes history earlier, or keeps personal data longer. |

The following are **not** destructive and need no approval:
- `backup`, `fingerprint` and `verify`;
- `restore` into a new, empty database;
- the safe diagnostics;
- a code rollback to a previous commit;
- the source kill switch (disabling).

---

## Retention

Audit of every pruning rule (Batch 8). "Safe default" means operational data with no user content, where the period only bounds debugging history. "Owner/legal" means the period is personal data or a commitment to users, and the value in the code is an engineering placeholder until approved.

| Data | Rule (where) | Default | Class |
|---|---|---|---|
| `task_runs` (worker history; not `running`) | `prune` task, `WORKER_HISTORY_RETENTION_DAYS` | 30 days | Safe default |
| `worker_heartbeats` of stopped or silent workers | `prune` task, same setting (**added in Batch 8**: each worker start added a row, and the table grew with every deploy and `once` run) | 30 days after last seen | Safe default |
| `source_run_rejections` of old runs | `prune` task, same setting | 30 days | Safe default (rejected source records, which may include employer contact text: owner may want shorter) |
| `rate_limit_counters` | `prune` task, when expired | About 2 windows | Safe default (HMAC keys only) |
| `application_link_visits` | `prune` task, when expired (`APPLICATION_LINK_RETENTION_HOURS`) | 72 hours after the last opening, then until the next daily prune | Owner decision (D-109) |
| `telegram_updates` (processed IDs) | `notifications:maintenance` | 7 days | Safe default (duplicate-delivery window) |
| `telegram_link_challenges` | `notifications:maintenance` | 30 days after expiry | Safe default (digests only) |
| `notification_transitions` | `notifications:maintenance` | 90 days | Owner/legal (per-user delivery history) |
| Finished `notifications` | `notifications:maintenance`, `NOTIFY_HISTORY_RETENTION_DAYS` | 180 days | Owner/legal |
| Ended `auth_sessions` and used or expired `auth_tokens` | `prune` task | 7 days after end | Safe default (digests; needed briefly for audit) |
| `security_audit_events` | `prune` task, `SECURITY_AUDIT_RETENTION_DAYS` (minimum 30) | 365 days | Owner/legal (contains IP addresses and user IDs) |
| `source_runs` | **Never pruned** | — | Owner decision. This is the provenance and ingestion history the catalogue cites; it grows by about one row per source per run. Its count is shown in `/v1/admin/health` `storage.source_runs`. |
| Closed jobs no user ever touched, with their listings and match scores | `prune` task, only with `JOB_RETENTION_ENABLED` (D-070); counted otherwise | Off; 30 days after closing | Owner decision |
| All other jobs, and companies | Never pruned; jobs are closed by lifecycle | — | Kept: users or open listings refer to them |
| Users and their profiles, saved jobs, matches, settings, channels | Kept until the user deletes the account; **no inactivity deletion** | — | Owner/legal (inactive-account policy) |
| Encrypted backups in the private repository | `backup_drill prune`, after each verified backup; GitHub's artifact expiry as a second limit | Newest 14 verified; at most 35 days and 300 MB while backups work. Nothing is deleted unless a restore has just passed; GitHub deletes everything after 90 days | Owner/legal (an erased user persists in backups for up to 35 days, or 90 if backups keep failing) |
| Neon history, snapshots and restore branches | Not managed by the code | Neon Free: 6 h history; branches until deleted | Owner/legal (erased users persist in backups until they age out) |

Orphans and stale records:
- Foreign keys prevent orphans. `verify` checks every foreign key for orphans and every key for duplicates; the CI round trip checks 69 keys.
- Stale records are handled by the code:
  - `running` source runs are recovered by `maintenance:recover_runs`;
  - orphaned `running` task runs are closed when their task is reclaimed;
  - expired leases are reported (`expired_task_leases`) and reclaimed.
- A `running` task run whose task was **disabled** before it could be reclaimed is never closed and is not pruned (the pruning skips `running`). It is harmless but permanent. It is listed under limitations.

No retention period was changed in Batch 8, and no new deletion of user data was introduced.

---

## Tooling reference

`python -m screed_api.recovery` (`apps/api/src/screed_api/recovery.py`):

| Command | Effect | Exit codes |
|---|---|---|
| `backup FILE` | `pg_dump -Fc --no-owner --no-privileges --snapshot=…` of `DATABASE_DIRECT_URL` (falls back to `DATABASE_URL`), plus `FILE.manifest.json`. Refuses an existing file. | 0 ok, 2 refused or failed |
| `backup FILE --user-data` | The daily job's form: user data and the jobs it refers to, plus `FILE.rows.gz`. | 0, 2 |
| `restore FILE` | Either form. `pg_restore --single-transaction --exit-on-error --no-owner --no-privileges` into `$SCREED_RESTORE_TARGET_URL`. Refuses a target that has tables. Leaves the database read-only until `after_restore secure`. | 0, 2 |
| `verify [--manifest M]` | Migration state; every constraint validated; foreign-key orphans; primary-key and unique duplicates. With a manifest, also an exact comparison of schema, row counts and checksums. | 0 ok, 1 problems, 2 error |
| `fingerprint` | Revision, per-table counts and md5 checksums, constraints, indexes (JSON). | 0, 2 |

`backup`, `verify` and `fingerprint` read `DATABASE_DIRECT_URL`. `--url` (and `--target-url` for `restore`) are only for disposable test databases, because other programs can read arguments.

`python -m screed_api.after_restore` (section 1): `secure [--previous-lost]`, `account ID --open` or `--erase`, `alerts`. Exit codes: 0 done, 1 database error, 2 refused. Each command is one transaction.

Credentials go to `pg_dump`, `pg_restore` and `psql` only through libpq environment variables. They never appear in arguments, output or the manifest (CI-tested).

The client tools must have the **same major version as the server**. `backup` and `restore` check this before doing anything and refuse a mismatch. A newer `pg_dump` writes settings that an older server rejects partway through a restore; CI hit this with a newer runner client against PostgreSQL 16. Set `SCREED_PG_BIN_DIR` to choose the binaries, for example `/usr/lib/postgresql/16/bin`. Neon gives the server version of each project.

---

## Neon facts (audited)

Audited 2026-12-19 from neon.com/docs: "Backup strategies", "Instant restore", "History window", "Backups with pg_dump". Re-check before relying on them; plans change.

**History window** (point-in-time restore, Time Travel, branching from the past). WAL outside the window is deleted, so data older than the window cannot be restored from Neon.

| Plan | Default | Maximum | Cost |
|---|---|---|---|
| Free | 6 hours | 6 hours (capped at 1 GB of history) | No charge |
| Launch | 1 day | 7 days | $0.20/GB-month of history |
| Scale | 1 day | 30 days | $0.20/GB-month of history |

Neon suggests 7 days for production.

**Instant restore**
- Replaces the whole branch (all databases) with the past state.
- Keeps the previous state as `<branch>_old_<timestamp>`, which can be used to undo.
- Keeps the branch ID and connection string, and interrupts connections for a few seconds.
- Branches with children need `preserve_under_name`; protected branches have extra limits.
- It is not supported on branches created from a snapshot restore.

**Snapshots**
- Manual snapshots are available on every plan (1 on Free, 100 on paid plans).
- Scheduled backups are paid-only and work on root branches only.

**`pg_dump`**
- Use the **unpooled** connection string.
- Use the custom format (`-Fc`).
- Match the client to the server version.

**Not a restore point**
- Neon's own 30-day storage retention cannot be used for restores.
- A deleted project can be recovered within 7 days.

**Implications for SCREED**
- On the Free plan, a mistake noticed more than 6 hours later can only be repaired from a `pg_dump` file or a manual snapshot.
- The independent copy is the encrypted backup in a private repository (`ops/backup-repository/README.md`). It is off until the owner sets it up.

**Restore points and the branch limit.** Neon Free allows 10 branches. Since 24 December 2026, 9 are in use: `production` and eight `pre-deploy-*` / `pre-redeploy-*` branches. Keep one free. The Neon Console sets a new branch to delete itself **after one day**: for a recovery branch, switch *Auto-delete* off, and check afterwards that no expiry is shown.
- Backups and their restore check no longer need a branch, so the limit does not affect them.
- **An instant restore does need one:** Neon keeps the previous state [in a new branch](https://neon.com/docs/postgres/backup-restore/branch-restore#automatic-backups). With all 10 in use it may be refused. Until a branch is free or the independent backup runs, do not count on the 6-hour history.
- A deployment does not need a new branch either. Its workflow asks for the *name* of a restore point. Before a deployment **without** a migration, the 6-hour history covers a mistake. Before one **with** a migration, run the backup by hand and wait for it to pass, or take the one manual snapshot Neon Free includes, and give that name.
- So backups and deployments do not wait for a branch to be deleted; a quick recovery by path A may. A branch is the only copy of its moment once the 6-hour history has passed, and deleting it is permanent.
- The three oldest (`pre-deploy-cbca873`, `pre-deploy-c9137cd`, `pre-redeploy-c9137cd`) were taken before the oldest account that exists today and before the first job import. `pre-deploy-cbca873` has no tables at all (schema comparison, 24 December 2026), so nothing can be recovered from it. `pre-deploy-5f56cf3` and `pre-deploy-8106b97` were taken after an account existed.
- `pre-deploy-a377f8f` was deleted on 24 December 2026 with the owner's approval, to make room for the restore test. It held the data of 22 December, 12:27:22 UTC (position 0/1B372F8), had never had a compute and had never been written to.
- Keep the others until one independent backup has been restored with the owner's own key. After that, removing the oldest costs no recovery coverage worth having. It still needs the owner's approval.

---

## Evidence

**Production's own data, 24 December 2026.** The Neon snapshot `screed-production-20261224-main-163e54e-rev0016` (position 0/E5E4B58, 09:47:09 UTC, revision 0016, 57.9 MB) was restored to a separate branch, with production left alone.
- The row counts and content checksums of all 55 tables were the same as production's at that position. So was one checksum over 1,368 schema objects: columns, constraints, indexes, functions, triggers, owners and permissions. The roles were there too.
- All 93 foreign keys were validated and no index was invalid.
- The application's own role could sign in, read and write there.
- Production's checksums were the same before the snapshot, after it and after the test. The restored branch was then deleted.
- From taking the snapshot to the last check took about a minute.
- Not tried: running the application against the copy, or swapping it into production.

The rest was done on disposable PostgreSQL 16 with synthetic data: fixture jobs, test accounts, and a fake Telegram API.

| Area | Test |
|---|---|
| Backup, restore, verify round trip through the real CLI. Covers users, credentials, sessions, preferences, saved jobs, Telegram channel, notifications and transitions, sources, runs, listings, jobs, companies, schedules with a held lease, task runs, heartbeats, rate-limit window and audit events. After restore: identical checksums, 69 keys checked, sign-in and saved jobs work, the held lease is honoured then reclaimed, `alembic upgrade head` is a no-op and `alembic check` passes. | `test_recovery_postgres.py::test_backup_restore_round_trip_preserves_everything` |
| Restore refuses a non-empty target, a missing file and a missing target; backup refuses to overwrite | `::test_restore_refuses_a_database_that_has_tables` |
| Automated backup with real `pg_dump`, `pg_restore` and `age`: restricted role, encrypted, reopened, restored and compared; another session writing throughout; a target with another language and time zone; public repository, writing role, transfer limit, failed dump, damaged or swapped file and lost rows all refused or reported | `test_backup_postgres.py`, `test_operations_unit.py` |
| The backup role cannot change SCREED's data; what it can do is noticed; the clean-up of section 7 works as written, run by an owner who is no superuser | `test_backup_role_postgres.py` |
| A truncated dump leaves the target empty, and the intact dump still restores | `::test_truncated_dump_restores_nothing` |
| Restoring a backup takes Jobicy's limits back (reproduced with a real dump); the hold and release in section 1, run as written, let no import start before 61 minutes and Jobicy's wait are over | `test_restore_jobicy_postgres.py` |
| After a restore: revoked sessions, old passwords, unlinked Telegram accounts and reset links do not work; deleted accounts are deleted again or disabled; alerts stay off and come back only for those who had them; sources stay off; Jobicy is held; a wrong or damaged previous database is refused; an interrupted run changes nothing | `test_after_restore_postgres.py` |
| The daily backup: every row users entered is there, a new table is copied by default, size over a year of growth, damaged or missing files refused | `test_backup_scope_postgres.py`, `test_operations_unit.py` |
| `verify` detects lost rows, orphaned foreign keys and unvalidated constraints | `::test_verify_detects_lost_rows_orphans_and_unvalidated_constraints` |
| Upgrade from base and from each of 0001–0007 converges to a schema identical to a fresh install, with seeded rows preserved, integrity ok and `alembic check` clean | `test_migration_resilience_postgres.py::test_upgrade_from_every_previous_revision_converges_and_keeps_data` (8 cases) |
| Downgrade 0008→0006 and re-upgrade (data preserved; 0007's column values lost as documented); full downgrade to base and back | `::test_downgrade_and_reupgrade_of_additive_migrations`, `::test_full_downgrade_to_base_and_back_on_an_empty_database` |
| Upgrade killed with SIGKILL mid-migration: everything rolled back, no advisory lock left, rerun succeeds | `::test_killed_upgrade_rolls_back_completely_and_can_be_rerun` |
| A failing migration rolls back the earlier migrations of the same run | `::test_failed_upgrade_leaves_the_previous_revision_intact` |
| Concurrent upgrades are serialised | `::test_concurrent_upgrades_are_serialised_by_the_advisory_lock` |
| Worker exits 3 on an unmigrated or behind schema; database ahead: readiness 503, worker runs | `::test_worker_refuses_a_database_that_is_behind_the_code`, `::test_database_ahead_of_the_code_is_reported_and_tolerated` |
| Graceful stop; SIGKILL then lease reclaim; overlapping `once` ×3; poison task; database outage and resume; outage while recording; restart after interrupted delivery (each alert exactly once); diagnostics; heartbeat retention | `test_worker_resilience_postgres.py` (9 tests) |
| CI also runs a CLI-level round trip on the seeded integration database | `.github/workflows/ci.yml`, job `recovery` |

---

## Limitations and owner decisions

**Not verified against real infrastructure.**
- No restore from Neon and no `pg_dump` against Neon has been run. Whether Neon Free allows an instant restore while all 10 branches are in use is unknown. The backup workflow has never run on GitHub.
- No Render deploy or rollback has been run.
- Timings (restore duration, lease expiry) are from local or CI runs only.

**At-least-once delivery.** A worker killed between Telegram's confirmation and recording it can send that one alert twice. After a restore nothing old is sent, because `secure` cancels it.

**After a restore, single items users deleted since the backup are back.** SCREED keeps no record of such deletions. With daily backups that is about a day's worth.

**Recovery time after a hard kill** is up to `WORKER_LEASE_SECONDS`: 2 hours by default for the claimed task. Lowering it shortens recovery but risks a slow task being run twice. This is an engineering trade-off, unchanged.

**A `running` task run of a task disabled before reclaim** is never closed.

**Owner decisions:**
- setting up the private backup repository, and its retention;
- the Neon plan and history window;
- the `source_runs` retention;
- inactive-account retention;
- final values for notification, transition and audit retention;
- the breach-notification process;
- who may perform destructive operations.

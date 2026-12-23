# SCREED backups: the private repository

Neon's free plan can undo mistakes for 6 hours and holds everything in one account. This template makes the independent copy: a daily encrypted backup, kept in a separate **private** GitHub repository and proven by restoring it.

**Nothing here runs from the public repository.** Its artifacts can be downloaded by anyone signed in to GitHub. The tool asks GitHub and refuses unless the repository it runs in is private.

## What a run does

1. Checks that the repository is private and that the database role cannot write.
2. Counts this month's runs and measures the data. It stops before the dump if a transfer limit would be passed.
3. Takes the dump and a checksum of every table from **one** database snapshot, so writes made meanwhile cannot make them disagree.
4. Encrypts both files to your public key (and to a key that exists only for this run), then deletes the plaintext.
5. **Stores the encrypted files.**
6. Downloads what was stored, opens it with the run's key, restores it into a throwaway PostgreSQL on the runner and compares every row and key. That step is not given production's address.
7. Deletes old backups, only after step 6 passed.
8. Reports to the heartbeat service, which alerts you on a failure and when no report arrives.

If step 6 fails you get an alert and still have the file. No Neon branch or Neon API key is used.

## Who can see what

| Item | Where | Who can read it |
|---|---|---|
| Encrypted dump and manifest | Artifacts of the private repository, at most 35 days | You. Useless without the private key |
| Private key | Offline, two places. **Never on GitHub** | You |
| Public key | Repository variable | Not secret: it can only encrypt |
| Database URL of `screed_backup` | Repository secret | Workflows of the private repository. The role can read everything and change nothing |
| Logs | Private repository | Totals only: no table counts, rows, host names or keys |
| Manifest (row counts, checksums) | Inside the encrypted file | You |

Anyone who can push to the private repository can read its secrets, so keep it to yourself: no collaborators, two-factor sign-in on. GitHub Free has no environments with approval for private repositories.

The workflow runs the tool from the public repository's `main`. Whoever can merge there can change what runs with the read-only database URL. To rule that out, set `SCREED_TOOL_REF` to the full id of a commit you have reviewed, and update it when a release changes the schema or this tool.

## Set-up (owner, about 30 minutes)

Each step is yours: they create accounts, keys and a database role, which nobody else should do for you. Do them in this order; nothing runs on its own until step 7.

1. **Heartbeat.** At healthchecks.io (free, 20 checks) create the check *SCREED backup*: period 1 day, grace 12 hours. GitHub started this schedule up to 7 hours late in December 2026. Turn on e-mail and, if you like, Telegram. Keep the ping URL.
2. **Key pair**, on your own computer with [age](https://github.com/FiloSottile/age):
   ```bash
   age-keygen -o screed-backup.key     # prints the public key, age1...
   ```
   Keep `screed-backup.key` offline in **two** places, such as a password manager and a USB stick. Without it no backup can ever be opened.
3. **Read-only database role**, in Neon's SQL Editor on `production`, database `screed`, as `screed_owner`. This changes production (a new login role; no table or row).
   ```sql
   CREATE ROLE screed_backup LOGIN PASSWORD '<a long random password>';
   ```
   Then run the statements printed by `python -m screed_api.db.roles backup-grants`. Do not create the role on Neon's *Roles* page: roles made there can write to every table, and the backup refuses them.
4. **Private repository.** Create `screed-backups` with visibility **Private** and copy `.github/workflows/backup.yml` from this folder into it, at the same path. In *Settings → Billing → Budgets*, make sure the Actions budget is $0.
5. **Secrets and variables** (*Settings → Secrets and variables → Actions*, repository level):

   | Name | Kind | Value |
   |---|---|---|
   | `BACKUP_DATABASE_URL` | secret | Neon's **direct** URL for `screed_backup` (the host has no `-pooler`), ending in `?sslmode=require` |
   | `BACKUP_HEARTBEAT_URL` | secret | The ping URL from step 1 |
   | `BACKUP_AGE_RECIPIENTS` | variable | The **public** key from step 2 |
   | `SCREED_BACKUP_KEEP` | variable, optional | Backups to keep: 14 (at most 35) |
   | `SCREED_BACKUP_MAX_TRANSFER_MB` | variable, optional | Largest single backup: 100 |
   | `SCREED_BACKUP_MONTHLY_TRANSFER_MB` | variable, optional | All backups of a month: 2500 (at most 3500) |
   | `SCREED_TOOL_REF` | variable, optional | Commit of the tool: `main` |

6. **Prove it once by hand.** Set the variable `SCREED_BACKUP_ENABLED` to `true`, open *Actions → SCREED backup → Run workflow*, and wait for every step to pass. Then restore that file yourself with your own key (`docs/RECOVERY.md`, section 1, path B). Until you have done this, you do not have a backup you can rely on.
7. **Leave it on.** The daily schedule is now active. To stop it, set `SCREED_BACKUP_ENABLED` to `false` and pause the heartbeat check.

Every three months, and after changing the key, repeat the restore with your own key. The daily check proves everything except that *you* still have it.

## Limits

| Plan limit | What a daily backup uses (23 December 2026) | Guard |
|---|---|---|
| Neon Free: 5 GB transfer a month, shared with the API and worker. Passing it suspends the database | About 32 MB a run, 1 GB a month | Refuses a dump over 100 MB, or a month over 2.5 GB. The size is measured inside the database, without a transfer |
| Neon Free: 100 compute hours a month | A few minutes a day | — |
| GitHub Free: 500 MB of private artifacts | A few MB a backup | One backup at most 100 MB, all together at most 300 MB |
| GitHub Free: $12 of private Actions minutes a month | About 5 minutes a day, roughly $1 | Stops at 30 minutes |

When a limit refuses a backup the run fails and you are alerted: decide between fewer backups, less data and a paid plan. Nothing here upgrades or pays for anything.

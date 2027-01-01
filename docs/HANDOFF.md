# Handoff

For whoever takes over SCREED, person or Claude account. It needs no earlier conversation. Facts were checked on **1 January 2027, 01:28 to 01:35 UTC**, unless a line gives another time. Check them again before acting: this page does not update itself.

This file describes the candidate branch of [#95](https://github.com/Flux-web3/Screed/pull/95). Until that is merged, files and sections named here may be missing on `main`.

Private operating details (names of restore points, the backup's record) are in the owner's Notion page [Current State, Documentation Reconciliation & Claude Handoff](https://app.notion.com/p/4481ae148ede8190a832c633ec6f6560), not in this public repository.

## Which source wins

1. **Production evidence** for what runs: `/health/live`, `/health/ready`, the database's revision, the log of the latest worker run.
2. **`main`** for what is integrated.
3. **An open pull request at its exact head** for what is proposed. It is not shipped.
4. **[COMPLETION.md](COMPLETION.md)** for requirements, status and what is left. It is the only such list.
5. **[DECISIONS.md](DECISIONS.md)** for why. Entries are history; a later one replaces an earlier one.
6. The Notion specifications for approved intent, not for status.

## What SCREED is

Job discovery and career management, free for candidates, Telegram first. Nigerian jobs first, then jobs abroad or remote that are really open to Nigerians.

| Part | Where |
|---|---|
| Bot | `@ScreedAi_bot`; code in [telegram/](../apps/api/src/screed_api/telegram) |
| Mini App (main surface) and website | [apps/web](../apps/web), one Next.js application: <https://screed-flux-build.vercel.app> |
| API | [apps/api](../apps/api), FastAPI: <https://screed-api.vercel.app> |
| Worker | [worker/](../apps/api/src/screed_api/worker), started by [worker.yml](../.github/workflows/worker.yml) |
| Database | PostgreSQL 16 on Neon Free. Migrations in [migrations/versions](../apps/api/migrations/versions) |
| Hosting | Vercel Hobby, two projects, Frankfurt |

Requirements: [PRODUCT.md](PRODUCT.md). Design: [ARCHITECTURE.md](ARCHITECTURE.md), [DATABASE.md](DATABASE.md), [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md).

## State

| | Value | Status |
|---|---|---|
| `main` | `1e26c8cd96844a32357bd989a991e4530d7c5fc8` | Merged |
| API and website in production | The same commit, read from `/health/live` and `/healthz` | Production verified |
| Database schema | `0018_job_retention`, 64 tables | Production verified |
| Database size | 411 MB for the whole server, of 1 GB on the free plan; imports stop at 900 MB | Production verified |
| Worker | Scheduled, on. Latest run [53065375823](https://github.com/Flux-web3/Screed/actions/runs/53065375823), 00:54 to 01:00 UTC, success, on `1e26c8cd` | Production verified |
| Imports | 132 in 24 hours, all succeeded, 2,892 new jobs. 35 of 90 live sources on, all 35 healthy | Production verified |
| Open jobs | 29,590, of which 1,862 in Nigeria (6%) | Production verified |
| Alerts | Off. That run had no bot token, the sending tasks are disabled, and no notification was ever stored | Production verified |
| Job retention | Off in that run (`JOB_RETENTION_ENABLED: false`); nothing was ever removed | Production verified |
| Application reminders | The worker's workflow does not pass the setting on, so they stay off | Implemented, not enabled |
| Production monitor | Its scheduled runs are skipped: not switched on | Not enabled |
| Completion candidate | #95, `claude/completion-2` at `835e62b01e8fb26c7257e29ab33444540028ed52`. Draft, not merged, not deployed. Adds migrations 0019 to 0021 | CI verified |
| CI of that commit | [Run 52956440227](https://github.com/Flux-web3/Screed/actions/runs/52956440227), 31 December: all five required jobs passed. API 3,224 and 21 tests, website 249 unit and 310 browser, 43 integration | CI verified |
| Independent encrypted backup | Prepared and passed on test data. The first run, on 31 December, was not started by GitHub because of a payment or spending limit of the account; its approval is used up. Not done until a run has passed **and** the owner has opened the file: [RECOVERY.md](RECOVERY.md#full-encrypted-backup-before-a-release) | Blocked, owner |
| Vercel's monthly usage | Not read | NOT VERIFIED |

**The states are separate.** Implemented, tested in CI, merged, deployed and seen working in production are five different things; COMPLETION.md gives each requirement its own. Its percentages are judgements, not measurements.

## Workstreams: what is outstanding

"Release" means everything that waits for #95. The numbers are those of COMPLETION.md.

| Workstream | Waits for the release | Not finished even then |
|---|---|---|
| 1. Core job discovery and intelligence | Several roles and places, search by role, corrected matching rules, facts from the whole advert | D-02 coverage, D-03 Nigerian jobs, D-05 sources with a key (deferred), D-28 education and industry (owner) |
| 2. Job and career management | To apply, screening, archive, contacts, offers, calendar, "Not interested" | C-12 a vacancy from a link or file, C-18 reminders (off), suggested follow-ups and the other PRD parts listed there |
| 3. User experience and platform experience | Sign-in that survives the switch to Telegram, bot buttons, share | U-20 alerts (off), acceptance on real phones |
| 4. Infrastructure, automation and reliability | Worker does first what users wait for | I-01 and I-06 (#85), I-02 and I-14 punctual imports, I-08 retention (off), I-13 usage, I-15 outside check |
| 5. Security and production readiness | Corrected privacy notice | S-09 backup and restore, S-10 going back (#85), S-11 acceptance by users, S-07 and S-12 legal texts, S-08 credentials (last) |

## Open pull requests

27 are open in this repository, all of them drafts. *Contained* means that the head commit is an ancestor of #95.

| Class | Pull requests |
|---|---|
| Current candidate | **#95** |
| Contained in #95, nothing left to merge | #76, #86, #87, #88, #92 |
| Already on `main` | #55, #56 |
| Independent and current | **#85**: the worker runs the deployed release, and migration numbers cannot clash. **#74**: records the slot a late GitHub start was meant for; the owner judges it once imports are reliable. Neither is in #95 |
| Wanted before alerts or reminders are switched on | #45 (notification safety), #50 (reports alerts that cannot be sent), #51 (says why a worker run failed). They are older than `main` and need to be brought up to date |
| Career work, mostly built again in #95 | #38, #40, #46, #49, #57. Kept as a reference: capture from a link or file, suggested follow-ups and scam-wording checks are only there |
| Source work, replaced by what #55 and #56 brought to `main` | #35, #47, #48, #53 |
| Combinations and runbooks, historical | #37, #52, #54, #80. Never merge #37, #52 or #80 |
| The owner decides | #91 (Husky hooks; four more like it are in other repositories, which were not read). Leave all five alone |

**Based on another branch, not on `main`:** #92 on `claude/original-dates`, #40 on #38, #49 on #40, #57 on #54, #54 on #52, #48 on #47, #47 on the branch of #35, #55 and #56 on branches of the source work. Merging one of them alone would not bring its work to `main`. #92's rule (D-175) is in #95 and still waits for the owner's decision.

Closing, merging or changing any of them needs the owner.

## What needs the owner's approval each time

Approval covers one action on one commit. It does not carry over, and neither a green CI run, a comment, this file nor a prepared prompt gives it.

- Pushing, opening or closing a pull request, marking one ready, merging. Merges are normal merge commits: no squash, rebase or force-push.
- Deploying. The owner also approves the `production` gate on GitHub.
- Any change to production's data, schema, roles, credentials, variables or Vercel settings.
- Creating, deleting, restoring or replacing a Neon branch or snapshot. All restore points stay.
- Running, pausing or switching on the worker. Exception: the safety stop the owner has laid down.
- Switching a source on or off, alerts, reminders, job retention, the monitor.
- Switching on the backup login, and every single backup run. No retry after a failure.
- Writing to publishers or employers.

Standing rules: alerts and job retention stay off. Credentials are changed last, when everything is built. Never downgrade production's schema. Never ask for, print or store a password, database address, token or private key. Do not use a user's account or data to test.

## What is left, in order

The full list with evidence is [COMPLETION.md](COMPLETION.md); [ROADMAP.md](ROADMAP.md) maps it to the workstreams.

1. **A verified independent backup** (S-09). Blocks the release.
2. **Release of #95** (most of workstreams 1 to 3). Worker paused, a second backup, merge, migrations 0019 to 0021 and deployment together, then checks, then the worker. In between, the worker on `main` refuses the older schema (exit 3).
3. **Acceptance in Telegram and a browser by real users** (S-11). Turns "tested" into "production verified" for most items.
4. **#85** (I-01, I-06, S-10), then a week of runs to judge punctuality (I-02, I-14, #74).
5. **More Nigerian sources** (D-02, D-03). Each needs its own approval.
6. **Career parts that are approved but not built:** a vacancy read from a link or file (C-12), suggested follow-ups, and the others listed under workstream 2 in COMPLETION.md.
7. **Alerts, reminders, retention** (U-20, C-18, I-08), after #45, #50 and #51 are settled.
8. **Legal texts, rehearsal of a restore, change of credentials** (S-07, S-12, S-09, S-08).

Decisions that wait for the owner: D-175 (one round, one alert); whether education or industry should count in a match; whether the career parts in step 6 follow the release.

## Known defects, test gaps and unverified claims

- **Matching.** Building projects whose title does not say so are offered to product managers; general software jobs in one language, or for embedded systems, to frontend and backend developers; titles in other languages are mostly missed. The closest thing to an independent test, 121 titles with the rules frozen, gave 97.1% precision and **78.8% recall**.
- **Sources.** `myjobmag-gh` and `golangprojects` are on and add nothing now (D-02).
- **Imports are late.** GitHub skips some of the 12 daily starts and delays others (I-02).
- **Never run against the real service:** alert and reminder delivery to Telegram, a restore of production, migrations 0019 to 0021 on production.
- **Never tested by real users:** journeys A to H on a phone in Telegram (S-11).
- **Not read:** how much of Vercel's monthly limits is used (I-13).
- **No CI run** covers the commit of this documentation until it is part of a pull request.

## The next task

**Release track, waits for the owner.** Once the owner says that GitHub Actions works again: a short read-only check of the backup's preconditions, then ask for the approval of one login window and one run.

**Development, not blocked by that: C-12, a vacancy from a link, text or file.** Recommended, to be confirmed by the owner:

1. New branch from the head of #95, in a worktree of its own. Do not change #95 or #38.
2. Read C-12 in COMPLETION.md, sections 4 and 13 of the career PRD in Notion, and the capture code of #38 as a reference. Do not merge #38: its migration numbers clash with those in production.
3. Build pasted text and links first, then PDF and Word. Every value is shown with its source and confidence and confirmed by the user; unknown fields stay empty. SCREED does not open a pasted link (the owner's decision).
4. No paid service, no new migration unless needed (then `0022_…`), tests for ownership, duplicates and bad files, one journey in the browser.
5. Commit locally, report, and ask before pushing.

## First steps after taking over

1. Read this page, COMPLETION.md, [OPERATIONS.md](OPERATIONS.md#production-today) and the Notion page.
2. Compare the "State" table with fresh, read-only evidence. Write down what differs.
3. Check the head and the checks of #95 again.
4. Ask the owner which step is approved. Do nothing from the approval list before that.

**Do not repeat:** the source research ([SOURCE_INVENTORY.md](SOURCE_INVENTORY.md)), the choice of host and database, the measurement of the matching rules (D-184), the design of the backup, and the comparison of the old pull requests above.

**Easily misread**
- The matching figures of D-184 come from titles that were in view while the rules were corrected. They are the upper end, not an independent test.
- [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md) is generated from code and still says that only Jobicy is on. The code text needs a change of its own; 35 sources are on.
- An older release can run on the newer schema, with limits: [DATABASE.md](DATABASE.md).

## Documentation corrected on 1 January 2027

| Document | Said | Is | Left open |
|---|---|---|---|
| README, on `main` | First build, nothing deployed, no source approved | In production since December 2026 | `main` keeps the old text until #95 and this branch are merged |
| ROADMAP | Batches of 20 December only | Five workstreams, mapped to COMPLETION | - |
| COMPLETION | A backup "in CI" only; counts of 30 December | Full backup prepared, not verified; counts of 1 January | Percentages are judgements |
| DATABASE, on `main` | Schema 0009 | Production 0018, candidate 0021; 0010 to 0015 were missing | - |
| DATABASE | Tables that do not exist (`job_history`, `notification_outbox`, `notification_logs`, `taxonomy`) listed as entities | Marked as never built | - |
| OPERATIONS | No bot, no token, Render; most sources off | Bot live, Vercel, 35 sources on | Sections on Render are marked |
| ARCHITECTURE | No live source has run; Telegram "a later batch" | Both run | - |
| RECOVERY | Six restore points that no longer exist; only the daily backup | Ten branches, a full backup before a release | Restore never rehearsed on Neon |
| PRODUCTION_LAUNCH | No approval given, no worker, empty catalogue | Gates G1 to G7 passed, the rest open | G8 to G14 |
| SOURCES, SOURCE_RELEASE, GLOBAL_DISCOVERY, SOURCE_COVERAGE | Only Jobicy imports | 35 sources import | SOURCE_INVENTORY, generated |
| LAUNCH_READINESS, DEPLOYMENT, INFRASTRUCTURE_READINESS, PRIVATE_STAGING_RUNBOOK, infra/render | Written for Render before the launch | Marked as historical | - |
| Package READMEs, CLASSIFICATION | "Not deployed", "later batch" | Status corrected | - |

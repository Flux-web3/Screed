# Career management: audit (CM-01) and build plan

Audited on 23 December 2026 against `main` at `2d3d9ec`. Requirements: the owner's PRD, Product & Technical Blueprint and Engineering Architecture for career management (kept in the owner's workspace, not in this repository). "Batch 1" below is the change that introduced this file; batch 2 is on the same branch. Neither is merged or deployed.

Evidence labels: **tested** means a test against real PostgreSQL shows it; **read** means it was read in the code and not run.

## 1. What exists

All of it is owned by a user, behind `/v1/me`, and served by one codebase to the website and the Mini App.

| Capability | Tables (migration) | API | Web and Mini App | Bot |
| --- | --- | --- | --- | --- |
| Applications and stages | `applications`, `application_events` (0011, 0012, 0017) | `/v1/me/applications`, `/{id}`, `/{id}/archive`, `/{id}/restore`, `/overview`, `/by-job` | `/applications`, `/applications/new`, `/applications/[id]` | `/applications`, `/workspace` |
| Saved jobs | `saved_jobs` (0004) | `/v1/me/saved-jobs` | `/saved`, save buttons | `/saved`, Save button |
| Contacts and notes | columns on `applications` (0011) | `PATCH /{id}` | application detail | never shown, by design |
| Follow-ups and reminders | `application_reminders` (0011) | `PATCH /{id}`, `/{id}/follow-up` (batch 1), `/{id}/reminders` | "What is next", Follow-up, Reminders | `/followups`, reminder messages |
| Interviews | `application_interviews` (0011) | `/{id}/interviews` | Interviews section, agenda | `/interviews` |
| Preparation | `prep_plans`, `prep_tasks`, `prep_questions`, `star_answers`, `practice_sessions`, `practice_responses`, `prep_events` (0013) | `/v1/me/prep` | `/prep/**` | `/prep` |
| Career documents | `career_documents`, `document_versions`, `application_documents`, `document_events` (0014) | `/v1/me/documents` | `/documents/**` | `/documents` |
| Profile and resumes | candidate profile tables (0012) | `api/candidate.py` | `/profile/**` | `/profile` |
| Analytics | computed, nothing stored | `/v1/me/applications/analytics` | `/applications/analytics` | counts only |
| Export and deletion | all of the above | `/v1/me/export`, `DELETE /v1/me` | `/account` | none |

Main code: `applications/service.py`, `applications/reminders.py`, `prep/service.py`, `documents/service.py`, `telegram/bot.py` (API); `ApplicationPipeline`, `ApplicationDetailView`, `ApplicationForm`, `TrackApplicationButton` (web).

No duplicate implementation was found: there is one application service, one reminder worker, one Telegram client and one notification throttle.

## 2. Data flow

```mermaid
flowchart LR
  subgraph Public catalogue
    SRC[Approved sources] --> JOBS[(jobs)]
  end
  subgraph Private to one user
    SAVED[(saved_jobs)]
    APP[(applications)]
    EV[(application_events)]
    INT[(application_interviews)]
    REM[(application_reminders)]
    PREP[(prep_plans)]
    DOC[(application_documents)]
  end
  JOBS -. job_id .-> SAVED
  JOBS -. job_id, may be empty .-> APP
  APP --> EV
  APP --> INT
  APP --> REM
  APP --> PREP
  APP --> DOC
  WEB[Website and Mini App] --> SVC[Application service]
  BOT[Telegram bot] --> SVC
  SVC --> APP
  REM --> WORKER[Worker: applications:reminders] --> TG[Telegram message]
  TG --> BOT
```

### Job records and private records stay apart

| Rule | Evidence |
| --- | --- |
| An application made elsewhere has no `job_id` and never creates a job or company | tested: `test_an_external_application_never_enters_the_catalogue` |
| Tracking or editing an application changes nothing on the public job | tested: `test_tracking_changes_nothing_about_the_public_job` |
| A tracked job cannot be deleted under its application, by SQL or by retention | tested: `test_a_tracked_job_cannot_be_deleted_under_its_application` |
| Every `/v1/me` route needs a session. The one exception is the practice rubric, the same published text for everyone | tested: `test_every_private_route_needs_a_session` |
| Another user gets 404, on the API and from bot buttons | tested: `test_applications_postgres.py`, `test_bot_buttons_reach_only_their_owner_and_show_nothing_private` |

## 3. Requirements against the code

State after batch 2. "Partial" says what is missing.

| Requirement | State | Missing |
| --- | --- | --- |
| Free, private record including outside applications | Met | |
| Job and application are separate; saved is not applied | Met | |
| More than one attempt at the same role | Met in batch 2 | one open attempt at a time, by design |
| Capture from a SCREED job or by hand | Met | |
| Capture from a pasted link, screenshot or document, with review | **Gap** | nothing exists (CM-03) |
| Submission channel and confirmation reference | Met in batch 2 | recorded on the website and Mini App, not in chat |
| Interested and Preparing stages | Met in batch 2 | |
| Board, list, filters, search | Met | |
| Note and real date on a status change | Met in batch 2 | the bot records the change as made now, without a note |
| Archive | Met in batch 2 | |
| Append-only history | Partial | the user cannot log a call, email or assessment |
| Several contacts for one application | Partial | one contact and one recruiter name |
| Follow-up with outcome and channel | Met in batch 1 | |
| Recommended follow-up date with its reason, "do not follow up", drafts | **Gap** | CM-05 |
| Consolidated reminders with quiet hours and visible failures | Partial | each reminder is its own message; sending is still switched off in production |
| Preparation from the job and profile, STAR, practice | Met | research notes with source and date are missing |
| Exact document versions per application | Met | |
| Interview reschedule and edit | Met in batch 1 | round, time zone and self-review are missing |
| Offers: amount, deadline, comparison | **Gap** | only a stage (CM-07) |
| Analytics with denominators and sample sizes | Partial | no time in stage, no split by source or channel, offer rate counts only applications now at Offer |
| Calendar page | **Gap** | the agenda lists upcoming items only |
| Same workflow on website, Mini App and bot | Met for tracking, status, follow-ups, archive and applying again | adding an outside application opens the Mini App form |
| Export and deletion | Met in batch 1 | |

## 4. Verified gaps

Each row was first shown by a failing test on `main`.

| # | Gap on `main` | Now |
| --- | --- | --- |
| 1 | A follow-up reminder that was sent is sent again after any edit, even a note | Fixed |
| 2 | The same for an interview reminder within 24 hours of the interview | Fixed |
| 3 | Turning reminders off and on sends old follow-ups again | Fixed |
| 4 | A reminder the user cancelled returns after any edit | Fixed |
| 5 | A second application for the same job is refused, even after a rejection | Fixed in batch 2 |
| 6 | The export leaves out the resume used, the profile version and whether an interview was reached | Fixed |
| 7 | The bot's "Open workspace" opens the website, where the user may not be signed in | Fixed |
| 8 | The bot cannot track a job or change an application | Fixed |

Gaps 1 to 4 have not reached users: `APPLICATION_REMINDERS_ENABLED` is off by default and the production worker workflow does not set it. They had to be fixed before it is turned on.

Two smaller gaps in merging listings (`catalogue/duplicates.py`) are fixed in batch 2: preparation plans and documents kept pointing at the old listing, and an active save was lost if the user had once saved and unsaved the surviving listing. The open source-expansion pull request changes the same file, so whichever merges second needs a careful update.

### Audit of the bot's buttons

| Point | Finding |
| --- | --- |
| Registration | The webhook already asks for `message` and `callback_query`, so new buttons need no new registration |
| Who may press | The secret header is checked first (401 without it); private chats only; a disabled account is refused; an application is found only together with its owner |
| Repeated delivery | Telegram's `update_id` is stored once; a repeat is answered and ignored |
| Failed reply | The reply is sent after the change is stored, so a Telegram failure does not undo it |
| Links | `/miniapp?start=…` chooses a page only; it never signs anyone in or grants access |

Three defects were found by tests and fixed: two simultaneous taps on "I applied" gave an error to one of them; two simultaneous changes could overwrite each other; a double tap on "In a week" recorded two follow-ups.

**Automated:** everything in the table, against real PostgreSQL with a fake Telegram. **Only the real bot can show:** how the buttons look, that a workspace button opens the right Mini App page, the short confirmation on a tap, real double taps, and reminder messages. That is section 7. It has not been done.

Security: no way to read or change another user's records was found.

## 5. Batch 1: work an application from any surface

No migration, no new setting, no new table, no new dependency.

- Reminders are sent once per chosen time (gaps 1 to 4).
- `POST /v1/me/applications/{id}/follow-up` records "sent" or "dismissed", with an optional channel and next date.
- Bot: "I applied to this job" on a job; numbered lists that open an application; change status; follow-up sent, in 3 days, in a week.
- Reminder and workspace buttons open the right page in the Mini App (`app_<id>`, `new_application`).
- Website and Mini App: record a follow-up, reschedule or edit an interview, add a contact phone when adding by hand.
- History shows whether a change came from the website, the Mini App or the bot.
- Export is complete (gap 6).

## 6. Batch 2: from interested to closed, and again

One migration, `0017_application_stages`. No new table, setting or dependency.

- **Stages before sending.** Interested and Preparing have no applied date and are never counted as applied, in analytics or anywhere else. "Track application" on a job now starts at Preparing; "Mark as applied" and the bot's "I applied" record it as sent.
- **Marking as applied** asks for the date, how it was sent and a confirmation reference. All are optional; the date is today in the user's own time zone.
- **A status change can carry a note and the real date.** History shows both the date it happened and who recorded it from where.
- **Archive** takes an application out of the pipeline and stops its reminders. It cannot be changed until it is restored. Nothing is deleted.
- **Apply again** starts a new attempt once the last one is rejected, withdrawn or archived. Each attempt keeps its own history and links to the others. The database allows one open attempt per job.
- **Scheduling an interview on an unsent application** moves it to Interview and dates it today, because an interview means it was sent. The date can be corrected.
- **Bot:** "Preparing to apply" on a job, Archive, Restore and Apply again on an application.

Tested end to end: prepare, apply, be rejected, archive, apply again (`test_application_stages_postgres.py`, `applications.spec.ts`, `integration/app.spec.ts`).

## 7. Release and live test

Not started. Nothing here may run without the owner's approval.

### Before the release

1. The release gates of the open pull requests that go first are closed, and this branch is updated on top of them.
2. All five required checks pass on the exact commit on `main`.
3. `release preflight` reads `0016_remote_eligibility` and no other pending migration than 0017 (and any from the releases before it).
4. A Neon restore point named after the commit exists. The free plan keeps six hours of history.
5. `SCREED_ALERTS_ENABLED` and `APPLICATION_REMINDERS_ENABLED` are still off.
6. The owner starts and approves *Deploy to production (manual)*.

### Rolling back

The previous release still runs on the new schema until someone stores an unsent, archived or second application. After that it can fail on those rows, so fix forward. The downgrade refuses while such rows exist rather than lose them. Restoring the restore point loses everything written since and needs the owner's approval.

### Live test, on the owner's account only

| # | Do | Expect |
| --- | --- | --- |
| 1 | `/jobs`, open a job, tap Preparing to apply | The application card, status Preparing, not sent |
| 2 | Tap Preparing to apply twice, quickly | One application |
| 3 | Tap the workspace button | The Mini App opens on that application, signed in |
| 4 | In the Mini App, mark it as applied with a channel | The card in the bot shows Applied and today's date |
| 5 | Record a follow-up as sent, then In a week | One follow-up a week from now |
| 6 | Change the status to Rejected, archive, restore, apply again | Two attempts, each with its own history |
| 7 | `/applications` and `/workspace` on the website and the bot | The same counts |
| 8 | Delete the test applications | Gone from all three surfaces |

For each step, keep the time and compare it with the rows in `applications` and `application_events`. A screen alone is not evidence that the change was stored. Reminder messages are tested separately, once the owner approves turning them on.

## 8. What comes next, in order

The approved roadmap groups the work into four iterations. Iteration 1 is the audit above. Batches 1 and 2 are the first part of iteration 2, which is not complete until batches 3 and 4 are.

| Iteration | Batch | Package | Content | Needs |
| --- | --- | --- | --- | --- |
| 2 | 3 (next) | CM-04, rest of CM-02 | Log calls, emails and assessments with their real date; correct an entry without erasing it; several contacts; assessment deadlines; calendar page | One migration (`application_contacts` and event details) |
| 2 | 4 | CM-03 | Capture from a link, pasted text or file, reviewed before saving, with where each value came from | A decision on whether SCREED may fetch a link the user pastes. Without it, the link is stored and the text is pasted |
| 3 | 5 | CM-05 | Suggested follow-up date with its reason; "do not follow up"; editable draft to copy; one message for several reminders | Batch 3 |
| 3 | 6 | CM-06, CM-07 | Research notes with source and date; interview round, time zone and self-review; offers with deadline and comparison | One migration |
| 4 | 7 | CM-08 | Time in stage; response time; results by source and channel with sample sizes; offer rate from history; follow-up results | Stable events from the batches above |

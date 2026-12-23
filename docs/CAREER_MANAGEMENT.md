# Career management: audit (CM-01) and build plan

Audited on 23 December 2026 against `main` at `2d3d9ec`. Requirements: the owner's PRD, Product & Technical Blueprint and Engineering Architecture for career management (kept in the owner's workspace, not in this repository). "Batch 1" below is the change that introduced this file.

Evidence labels: **tested** means a test against real PostgreSQL shows it; **read** means it was read in the code and not run.

## 1. What exists

All of it is owned by a user, behind `/v1/me`, and served by one codebase to the website and the Mini App.

| Capability | Tables (migration) | API | Web and Mini App | Bot |
| --- | --- | --- | --- | --- |
| Applications and stages | `applications`, `application_events` (0011, 0012) | `/v1/me/applications`, `/{id}`, `/overview`, `/by-job` | `/applications`, `/applications/new`, `/applications/[id]` | `/applications`, `/workspace` |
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

State after batch 1. "Partial" says what is missing.

| Requirement | State | Missing |
| --- | --- | --- |
| Free, private record including outside applications | Met | |
| Job and application are separate; saved is not applied | Met | |
| More than one attempt at the same role | **Gap** | `uq_applications_user_job` allows one per job, ever |
| Capture from a SCREED job or by hand | Met | |
| Capture from a pasted link, screenshot or document, with review | **Gap** | nothing exists (CM-03) |
| Submission channel and confirmation reference | **Gap** | no columns |
| Interested and Preparing stages | **Gap** | the first stage is Applied; Track application on a job therefore records it as applied today |
| Board, list, filters, search | Met | |
| Note and real date on a status change | **Gap** | history has only the time it was recorded |
| Archive | **Gap** | only permanent deletion |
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
| Same workflow on website, Mini App and bot | Met in batch 1 for tracking, status and follow-ups | adding an outside application opens the Mini App form |
| Export and deletion | Met in batch 1 | |

## 4. Verified gaps

Each row was first shown by a failing test on `main`.

| # | Gap on `main` | Now |
| --- | --- | --- |
| 1 | A follow-up reminder that was sent is sent again after any edit, even a note | Fixed |
| 2 | The same for an interview reminder within 24 hours of the interview | Fixed |
| 3 | Turning reminders off and on sends old follow-ups again | Fixed |
| 4 | A reminder the user cancelled returns after any edit | Fixed |
| 5 | A second application for the same job is refused, even after a rejection | Open: needs a migration, batch 2 |
| 6 | The export leaves out the resume used, the profile version and whether an interview was reached | Fixed |
| 7 | The bot's "Open workspace" opens the website, where the user may not be signed in | Fixed |
| 8 | The bot cannot track a job or change an application | Fixed |

Gaps 1 to 4 have not reached users: `APPLICATION_REMINDERS_ENABLED` is off by default and the production worker workflow does not set it. They had to be fixed before it is turned on.

Two smaller points, **read** and not run: when two listings are merged, preparation plans and documents keep pointing at the old listing; and an active save is not moved if the user once saved and unsaved the surviving listing (`catalogue/duplicates.py`). That file is also changed by the open source-expansion pull request, so it waits for batch 2.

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

## 6. What comes next, in order

Each batch is usable on its own on all three surfaces.

| Batch | Package | Content | Needs |
| --- | --- | --- | --- |
| 2 | CM-02 | Interested and Preparing stages; submission channel and confirmation reference; note and real date on a status change; archive; second attempt for one job; merge fixes from section 4 | One migration. After the source-expansion pull request, which changes `duplicates.py` |
| 3 | CM-08, first part | Time in stage; results by source and channel with sample sizes; offer rate from history; follow-up results | Batch 2 for channel. No migration |
| 4 | CM-04 | Log calls, emails and assessments with their real date; several contacts | One migration (`application_contacts`) |
| 5 | CM-05 | Suggested follow-up date with its reason; "do not follow up"; editable draft to copy; one message for several reminders | Batch 4 |
| 6 | CM-07 | Interview round, time zone and self-review; offers with deadline and comparison | One migration |
| 7 | CM-03 | Capture from a link or file, reviewed before saving | A decision on fetching links the user pastes |
| 8 | CM-06, CM-08 rest | Research notes with source and date; calendar page | |

### Batch 2 in detail

1. **Migration.** Add `interested` and `preparing` to the status check. Allow `applied_on` to be empty only while the status is one of those, or when the application was closed before being sent. Add `submission_channel`, `confirmation_reference`, `archived_at`; add `occurred_at` and `note` to `application_events`. Replace `uq_applications_user_job` with one that covers only open, unarchived applications. Existing rows keep their values; the downgrade must refuse while rows use the new stages.
2. **Service.** Moving to Applied asks for the date and channel. `status_for_jobs` returns the latest attempt. Analytics count only applications with an applied date.
3. **Website and Mini App.** Track application starts at Preparing; "Mark as applied" asks for the date. Archived view next to the board.
4. **Bot.** "I applied" stays one tap; add "Preparing to apply".
5. **Accepted when** a user can save, prepare, apply, be rejected, archive and apply again to one job with both attempts in the history, on all three surfaces; and nothing recorded as Preparing is counted as applied.

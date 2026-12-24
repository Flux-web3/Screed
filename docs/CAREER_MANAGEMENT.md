# Career management: audit (CM-01) and build plan

Audited on 23 December 2026 against `main` at `2d3d9ec`. Requirements: the owner's PRD, Product & Technical Blueprint and Engineering Architecture for career management (kept in the owner's workspace, not in this repository). "Batch 1" below is the change that introduced this file; batches 2 and 3 are on the same branch and form one release. Batch 4 is on its own branch on top of them. Nothing is merged or deployed.

Evidence labels: **tested** means a test against real PostgreSQL shows it; **read** means it was read in the code and not run.

## 1. What exists

All of it is owned by a user, behind `/v1/me`, and served by one codebase to the website and the Mini App.

| Capability | Tables (migration) | API | Web and Mini App | Bot |
| --- | --- | --- | --- | --- |
| Applications and stages | `applications`, `application_events` (0011, 0012, 0017) | `/v1/me/applications`, `/{id}`, `/{id}/archive`, `/{id}/restore`, `/overview`, `/by-job` | `/applications`, `/applications/new`, `/applications/[id]` | `/applications`, `/workspace` |
| Saved jobs | `saved_jobs` (0004) | `/v1/me/saved-jobs` | `/saved`, save buttons | `/saved`, Save button |
| Contacts | `application_contacts` (0018) | `/{id}/contacts` | Contacts section | never shown, by design |
| Notes | `applications.notes` (0011) | `PATCH /{id}` | application detail | never shown, by design |
| Vacancies from elsewhere | `captured_vacancies` (0018) | `/v1/me/captures`, `/captures/file`, `/captures/{id}/confirm`, `/{id}/vacancy` | `/applications/new`, `/applications/capture/[id]`, "The vacancy" | send a link or a long text, `/add` |
| History and what happened | `application_events` (0011, 0017, 0018) | `/{id}/activity`, `/{id}/events/{id}/correct`, `/activity` | History, `/applications?view=timeline` | "Something happened" |
| Calendar | computed, nothing stored | `/v1/me/applications/calendar` | `/applications/calendar` | `/calendar` |
| Follow-ups and reminders | `application_reminders` (0011, 0019) | `PATCH /{id}`, `/{id}/follow-up` with `/message`, `/draft` and `/dismiss-suggestion`, `/{id}/reminders` with `/retry` | "What is next", Follow-up, Reminders | `/followups`, reminder messages |
| Interviews | `application_interviews` (0011, 0019) | `/{id}/interviews`, `/{id}/interviews/{id}/review` | Interviews section, agenda | `/interviews` |
| Offers | `application_offers` (0019) | `/{id}/offer`, `/offers` | Offer section, `/applications/offers` | that an answer is due, never the amount |
| Preparation | `prep_notes` (0019), `prep_plans`, `prep_tasks`, `prep_questions`, `star_answers`, `practice_sessions`, `practice_responses`, `prep_events` (0013) | `/v1/me/prep` | `/prep/**` | `/prep` |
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

State after batch 5. "Partial" says what is missing.

| Requirement | State | Missing |
| --- | --- | --- |
| Free, private record including outside applications | Met | |
| Job and application are separate; saved is not applied | Met | |
| More than one attempt at the same role | Met in batch 2 | one open attempt at a time, by design |
| Capture from a SCREED job or by hand | Met | |
| Capture from a pasted link, text, screenshot or document, with review | Met in batch 3 | SCREED does not open a pasted link (owner's decision); pictures in English only; the bot takes a link or text, files go through the Mini App |
| Submission channel and confirmation reference | Met in batch 2 | recorded on the website and Mini App, not in chat; a file as evidence cannot be attached |
| Interested and Preparing stages | Met in batch 2 | |
| Board, list, filters, search | Met | |
| Note and real date on a status change | Met in batch 2 | the bot records the change as made now, without a note |
| Archive | Met in batch 2 | |
| Append-only history, with calls, emails, assessments and offers, corrected without erasing | Met in batch 3 | the bot records without a note or an earlier date |
| Several contacts for one application | Met in batch 3 | |
| Follow-up with outcome and channel | Met in batch 1 | |
| Recommended follow-up date with its reason, "do not follow up", drafts | Met in batch 4 | the message is written on the website and in the Mini App, not in chat |
| Consolidated reminders with quiet hours and visible failures | Met in batch 4 | sending is still switched off in production |
| Preparation from the job and profile, STAR, practice | Met in batch 4 | SCREED does not research employers; the user adds what they find |
| Exact document versions per application | Met | |
| Interview rounds, time zone, reschedule, cancel, self-review | Met in batch 4 | scheduling needs the website or the Mini App |
| Offers: amount, deadline, comparison | Met in batch 4 | one offer per application; no currency conversion |
| Analytics with denominators and sample sizes, time in stage, results by source and channel, results of follow-ups | Met in batch 5 | the bot shows counts only |
| Calendar page | Met in batch 3 | |
| One timeline over all applications, with filters | Met in batch 3 | |
| Same workflow on website, Mini App and bot | Met for capture, tracking, status, what happened, follow-ups, calendar, archive and applying again | reviewing every field of a captured vacancy, contacts and corrections need the Mini App or the website |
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

**Automated:** everything in the table, against real PostgreSQL with a fake Telegram. **Only the real bot can show:** how the buttons look, that a workspace button opens the right Mini App page, the short confirmation on a tap, real double taps, and reminder messages. That is section 9. It has not been done.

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

## 7. Batch 3: from a vacancy elsewhere to a history that can be trusted

One migration, `0018_capture_and_activity`. No paid service and no new server dependency. The website gains an open-source text recogniser (`tesseract.js`, Apache 2.0, with MIT-licensed English data), copied into the build and loaded only when someone chooses a picture. Decisions: D-082, D-083.

```mermaid
flowchart LR
  LINK[Link] --> DRAFT
  TEXT[Text] --> DRAFT
  FILE[PDF or Word] -- read on the server, not kept --> DRAFT
  PIC[Picture] -- read on the device --> DRAFT
  DRAFT[(captured_vacancies: draft)] --> REVIEW{User checks every value}
  REVIEW -- save --> APP[(applications)]
  REVIEW -- discard, or a week passes --> GONE[Deleted]
  JOBS[(jobs)] -. same link: offered, never assumed .-> REVIEW
```

- **Reading.** Title, company, location, work mode, pay, employment type, closing date, requirements, responsibilities, skills and link, each with a confidence and the words it came from. Unknown stays empty.
- **Where a link leads.** A post in a community (Telegram, Reddit, X, Facebook, Instagram, Threads, WhatsApp, Discord, Nairaland, and LinkedIn outside its job pages) is labelled as a post, not a vacancy. If its text names the employer's own link, that becomes the place to apply, and the post is kept as where it was found. Shortened links and public forms are pointed out too.
- **Warnings.** Wording that dishonest offers often use is quoted back before anything is saved: asking for money, for bank, card or sign-in details, or for passing on money or parcels; an address that borrows a known site's name; and, less serious, connecting a wallet, a program to download, no interview, a free email address, or contact only by private chat. A post by someone looking for work is recognised. The rules read English, open no link, block nothing and store nothing (D-105). No warning does not mean that a job is genuine, and the page says so.
- **Review.** Changed values are saved as the user's own. Details the bot saved without showing them stay marked "not checked by you yet" until they are reviewed.
- **Duplicates.** The same link, or the same company and title, is reported before saving. The user can still add it as a separate application.
- **What happened.** Emails, messages, calls, meetings, assessments, offers and notes, on the day they happened, with a contact. An entry can move the application in the same step.
- **Corrections** keep the first version (D-083).
- **Calendar and timeline** on the website and in the Mini App; the next two weeks in the bot with `/calendar`.
- **Bot.** A link or a long text becomes a draft with "Save these details" and "Check and complete". A file or photo gets the address of the upload page: the bot never downloads it.

Limits: up to 60 captures an hour on the website and in the Mini App (the bot has no hourly limit; a Telegram message holds at most 4,096 characters), 20 open drafts per user with the oldest dropped first, 60,000 characters of text, 2 MB per file, 10 MB per picture.

## 8. Batch 4: the next step, the preparation and the offer

Iteration 3 (CM-05, CM-06, CM-07). One migration, `0019_career_lifecycle`. No new dependency, service or cost. Decisions: D-086 to D-088.

**Reused:** the application service and its history, the one reminder worker with its quiet hours and Telegram client, the preparation plans, practice and answers, the profile and resume evidence rules, contacts, the calendar and the bot's buttons. **New:** only what the audit in sections 3 and 4 showed was missing.

```mermaid
flowchart LR
  SAID[What the employer said] --> RULES
  OWN[The user's own date] --> RULES
  HIST[History] --> RULES
  GUIDE[General guidance] --> RULES
  RULES[Follow-up rules] --> SUG[Suggestion with evidence]
  SUG -- accept --> REM[(application_reminders)]
  SUG -- dismiss, with a reason --> EV[(application_events)]
  REM --> WORKER[Worker: one message for what is due] --> TG[Telegram]
  WORKER -- failed --> SHOWN[Shown as not delivered; the user sends it again]
  SUG --> MSG[Message to edit and copy] -- user sends it, then says so --> EV
```

- **Follow-ups.** A suggested date with its reason and evidence; plan, move, dismiss or drop it with a reason; a message to edit, save and copy; what was sent and whether they answered.
- **Reminders.** Follow-ups, interviews, preparation, closing dates and offers. What is due together is one message.
- **Preparation.** Strengths and gaps against the profile and the chosen resume, by required and preferred; task priority; points to make, questions to ask, research with its source.
- **Interviews.** Round, name, time zone, contact, instructions, moved and cancelled with a reason, a private review afterwards.
- **Offers.** Pay, dates, benefits and notes; side by side at `/applications/offers`.

**Limits.** Rules, not AI: an unusual phrase in a posting may be missed, and the user can record what it says. Telegram offers no key against duplicates, so if the worker stops in the moment between sending and saving, that message is sent again: a reminder can arrive twice, but is never lost silently. Everything here needs batches 1 to 3 released first.

## 8a. Batch 5: what the applications add up to

CM-08. No migration: everything is worked out from the history when it is asked for (`applications/analytics.py`, decision D-108).

- **New:** the typical time in each stage and the longest wait now; response, interview and offer rates by source and by how the user applied; how many applications were answered after a follow-up.
- **Small samples stay hidden.** A rate needs 5 applications and a duration 3; below that the page shows the bare counts.

Five defects, each shown by a test:

| Before | Now |
| --- | --- |
| An offer stopped counting once it was declined, or the application ended | It counts for good, unless the user takes it back |
| A mistaken tap on Interview or Rejected, put right by moving back to Applied, counted as an answer forever | It no longer counts, and the application is waiting again |
| An application added after the employer had answered got today as the day of the answer, which made the average wrong | Its response time is unknown and left out |
| Outstanding follow-ups and upcoming interviews stopped at 20, and interviews more than 30 days ahead were missing | Real counts |
| Response days compared the user's own date with a UTC date | Both are the user's own days |

`tests/test_private_routes_postgres.py` reads the list of private routes from the API's own description. Without signing in each answers 401. With another user's ids each answers 404, and that user's export is the same before and after. A new route is covered the day it is added.

## 9. Release and live test

Not started. Nothing here may run without the owner's approval.

### Order of the open pull requests

Merge the notification safety rules (#45) first: this work already contains them. The scheduler (#37) comes next; it conflicts only in `docs/DECISIONS.md` (keep both). Then iteration 2 (#38, migrations 0017 and 0018), and Batch 4 (#40, migration 0019) with its base changed to `main`. The last two can share one deployment. The scheduled worker runs the code on `main` and does no work while the database is behind it, although its GitHub run shows green, so deploy straight after merging. The source expansion (#35) is independent, keeps its own gates and is best merged last: it conflicts with this work in `ci.yml` and `catalogue/duplicates.py`, where both sides are kept.

### Before the release

1. The release gates of the open pull requests that go first are closed, and this branch is updated on top of them.
2. All five required checks pass on the exact commit on `main`.
3. `release preflight` reads `0016_remote_eligibility` and no other pending migrations than 0017, 0018 and, with Batch 4, 0019 (and any from the releases before it).
4. A restore point exists: a manual Neon snapshot (one is free) or a verified backup. All 10 free branches are in use (`RECOVERY.md`). The free plan keeps six hours of history.
5. The owner has confirmed the values of `SCREED_ALERTS_ENABLED`, as a repository variable and in the `production-worker` environment. `APPLICATION_REMINDERS_ENABLED` is off; the worker workflow does not set it.
6. The owner starts and approves *Deploy to production (manual)*.

### Rolling back

The previous release still runs on the new schema until someone stores an unsent, archived or second application, or an entry of a kind it does not know. After that it can fail on those rows, so fix forward. It also does not show contacts added since. The downgrades refuse while they would lose rows. Restoring the restore point loses everything written since and needs the owner's approval.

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
| 8 | Send the bot a link with the text of a vacancy, tap Save these details, then Check and complete | One application; the Mini App opens on it with the unchecked details marked |
| 9 | In the Mini App, add a job from a screenshot | The text is read on the phone; nothing is saved before the review |
| 10 | Something happened, Email received; correct its date in the Mini App | Both versions in the history |
| 11 | `/calendar` and the Calendar page | The same dates |
| 12 | On an application sent more than 10 days ago, read the suggested follow-up, then Remind me (Plan for, while reminders are off) | The reason and evidence are right; the date is on the calendar and in `/followups` |
| 13 | Write a message, copy it, record it as sent, then They answered | Nothing was sent by SCREED; the history shows both |
| 14 | Add an interview in another time zone, then move it | Both times are right; the old time is in the history |
| 15 | Prepare for that application | Every strength is something in the profile; gaps are named as gaps |
| 16 | Record two offers and compare them | The figures are as entered; the bot shows no amount |
| 17 | Delete the test applications | Gone from all three surfaces |

For each step, keep the time and compare it with the rows in `applications` and `application_events`. A screen alone is not evidence that the change was stored. Reminder messages are tested separately, once the owner approves turning them on.

## 10. What comes next, in order

The approved roadmap groups the work into four iterations. Iteration 1 is the audit above. Batches 1 to 3 are iteration 2 (CM-02, CM-03 and CM-04): built and tested, not released. It is complete when section 9 has been done. Batch 4 is iteration 3 (CM-05, CM-06 and CM-07): built and tested, not released.

Batch 5 is iteration 4 (CM-08): built and tested, not released. That completes the roadmap.

Not built: **the posting as it was when the user applied.** For a vacancy from elsewhere SCREED keeps the reviewed text. For a SCREED job it keeps company, title, link and place, and shows the listing as it is now, which the source can change. Keeping a copy needs a migration, because `captured_vacancies.method` allows no value for it: proposed as `0020`, after 0019.

Open decision for the owner: whether SCREED may open a link the user pastes. It works without.

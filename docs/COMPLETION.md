# Completion register

The one list of what SCREED must do, how far each part is and what is left. It replaces the status tables that used to be in ROADMAP.md and README.md. State of 28 December 2026: `main` at `694a907c`, which is in production, with D-169 to D-174, none of which is released.

**How to read it**
- *Production-verified*: seen working in production, on the release that runs there. A deployment alone is not proof.
- *Tested, not production-verified*: the code is there and automated tests pass. "Release" in the last column means that it is not in production yet.
- *Partially implemented*: a part is missing on this branch, also when it is ready in another pull request.
- An item is accepted when its last column is "-" and it is production-verified. Every change needs a regression test.
- The percentages are counted from the tables below. Items that are deferred or no longer required do not count.

| Workstream | Items | Tested or better | Production-verified |
|---|---|---|---|
| 1. Core job discovery and intelligence | 31 | 21 (68%) | 3 (10%) |
| 2. Job and career management | 26 | 15 (58%) | 0 (0%) |
| 3. User experience and platforms | 19 | 16 (84%) | 1 (5%) |
| 4. Infrastructure, automation and reliability | 12 | 6 (50%) | 3 (25%) |
| 5. Security and production readiness | 10 | 6 (60%) | 0 (0%) |
| **All** | **98** | **64 (65%)** | **7 (7%)** |

## Order of work

| | Package | Items | Needs |
|---|---|---|---|
| 1 | Imports run the released version, #85 | I-01, I-06, S-10 | Merge, then one setting by the owner |
| 2 | Sign-in, account and import corrections | D-14, D-20, U-09, U-11, U-13, U-14, S-07 | Pull request, merge, deployment |
| 3 | Role search and three match levels, #76 | D-17, D-18, D-25, D-26 | Merge, deployment, all matches calculated again |
| 4 | "To apply", "Did you apply?", sharing | C-06, C-10, C-11, U-19 | Pull request, migration 0019 |
| 5 | Calendar, then corrections of interviews, figures and reminders | C-15, C-16, C-18, C-19, D-29 | 4 |
| 6 | Stages, contacts, offers, in slices from #57 | C-07, C-13, C-17 | 4; migrations from 0020 on |
| 7 | Relocation, sponsorship, industry, qualifications, functions | D-10, D-22, D-28 | 3 |
| 8 | Operator's console, loading feedback, more Nigerian sources | I-11, I-12, U-17, D-03 | Approval of each source |
| 9 | Acceptance with real users, credentials, switching on retention and alerts | S-08, S-11, I-08, C-18 | Owner |

#57 is not merged as a whole: 41 of its files conflict, its migration numbers are taken, and `main` has its own version of its scheduling part.

## Decisions of the owner (28 December)

1. **Not interested** (C-04) is explicit negative feedback for recommendations, apart from Hidden. It neither deletes nor hides the job.
2. **Full adverts** (D-07) may be read in memory for skills, duties and qualifications. Only the compact text is kept.
3. **"Software engineer"** (D-25) also finds "Python developer", as a related title and not as the exact role.
4. **Start of imports** (I-02) stays with GitHub. #74 is judged on its own once imports are reliable.
5. **MyJobMag Ghana and Golangprojects** (D-02) stay on while their data is looked into.

None of them is built yet.

## 1. Core job discovery and intelligence

| ID | Requirement | Status | Where | Evidence | Left |
|---|---|---|---|---|---|
| D-01 | Source register, permissions, kill switch | Production-verified | `ingestion/registry.py`, `approvals.py` | 35 of 92 sources on; the last import of each, on 27 or 28 December, succeeded | Decision and code disagree about MyJobNigeria (link only, but still importable if switched on) |
| D-02 | Source coverage and quality reviewed | Partially implemented | `/admin/coverage`, SOURCE_INVENTORY.md | Counted in production on 28 December | Two sources that are on add nothing now and stay on (owner, 28 December). `myjobmag-gh`: the import works, but the board's newest advert is of 2 November. `golangprojects`: the feed gives no publication dates |
| D-03 | Nigerian jobs | Partially implemented | `myjobmag-ng`, `hotnigerianjobs`, `jobzilla`, `nelex`, employers' boards | 632 of 15,725 jobs on offer (4%) | More approved Nigerian sources. Accepted when the share and daily intake are agreed and met |
| D-04 | International jobs open to Nigerians | Tested, not production-verified | `geo.py`, `eligibility.py` | `test_remote_eligibility_unit` | Read the result for a Nigerian profile in production |
| D-05 | Sources that need a key (Adzuna, Web3, USAJobs) | Explicitly deferred | `readiness.py` | Connectors tested on fixtures | Owner's keys and approval |
| D-06 | Scheduled import | Production-verified | `worker.yml`, `worker/tasks.py` | Runs every day; GitHub starts them late | See I-02 |
| D-07 | Parsing and normalisation | Tested, not production-verified | `pipeline.py`, `enrichment.py` | `test_ingestion_unit` | Facts are read from the extract of 200 characters for most boards, so skills and duties are thin. Approved on 28 December: read skills, duties and qualifications from the full text in memory, keep only the short text. To build |
| D-08 | Canonical addresses | Tested, not production-verified | `normalization.py` | `test_ingestion_unit` | - |
| D-09 | Duplicates | Tested, not production-verified | `catalogue/duplicates.py` | `test_discovery_postgres` | D-29 |
| D-10 | Employer, place, employment type | Partially implemented | `geo.py`, `taxonomy.py` | `test_intelligence_unit` | Job function is missing for nurses, teachers, drivers and trades. "Staff Nurse" is read as a very senior role |
| D-11 | Salary | Tested, not production-verified | `ingestion/pay.py` | `test_pay_unit` | From structured fields only, by design |
| D-12 | Original publication date, recruitment round, discovery and update kept apart (D-174); 30 days; undated jobs last by date posted and without points for freshness | Tested, not production-verified | `catalogue/freshness.py` | `test_job_freshness_postgres`, `test_matching_unit`, `date-posted.spec`, `jsonld.test`, `found-not-new.test` | Draft #89. Marking it ready, merge and deployment: not approved. Known: "first published on null" for an undated job whose evidence ended, and "Recruiting again since" on cards of inactive jobs |
| D-13 | Closed and expired jobs | Tested, not production-verified | `catalogue/lifecycle.py` | `test_lifecycle_worker_postgres` | - |
| D-14 | An empty answer does not close a source's jobs | Tested, not production-verified | `pipeline.py` (D-172) | 2 new tests | Release |
| D-15 | Rejected records and import history | Production-verified | `source_run_rejections`, `/admin/runs` | Read in production after each release | - |
| D-16 | Unchanged listings are not rewritten | Tested, not production-verified | `persistence.py`, migration 0018 | `test_job_retention_postgres` | First import after the release of #84, compared with the figures from before |
| D-17 | Search by keyword and place | Partially implemented | `api/search.py` | `test_search_api_postgres` | Matches a word anywhere in the advert. Role search is built in #76 |
| D-18 | Several roles and places in one search | Partially implemented | #76 | `test_multi_search_postgres` in #76 | Release #76 |
| D-19 | Filters: work mode, type, level, date | Tested, not production-verified | `lib/search.ts` | `date-posted.spec`, `public.spec` | A country filter leaves out remote jobs that do not say where they hire, without saying so |
| D-20 | Salary filter and "Highest salary" | Tested, not production-verified | `lib/search.ts` (D-172) | `lib.test` | Release |
| D-21 | Remote eligibility: worldwide, region, country, unknown | Tested, not production-verified | `eligibility.py` | `test_match_places_postgres` | - |
| D-22 | Relocation and sponsorship offered by the job | Not started | - | - | Read them from the advert, show and filter them. Accepted when unknown stays unknown |
| D-23 | Sorting, pages, empty lists | Tested, not production-verified | `api/search.py` | `test_search_api_postgres`, `public.spec` | - |
| D-24 | Saved searches | Tested, not production-verified | `api/saved_searches.py` | `test_saved_searches_postgres` | Date filter and order are not kept. Release of D-173 with D-174, before alerts are switched on: approved neither for merge nor deployment. Known: a round withdrawn and recorded again alerts twice, and a withdrawn one can leave a "Reopened job" alert |
| D-25 | Matching by role in three levels | Partially implemented | #76 (D-167, D-168) | `test_role_search_postgres` in #76 | Release #76. Then "Python developer" as a title related to "software engineer", below the exact role (owner, 28 December) |
| D-26 | Duties for further roles | Partially implemented | #76, `roles.py` | Product and project manager reviewed | Next: software engineer, data analyst, accountant, customer support, sales, nurse |
| D-27 | Matching by skills, experience, level, place | Tested, not production-verified | `matching/engine.py`, `matching/service.py` | `test_matching_unit`, `test_job_freshness_postgres` | Only the newest 5,000 candidates are scored, and beside them the jobs that verified employer evidence keeps on offer, without an upper limit (D-174); measure before changing |
| D-28 | Matching by industry and qualifications | Not started | - | Stored in the profile, not used | Use them in the score. Accepted with tests for wrong and missed matches |
| D-29 | Merging a duplicate keeps saves, plans and documents | Partially implemented | `catalogue/duplicates.py` | `test_job_states_postgres` | A save on the closed copy can stay hidden; plans and documents are not moved |
| D-30 | Match explained | Tested, not production-verified | `matching/engine.py`, match page | `test_matching_unit`, `account.spec` | - |
| D-31 | Found since your last visit, above the best matches | Tested, not production-verified | `matching/visits.py`, `matches/page.tsx` | `new-matches.spec` | Owner's signed-in check |
| D-32 | Links to Jobberman and MyJobNigeria searches | Tested, not production-verified | `jobs/page.tsx` | `public.spec` | With #76: hide them when another country is chosen as a place |

## 2. Job and career management

| ID | Requirement | Status | Where | Evidence | Left |
|---|---|---|---|---|---|
| C-01 | Save, saved jobs, state of the advert | Tested, not production-verified | `api/saved_jobs.py`, `/saved` | `test_job_states_postgres` | The filter covers the loaded 100 jobs only |
| C-02 | Viewed, and back to not viewed | Tested, not production-verified | `catalogue/viewed.py` | `viewed.spec`, integration | Owner's signed-in check |
| C-03 | Hidden, Hidden jobs, show again | Tested, not production-verified | `catalogue/hidden.py` | `hidden.spec`, integration | Owner's signed-in check |
| C-04 | Not interested as a state of its own | Not started | Table kept, unused | - | Owner, 28 December: negative feedback for recommendations, apart from Hidden; it neither deletes nor hides the job. Replaces that part of D-165 |
| C-05 | Stages: applied to offer, rejected, withdrawn | Tested, not production-verified | `applications/service.py` | `test_applications_postgres` | - |
| C-06 | Stage "to apply" | Partially implemented | Local branch, was #78 | `test_apply_flow_postgres`: 2,393 API tests pass | Pull request and release, migration 0019 |
| C-07 | Stages: screening, archived; rules between stages | Not started | #57 has archiving | - | After "to apply". Accepted when a wrong stage can be corrected, figures included |
| C-08 | Fields, notes, history | Tested, not production-verified | `models/application.py` | `test_applications_postgres` | - |
| C-09 | Records stay when the job disappears | Tested, not production-verified | Foreign keys, `retention.py` | `test_job_retention_postgres` | - |
| C-10 | Opened link, then "Did you apply?" | Partially implemented | Local branch, was #78 | `apply-flow.spec` | As C-06. Untouched entries should expire |
| C-11 | "Track application" does not claim that you applied | Partially implemented | `TrackApplicationButton.tsx` | - | It records "applied" today. Correct it together with C-06 |
| C-12 | Applications found elsewhere | Tested, not production-verified | `ApplicationForm` | `applications.spec` | Reading them from a link or a file is in #57 |
| C-13 | Several contacts | Partially implemented | One contact; #57 has more | - | From #57 |
| C-14 | Follow-ups, "To apply" included | Tested, not production-verified | `/applications/follow-ups`, `applications/service.py` | `test_applications_postgres`, `applications.spec`, `telegram-journeys.spec` | Release |
| C-15 | Interviews | Partially implemented | `/applications/interviews`, `ApplicationDetailView.tsx` | `test_applications_postgres`, `applications.spec`, `telegram-journeys.spec` | The page cannot move or correct one; those of closed applications still show as coming up |
| C-16 | Calendar | Not started | #57 | - | No migration needed. Accepted when interviews, follow-ups and closing dates appear in the user's time zone |
| C-17 | Offers, pay, decision | Not started | #57 | - | From #57 |
| C-18 | Reminders | Partially implemented | `applications/reminders.py` | `test_applications_postgres` | Off. An edit can send a delivered reminder again: correct it before they are switched on |
| C-19 | Figures | Partially implemented | `service.analytics` | `test_applications_postgres` | A corrected stage and an ended offer distort them |
| C-20 | Profile: experience, education, skills, targets | Tested, not production-verified | `models/candidate.py` | `profile.spec` | - |
| C-21 | Work authorisation, salary, work mode | Tested, not production-verified | `models/account.py`, `preferences.py` | `profile.spec` | They do not count towards completeness |
| C-22 | Resume import and review | Tested, not production-verified | `api/candidate.py` | `test_candidate_postgres` | - |
| C-23 | Tailored resume and cover letter, versions, editing | Tested, not production-verified | `documents/` | `test_documents_postgres`, `documents.spec` | - |
| C-24 | Nothing invented in documents | Tested, not production-verified | `documents/builder.py` | `test_documents_postgres` | - |
| C-25 | Documents attached to an application | Tested, not production-verified | `ApplicationMaterials.tsx` | `test_documents_postgres` | - |
| C-26 | Interview preparation, answers, practice | Tested, not production-verified | `prep/` | `prep.spec` | - |

## 3. User experience and platforms

| ID | Requirement | Status | Where | Evidence | Left |
|---|---|---|---|---|---|
| U-01 | Workspace Dashboard: what is next | Tested, not production-verified | `/dashboard`, `/onboarding` | `experience.spec` | Going on with an application from here has no browser test |
| U-02 | Workspace Discover: matches, search, saved, viewed, hidden | Tested, not production-verified | six sections | `public`, `hidden`, `viewed`, `new-matches` specs | - |
| U-03 | Workspace Applications: pipeline and figures | Partially implemented | `/applications` | `applications.spec` | C-07, C-13, C-15 to C-19 |
| U-04 | Workspace Interview prep: plans, answers, practice | Tested, not production-verified | `/prep` | `prep.spec` | - |
| U-05 | Workspace Documents: resumes and letters | Tested, not production-verified | `/documents` | `documents.spec` | - |
| U-06 | Workspace Profile: career information and targets | Tested, not production-verified | `/profile` | `profile.spec` | - |
| U-07 | Workspace Settings: account, alerts, Telegram | Tested, not production-verified | `/account` | `account.spec`, `miniapp.spec` | - |
| U-08 | Public registration through Telegram | Tested, not production-verified | `telegram/identity.py`, `/login` | `sign-in.spec`, `test_telegram_identity_postgres` | Email registration still exists, folded away |
| U-09 | Sign-in survives the switch to Telegram | Tested, not production-verified | `TelegramLogin.tsx` (D-171) | `sign-in.spec`, `telegram-journeys.spec` (real API) | Release, then the owner's phone |
| U-10 | Bot: commands, menus, links, linking | Tested, not production-verified | `telegram/bot.py` | `test_notifications_postgres`, `test_telegram_identity_postgres` | `/help` does not name the support contacts |
| U-11 | Bot buttons open the Mini App | Tested, not production-verified | `telegram/bot.py` (D-171) | `test_applications_postgres` | Release |
| U-12 | Mini App: signed data checked, deep links, Back | Tested, not production-verified | `MiniAppEntry.tsx` | `test_miniapp_auth_postgres`, `miniapp.spec` | Owner's signed-in check in Telegram |
| U-13 | Mini App: ended session is renewed | Tested, not production-verified | `MiniAppReturn.tsx` (D-171) | `miniapp.spec` | Release |
| U-14 | Sign out on all devices | Tested, not production-verified | `AccountPanel.tsx` (D-171) | `sign-in.spec`, `telegram-journeys.spec` (real API) | Release |
| U-15 | Website: landing, jobs, support, metadata | Production-verified | `app/page.tsx`, `sitemap.ts` | `public.spec`; live at normal speed on 28 December | Jobs are not in the sitemap |
| U-16 | Phone layout and accessibility | Tested, not production-verified | All pages at 320 and 1360 px | axe WCAG 2.2 AA in 20 specs | Sign-in, terms and the Mini App's first screen by axe |
| U-17 | Feedback while a page loads | Partially implemented | Search only | - | Every workspace page |
| U-18 | Errors and empty lists | Tested, not production-verified | `error.tsx`, `EmptyState` | `experience.spec` | - |
| U-19 | Share a job | Partially implemented | Local branch, was #78 | `apply-flow.spec` | As C-06 |

## 4. Infrastructure, automation and reliability

| ID | Requirement | Status | Where | Evidence | Left |
|---|---|---|---|---|---|
| I-01 | Imports run the released version | Partially implemented | #85 | All five required checks pass | Merge, then `SCREED_API_URL` for the worker |
| I-02 | Imports start on time | Partially implemented | `worker.yml`; #74 | GitHub starts them hours late | Not from Vercel yet (owner, 28 December): #74 is judged on its own once imports are reliable |
| I-03 | Schema not ready is a failure (exit 3) | Production-verified | `worker/batch.py` | Seen in production on 28 December, nothing written | - |
| I-04 | Partial and total failure are told apart | Tested, not production-verified | `pipeline.py` | `test_ingestion_postgres` | - |
| I-05 | One import at a time, retries, catching up | Tested, not production-verified | `worker/scheduler.py` | `test_parallel_imports_postgres` | - |
| I-06 | Migration numbers cannot clash | Partially implemented | #85 | `test_release_order_unit` in #85 | Merge #85 |
| I-07 | Schema and migrations | Production-verified | Migration 0018 | Applied on 28 December, data compared before and after | - |
| I-08 | Old jobs are deleted (retention) | Explicitly deferred | `catalogue/retention.py` | `test_job_retention_postgres` | Built, off. Owner's approval |
| I-09 | Storage growth | Tested, not production-verified | `catalogue/capacity.py` | `test_operations_postgres` | D-16 |
| I-10 | Health of API, worker, sources | Production-verified | `/health/*`, `monitor.yml` | 22 checks after the deployment | - |
| I-11 | Import duration, limits reached, failed sign-ins | Partially implemented | Admin API only | - | Show them in the console. No alerts |
| I-12 | Reports of jobs reach the operator | Partially implemented | Admin API only | - | Page in the console, and a line in the health report |
| I-13 | Use of Vercel and Neon | Partially implemented | OPERATIONS.md | Database size and writes measured | Monthly review of function time and transfer |

## 5. Security and production readiness

| ID | Requirement | Status | Where | Evidence | Left |
|---|---|---|---|---|---|
| S-01 | Telegram identity checked by the server | Tested, not production-verified | `auth/`, `telegram/identity.py` | `test_miniapp_auth_unit` | - |
| S-02 | Sessions | Tested, not production-verified | `auth/` | `test_accounts_postgres` | - |
| S-03 | Users cannot reach each other's records | Tested, not production-verified | Every `/v1/me` route | One test per area, integration with two users | - |
| S-04 | Operator and owner access | Tested, not production-verified | `api/admin.py`, `api/owner.py` | `test_owner_postgres`, `admin.spec` | - |
| S-05 | Request limits | Tested, not production-verified | `ratelimit/` | `test_shared_rate_limit_postgres` | - |
| S-06 | Export and deletion | Tested, not production-verified | `account_export.py` | `test_account_data_postgres`: every column | - |
| S-07 | Privacy notice says what is stored | Partially implemented | `/privacy` | Corrected against the export (D-171) | Release; legal review by the owner |
| S-08 | Credential rotation | Explicitly deferred | PRODUCTION_LAUNCH.md | - | Owner: after everything is built |
| S-09 | Backup and restore | Partially implemented | RECOVERY.md | Recovery job in CI, synthetic data | Procedure and limits are in RECOVERY.md |
| S-10 | Going back to an older release | Partially implemented | OPERATIONS.md, #85 | `test_release_order_unit` in #85 | Merge #85. Older code does not know newer states |
| S-11 | Acceptance by real users | Not started | - | - | Journeys A to H in Telegram and in a browser, on the release |

## Journeys

| | Journey | Covered by | Not covered yet |
|---|---|---|---|
| A | New user | `sign-in.spec`, `telegram-journeys.spec`, `account.spec`, integration, `test_onboarding_postgres` | One run from the bot to the first match |
| B | Discovery | `public.spec`, `new-matches.spec`, integration | One run from a search to a saved job after signing in again |
| C | Job states | `viewed.spec`, `hidden.spec`, integration | Not interested, see C-04 |
| D | Application | `applications.spec`, integration | Return from the advert (C-10); follow-up and offer in the browser |
| E | Career | `profile.spec`, `documents.spec`, `prep.spec` | One run through all of them |
| F | Returning user | `new-matches.spec`, integration | Overdue follow-up in the browser |
| G | Import | `test_ingestion_postgres`, `test_lifecycle_worker_postgres`, `test_migration_resilience_postgres` | - |
| H | Security | Integration, `telegram-journeys.spec`, `sign-in.spec`, `miniapp.spec` | - |

## The seven workspaces

`apps/web/src/lib/account-nav.ts` defines them: Dashboard, Discover, Applications, Interview prep, Documents, Profile and Settings (U-01 to U-07). Each is accepted when every section opens from the sidebar and on a phone, shows what to do when it is empty and when it fails, passes axe at 320 and 1360 px in both themes, and its main action has a browser test.

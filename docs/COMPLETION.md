# Completion register

The one list of what SCREED must do, how far each part is and what is left. It replaces the status tables that used to be in ROADMAP.md and README.md. State of 1 January 2027: `main` at `1e26c8cd`, which is in production with schema `0018_job_retention`. D-167 to D-173, D-175 and D-177 to D-184 are built and tested on one branch, draft pull request #95. They are not merged and not in production. Everything marked "Release" below is on it.

Its head `835e62b0` passed every required check in [run 52956440227](https://github.com/Flux-web3/Screed/actions/runs/52956440227) on 31 December: 3,224 and 21 API tests, 249 unit and 310 browser tests of the website, 43 integration tests, the recovery job. That proves the code on test data, not in production. A result belongs to its commit: a later one needs its own run.

Where the evidence is: tests named `test_…` are in [apps/api/tests](../apps/api/tests), `….spec` in [apps/web/tests](../apps/web/tests); decisions (D-100 and up) are in [DECISIONS.md](DECISIONS.md), not to be confused with the requirements D-01 to D-32 here. Figures called "in production" were read there without changing anything, on the date given.

**How to read it**
- *Production-verified*: seen working in production, on the release that runs there. A deployment alone is not proof.
- *Tested, not production-verified*: the code is there and automated tests pass. "Release" in the last column means that it is not in production yet.
- *Partially implemented*: a part is missing on this branch, also when it is ready in another pull request.
- An item is accepted when its last column is "-" and it is production-verified. Every change needs a regression test.
- The percentages are counted from the tables below. Items that are deferred or no longer required do not count.

| Workstream | Items | Tested or better | Production-verified |
|---|---|---|---|
| 1. Core job discovery and intelligence | 31 | 29 (94%) | 6 (19%) |
| 2. Job and career management | 26 | 26 (100%) | 0 (0%) |
| 3. User experience and platforms | 21 | 21 (100%) | 1 (5%) |
| 4. Infrastructure, automation and reliability | 14 | 10 (71%) | 3 (21%) |
| 5. Security and production readiness | 11 | 6 (55%) | 0 (0%) |
| **All** | **103** | **92 (89%)** | **10 (10%)** |

### How much of the whole product is done

The table above counts items, whatever their size. This one weighs them by importance and
complexity, and counts parts of an item. It is made by `python docs/completion/calculate.py`
from [inventory.tsv](completion/inventory.tsv), which also names the priority and dependency
of what is left. Deferred items count here, because the whole product includes them. The
percentages of each item are judgements against the evidence below, not measurements.

| Workstream | Items | Weight | Built | Tested | Released | Seen in production | Overall |
|---|---|---|---|---|---|---|---|
| 1. Core job discovery and intelligence | 32 | 278 | 95% | 95% | 70% | 43% | 83% |
| 2. Job and career management | 26 | 188 | 99% | 99% | 64% | 11% | 80% |
| 3. User experience and platforms | 21 | 177 | 99% | 99% | 67% | 33% | 84% |
| 4. Infrastructure, automation and reliability | 15 | 100 | 92% | 92% | 59% | 40% | 79% |
| 5. Security and production readiness | 12 | 105 | 71% | 69% | 65% | 21% | 62% |
| All | 106 | 848 | 93% | 93% | 66% | 31% | 80% |

## Order of work

| | Package | Items | Needs |
|---|---|---|---|
| 1 | Release of everything that is built | All with "Release" | A verified independent backup first (S-09). #95 is a draft. Review, merge, migrations 0019 to 0021, deployment, all matches calculated again |
| 2 | Imports run the released version, #85 | I-01, I-06, S-10 | Merge, then one setting by the owner |
| 3 | Imports on time and within the limit | I-02, I-14 | 1, then a week of runs |
| 4 | More Nigerian sources | D-02, D-03 | Approval of each source |
| 5 | Acceptance with real users | S-11, and every item "not production-verified" | 1, the owner |
| 6 | Switching on alerts, reminders and retention | C-18, I-08 | 5, the owner |
| 7 | Credentials, rehearsal of a restore | S-08, S-09 | The owner, last |

#57 is not merged as a whole: what was needed from it is built again on this branch.

## Decisions of the owner (28 December)

1. **Not interested** (C-04) is explicit negative feedback for recommendations, apart from Hidden. It neither deletes nor hides the job.
2. **Full adverts** (D-07) may be read in memory for skills, duties and qualifications. Only the compact text is kept.
3. **"Software engineer"** (D-25) also finds "Python developer", as a related title and not as the exact role.
4. **Start of imports** (I-02) stays with GitHub. #74 is judged on its own once imports are reliable.
5. **MyJobMag Ghana and Golangprojects** (D-02) stay on while their data is looked into.

1 to 3 are built and tested, not released: D-178, D-177 and D-168. 4 and 5 ask for no code.

## 1. Core job discovery and intelligence

| ID | Requirement | Status | Where | Evidence | Left |
|---|---|---|---|---|---|
| D-01 | Source register, permissions, kill switch | Production-verified | `ingestion/registry.py`, `approvals.py` | 35 of 90 live sources on (two more are test sources); all healthy on 1 January | Release of D-183: MyJobNigeria can no longer be switched on |
| D-02 | Source coverage and quality reviewed | Partially implemented | `/admin/coverage`, SOURCE_INVENTORY.md | Counted in production on 28 and 30 December | Two sources that are on add nothing now and stay on (owner, 28 December). `myjobmag-gh`: the import works, but the board's newest advert is of 2 November. `golangprojects`: the feed gives no publication dates |
| D-03 | Nigerian jobs | Partially implemented | `myjobmag-ng`, `hotnigerianjobs`, `jobzilla`, `nelex`, employers' boards | 1,862 of 29,590 open jobs (6%) on 1 January; 1,968 of 28,858 (7%) on 30 December | More approved Nigerian sources. Accepted when the share and daily intake are agreed and met |
| D-04 | International jobs open to Nigerians | Tested, not production-verified | `geo.py`, `eligibility.py` | `test_remote_eligibility_unit` | Read the result for a Nigerian profile in production |
| D-05 | Sources that need a key (Adzuna, Web3, USAJobs) | Explicitly deferred | `readiness.py` | Connectors tested on fixtures | Owner's keys and approval |
| D-06 | Scheduled import | Production-verified | `worker.yml`, `worker/tasks.py` | 132 imports in the 24 hours to 1 January, 01:30 UTC, none failed: 2,892 new jobs | See I-02 and I-14 |
| D-07 | Parsing and normalisation | Tested, not production-verified | `pipeline.py`, `intelligence/advert.py` (D-177) | `test_advert_facts_unit`, `test_advert_facts_postgres` | Release, migration 0020 |
| D-08 | Canonical addresses | Tested, not production-verified | `normalization.py` | `test_ingestion_unit` | - |
| D-09 | Duplicates | Production-verified | `catalogue/duplicates.py` | `test_discovery_postgres`; 184 merged in production on 30 December | See I-14 |
| D-10 | Employer, place, employment type | Tested, not production-verified | `geo.py`, `titles.py` (D-176, D-181) | `test_titles_unit`, `test_classification_postgres` | Release of D-181. Agriculture, science and construction have no function |
| D-11 | Salary | Tested, not production-verified | `ingestion/pay.py` | `test_pay_unit` | From structured fields only, by design |
| D-12 | Original publication date, recruitment round, discovery and update kept apart (D-174); 30 days; undated jobs last by date posted and without points for freshness | Tested, not production-verified | `catalogue/freshness.py` | `test_job_freshness_postgres`, `test_matching_unit`, `date-posted.spec`, `jsonld.test`, `found-not-new.test` | In production since 30 December; read an undated and an old job there. D-175 (one round, one alert) waits for the owner in #92 |
| D-13 | Closed and expired jobs | Production-verified | `catalogue/lifecycle.py` | `test_lifecycle_worker_postgres`; 98 expired and 649 marked possibly stale in production on 31 December | - |
| D-14 | An empty answer does not close a source's jobs | Tested, not production-verified | `pipeline.py` (D-172) | 2 new tests | Release |
| D-15 | Rejected records and import history | Production-verified | `source_run_rejections`, `/admin/runs` | Read in production after each release | - |
| D-16 | Unchanged listings are not rewritten | Production-verified | `persistence.py`, migration 0018 | `test_job_retention_postgres`; 9,913 of 12,805 listings left alone in the import of 30 December | - |
| D-17 | Search by keyword and place | Tested, not production-verified | `api/search.py`, `intelligence/roles.py` (D-168) | `test_role_search_postgres`, `test_search_api_postgres` | Release |
| D-18 | Several roles and places in one search | Tested, not production-verified | `api/search.py` (D-167) | `test_multi_search_postgres`, `multi-search.spec` | Release |
| D-19 | Filters: work mode, type, level, date | Tested, not production-verified | `lib/search.ts` | `date-posted.spec`, `public.spec` | Release of the note that a country leaves out remote jobs that do not say where they hire |
| D-20 | Salary filter and "Highest salary" | Tested, not production-verified | `lib/search.ts` (D-172) | `lib.test` | Release |
| D-21 | Remote eligibility: worldwide, region, country, unknown | Tested, not production-verified | `eligibility.py` | `test_match_places_postgres` | - |
| D-22 | Relocation and sponsorship offered by the job | Tested, not production-verified | `intelligence/advert.py` (D-177) | `test_advert_facts_postgres` | Release, migration 0020 |
| D-23 | Sorting, pages, empty lists | Tested, not production-verified | `api/search.py` | `test_search_api_postgres`, `public.spec` | - |
| D-24 | Saved searches | Tested, not production-verified | `api/saved_searches.py` | `test_saved_searches_postgres` | Date filter and order are not kept. Release of D-173 with D-174, before alerts are switched on: approved neither for merge nor deployment. Known: a round withdrawn and recorded again alerts twice, and a withdrawn one can leave a "Reopened job" alert |
| D-25 | Matching by role in three levels | Tested, not production-verified | `matching/engine.py` (D-167, D-168, D-176, D-184) | `test_role_search_postgres`, `test_matching_unit`, `test_matching_quality` | Release; all matches are calculated again. Jobs that share only the function are no match any more for users with target titles: the owner confirms this |
| D-26 | Duties for further roles | Tested, not production-verified | `intelligence/roles.py` | `test_roles_unit` | Release |
| D-27 | Matching by skills, experience, level, place | Tested, not production-verified | `matching/engine.py`, `matching/service.py` | `test_matching_unit`, `test_job_freshness_postgres` | Only the newest 5,000 candidates are scored, and beside them the jobs that verified employer evidence keeps on offer, without an upper limit (D-174); measure before changing |
| D-28 | Matching by industry and qualifications | Tested, not production-verified | `intelligence/education.py` (D-180) | `test_education_unit`, `test_matching_postgres` | Release. Education is shown, not scored; industry is not used, no source gives it. The owner can decide otherwise |
| D-29 | Merging a duplicate keeps saves, plans and documents | Tested, not production-verified | `catalogue/duplicates.py` | `test_career_corrections_postgres`, `test_discovery_postgres` | Release |
| D-30 | Match explained | Tested, not production-verified | `matching/engine.py`, match page | `test_matching_unit`, `account.spec` | - |
| D-31 | Found since your last visit, above the best matches | Tested, not production-verified | `matching/visits.py`, `matches/page.tsx` | `new-matches.spec` | Owner's signed-in check |
| D-32 | Links to Jobberman and MyJobNigeria searches | Tested, not production-verified | `jobs/page.tsx` | `public.spec` | - |

## 2. Job and career management

| ID | Requirement | Status | Where | Evidence | Left |
|---|---|---|---|---|---|
| C-01 | Save, saved jobs, state of the advert | Tested, not production-verified | `api/saved_jobs.py`, `/saved` | `test_job_states_postgres` | Release of the filter over all saved jobs |
| C-02 | Viewed, and back to not viewed | Tested, not production-verified | `catalogue/viewed.py` | `viewed.spec`, integration | Owner's signed-in check |
| C-03 | Hidden, Hidden jobs, show again | Tested, not production-verified | `catalogue/hidden.py` | `hidden.spec`, integration | Owner's signed-in check |
| C-04 | Not interested as a state of its own | Tested, not production-verified | `catalogue/not_interested.py`, `/not-interested` (D-178) | `test_job_states_postgres`, `not-interested.spec` | Release |
| C-05 | Stages: applied to offer, rejected, withdrawn | Tested, not production-verified | `applications/service.py` | `test_applications_postgres` | - |
| C-06 | Stage "to apply" | Tested, not production-verified | `applications/service.py` (D-169) | `test_apply_flow_postgres`, `apply-flow.spec` | Release, migration 0019 |
| C-07 | Stages: screening, archived; rules between stages | Tested, not production-verified | `applications/details.py` (D-179) | `test_career_details_postgres`, `career-details.spec` | Release, migration 0021 |
| C-08 | Fields, notes, history | Tested, not production-verified | `models/application.py` | `test_applications_postgres` | - |
| C-09 | Records stay when the job disappears | Tested, not production-verified | Foreign keys, `retention.py` | `test_job_retention_postgres` | - |
| C-10 | Opened link, then "Did you apply?" | Tested, not production-verified | `applications/details.py` (D-169, D-179) | `apply-flow.spec`, `test_career_details_postgres` | Release |
| C-11 | "Track application" does not claim that you applied | Tested, not production-verified | `TrackApplicationButton.tsx` (D-169) | `apply-flow.spec` | Release |
| C-12 | Applications found elsewhere | Tested, not production-verified | `ApplicationForm` | `applications.spec` | Reading them from a link or a file is not built |
| C-13 | Several contacts | Tested, not production-verified | `ApplicationDetails.tsx` (D-179) | `test_career_details_postgres`, `career-details.spec` | Release, migration 0021 |
| C-14 | Follow-ups, "To apply" included | Tested, not production-verified | `/applications/follow-ups`, `applications/service.py` | `test_applications_postgres`, `applications.spec`, `telegram-journeys.spec` | Release |
| C-15 | Interviews | Tested, not production-verified | `/applications/interviews` | `test_career_corrections_postgres`, `applications.spec` | Release |
| C-16 | Calendar | Tested, not production-verified | `applications/calendar.py`, `/applications/calendar` | `test_career_corrections_postgres`, `applications.spec` | Release |
| C-17 | Offers, pay, decision | Tested, not production-verified | `/applications/offers` (D-179) | `test_career_details_postgres`, `career-details.spec` | Release, migration 0021 |
| C-18 | Reminders | Tested, not production-verified | `applications/reminders.py` | `test_career_corrections_postgres` | Release. Off until the owner switches them on |
| C-19 | Figures | Tested, not production-verified | `service.analytics` | `test_career_corrections_postgres` | Release |
| C-20 | Profile: experience, education, skills, targets | Tested, not production-verified | `models/candidate.py` | `profile.spec` | - |
| C-21 | Work authorisation, salary, work mode | Tested, not production-verified | `models/account.py`, `preferences.py` | `profile.spec` | They do not count towards completeness |
| C-22 | Resume import and review | Tested, not production-verified | `api/candidate.py` | `test_candidate_postgres` | - |
| C-23 | Tailored resume and cover letter, versions, editing | Tested, not production-verified | `documents/` | `test_documents_postgres`, `documents.spec` | - |
| C-24 | Nothing invented in documents | Tested, not production-verified | `documents/builder.py` | `test_documents_postgres` | - |
| C-25 | Documents attached to an application | Tested, not production-verified | `ApplicationMaterials.tsx` | `test_documents_postgres` | - |
| C-26 | Interview preparation, answers, practice | Tested, not production-verified | `prep/` | `prep.spec` | - |

**Approved in the career PRD, not built on `main` or in #95, and not counted in the percentages:** suggested follow-up dates with their reason and a message draft; emails, calls and messages as events of their own; corrections that keep the first version; one timeline over all applications; a second attempt for the same listed job; an interview's round and time zone; time in each stage and results by source. Drafts #38 and #40 hold earlier versions of most of them. The owner decides whether they follow the release.

## 3. User experience and platforms

| ID | Requirement | Status | Where | Evidence | Left |
|---|---|---|---|---|---|
| U-01 | Workspace Dashboard: what is next | Tested, not production-verified | `/dashboard`, `/onboarding` | `experience.spec` | Going on with an application from here has no browser test |
| U-02 | Workspace Discover: matches, search, saved, viewed, hidden | Tested, not production-verified | six sections | `public`, `hidden`, `viewed`, `new-matches` specs | - |
| U-03 | Workspace Applications: pipeline and figures | Tested, not production-verified | `/applications` | `applications.spec`, `career-details.spec` | Release |
| U-04 | Workspace Interview prep: plans, answers, practice | Tested, not production-verified | `/prep` | `prep.spec` | - |
| U-05 | Workspace Documents: resumes and letters | Tested, not production-verified | `/documents` | `documents.spec` | - |
| U-06 | Workspace Profile: career information and targets | Tested, not production-verified | `/profile` | `profile.spec` | - |
| U-07 | Workspace Settings: account, alerts, Telegram | Tested, not production-verified | `/account` | `account.spec`, `miniapp.spec` | - |
| U-08 | Public registration through Telegram | Tested, not production-verified | `telegram/identity.py`, `/login` | `sign-in.spec`, `test_telegram_identity_postgres` | Email registration still exists, folded away |
| U-09 | Sign-in survives the switch to Telegram | Tested, not production-verified | `TelegramLogin.tsx` (D-171) | `sign-in.spec`, `telegram-journeys.spec` (real API) | Release, then the owner's phone |
| U-10 | Bot: commands, menus, links, linking | Tested, not production-verified | `telegram/bot.py` | `test_notifications_postgres`, `test_telegram_identity_postgres` | Release: `/help` names the support contacts |
| U-11 | Bot buttons open the Mini App | Tested, not production-verified | `telegram/bot.py` (D-171) | `test_applications_postgres` | Release |
| U-12 | Mini App: signed data checked, deep links, Back | Tested, not production-verified | `MiniAppEntry.tsx` | `test_miniapp_auth_postgres`, `miniapp.spec` | Owner's signed-in check in Telegram |
| U-13 | Mini App: ended session is renewed | Tested, not production-verified | `MiniAppReturn.tsx` (D-171) | `miniapp.spec` | Release |
| U-14 | Sign out on all devices | Tested, not production-verified | `AccountPanel.tsx` (D-171) | `sign-in.spec`, `telegram-journeys.spec` (real API) | Release |
| U-15 | Website: landing, jobs, support, metadata | Production-verified | `app/page.tsx`, `sitemap.ts` | `public.spec`; live at normal speed on 28 December | Jobs are not in the sitemap |
| U-16 | Phone layout and accessibility | Tested, not production-verified | All pages at 320 and 1360 px | axe WCAG 2.2 AA in 20 specs | Sign-in, terms and the Mini App's first screen by axe |
| U-17 | Feedback while a page loads | Tested, not production-verified | `PageProgress.tsx` (D-180) | `page-progress.test`, `experience.spec` | Release |
| U-18 | Errors and empty lists | Tested, not production-verified | `error.tsx`, `EmptyState` | `experience.spec` | - |
| U-19 | Share a job | Tested, not production-verified | `ShareJobButton.tsx` (D-169) | `apply-flow.spec` | Release |
| U-20 | Alerts for new matches and saved searches | Tested, not production-verified | `notifications/`, `/notifications` | `test_notifications_postgres`, `test_saved_searches_postgres` | Release of D-173, then the owner switches them on. No message was ever sent in production |
| U-21 | Every journey A to H is tested from start to end | Tested, not production-verified | `tests/e2e`, `tests/integration` | See Journeys below | - |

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
| I-11 | Import duration, limits reached, failed sign-ins | Tested, not production-verified | `/admin/runs`, `/admin/reports` (D-180) | `admin.spec`, `test_saved_searches_postgres` | Release. No alerts |
| I-12 | Reports of jobs reach the operator | Tested, not production-verified | `/admin/reports` (D-180) | `admin.spec`, `test_saved_searches_postgres` | Release |
| I-13 | Use of Vercel and Neon | Partially implemented | OPERATIONS.md | Database size and writes measured | Monthly review of function time and transfer |
| I-14 | A run of the worker ends within its 20 minutes | Tested, not production-verified | `worker/batch.py`, `catalogue/duplicates.py` (D-182) | `test_operations_postgres`, `test_discovery_postgres`. In production on 30 December the time was up before the matches; the next run calculated them | Release, then read the length of the next runs |
| I-15 | Somebody is told when the worker stops | Tested, not production-verified | `WORKER_HEARTBEAT_URL` | `test_release_unit` | The owner sets the address of a free monitor. Until then nobody is told |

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
| S-09 | Backup and restore | Partially implemented | RECOVERY.md | Recovery job in CI, synthetic data. The full backup passed on a test database of production's size (31 December) | A verified run on production, opened with the owner's key; then a rehearsed restore. [RECOVERY.md](RECOVERY.md#full-encrypted-backup-before-a-release) |
| S-10 | Going back to an older release | Partially implemented | OPERATIONS.md, #85 | `test_release_order_unit` in #85 | Merge #85. Older code does not know newer states |
| S-11 | Acceptance by real users | Not started | - | - | Journeys A to H in Telegram and in a browser, on the release |
| S-12 | Terms of use | Partially implemented | `/terms` | - | A draft, marked as one; legal review by the owner |

## Journeys

| | Journey | Covered by | Not covered yet |
|---|---|---|---|
| A | New user | `sign-in.spec`, `telegram-journeys.spec`, `account.spec`, integration, `test_onboarding_postgres` | - |
| B | Discovery | `public.spec`, `new-matches.spec`, integration | - |
| C | Job states | `viewed.spec`, `hidden.spec`, `not-interested.spec`, integration | - |
| D | Application | `applications.spec`, `apply-flow.spec`, `career-details.spec`, integration | - |
| E | Career | `profile.spec`, `documents.spec`, `prep.spec` | - |
| F | Returning user | `new-matches.spec`, integration | - |
| G | Import | `test_ingestion_postgres`, `test_lifecycle_worker_postgres`, `test_migration_resilience_postgres` | - |
| H | Security | Integration, `telegram-journeys.spec`, `sign-in.spec`, `miniapp.spec` | - |

## The seven workspaces

`apps/web/src/lib/account-nav.ts` defines them: Dashboard, Discover, Applications, Interview prep, Documents, Profile and Settings (U-01 to U-07). Each is accepted when every section opens from the sidebar and on a phone, shows what to do when it is empty and when it fails, passes axe at 320 and 1360 px in both themes, and its main action has a browser test.

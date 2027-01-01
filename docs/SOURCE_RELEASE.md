# Source register and release runbook

State on 25 December 2026. What each publisher says: [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md). Permission rules: [SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md). Import counts in full: [GLOBAL_DISCOVERY.md](GLOBAL_DISCOVERY.md). 🔒 marks a step that only the owner may start.

## What the words mean
| Term | Meaning |
|---|---|
| Implemented | The connector is in the code |
| Unit tested | Its tests pass in CI, without a request to the publisher |
| Real-data tested | A real answer of the publisher was imported into a local test database |
| Search verified | Imported jobs were found by search and showed the publisher's credit and link, in that database |
| Technically ready | The three above, and no known defect in its data |
| Approved | Its key is in `APPROVED_SOURCES`, after a review of the published terms. That is not legal advice |
| Enabled in configuration | An operator switched it on in this deployment |
| Production deployed | Its code is live |
| Production active | Deployed and enabled |
| Successfully importing in production | A production run has stored its jobs |

## Register: 42 sources
> **Since then:** 35 sources are on and import in production (1 January 2027). The current list is in [SOURCES.md](SOURCES.md#current-status-1-january-2027). The states below are of 24 and 25 December 2026; the procedure still holds.

All 42 are implemented and unit tested. **Only `jobicy` is deployed, enabled, active and importing in production.** The other 41 are none of these.

The read and stored numbers come from Import 1, 24 December, 15:42 to 15:51 UTC, on a local database: 33 sources, 13,685 jobs. The search check covered up to six jobs of each of the 33. The website and the Mini App use the same search; the Mini App was not checked for each source separately, and not on a real phone.

| Source | Where | Real-data tested: read / stored | Search verified | Technically ready | Approved | What is missing |
|---|---|---|---|---|---|---|
| `bamboohr-flutterwavego` | Nigeria, some elsewhere | 8 / 8 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `devitjobs-ch` | Switzerland | 198 / 198 | Yes | Yes | No | The publisher's agreement |
| `devitjobs-de` | Germany | 2,084 / 2,084 | Yes | Yes | No | The publisher's agreement |
| `devitjobs-uk` | United Kingdom | 1,139 / 1,139 | Yes | Yes | No | The publisher's agreement |
| `devitjobs-us` | United States | 1,449 / 1,449 | Yes | Yes | No | The publisher's agreement |
| `euraxess` | Europe, research | 20 / 20 | Yes | Yes | No | The publisher's agreement |
| `getonboard` | Latin America and remote | 707 / 707 | Yes | Yes | No | The publisher's agreement |
| `golangprojects` | Worldwide, Go | 15 / 15 | Yes | Yes | No | The publisher's agreement |
| `greenhouse-moniepoint` | Nigeria (30) and Europe | 48 / 48 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `himalayas` | Remote; worldwide or open to NG, GH, KE, ZA | 700 / 643 | Yes | Yes | Yes | Release, then a separate approval to switch it on |
| `hotnigerianjobs` | Nigeria | 270 / 216 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `jobicy` | Remote, worldwide | 1,531 / 1,531 | Yes | Yes | Yes | Nothing: in production |
| `jobsly` | Libya | 53 / 53 | Yes | Yes | Yes | Release, then a separate approval to switch it on |
| `jobweb-gh` | Ghana | 30 / 30 | Yes | Yes | No | The publisher's agreement |
| `jobweb-ke` | Kenya | 30 / 27 | Yes | Yes | No | The publisher's agreement |
| `jobzilla` | Nigeria | 200 / 199 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `mycareersfuture` | Singapore | 500 / 498 | Yes | Yes | No | The publisher's agreement |
| `myjobmag-gh` | Ghana | 100 / 100 | Yes | Yes | No | The publisher's agreement |
| `myjobmag-ke` | Kenya | 100 / 100 | Yes | Yes | No | The publisher's agreement |
| `myjobmag-ng` | Nigeria | 100 / 100 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `myjobmag-za` | South Africa | 100 / 100 | Yes | Yes | No | The publisher's agreement |
| `myjobnigeria` | Nigeria | 473 / 473 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `naturecareers` | Worldwide, science | 20 / 20 | Yes | Yes | No | The publisher's agreement |
| `nelex` | Nigeria | 15 / 15 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `nhsjobs` | England and Wales | 300 / 299 | Yes | Yes | No | The publisher's agreement |
| `nycjobs` | New York City | 1,479 / 1,472 | Yes | Yes | Yes | Release, then a separate approval to switch it on |
| `platsbanken` | Sweden | 750 / 750 | Yes | Yes | Yes | Release, then a separate approval to switch it on |
| `pythonorg` | Worldwide, Python | 20 / 17 | Yes | Yes | Yes | Release, then a separate approval to switch it on. Three jobs without a page are left out |
| `realworkfromanywhere` | Remote, anywhere | 140 / 140 | Yes | Yes | Yes | Release, then a separate approval to switch it on |
| `remotefirstjobs` | Remote, worldwide | 400 / 329 | Yes | Yes | Yes | Release, then a separate approval to switch it on |
| `remoteok` | Remote, mostly US | 100 / 100 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `sciencecareers` | Worldwide, science | 20 / 20 | Yes | Yes | No | The publisher's agreement |
| `teachingvacancies` | England | 500 / 500 | Yes | Yes | Yes | Release, then a separate approval to switch it on |
| `ugandanjobline` | Uganda | 30 / 29 | Yes | Yes | No | The publisher's agreement |
| `usajobs` | United States, federal | Never read | No | No | Yes | The owner's free key; then a first real read |
| `vacancymail` | Zimbabwe | 30 / 30 | Yes | Yes | No | The publisher's agreement |
| `vuejobs` | Worldwide, Vue | 891 / 891 | Yes | Yes | No | The publisher's agreement |
| `web3career` | Worldwide, web3 | Never read | No | No | Yes | The owner's free key; then a first real read |
| `weworkremotely` | Remote, worldwide | 100 / 100 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `wordpressjobs` | Remote, WordPress | 8 / 8 | Yes | Yes | No | The publisher's agreement |
| `workable-kuda` | Nigeria | 2 / 2 | Yes | Yes | Owner's decision | Release, then a separate approval to switch it on |
| `workingnomads` | Remote, worldwide | 37 / 37 | Yes | Yes | No | The publisher's agreement |

The boards and employers of D-157 are in the table below. Of the 39 sources above, 11 are approved after a review of the terms and 10 on the owner's decision alone (D-140, D-157). All ready sources except `jobicy` wait for the release. The eight Nigerian sources were read on 25 December.

**What stops a source that is not approved**
| Sources | Switch, without the acknowledgement | With it | Schedule, retry, "run now", command line, a row switched on in the data |
|---|---|---|---|
| `myjobnigeria`; any source in `WITHHELD_SOURCES`, one that is held back, or one nobody has approved | Refused | Refused | Refused |
| The other 21 | Refused | Possible. It records a decision of the owner; it is not a permission | Refused while the source is off. One that is on in the data, for example after a restore, would run, and the health check lists it under `enabled_with_open_permission` |

Each refused request is logged with the source and the reason, not with a person: there is one admin token. No setting or environment variable can approve a source.

## What is still needed
- **`usajobs`:** a free API key and the e-mail address it was issued to, requested by the owner at developer.usajobs.gov. Then `USAJOBS_API_KEY` and `USAJOBS_EMAIL` as secrets of the GitHub environment `production-worker`.
- **`web3career`:** a free API token from an account at web3.career, as `WEB3CAREER_API_TOKEN` in the same place.
- **We Work Remotely:** ask which of its two pages holds. It is listed on the owner's decision meanwhile, without its text (D-157).
- **LinkedIn:** its job API lets approved partners publish jobs and does not search them, and LinkedIn says it takes no new partners for it. **X:** reading posts is charged by use, and there is no feed of jobs. Neither is planned.

### Africa
- **With permission, after the release:** remote jobs open to Nigeria, Ghana, Kenya and South Africa (`himalayas`), remote jobs without a country limit (`realworkfromanywhere`, `remotefirstjobs`), and Libya (`jobsly`).
- **Built and waiting for an agreement:** Kenya, Ghana, South Africa, Uganda and Zimbabwe. **No source with permission covers local jobs in sub-Saharan Africa.**
- **Nigeria:** eight sources on the owner's decision, 897 different vacancies in Nigeria (25 December), other sources included. Table: [SOURCES.md](SOURCES.md#nigeria).
- **Best next step: MyJobMag.** One agreement would open four countries, and it already publishes feeds for others. The request is in [SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md).
- **Employers:** one written agreement opens an employer's own board on Greenhouse, Lever, Ashby and the other supported systems, without another party's terms.
- **Looked at on 24 December, not usable yet:** Wadifa Info (Morocco), African Union, ReliefWeb. Reasons are in the inventory.

## Release order
The first production release is the branch `claude/first-release`: #53, #55 and #56 in one, the corrections for places and remote jobs, and the Nigerian sources. It has no migration.

| # | Step | |
|---|---|---|
| 1 | Rotate the exposed credentials (`RECOVERY.md`, "Rotating several at once") | 🔒 |
| 2 | Worker off, restore point (below) | 🔒 |
| 3 | Merge the release into `main` with a merge commit, never squashed | 🔒 |
| 4 | Wait for the five required checks on the new `main`, then deploy that commit once | 🔒 |
| 5 | Worker on. See one normal Jobicy run | 🔒 |
| 6 | Switch sources on, one at a time | 🔒 each |

#53, #55 and #56 are contained in it and can be closed afterwards. #52 comes later: bring `main` into it first; only `worker.yml` conflicts, and there `main`'s side stays whole.

A check passed on another commit does not count.

### Around the merges
The scheduled worker runs `main`, so a merge changes the worker before anything is deployed.
1. 🔒 Set the **repository** variable `SCREED_WORKER_ENABLED` to `false` before the merge. Wait until no *Scheduled worker* run is queued or in progress. `SCREED_ALERTS_ENABLED` stays `false`.
2. 🔒 Make a restore point of the current data.
3. Merge and deploy. Then check `/health/ready`, and `GET /v1/admin/sources/readiness`: every new source is off.
4. 🔒 Set `SCREED_WORKER_ENABLED` to `true`. Wait for the next run by itself: `ingest:jobicy` succeeded, no other source made a request, no alert task ran, and nothing follows `TELEGRAM_BOT_TOKEN:` in the log.

**Expected in the data:** the first Jobicy import also cleans the text of the older Jobicy jobs that are still in its feed. No migration runs.

### Switching a source on
Order: `himalayas` first. Then Nigeria: `greenhouse-moniepoint`, `workable-kuda`, `bamboohr-flutterwavego`, `myjobmag-ng`, `nelex`, `hotnigerianjobs`, `jobzilla`, and `myjobnigeria` last, because its terms forbid the use. Then `realworkfromanywhere`, `remotefirstjobs`, `platsbanken`, `jobsly`, `teachingvacancies`, `nycjobs`. After each, look at its first run before the next: records read, refused and stored, one job on the website with the right credit and link, and the size of the database. Imports stop at 900 MB.

### Going back
| Problem | What to do |
|---|---|
| One source | Switch it off, with a reason. Its jobs stay valid |
| A publisher objects | Switch it off with `"take_down": true`. Its text and links go at once |
| One advert | `POST /v1/admin/jobs/{job_id}/withdraw`. No import brings it back |
| The worker | `SCREED_WORKER_ENABLED=false`. Works for every run that has not started |
| The website or API | Worker off, then deploy the previous commit with the normal workflow. There is no migration to undo. Then revert the merge on `main`, wait for its checks, and turn the worker on |
| The data | Only for lost or damaged data: the restore point, by `RECOVERY.md`. It loses everything entered since |

After a rotation of credentials, never use Vercel's *Instant Rollback*: an old deployment keeps its old values.

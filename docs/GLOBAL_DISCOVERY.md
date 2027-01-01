# Global job discovery

All 42 sources with their status, and the order, checks and way back for releasing them: [SOURCE_RELEASE.md](SOURCE_RELEASE.md).

How SCREED goes from one source to several. Terms, limits and data notes for each source are in [SOURCES.md](SOURCES.md).

**Implemented, released and live are three different things.** A source is live only after a scheduled production run has imported and stored real jobs that people can find in SCREED.

## Status (24 December 2026)
> **Since then:** 35 sources are on and import in production (1 January 2027). The current list is in [SOURCES.md](SOURCES.md#current-status-1-january-2027). The states below are of 24 and 25 December 2026; the procedure still holds.

| Source | Covers | Code | In production | Permission |
|---|---|---|---|---|
| Jobicy | Remote, mostly US | Released | **Live** since 23 December | Allowed; credit and link |
| Himalayas | Remote, open worldwide or to Nigeria, Ghana, Kenya, South Africa | This release, off | Never run | Allowed; credit, their Apply link, no passing on |
| Remote OK | Remote, mostly US | This release, off | Never run | **Withheld.** The API notice asks for a followed link and a mention; it does not say whether a commercial service may store and show the jobs |
| jobs.ly | Libya | This release, off | Never run | Allowed; credit and link |
| Platsbanken | Sweden | This release, off | Never run | Open data (CC0), confirmed |

## What a test import showed
On 24 December, before 14:50 UTC, the scheduled worker's own code imported all four from the real providers into a local test database that already held 1,520 real Jobicy jobs. This is not production evidence. The table is the first import of that run only. Later imports of the same day are listed [below](#further-boards-built-off-tested-with-real-data); their counts differ because the feeds had moved on.

| Source | Fetched | Stored | Rejected | Requests | Time |
|---|---|---|---|---|---|
| Himalayas | 700 | 643 (57 were seen twice in the run) | 0 | 35 | 68 s |
| Remote OK | 100 | 100 | 0 | 1 | 3 s |
| jobs.ly | 53 | 53 | 0 | 1 | under 1 s |
| Platsbanken | 750 | 750 | 0 | 8 | 43 s |

- **Jobicy unchanged.** The identity, text, link, closing date and status of all Jobicy jobs gave the same fingerprint before the first import, after it, and after a second one. An earlier run with 1,509 Jobicy jobs gave the same result.
- No job was left without a listing, no ID appeared twice, and no raw provider answer was kept.
- Importing the same feeds again stored only jobs that were new: 561 of the 681 Himalayas returned, and none for jobs.ly, Platsbanken and Remote OK.
- No personal e-mail address or phone number was left in the text of the four sources.
- **Found by people:** in a sample of 25 jobs per source, searches by title, employer, country, city, employment type, seniority and function returned the job, with its credit and the source's own link. The one miss was a title that contains "-Contract", which search reads as "without contract".
- Few vacancies overlap: one pair was merged as certain.
- Of the first 643 Himalayas jobs, 600 are open worldwide and 20 name Nigeria. The rest of the country lists follows over later runs.

## A source that is off stays off
One gate, `ensure_runnable`, stands before every import: the schedule, a retry, "run now", the command line. A test drives all of them, and the tasks that reprocess stored jobs, for every source and checks that no request is sent (`test_a_source_that_is_off_stays_off_on_every_path`). There is no backfill command.

## Switching the sources on
Each step is a separate decision of the owner. The release itself starts nothing.

1. **Release** API and website first. The worker runs `main`, and the website must be able to show each credit before the jobs arrive.
2. **Check** `GET /v1/admin/sources/readiness`: `jobsly`, `himalayas` and `platsbanken` are `approved_disabled` with no other blocker, and `remoteok` is `awaiting_approval`, with the reason `approval_withheld`. They appear after the first worker run on the new code.
3. **Enable one source**, in the order of [SOURCE_RELEASE.md](SOURCE_RELEASE.md#switching-a-source-on), `himalayas` first. `remoteok` cannot be enabled: the switch refuses it, whatever the request states, until Remote OK's written permission is on file and a reviewed change approves it. Use `POST /v1/admin/sources/{source_key}/status` with `{"enabled": true}`.
   The sources [below](#further-boards-built-off-tested-with-real-data) follow the same steps, one at a time.
4. **Wait for the next scheduled run.** Do not start the worker by hand.
5. **Check** before the next one:
   - `/v1/admin/runs`: the run succeeded; counts are close to the table above; look at every rejection reason.
   - `/v1/admin/sources`: Jobicy still succeeds and its number of listings has not dropped.
   - `/admin/duplicates`: decide the pairs that wait.
   - On the website and in the Mini App: search for a new job by title and by employer, open it, check the credit, and follow Apply to the source's own page.
   - Jobicy's fingerprint (below) is the same as before.
   - `/v1/admin/health`: storage well below 900 MB.
6. **If anything is wrong,** switch that source off with `{"enabled": false, "reason": "..."}`. The others go on. Its jobs stay until they expire or go stale.

**Jobicy's fingerprint.** Read-only. It covers which job each Jobicy listing belongs to and where it links. Use the same time in both runs, before enabling a source and after its first import. The count must stay the same. A different `md5` means a listing moved to another job: check that `/admin/duplicates` explains it.
```sql
SELECT count(*), md5(string_agg(js.external_job_id || js.job_id || js.original_url, '|' ORDER BY js.external_job_id))
FROM job_sources js JOIN sources s ON s.id = js.source_id
WHERE s.source_key = 'jobicy' AND js.first_seen_at < '2026-12-24T00:00:00Z'; -- the time the source was enabled
```

**Alerts.** The first import brings many jobs at once. Leave notification delivery off until it has settled: alerts consider only jobs found in the last 24 hours.

**Undoing the release.** There is no migration. Switch the four sources off first, then return to the previous commit; the older code treats their stored jobs like any others.

## Jobicy: addresses already stored
Audit of production on 24 December, read-only, 1,842 Jobicy jobs, all open.

| | Jobs | Different addresses |
|---|---|---|
| Any e-mail address in the text | 332 | 121 |
| Shared mailboxes (accommodations, careers, recruiting, privacy, security ...): kept | 247 or more | 99 |
| Others, treated as personal: removed | 85 | 22 |

- About half of all addresses are how an applicant with a disability asks for help, and an eighth warn about fake recruiters. That is why shared mailboxes stay.
- **No address is the only way to apply.** All 332 jobs link to their page on Jobicy.
- They are in `jobs.description`, in the search index built from it (`jobs.search_vector`) and, for one job, in `jobs.required_qualifications`. No other table holds any. `field_provenance` contains `rules@taxonomy-...`, SCREED's own label, not an address.

**New imports** are cleaned before anything is stored, for every source (`ingestion/contacts.py`).

**Jobs already stored:**
- **Most clean themselves.** Jobicy lists a job for seven days. At the first import after the release is merged, about 6 in 10 of the 85 are still listed, and their text is replaced by the cleaned one. This changes production records without any manual step: same job, same link, same credit. No alert is sent, because a change of wording alone never sends one.
- **The rest stop being shown** when they close, at the latest on 23 January 2027.
- **Optional clean-up of the rest, now:** [OPERATIONS.md](OPERATIONS.md#remove-personal-addresses-from-stored-jobs). It is reversible, checks itself with checksums, touches only the text of Jobicy jobs, and has not been run. At 20:55 UTC on 24 December, 387 of 1,918 jobs were no longer in the feed; 3 of those hold an American phone number, which the clean-up removes too. It needs the owner's approval.

## Known limits
- None of these sources covers local jobs in Nigeria or elsewhere in sub-Saharan Africa. That needs permission from a publisher or employer.
- Platsbanken adverts are mostly in Swedish and are not confirmed as remote.
- **Contacts in adverts:** a person's name can remain in the text, and so can the number of a line for accommodation requests, which is kept on purpose. Jobicy jobs stored before this release: see below.
- **Himalayas jobs are not in search** unless another board gives their publication date or evidence was recorded for that vacancy: the source states only when a job was last updated ([D-165](DECISIONS.md)).
- Jobicy now recommends a newer API address and describes the one SCREED uses as legacy. It still works; moving is separate work.

## Further boards: built, off, tested with real data
On 24 December 2026 the import code read these boards into a local test database. This is not production evidence. There were two imports. **Counts belong to one of them and must not be mixed:** "fetched" is what the source returned, "stored" is how many different jobs that made.

### Import 1: 15:42 to 15:51 UTC, into an empty database
The database is kept, and the counts were read from it again. "Permission" is about the right to show the jobs, not about whether the feed works: see [SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md).

| Source | Fetched | Stored | Permission |
|---|---|---|---|
| `jobicy` | 1,531 | 1,531 | Allowed; already in production |
| `nycjobs` | 1,479 | 1,472 | Allowed |
| `platsbanken` | 750 | 750 | Allowed |
| `himalayas` | 700 | 643 | Allowed |
| `teachingvacancies` | 500 | 500 | Allowed |
| `remotefirstjobs` | 400 | 329 | Allowed |
| `realworkfromanywhere` | 140 | 140 | Allowed |
| `remoteok` | 100 | 100 | **Withheld** until Remote OK agrees in writing |
| `jobsly` | 53 | 53 | Allowed |
| `pythonorg` | 20 | 20 | Allowed, but **not approved**: see below |
| `devitjobs-de`, `-us`, `-uk`, `-ch` | 2,084, 1,449, 1,139, 198 | all | Open |
| `vuejobs` | 891 | 891 | Open |
| `getonboard` | 707 | 707 | Open |
| `mycareersfuture` | 500 | 498 | Open |
| `nhsjobs` | 300 | 299 | Open |
| `hotnigerianjobs` | 283 | 246 (37 announcements refused) | Open |
| `myjobmag-ng`, `-ke`, `-gh`, `-za` | 100 each | all | Open |
| `workingnomads` | 37 | 37 | Open |
| `jobweb-gh`, `jobweb-ke` | 30, 30 | 30, 27 | Open |
| `ugandanjobline`, `vacancymail` | 30, 30 | 29, 30 | Open |
| `euraxess`, `naturecareers`, `sciencecareers` | 20 each | all | Open |
| `golangprojects`, `wordpressjobs` | 15, 8 | all | Open. Golangprojects gives no publication dates, so its jobs are not in search (D-165) |

Where fewer were stored than fetched, the source returned the same job more than once, except for the refused ones: 37 of `hotnigerianjobs` and 3 of `jobweb-ke`. `devitjobs-de`, `-us`, `-uk` and `vuejobs` failed at 15:42 and were read at 15:50.

- `web3career` and `usajobs` need a free key and have never been read for real.
- Together that is 13,685 listings in 125 MB, one for each job.
- For 198 jobs, up to six from each of 33 sources, the page showed the credit and the original link. A search by title, or title and employer, found all of them: 196 on the first 50 results, two with common titles on later pages.

### Import 2: about 17:25 UTC, into a copy of that database, with corrected rules for pay and phone numbers
It added 615 jobs and changed 79 in place. No listing was lost, moved to another job, doubled or given another link. The copy was deleted afterwards; the counts are from its log.

| Source | Fetched | New | Changed | Same |
|---|---|---|---|---|
| `himalayas` | 681 | 564 | 0 | 117 |
| `mycareersfuture` | 500 | 45 | 13 | 442 |
| `remotefirstjobs` | 385 | 5 | 0 | 380 |
| `teachingvacancies` | 500 | 1 | 2 | 497 |
| `realworkfromanywhere` | 140 | 0 | 30 | 110 |
| `ugandanjobline` | 30 | 0 | 29 | 1 |
| `nycjobs` | 1,479 (6 of them repeated) | 0 | 5 | 1,468 |
| `platsbanken` | 750 | 0 | 0 | 750 |

The other sources that were read again brought nothing new.

### What this means for each source
- `teachingvacancies` had 8,328 open jobs and SCREED reads the newest 500 every 12 hours, so its coverage grows over days. Such a job stays in the search until its stated end, and for 30 days from its publication at most (D-165).
- **`pythonorg`** was not approved in this release, because 3 of the 20 jobs in its feed led to missing pages and it gives no dates. Since D-157 its connector reads the job pages, and it is approved.
- **`teachingvacancies` says whether another page follows.** If it ever stops saying so, the jobs it sent are kept, the run ends as `partial` with `incomplete_feed`, and no job is closed.
- Jobs without a category are common outside technology (76 to 92% of `nycjobs`, `teachingvacancies`, `platsbanken`, `nhsjobs`): SCREED has no category for health or teaching yet. Search finds them; the category filter does not.
- Some feeds give no job text; SCREED then shows none and links to the original.

## Next batch
An owner's decision for each open permission, then one source at a time as above. The full list, with what each one waits for, is in [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md).

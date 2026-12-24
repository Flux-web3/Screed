# Global job discovery

How SCREED goes from one source to several. Terms, limits and data notes for each source are in [SOURCES.md](SOURCES.md).

**Implemented, released and live are three different things.** A source is live only after a scheduled production run has imported and stored real jobs that people can find in SCREED.

## Status (24 December 2026)
| Source | Covers | Code | In production | Permission |
|---|---|---|---|---|
| Jobicy | Remote, mostly US | Released | **Live** since 23 December | Allowed; credit and link |
| Himalayas | Remote, open worldwide or to Nigeria, Ghana, Kenya, South Africa | This release, off | Never run | Allowed; credit, their Apply link, no passing on |
| Remote OK | Remote, mostly US | This release, off | Never run | **Open.** The API notice asks for a followed link and a mention; it does not say whether a commercial service may store and show the jobs |
| jobs.ly | Libya | This release, off | Never run | Allowed; credit and link |
| Platsbanken | Sweden | This release, off | Never run | Open data (CC0), confirmed |

## What a test import showed
On 24 December the scheduled worker's own code imported all four from the real providers into a local test database that already held 1,509 real Jobicy jobs. This is not production evidence.

| Source | Fetched | Stored | Rejected | Requests | Time |
|---|---|---|---|---|---|
| Himalayas | 700 | 643 (57 were seen twice in the run) | 0 | 35 | 68 s |
| Remote OK | 100 | 100 | 0 | 1 | 2 s |
| jobs.ly | 53 | 53 | 0 | 1 | under 1 s |
| Platsbanken | 750 | 750 | 0 | 8 | 43 s |

- **Jobicy unchanged.** The identity, text, link, closing date and status of all Jobicy jobs gave the same fingerprint before the first import, after it, and after a second one (repeated with 1,520 jobs on the final code).
- No job was left without a listing, no ID appeared twice, and no raw provider answer was kept.
- Importing the same feeds again stored only jobs that were new: none for jobs.ly, Platsbanken and Remote OK.
- No personal e-mail address or phone number was left in the text of the four sources.
- **Found by people:** in a sample of 25 jobs per source, searches by title, employer, country, city, employment type, seniority and function returned the job, with its credit and the source's own link. The one miss was a title that contains "-Contract", which search reads as "without contract".
- Few vacancies overlap: one pair was merged as certain.
- Of the first 643 Himalayas jobs, 600 are open worldwide and 20 name Nigeria. The rest of the country lists follows over later runs.

## A source that is off stays off
One gate, `ensure_runnable`, stands before every import: the schedule, a retry, "run now", the command line. A test drives all of them, and the tasks that reprocess stored jobs, for every source and checks that no request is sent (`test_a_source_that_is_off_stays_off_on_every_path`). There is no backfill command.

## Switching the sources on
Each step is a separate decision of the owner. The release itself starts nothing.

1. **Release** API and website first. The worker runs `main`, and the website must be able to show each credit before the jobs arrive.
2. **Check** `GET /v1/admin/sources/readiness`: `jobsly`, `himalayas` and `platsbanken` are `approved_disabled` with no other blocker, and `remoteok` is `permission_open`. They appear after the first worker run on the new code.
3. **Enable one source**, in this order: `jobsly` (53 jobs, a complete feed), `himalayas`, `platsbanken`. Then `remoteok`, if the owner decides to run it before Remote OK has answered: it needs `"acknowledge_open_permission": true` as well, and every operator view keeps showing the open question. Use `POST /v1/admin/sources/{source_key}/status` with `{"enabled": true}`.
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
- **Optional clean-up of the rest, now:** [OPERATIONS.md](OPERATIONS.md#remove-personal-addresses-from-stored-jobs). It is reversible, touches only the text of Jobicy jobs, and has not been run. It needs the owner's approval.

## Known limits
- None of these sources covers local jobs in Nigeria or elsewhere in sub-Saharan Africa. That needs permission from a publisher or employer.
- Platsbanken adverts are mostly in Swedish and are not confirmed as remote.
- **Contacts in adverts:** a person's name can remain in the text, and so can the number of a line for accommodation requests, which is kept on purpose. Jobicy jobs stored before this release: see below.
- An employer can withdraw a Himalayas job early. SCREED then shows it until its stated expiry, at most 35 days after the source last returned it.
- Jobicy now recommends a newer API address and describes the one SCREED uses as legacy. It still works; moving is separate work.

## Further boards: built, off, tested with real data
On 24 December 2026 the import code read these boards into a local test database. This is not production evidence. "Permission" is about the right to show the jobs, not about whether the feed works: see [SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md).

| Source | Fetched | Stored | Permission |
|---|---|---|---|
| `nycjobs` | 1,479 | 1,472 | Allowed |
| `teachingvacancies` | 500 | 500 | Allowed |
| `remotefirstjobs` | 400 | 329 | Allowed |
| `realworkfromanywhere` | 140 | 140 | Allowed |
| `pythonorg` | 20 | 20 | Allowed; hold back, see below |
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
| `golangprojects`, `wordpressjobs` | 15, 8 | all | Open |

- `web3career` and `usajobs` need a free key and have never been read for real.
- With every source together the database held 13,685 jobs in 125 MB, one listing for each job. After a repeat import no earlier listing was lost, moved to another job or given another link.
- For 198 jobs, up to six from each of 33 sources, the page showed the credit and the original link. A search by title, or title and employer, found all of them: 196 on the first 50 results, two with common titles on later pages.
- A second import with corrected rules changed 79 stored jobs in place and added 615 new ones; none was lost, moved or doubled.
- `teachingvacancies` had 8,328 open jobs and SCREED reads the newest 500 every 12 hours, so its coverage grows over days. Such a job stays in the search until its stated end.
- **Hold `pythonorg` back:** 3 of the 20 jobs in its feed led to missing pages, and it gives no dates.
- Jobs without a category are common outside technology (76 to 92% of `nycjobs`, `teachingvacancies`, `platsbanken`, `nhsjobs`): SCREED has no category for health or teaching yet. Search finds them; the category filter does not.
- Some feeds give no job text; SCREED then shows none and links to the original.

## Next batch
An owner's decision for each open permission, then one source at a time as above. The full list, with what each one waits for, is in [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md).

# Global job discovery

How SCREED goes from one source to several. Terms, limits and data notes for each source are in [SOURCES.md](SOURCES.md).

**Implemented, released and live are three different things.** A source is live only after a scheduled production run has imported and stored real jobs that people can find in SCREED.

## Status (24 December 2026)
| Source | Covers | Code | In production | Permission |
|---|---|---|---|---|
| Jobicy | Remote, mostly US | Released | **Live** since 23 December | Allowed; credit and link |
| Himalayas | Remote, open worldwide or to Nigeria, Ghana, Kenya, South Africa | This release, off | Never run | Allowed; credit, their Apply link, no passing on |
| Remote OK | Remote, mostly US | This release, off | Never run | Allowed; followed link and mention |
| jobs.ly | Libya | This release, off | Never run | Allowed; credit and link |
| Platsbanken | Sweden | This release, off | Never run | Open data (CC0) |

## What a test import showed
On 24 December the scheduled worker's own code imported all four from the real providers into a local test database that already held 1,509 real Jobicy jobs. This is not production evidence.

| Source | Fetched | Stored | Rejected | Requests | Time |
|---|---|---|---|---|---|
| Himalayas | 700 | 643 (57 were seen twice in the run) | 0 | 35 | 68 s |
| Remote OK | 100 | 100 | 0 | 1 | 2 s |
| jobs.ly | 53 | 53 | 0 | 1 | under 1 s |
| Platsbanken | 750 | 750 | 0 | 8 | 43 s |

- No Jobicy record was lost, moved or changed, no job was left without a listing, and no ID appeared twice.
- Importing the same feeds again stored only jobs that were new since the first time.
- Few vacancies overlap: one pair was merged as certain and one waited for an operator.
- Of the 643 Himalayas jobs, 600 are open worldwide and 20 name Nigeria. The rest of the country lists follows over later runs.

## Switching the sources on
Each step is a separate decision of the owner. The release itself starts nothing.

1. **Release** API and website first. The worker runs `main`, and the website must be able to show each credit before the jobs arrive.
2. **Check** `GET /v1/admin/sources/readiness`: the four are `approved_disabled` with no other blocker. They appear after the first worker run on the new code.
3. **Enable one source**, starting with the smallest: `jobsly`, `remoteok`, `himalayas`, then `platsbanken`. Use `POST /v1/admin/sources/{source_key}/status` with `{"enabled": true}`.
4. **Wait for the next scheduled run.** Do not start the worker by hand.
5. **Check** before the next one:
   - `/v1/admin/runs`: the run succeeded; counts are close to the table above; look at every rejection reason.
   - `/v1/admin/sources`: Jobicy still succeeds and its number of listings has not dropped.
   - `/admin/duplicates`: decide the pairs that wait.
   - On the website and in the Mini App: open a job, check the credit, and follow Apply to the source's own page.
   - `/v1/admin/health`: storage well below 900 MB.
6. **If anything is wrong,** switch that source off with `{"enabled": false, "reason": "..."}`. The others go on. Its jobs stay until they expire or go stale.

**Alerts.** The first import brings many jobs at once. Leave notification delivery off until it has settled: alerts consider only jobs found in the last 24 hours.

**Undoing the release.** There is no migration. Switch the four sources off first, then return to the previous commit; the older code treats their stored jobs like any others.

## Known limits
- None of these sources covers local jobs in Nigeria or elsewhere in sub-Saharan Africa. That needs permission from a publisher or employer.
- Platsbanken adverts are mostly in Swedish and are not confirmed as remote.
- An employer can withdraw a Himalayas job early. SCREED then shows it until its stated expiry, at most 35 days after the source last returned it.
- Jobicy now recommends a newer API address and describes the one SCREED uses as legacy. It still works; moving is separate work.

## Next batch
Research and new connectors start only after the four above are verified in production, as a separate release. We Work Remotely, employer systems and African boards are among the candidates; draft pull requests #35, #47 and #48 hold earlier work on them.

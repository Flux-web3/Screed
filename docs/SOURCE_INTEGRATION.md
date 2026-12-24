# Adding a job source

How a source goes from a name to running imports. The shared pipeline is described in [ARCHITECTURE.md](ARCHITECTURE.md) and [SOURCES.md](SOURCES.md); permission rules are in [SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md).

## Status of a source
[SOURCE_INVENTORY.md](SOURCE_INVENTORY.md) and the operator console (`/admin/catalogue`) use the same eight steps:

| | Status | Decided by |
|---|---|---|
| 1 | Discovered | Someone named it |
| 2 | Researched | Its pages were read |
| 3 | Public endpoint or feed verified | A real response was fetched and read |
| 4 | Access and permitted use assessed | Its terms were read and classified |
| 5 | Implementation complete | A connector exists |
| 6 | Tests passed | Its tests pass in CI |
| 7 | Enabled for automated ingestion | Read from the database |
| 8 | Verified in production | A successful run in the production database |

Steps 1–6 are recorded in `ingestion/source_catalogue.py`. Steps 7 and 8 are never written by hand.

## Steps
1. **Read the terms**, not only the API documentation. Record the finding, its link and the date in the catalogue, whatever the outcome.
2. **Fetch one real response** if that is allowed, and note its size, fields, dates, time zones and links.
3. **Write the connector** (`SourceConnector`). It only fetches and maps. Rate limits, retries, `Retry-After`, timeouts, the response-size cap, the host allowlist, run records, deduplication and storage are shared code; do not repeat them.
4. **Describe it** in a `ConnectorDescriptor` and `SourcePolicy`: credit, link rule, retention, request budget, time between runs, whether a run returns the full list.
5. **Add a readiness record** in `ingestion/readiness.py` and set the catalogue entry's `family` and `stage`. A test fails if either is missing.
6. **Test it** with small invented records in the provider's real format: mapping, pagination, bad input, links that leave the provider, missing facts, the request budget. CI never calls a provider.
7. **Approve it** in `ingestion/approvals.py`, only if the permission is held.
8. **Regenerate the inventory**: `cd apps/api && python -m screed_api.ingestion.source_catalogue > ../../docs/SOURCE_INVENTORY.md`.

## What a connector may not do
- Guess. A missing salary, country, date or work mode stays empty. "Remote" alone never means "worldwide": eligibility is *unspecified* until the source names a place or says anywhere.
- Change the application link the source requires, or drop its tracking parameters where the terms ask for them.
- Follow links from a listing, or open the employer's site.
- Keep contact persons' names, addresses or phone numbers from the feed's own contact fields. What someone wrote into the text is handled for you: the pipeline removes personal e-mail addresses and phone numbers before anything is stored (`ingestion/contacts.py`).
- Treat a missing job as closed unless the source returns its whole list. Set `close_when_unseen=False` for a feed of the newest jobs or a search.

## Adding an employer
No code is needed for an employer on Ashby, Breezy, Greenhouse, Lever, Personio, Pinpoint, Recruitee, SmartRecruiters or Teamtailor.

1. Get the employer's written agreement ([SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md)).
2. Find the board's name in its address: `examplecorp` in `examplecorp.pinpointhq.com`. If the careers site has its own domain (Breezy, Personio, Pinpoint, Teamtailor), also set `host`.
3. Add one `EmployerAuthorization`. After the release an operator switches the board on.

A board listed only in `INGESTION_*_BOARDS` or `INGESTION_LEVER_SITES` is shown to operators as awaiting approval and never runs. An employer on another system can only be added through a feed it creates for SCREED.

## How a source is switched on
A person does it, one source at a time (D-107): `POST /v1/admin/sources/{source_key}/status` with `{"enabled": true}`. Approval in code and a configured key only make that possible.

- **Merging or deploying never starts imports.** There is no setting that switches sources on by themselves.
- A source someone switched off stays off, through every restart and release.
- After a database restore every source is off until an operator enables it.

The order and the checks after each first run are in [GLOBAL_DISCOVERY.md](GLOBAL_DISCOVERY.md).

## One vacancy, several sources
Every source's listing is kept, with its own ID, link, credit, first-seen and last-seen time. Two listings become one job only under the rules in SOURCES.md ("Deduplication") and the duplicate review.

A job shows its text, credit and Apply link **from one source**: the one that supplied the text. All other sources are listed on the job page with their own credit and link. If the first source stops listing the job, the next source that still lists it takes over all three together.

## Limits
| Limit | Value |
|---|---|
| Response size | 10 MB (`INGESTION_HTTP_MAX_RESPONSE_BYTES`) |
| Requests and pages in a run | `INGESTION_MAX_REQUESTS_PER_RUN`, `INGESTION_MAX_PAGES_PER_RUN`, or the source's lower budget |
| Time between runs | Set by each source |
| Database size | No import starts at `INGESTION_STORAGE_STOP_MB` (900 MB of the free 1 GB) or above; the import task fails with `storage_limit` and the worker run turns red |
| Closing a job | Possibly stale once it is missing from a source's complete list, or not seen for 72 hours. Closed after 21 days, or when the closing date the source gave has passed. A source that returns only part of its jobs never closes one for its absence |

A stored job takes about 18–22 KB. Saved jobs and applications are never removed because a source dropped a job.

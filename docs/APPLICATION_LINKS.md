# Opened application links

When a signed-in user follows "Apply" to an employer's or source's site, SCREED remembers it for 72 hours, so they can find the job again and finish. Decision: D-109.

**State:** the API, storage, expiry, cleanup and recording are built and tested. The page is not: it waits for the design handoff.

## Behaviour

| Situation | What happens |
| --- | --- |
| Signed in, on the website or in the Mini App | Following "Apply" on a job page records it. In the Mini App this includes Telegram's own bottom button. The link opens at once, also when recording fails. |
| Signed out | The link works. Nothing is stored. |
| Same link again | Still one entry. It moves to the top and its 72 hours start again. Within a minute nothing is written. |
| Several devices, website and Telegram | One list per account. |
| 72 hours pass | The entry disappears from the list at that moment. The daily worker cleanup then deletes it. |
| Job closes or leaves its source | The entry stays until it expires, with the job's status and without its link. |
| Job is merged into another | The entry follows the job that stays. |
| Job is deleted | Its entry goes too. |
| Account is exported or deleted | The entries are in the export and are deleted with the account. |

Opening a link **never** creates or changes an application. SCREED cannot see whether the user applied; only the user can say so.

Not recorded: "Apply" links in Telegram **chat messages**, which Telegram opens without telling SCREED; the "Sources" links on a job page; and "open in new tab" from the browser's context menu.

## API

Session required. The shapes are in `apps/web/openapi.json`.

- `PUT /v1/me/application-links/{job_id}`: records an opening. SCREED looks up the address itself; a client cannot supply one.
- `GET /v1/me/application-links?limit=&cursor=`: newest first. Each item has `job`, `opened_at`, `expires_at` and `apply_url` (null when the job is closed or its listing is gone). The page also has `retention_hours`.
- `GET /v1/me/applications/by-job` says which of these jobs the user already tracks, as on "Saved jobs".

## What it costs

One table, `application_link_visits`: two ids and two times per row, one row per user and job. The primary key serves the user's list; one more index serves expiry. No new scheduler or service: the daily `maintenance:prune` task deletes expired rows, at most 1,000 per transaction and 20,000 per run. An "Apply" costs one small write.

`APPLICATION_LINK_RETENTION_HOURS` (default 72) is the only setting. A new value applies to links opened from then on.

## Requirements for the design handoff

### Screens

| Screen | Needed |
| --- | --- |
| New page in the workspace (website and Mini App) | The list, all states below, light and dark, 320px and up |
| `lib/account-nav.ts` | One new section. It draws the sidebar, section tabs, "More" page and command menu |
| Job page `/jobs/[id]` | Optional: say when the user last opened the link |
| Dashboard `/dashboard` | Optional: a way back to a recently opened job |

Existing parts to build from: `PageHead`, `JobCard` with its `actions`, `TrackApplicationButton`, `EmptyState`, `Pagination`, `When`.

### Each entry shows
1. The job: title, company, facts and status. The title opens it in SCREED.
2. When the link was opened, and when the entry expires.
3. A way to open the application link again (new tab; Telegram's browser in the Mini App). This starts the 72 hours again.
4. Whether the user tracks an application for it. If not, a deliberate action to say "I applied". If so, a link to that application.

### States

| State | Must say or do |
| --- | --- |
| Empty | What will appear here, for how long, and a way to jobs |
| Entry | Opened, not applied. The wording must not suggest an application was sent |
| Already tracked | The application's stage, linked |
| Expires soon | Readable without colour |
| Closed, or listing gone | The status, and no application link |
| Loading, failed | As in `DESIGN_SYSTEM.md` "States" |
| Opened again | The new times, announced to screen readers |

### Decisions that need approval
1. **Name.** "Recently viewed" suggests job pages the user looked at; "Application activity" suggests applications sent, and draft PR #38 already uses "activity" for application history. Suggested: "Opened links".
2. **Place.** Under Discover, beside "Saved jobs" (suggested), or under Applications, where it could be taken for the pipeline.
3. **Words for the "I applied" action.** "Saved jobs" says "Mark as applied", the job page says "Track application".
4. **Time format:** a date and time, or "expires in 2 days".
5. **Reminder of the difference:** once at the top of the page, or on each entry.
6. **Job page and dashboard:** whether to show it there at all.
7. **Removing an entry by hand.** Not requested, so not built. It would need one more endpoint.
8. **"Apply" in chat messages.** Recording these means sending people through a SCREED page first, which costs a step. Suggested: leave as is.

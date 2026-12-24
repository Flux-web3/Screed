# SCREED Product Requirements

## Product summary
SCREED is an automated job-discovery platform. It aggregates vacancies from public and authorized sources, standardizes and deduplicates them, and distributes relevant opportunities through a searchable website, Telegram bot and Telegram Mini App.

The Mini App is the same responsive web product opened inside Telegram, not a separate app with a separate backend.

## Goals
1. Give candidates one searchable catalogue across supported job sources.
2. Find new and changed vacancies on a recurring schedule.
3. Support meaningful filters and multiple saved searches.
4. Deliver timely Telegram notifications without duplicate spam.
5. Preserve employer/source attribution and original application links.
6. Build an extensible product that can add paid intelligence features later.

## MVP scope

### Job catalogue
- Search titles, keywords, employers and descriptions.
- Filter by geography, remote/hybrid/on-site, employment type, seniority, salary and date.
- Sort by newest and relevance; salary sort only where salary is disclosed.
- Paginated results and responsive job cards.
- Show source, original URL, published date when known, first-seen and last-verified timestamps.

### Job detail
- Title, company, description and requirements.
- Location, work mode, employment type, seniority and salary where available.
- Source attribution and direct employer application link. Where a source's terms require it, attribution links to the source (Adzuna, Jobicy) and the link goes to the page the source designates (Jobicy job page, Adzuna redirect).
- Save and share actions.
- Distinguish source publication date from SCREED discovery/verification timestamps.

### User workspace
- User profile and job preferences.
- Multiple saved searches with enable/pause controls.
- Included and excluded keywords.
- Location, work mode, employment type, seniority and salary preferences.
- Saved jobs.
- Private application tracker with stages from interested to offer, repeat attempts, archive, interviews, follow-ups, reminders, preparation and documents. What exists and what is next: `docs/CAREER_MANAGEMENT.md`.

Implemented so far (Batch 3, API only, no UI): email + password accounts with sessions, password reset and email verification (delivery provider not yet chosen), profile, up to five named preference profiles (titles, functions, industries, excluded keywords, countries/cities, work arrangement, relocation, employment types, seniority, required/preferred/excluded skills, salary in one currency), stored notification settings (not yet delivered), saved jobs, and explainable recommendations with match categories (strong, partial, weak, insufficient information, ineligible), self-service data export and account deletion. Saved searches as alert rules arrive with notifications.

Batch 5 adds the website for all of the above: public search and job pages, sign-in and recovery flows, and the signed-in workspace. The workspace covers recommendations with explanations, preference profiles, saved jobs (including closed ones), alert settings with pause/resume and history, Telegram linking, profile, export and deletion. It is the same app in the Telegram Mini App. When no genuine jobs exist, search shows an explanatory empty state instead of filler.

### Telegram
- Bot onboarding and account linking. *(Batch 4: implemented; tested against a mocked Bot API only.)*
- Mini App launch and deep links. *(Batch 5: implemented: `/miniapp` signs in linked accounts and routes by start parameter (`job_<id>`, `dashboard`, `jobs`, `saved`, `alerts`, `preferences`, `telegram`); not yet opened in a real Telegram client.)*
- Individual alerts and daily/weekly digests. *(Batch 4.)*
- User-controlled notification frequency, minimum score, quiet hours, time zone, pause/resume — from the API and from the bot. *(Batch 4.)*
- Delivery logging and retries; notification history with read state. *(Batch 4.)*

Alerts are opt-in (D-089), and so, separately, are application reminders (D-097): connecting the bot does not start them; the user turns them on in the bot or on the Alerts page. Only jobs found after that, and within the last 24 hours, are sent, never the backlog. A job is alerted only if it is genuine (never synthetic), open, not past its closing date, recently listed, has an apply link, and its current match is strong or partial with a score at or above the user's minimum. Each job is alerted once per listing period; a job that closes and reopens can be alerted once more. A **material** change to a job the user was already alerted about (salary, location, work arrangement, employment type, closing date, skills or qualifications) sends one update alert listing what changed, after the match is recalculated, at most once per 24 hours per job, with changes in between combined; wording or formatting edits never do. Defaults: alerts off; immediate delivery; minimum match score 50; no daily limit (D-074); the user's time zone (UTC if unset); daily digest at 09:00 local, weekly on Monday; no quiet hours. All users have the same capabilities; there are no plans or tiers.

## Core journey
1. Discover SCREED through the web or Telegram.
2. Register/link an account.
3. Configure job titles, keywords, locations, work mode and other preferences.
4. Search the existing catalogue and save searches.
5. Receive matching job alerts or browse new listings.
6. Open the employer's original application destination and optionally track progress.

## MVP non-goals
- Automatic job applications.
- Employer ATS/recruitment management.
- Circumventing logins, CAPTCHAs, paywalls or anti-bot restrictions.
- Claiming all online vacancies are indexed.
- Presenting salary, posting date or job availability that a source has not evidenced.

## Open product decisions
- Launch geography: Nigeria-first, global remote, international relocation/on-site, or staged coverage.
- Initial approved source list and rights. Batch 6 evidence (`docs/SOURCES.md`): no implemented source is shown to cover Nigeria at useful volume. Owner questions:
  - Which employers (Greenhouse/Lever boards) should SCREED ask for permission, and in which markets?
  - Approve Jobicy (remote roles, free, attribution + Jobicy apply links) as the first live source?
  - Pursue an Adzuna licence (paid; country coverage for Africa unverified)?
  - Contact Nigerian job boards (e.g. MyJobMag, Jobberman) for a partner feed?
  - Is SCREED willing to launch remote-first while local Nigerian coverage depends on partnerships?
- Authentication model: built-in email accounts are implemented and Telegram identities can be linked once verification exists; whether to adopt an external provider for launch is open (D-021).
- Salary currencies and pay-period normalization.
- Whether application tracking is part of the first public MVP.
- Monetization and feature entitlements; no pricing is approved.
- Transactional email provider (Batch 7). Until one is chosen, SCREED states plainly that email verification and reset by email are unavailable, and never claims that an email was sent.
- Privacy notice and terms (Batch 7). Factual drafts are published at `/privacy` and `/terms`. The controller identity, legal bases, governing law and retention commitments await owner/legal decisions.
- Worker hosting for launch: paid Render worker vs a free scheduled alternative (`docs/DEPLOYMENT.md`).

## Launch readiness
See `docs/LAUNCH_READINESS.md`. Every launch item is classified as implemented and verified, prepared, awaiting an owner decision, or blocked externally. Nothing is deployed or production verified.

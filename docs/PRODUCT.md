# SCREED Product Requirements

## Product summary
SCREED is an automated job-discovery and career-management platform, Telegram first. It aggregates vacancies from public and authorized sources, standardizes and deduplicates them, and distributes relevant opportunities through a searchable website, Telegram bot and Telegram Mini App.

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
- Offer a job for 30 days from its original publication date. An older one needs evidence from the employer (D-165).
- Search titles, keywords, employers and descriptions.
- Filter by geography, remote/hybrid/on-site, employment type, seniority, salary and date.
- Sort by date posted (jobs whose advert states no date come last) and relevance; salary sort only where salary is disclosed.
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
- Viewed, hidden and "not interested", each separate and each reversible (D-164, D-178).
- Applications: from "to apply" to the offer or its end, with interviews, follow-ups, contacts, offers, a calendar and an archive (D-169, D-179). The user records them; SCREED never applies and never claims that somebody did.
- Resumes and cover letters from the user's own facts, and interview preparation.
- The same workspace on the website and in the Telegram Mini App, in seven parts: Dashboard, Discover, Applications, Interview prep, Documents, Profile and Settings.

What of this is released is in [COMPLETION.md](COMPLETION.md).

### Telegram
- Bot onboarding and account linking.
- Mini App launch and deep links. `/miniapp` signs in with Telegram's signed data and routes by start parameter (`job_<id>`, `dashboard`, `jobs`, `saved`, `alerts`, `preferences`, `telegram`).
- Individual alerts and daily/weekly digests.
- User-controlled notification frequency, minimum score, quiet hours, time zone, pause/resume — from the API and from the bot.
- Delivery logging and retries; notification history with read state.

Alerts are built and tested, and switched off in production until the owner turns them on. They are opt-in (D-089): connecting the bot does not start them; the user turns them on in the bot or on the Alerts page. Only jobs found after that, and within the last 24 hours, are sent, never the backlog. A job is alerted only if it is genuine (never synthetic), open, not past its closing date, recently listed, has an apply link, and its current match is strong or partial with a score at or above the user's minimum. Each job is alerted once per listing period; a job that closes and reopens can be alerted once more. A **material** change to a job the user was already alerted about (salary, location, work arrangement, employment type, closing date, skills or qualifications) sends one update alert listing what changed, after the match is recalculated, at most once per 24 hours per job, with changes in between combined; wording or formatting edits never do. Defaults: alerts off; immediate delivery; minimum match score 50; no daily limit (D-074); the user's time zone (UTC if unset); daily digest at 09:00 local, weekly on Monday; no quiet hours. All users have the same capabilities; there are no plans or tiers.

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

## Decisions since the first version
- Nigerian jobs first, then international jobs open to Nigerians.
- Telegram is the account, and registration is public (TELEGRAM_FIRST.md, D-171).
- Sources are approved one by one: SOURCES.md and SOURCE_PERMISSIONS.md.
- Hosting on Vercel and Neon; imports on GitHub Actions (D-066).

Open decisions are listed in [COMPLETION.md](COMPLETION.md). The controller identity, legal bases, governing law and retention commitments of the privacy notice and the terms, and pricing, still await the owner.

## Requirements in Notion
The approved intent in full: [Product & Technical Blueprint](https://app.notion.com/p/43a1ae148ede81d5a422e1a80ddc7ee5), [Engineering Architecture](https://app.notion.com/p/43a1ae148ede81be82d8f44632f7279b), [Career Management PRD](https://app.notion.com/p/43f1ae148ede813dbf94d6f6fde406da) (private to the owner). They say what is wanted, not what is built.

## Status
SCREED is in production. See [COMPLETION.md](COMPLETION.md) for what is verified and what is left.

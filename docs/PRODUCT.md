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
- Source attribution and direct employer application link.
- Save and share actions.
- Distinguish source publication date from SCREED discovery/verification timestamps.

### User workspace
- User profile and job preferences.
- Multiple saved searches with enable/pause controls.
- Included and excluded keywords.
- Location, work mode, employment type, seniority and salary preferences.
- Saved jobs.
- Basic user-managed application tracker is planned; final release placement remains open.

Implemented so far (Batch 3, API only, no UI): email + password accounts with sessions, password reset and email verification (delivery provider not yet chosen), profile, up to five named preference profiles (titles, functions, industries, excluded keywords, countries/cities, work arrangement, relocation, employment types, seniority, required/preferred/excluded skills, salary in one currency), stored notification settings (not yet delivered), saved jobs, and explainable recommendations with match categories (strong, partial, weak, insufficient information, ineligible), self-service data export and account deletion. Saved searches as alert rules arrive with notifications.

### Telegram
- Bot onboarding and account linking.
- Mini App launch and deep links.
- Individual alerts and daily/weekly digests.
- User-controlled notification frequency, quiet hours, pause/resume.
- Delivery logging and retries.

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
- Initial approved source list and rights.
- Authentication model: built-in email accounts are implemented and Telegram identities can be linked once verification exists; whether to adopt an external provider for launch is open (D-021).
- Notification frequency and caps defaults (stored per profile; no defaults chosen).
- Salary currencies and pay-period normalization.
- Whether application tracking is part of the first public MVP.
- Monetization and feature entitlements; no pricing is approved.

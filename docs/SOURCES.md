# SCREED Job Source Integration Policy

## Strategy
Use modular connectors. Each connector owns retrieval from one source and maps the result into SCREED's canonical job format.

## Candidate source types
- Employer ATS job boards (for example, Greenhouse Job Board API and Lever Postings API).
- Approved aggregator APIs (for example, Adzuna, subject to country coverage and commercial/display terms).
- Remote-focused job boards that expose an authorized API or feed.
- Company career pages where crawling is permitted.
- Public-sector job portals with official feeds or permitted access.

These are candidates, not confirmed launch integrations. Verify access, coverage, attribution, retention and commercial use before implementation.

## Rules
- Prefer official APIs, feeds and partner agreements.
- Do not bypass authentication, paywalls, CAPTCHAs, rate limits, access controls or anti-bot protections.
- Respect terms of service, robots directives, source rate limits and attribution.
- Preserve original application URLs and source identity.
- Do not infer publication date, salary or vacancy state without source evidence.
- Provide per-source enable/disable controls.
- Track fetch status, response errors, counts and last successful run.

## Connector contract
Each connector needs a stable source key, bounded paginated fetch, source-neutral normalization, URL and field validation, rate-limit/retry policy, attribution/retention policy and a low-impact health check.

## Canonical candidate fields
Source key, external source job ID, title, employer, permitted description, location, work arrangement, employment type, seniority, explicitly supplied salary fields, publication time when supplied, original URL and observation time.

## Deduplication
Prefer stable source IDs and canonical URLs. Use normalized title/company/location and content fingerprints as secondary evidence. Similar titles alone are not enough to merge jobs. Retain source provenance for every canonical job.

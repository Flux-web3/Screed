# Source inventory

<!-- Generated from apps/api/src/screed_api/ingestion/source_catalogue.py. Do not edit:
     python -m screed_api.ingestion.source_catalogue > ../../docs/SOURCE_INVENTORY.md -->

Every job source SCREED has looked at: 95 in all. It records what each publisher's own pages say and how far the work has come. The operator console shows the same list with live figures (`GET /v1/admin/sources/catalogue`).

Rules behind the permission column: [SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md). How connectors work: [SOURCE_INTEGRATION.md](SOURCE_INTEGRATION.md).

Adding a vacancy by link, text, screenshot or file is built in draft pull request #38 and is not in production yet.

| Status | Sources |
|---|---|
| 1. Discovered | 7 |
| 2. Researched | 24 |
| 3. Public endpoint or feed verified | 7 |
| 4. Access and permitted use assessed | 40 |
| 5. Implementation complete | 0 |
| 6. Tests passed | 16 |
| 7. Enabled for automated ingestion | 0 |
| 8. Verified in production | 1 |

Status 7 is set by a deployment, not by this document. A source marked **Approved** below is switched on by the first production worker run after its change is deployed.

## Web3, crypto and AI

### [web3.career](https://web3.career)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; not yet in production |
| Permission | Permitted; needs a free key |
| Finding | The API documentation lets sites show the jobs if they link with the given apply_url, unchanged and followed. |
| Coverage | Web3 jobs worldwide |
| Access | JSON API with a personal token |
| Cost | Free |
| Authentication | Free token from web3.career/web3-jobs-api |
| Attribution | Followed link; never nofollow |
| Application link | The API's apply_url, unmodified |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://docs.bondex.app/api-reference) |

### [Cryptocurrency Jobs](https://cryptocurrencyjobs.co)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | No commercial use, bulk republishing or scraping. |
| Coverage | Crypto jobs worldwide |
| Access | Website |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://cryptocurrencyjobs.co/terms/) |

### [CryptoJobsList](https://cryptojobslist.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | The RSS feed is marked all rights reserved and API access is by application. crypto.jobs now redirects here. |
| Coverage | Crypto jobs worldwide |
| Access | RSS; API by application |
| Cost | Free |
| Authentication | API access is granted on application |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://cryptojobslist.com/api-access) |

### [Moledao](https://moledao.io)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Terms forbid display, distribution or reproduction without prior written consent. |
| Coverage | Web3 jobs, mostly Asia |
| Access | Website only; no feed or API found |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://moledao.io/terms) |

### [Remote3](https://www.remote3.co)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Personal, non-commercial use only; no republishing and no competing site. |
| Coverage | Remote Web3 jobs |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.remote3.co/terms) |

### [LaborX](https://laborx.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page returned an error, and no feed was found. |
| Coverage | Crypto-paid freelance and full-time work |
| Access | Website |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Blockchain Works](https://blockchain.works-hub.com)

| | |
|---|---|
| Status | 1. Discovered |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | No feed or API terms were found. |
| Coverage | Blockchain developer jobs |
| Access | Website |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

## Global and remote boards

### [Adzuna](https://www.adzuna.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Needs a paid licence |
| Finding | Matches, alerts and vacancy counts need a licence agreement. |
| Coverage | Country by country; the list could not be verified |
| Access | JSON API with a key |
| Cost | Licence for SCREED's use |
| Authentication | App ID and key |
| Attribution | 'Adzuna' label on every advert |
| Application link | Adzuna's redirect link |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-23, [source](https://developer.adzuna.com/docs/terms_of_service) |

### [Himalayas](https://himalayas.app)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; not yet in production |
| Permission | Permitted |
| Finding | Job boards may show the jobs without asking. They must not be passed on to other boards or Google Jobs. |
| Coverage | Remote jobs worldwide; SCREED reads worldwide jobs and jobs open to Nigeria, Ghana, Kenya and South Africa |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Name Himalayas with a visible link |
| Application link | The API's applicationLink |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://himalayas.app/terms) |

### [Jobicy](https://jobicy.com)

| | |
|---|---|
| Status | 8. Verified in production |
| Enabled | Enabled in production |
| Permission | Permitted |
| Finding | Free for commercial job boards. The paid option only adds direct employer links, which SCREED does not use. |
| Coverage | Remote jobs worldwide, mostly United States |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Credit Jobicy with a link |
| Application link | The original job page on Jobicy |
| Retention and reuse limits | No limit; keep listings in sync |
| Last successful run | 2026-12-24 01:43 UTC |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://jobicy.com/jobs-rss-feed) |

### [Real Work From Anywhere](https://www.realworkfromanywhere.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; not yet in production |
| Permission | Permitted |
| Finding | 'Can I show the jobs on my own site or app? Yes, you don't need to ask first.' |
| Coverage | Jobs open to people anywhere in the world |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Link each job to its page there; do not claim a partnership |
| Application link | The feed's link, unchanged |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.realworkfromanywhere.com/rss-feeds) |

### [Remote First Jobs](https://remotefirstjobs.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; not yet in production |
| Permission | Permitted |
| Finding | The API rules are written permission to show the jobs on a job board. No onward feeds and no Google Jobs markup. |
| Coverage | Remote jobs worldwide, including African countries |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Name Remote First Jobs as the source |
| Application link | The job's page on Remote First Jobs |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://remotefirstjobs.com/jobs-api) |

### [Remote OK](https://remoteok.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; not yet in production |
| Permission | Permitted |
| Finding | The API's own notice asks for a followed link and a mention. The feed holds about 100 jobs. |
| Coverage | Remote jobs, mostly United States |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Followed link and a mention; never the logo |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://remoteok.com/api) |

### [We Work Remotely](https://weworkremotely.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Its two pages disagree: the feed page lets anyone use the feed with credit, the API terms forbid copying or storing its data. |
| Coverage | Remote jobs worldwide |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Links must credit We Work Remotely |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://weworkremotely.com/remote-job-rss-feed) |

### [4 day week](https://4dayweek.io)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | The API licence forbids filling a competing job board. |
| Coverage | Reduced-hours jobs |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://4dayweek.io/terms) |

### [Arbeitnow](https://www.arbeitnow.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Needs a paid licence |
| Finding | Personal use only; commercial use is for a monthly fee. |
| Coverage | Germany and Europe |
| Access | JSON API |
| Cost | Monthly fee for commercial use |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.arbeitnow.com/terms) |

### [Authentic Jobs](https://authenticjobs.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Terms do not mention use of the feed. |
| Coverage | Design and web jobs |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://authenticjobs.com/terms/) |

### [Careerjet](https://www.careerjet.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Publishers may not build a job database or index, and need a fixed IP address. |
| Coverage | Many countries |
| Access | Publisher search API |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-23 |

### [Dice](https://www.dice.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid automated retrieval and indexing. |
| Coverage | United States technology jobs |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.dice.com/about/terms-and-conditions) |

### [Indeed](https://www.indeed.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Personal, non-commercial use only; no job search API. |
| Coverage | Global |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.indeed.com/legal) |

### [Jobspresso](https://jobspresso.co)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Non-commercial use only; no public display. |
| Coverage | Remote jobs |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://jobspresso.co/terms-and-conditions/) |

### [Jora](https://jora.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Personal, non-commercial use only; no republishing. |
| Coverage | Australia and others |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://au.jora.com/cms/terms-of-service) |

### [Landing.Jobs](https://landing.jobs)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid copying and republishing. |
| Coverage | Technology jobs in Europe |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://landing.jobs/tos) |

### [Monster](https://www.monster.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid robots and data extraction. |
| Coverage | Mostly United States |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.monster.com/inside/terms-of-use) |

### [NoDesk](https://nodesk.co)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid republishing its information in bulk. |
| Coverage | Remote jobs |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://nodesk.co/legal/terms/) |

### [Python Job Board](https://www.python.org/jobs/)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | The legal page does not mention reuse of job posts. |
| Coverage | Python jobs |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.python.org/about/legal/) |

### [Reed](https://www.reed.co.uk)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | The published terms do not cover showing API results on another job board. |
| Coverage | United Kingdom |
| Access | JSON API with a key |
| Cost | Free |
| Authentication | Free API key |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.reed.co.uk/policies) |

### [Remotive](https://remotive.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Jobs may not sit behind sign-up or be passed to third parties, which SCREED's matching and alerts would do. |
| Coverage | Remote jobs |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Credit and link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://remotive.com/remote-jobs/api) |

### [Welcome to the Jungle](https://www.welcometothejungle.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid copying or scraping any part. |
| Coverage | Europe and United States |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.welcometothejungle.com/en/pages/terms) |

### [Wellfound](https://wellfound.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid collecting content or competing use. |
| Coverage | Startups, global |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://wellfound.com/terms) |

### [DevITjobs UK and GermanTechJobs](https://devitjobs.uk)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page has no readable text without running its scripts. |
| Coverage | Technology jobs in the United Kingdom and Germany |
| Access | XML feeds (4.7 MB and 9.7 MB) |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Working Nomads](https://www.workingnomads.com)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The endpoint answers, but no terms page exists. |
| Coverage | Remote jobs |
| Access | JSON endpoint |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [CareerBuilder](https://www.careerbuilder.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page was not found. |
| Coverage | United States |
| Access | No public feed found |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [FlexJobs](https://www.flexjobs.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | Paid membership for candidates; the terms page did not load. |
| Coverage | Remote jobs, mostly United States |
| Access | No public feed found |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Glassdoor](https://www.glassdoor.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page refuses automated reading. |
| Coverage | Global |
| Access | No public feed found |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Jobrapido](https://www.jobrapido.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page was not found. |
| Coverage | 58 countries |
| Access | No public feed found |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Jooble](https://jooble.org)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page refuses automated reading. |
| Coverage | Many countries |
| Access | Partner API |
| Cost | Free |
| Authentication | Key on request |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [SimplyHired](https://www.simplyhired.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page refuses automated reading. |
| Coverage | United States |
| Access | No public feed found |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Talent.com](https://www.talent.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Publishers need approval, and the API only answers live searches. |
| Coverage | 79 countries |
| Access | Publisher API |
| Cost | Free |
| Authentication | Partner approval |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-23 |

### [The Muse](https://www.themuse.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The API terms page refuses automated reading. |
| Coverage | Mostly United States |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Totaljobs, CV-Library and StepStone](https://www.totaljobs.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page was not found. |
| Coverage | United Kingdom and Europe |
| Access | No public feed found |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [ZipRecruiter](https://www.ziprecruiter.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page refuses automated reading. |
| Coverage | Mostly United States |
| Access | No public feed found |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

## African boards

### [Hot Nigerian Jobs](https://www.hotnigerianjobs.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | It publishes a feed of about 280 jobs, but no terms page. |
| Coverage | Nigeria |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.hotnigerianjobs.com/feed/rss.xml) |

### [MyJobMag](https://www.myjobmag.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | It publishes aggregate feeds and a website widget. Its terms only grant redistribution of 'the service (alerts) we send to you'. |
| Coverage | Nigeria, Kenya, Ghana, South Africa |
| Access | XML aggregate feeds and RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.myjobmag.com/feeds/) |

### [BrighterMonday](https://www.brightermonday.co.ke)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | No scraping or republishing without written consent. |
| Coverage | Kenya and Uganda |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | A written agreement; or candidates add the vacancy |
| Reviewed | 2026-12-24, [source](https://www.brightermonday.co.ke/terms) |

### [Jobberman](https://www.jobberman.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Clause 22 forbids automated extraction without written approval. NgCareers now redirects here. |
| Coverage | Nigeria and Ghana |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | A written agreement with Jobberman; or candidates add the vacancy |
| Reviewed | 2026-12-24, [source](https://www.jobberman.com/terms) |

### [NgCareers](https://ngcareers.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Same operator and rules as Jobberman. |
| Coverage | Nigeria |
| Access | Redirects to Jobberman |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.jobberman.com/terms) |

### [NGO Jobs in Africa](https://ngojobsinafrica.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Its terms only grant redistribution of the alerts it sends. |
| Coverage | NGO jobs across Africa |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://ngojobsinafrica.com/terms-and-conditions/) |

### [PNet](https://www.pnet.co.za)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid reproducing or distributing its data. |
| Coverage | South Africa |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.pnet.co.za/about-us/general-terms-conditions) |

### [Corporate Staffing Services](https://www.corporatestaffing.co.ke)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | No terms on reuse were found. |
| Coverage | Kenya |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Joblist Nigeria](https://joblistnigeria.com)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The feed is out of date and there are no terms. |
| Coverage | Nigeria |
| Access | RSS, last updated June 2025 |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Jobweb Kenya and Jobweb Ghana](https://jobwebghana.com)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms do not mention the feed. |
| Coverage | Kenya and Ghana |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [The Ugandan Jobline](https://www.theugandanjobline.com)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | No terms on reuse were found. |
| Coverage | Uganda |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Careers24](https://www.careers24.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The site refuses automated reading. |
| Coverage | South Africa |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [DPSA vacancy circular](https://www.dpsa.gov.za/newsroom/psvc/)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Vacancies are published as documents. Reuse terms are not stated. |
| Coverage | South African public service |
| Access | Weekly documents, no feed |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Fuzu](https://www.fuzu.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page refuses automated reading; a search excerpt says scraping is not allowed. |
| Coverage | Kenya, Uganda, Nigeria |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [JobMail](https://www.jobmail.co.za)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | No terms page was found. |
| Coverage | South Africa |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Ethiojobs](https://ethiojobs.net)

| | |
|---|---|
| Status | 1. Discovered |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | No terms page was found. |
| Coverage | Ethiopia |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [GreatZim Jobs](https://www.greatzimjobs.com)

| | |
|---|---|
| Status | 1. Discovered |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The site did not answer. |
| Coverage | Zimbabwe |
| Access | Not reachable |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Jobs in Ghana](https://www.jobsinghana.com)

| | |
|---|---|
| Status | 1. Discovered |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | No terms page was found. |
| Coverage | Ghana |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

## Country and public-sector sources

### [jobs.ly](https://jobs.ly)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; not yet in production |
| Permission | Permitted |
| Finding | The feed is published for job-board aggregators. Applicants must never be charged. |
| Coverage | Libya |
| Access | XML feed |
| Cost | Free |
| Authentication | None |
| Attribution | 'Jobs from jobs.ly' with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-23, [source](https://jobs.ly) |

### [Platsbanken](https://arbetsformedlingen.se/platsbanken)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; not yet in production |
| Permission | Permitted |
| Finding | 'Ads are licensed under CC0.' |
| Coverage | Sweden |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Not required; given anyway |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | No limit |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-23, [source](https://jobsearch.api.jobtechdev.se) |

### [USAJOBS](https://www.usajobs.gov)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; not yet in production |
| Permission | Permitted; needs a free key |
| Finding | Commercial redistribution is allowed without approval. No government seal and no implied affiliation. |
| Coverage | United States federal jobs, mostly for US citizens |
| Access | JSON API with a key |
| Cost | Free |
| Authentication | Free API key |
| Attribution | Not stated |
| Application link | The official announcement on USAJOBS |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://developer.usajobs.gov/guides/terms-of-service) |

### [Bundesagentur für Arbeit](https://www.arbeitsagentur.de/jobsuche/)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | The site's terms forbid robots and similar technology, and the API is not offered to third parties. |
| Coverage | Germany |
| Access | Unofficial API |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Job Bank Canada](https://www.jobbank.gc.ca)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Permitted |
| Finding | Open data, but the files are past months, not current vacancies. Not useful as a source. |
| Coverage | Canada |
| Access | Monthly historical files |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [NAV Arbeidsplassen](https://arbeidsplassen.nav.no)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Permitted; needs a free key |
| Finding | Anyone may republish, but an advert must be removed or changed at once when NAV does so, and SCREED would have to inform the contact persons named in it. Imports every few hours cannot meet that, so there is no connector. |
| Coverage | Norway |
| Access | JSON feed |
| Cost | Free |
| Authentication | Free token, by email to NAV |
| Attribution | Not stated |
| Application link | The advert's application link or source |
| Retention and reuse limits | Remove as soon as the feed marks an advert inactive |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://arbeidsplassen.nav.no/vilkar-api) |

### [ReliefWeb](https://reliefweb.int/jobs)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Needs an approved application name. The site terms allow personal, non-commercial use only. |
| Coverage | Humanitarian jobs, strong in Africa |
| Access | JSON API for approved names |
| Cost | Free |
| Authentication | Approved application name |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://reliefweb.int/terms-conditions) |

### [UNjobnet](https://www.unjobnet.org)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid collecting job listings in bulk. |
| Coverage | United Nations and NGO jobs |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.unjobnet.org/terms) |

### [MyCareersFuture](https://www.mycareersfuture.gov.sg)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms page has no readable text without running its scripts. |
| Coverage | Singapore |
| Access | JSON endpoint |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [EURES](https://eures.europa.eu)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | No feed or reuse terms for vacancies were found. |
| Coverage | European Union |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Impactpool, Devex and UN Jobs](https://www.impactpool.org)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The sites refuse automated reading. |
| Coverage | International organisations |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [DevNetJobs](https://devnetjobs.org)

| | |
|---|---|
| Status | 1. Discovered |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | No terms on reuse were found. |
| Coverage | Development jobs worldwide |
| Access | Website only |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [France Travail](https://francetravail.io)

| | |
|---|---|
| Status | 1. Discovered |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The terms are shown after sign-up. |
| Coverage | France |
| Access | JSON API with an account |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Get on Board](https://www.getonbrd.com)

| | |
|---|---|
| Status | 1. Discovered |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The API documentation could not be read. |
| Coverage | Latin America |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

## Employer career systems

### [Ashby](https://www.ashbyhq.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | JSON API per employer |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-23, [source](https://developers.ashbyhq.com/docs/public-job-posting-api) |

### [Greenhouse](https://www.greenhouse.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | JSON API per employer |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-23, [source](https://developers.greenhouse.io/job-board.html) |

### [Lever](https://www.lever.co)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | JSON API per employer |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-23, [source](https://github.com/lever/postings-api) |

### [Recruitee](https://recruitee.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | JSON API per employer |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-23, [source](https://docs.recruitee.com/reference/intro-to-careers-site-api) |

### [Breezy HR](https://breezy.hr)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | JSON file per employer |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Personio](https://www.personio.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | XML feed per employer |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://developer.personio.de/docs/retrieving-open-job-positions) |

### [Pinpoint](https://www.pinpointhq.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | JSON file per employer |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [SmartRecruiters](https://www.smartrecruiters.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | JSON API per employer |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://developers.smartrecruiters.com/docs/posting-api) |

### [Teamtailor](https://www.teamtailor.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | RSS feed per employer |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://support.teamtailor.com/en/articles/11171756-rss-feed-how-to-guide) |

### [Workable](https://www.workable.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Workable offers the feed to employers to share with a job board it has no integration with. |
| Coverage | Whatever each employer posts |
| Access | One XML feed for all employers, one request an hour |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | The employer's own feed, with their permission; or candidates add the vacancy |
| Reviewed | 2026-12-24, [source](https://help.workable.com/hc/en-us/articles/4420464031767) |

### [BambooHR](https://www.bamboohr.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | No documented public job feed. |
| Coverage | Whatever each employer posts |
| Access | Undocumented page data; official API needs the employer's key |
| Cost | Free |
| Authentication | The employer's API key |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | The employer's own feed, with their permission; or candidates add the vacancy |
| Reviewed | 2026-12-24 |

### [iCIMS](https://www.icims.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | No open public feed. Only the employer can create one. |
| Coverage | Large employers |
| Access | XML feed the employer sets up for a job board |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | The employer's own feed, with their permission; or candidates add the vacancy |
| Reviewed | 2026-12-24 |

### [Oracle Recruiting](https://www.oracle.com/human-capital-management/recruiting/)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | No open public feed. Only the employer can create one. |
| Coverage | Large employers |
| Access | XML feed the employer sets up for a job board |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | The employer's own feed, with their permission; or candidates add the vacancy |
| Reviewed | 2026-12-24 |

### [SAP SuccessFactors](https://www.sap.com/products/hcm/recruiting-software.html)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | No open public feed. Only the employer can create one. |
| Coverage | Large employers |
| Access | XML feed the employer sets up for a job board |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | The employer's own feed, with their permission; or candidates add the vacancy |
| Reviewed | 2026-12-24 |

### [Workday](https://www.workday.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | No open public feed. Only the employer can create one. |
| Coverage | Large employers |
| Access | XML feed the employer sets up for a job board |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | The employer's own feed, with their permission; or candidates add the vacancy |
| Reviewed | 2026-12-24 |

## Social and community

### [Hacker News, Who is hiring](https://news.ycombinator.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | The API is open, but the site's terms forbid copying its content without permission. |
| Coverage | Global |
| Access | JSON API |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.ycombinator.com/legal/) |

### [LinkedIn](https://www.linkedin.com/jobs/)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid scraping, and no search feed is offered. |
| Coverage | Global |
| Access | Partner API that only publishes jobs |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.linkedin.com/legal/user-agreement) |

### [Public Telegram channels](https://telegram.org)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | Terms forbid scraping. |
| Coverage | Global |
| Access | No feed; bots read only channels that add them |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://telegram.org/tos) |

### [X](https://x.com)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Needs a paid licence |
| Finding | Scraping is forbidden, and reading posts is charged per post. |
| Coverage | Global |
| Access | Paid API |
| Cost | $0.005 per post read |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://x.com/en/tos) |

### [Company announcements and community posts](https://screed-flux-build.vercel.app)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | Each needs checking that the vacancy is real before it counts as a job. |
| Coverage | Global |
| Access | No single feed |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Reddit](https://www.reddit.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Needs a paid licence |
| Finding | Terms forbid commercial use of the data API without written approval, and Reddit may charge for it. |
| Coverage | Global |
| Access | API; commercial use needs written approval |
| Cost | Not published |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://redditinc.com/policies/data-api-terms) |

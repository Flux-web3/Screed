# Source inventory

<!-- Generated from apps/api/src/screed_api/ingestion/source_catalogue.py. Do not edit:
     python -m screed_api.ingestion.source_catalogue > ../../docs/SOURCE_INVENTORY.md -->

Every job source SCREED has looked at: 129 in all. It records what each publisher's own pages say and how far the work has come. The operator console shows the same list with live figures (`GET /v1/admin/sources/catalogue`).

Rules behind the permission column: [SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md). How connectors work: [SOURCE_INTEGRATION.md](SOURCE_INTEGRATION.md).

Adding a vacancy by link, text, screenshot or file is built in draft pull request #38 and is not in production yet.

| Status | Sources |
|---|---|
| 1. Discovered | 6 |
| 2. Researched | 26 |
| 3. Public endpoint or feed verified | 7 |
| 4. Access and permitted use assessed | 35 |
| 5. Implementation complete | 0 |
| 6. Tests passed | 54 |
| 7. Enabled for automated ingestion | 0 |
| 8. Verified in production | 1 |

Status 7 is set by a deployment, not by this document. A source marked **Approved** may run once an operator switches it on. Nothing switches itself on.

## Roadmap

Every source below is off until an operator switches it on. Only Jobicy is on in production.

### 1. Ready and permitted (11)

- **web3.career** (Web3 jobs worldwide): The API documentation lets sites show the jobs if they link with the given apply_url, unchanged and followed.
- **Himalayas** (Remote jobs worldwide; SCREED reads worldwide jobs and jobs open to Nigeria, Ghana, Kenya and South Africa): Job boards may show the jobs without asking. They must not be passed on to other boards or Google Jobs.
- **Jobicy** (Remote jobs worldwide, mostly United States): Free for commercial job boards. The paid option only adds direct employer links, which SCREED does not use.
- **Python Job Board** (Python jobs worldwide; the newest 20): Posts are licensed to all users of the site to reproduce, distribute and display.
- **Real Work From Anywhere** (Jobs open to people anywhere in the world): 'Can I show the jobs on my own site or app? Yes, you don't need to ask first.'
- **Remote First Jobs** (Remote jobs worldwide, including African countries): The API rules are written permission to show the jobs on a job board. No onward feeds and no Google Jobs markup.
- **Jobs NYC (NYC Open Data)** (City government jobs in New York, open to the public): Open data: city law allows no licence requirement or limits on use.
- **jobs.ly** (Libya): The feed is published for job-board aggregators. Applicants must never be charged.
- **Platsbanken** (Sweden): 'Ads are licensed under CC0.'
- **Teaching Vacancies (GOV.UK)** (Schools and colleges in England): Open Government Licence; no fee may be charged for contacting, interviewing or hiring.
- **USAJOBS** (United States federal jobs, mostly for US citizens): Commercial redistribution is allowed without approval. No government seal and no implied affiliation.

### 2. Implemented but not approved for activation (31)

Sources marked `*` can run if the owner decides so without the publisher's answer, with an explicit acknowledgement. The others cannot run at all: the switch refuses them until a reviewed code change approves them.

- **DevITjobs UK**`*` (Developer jobs in UK): Not confirmed: the terms page has no text that can be read without its scripts.
- **DevITjobs US**`*` (Developer jobs in the USA and Canada): Not confirmed: the terms page has no text that can be read without its scripts.
- **DjangoJobs**`*` (Python and Django jobs worldwide; the newest 100): Not confirmed: no terms about reusing the feed were found.
- **Elixir Jobs**`*` (Elixir jobs worldwide; employer in the text only): Not confirmed: no terms about reusing the feed were found.
- **EURAXESS**`*` (Research jobs in Europe; the newest 20): Not confirmed: Commission content may be reused, adverts belong to third parties.
- **GermanTechJobs**`*` (Developer jobs in Germany): Not confirmed: the terms page has no text that can be read without its scripts.
- **Golangprojects**`*` (Go jobs, many of them remote): Not confirmed: the terms do not mention the feed.
- **Nature Careers**`*` (Science jobs worldwide; 20 at a time): Not confirmed: no terms about reusing the feed were found.
- **Science Careers**`*` (Science jobs worldwide; 20 at a time): Not confirmed: no terms about reusing the feed were found.
- **SwissDevJobs**`*` (Developer jobs in Switzerland): Not confirmed: the terms page has no text that can be read without its scripts.
- **VueJobs**`*` (Developer jobs worldwide): Not confirmed: no terms about reusing the feed were found.
- **WordPress Jobs**`*` (WordPress jobs worldwide; employer in the text): Not confirmed: no terms about reusing the feed were found.
- **Working Nomads**`*` (Remote jobs worldwide): Not confirmed: the page about the API could not be read.
- **Jobweb Ghana**`*` (Ghana): Not confirmed: no terms about reusing the feed were found.
- **Jobweb Kenya**`*` (Kenya): Not confirmed: no terms about reusing the feed were found.
- **The Ugandan Jobline**`*` (Uganda): Not confirmed: no terms about reusing the feed were found.
- **Vacancy Mail**`*` (Zimbabwe; employer in the text only): Not confirmed: no terms about reusing the feed were found.
- **Get on Board**`*` (Technology jobs in Latin America, mostly in Spanish): Not confirmed: a public API is offered; its terms could not be read.
- **MyCareersFuture**`*` (Singapore): Not confirmed: the terms page has no text that can be read without its scripts.
- **NHS Jobs**`*` (Health service jobs in England and Wales): Not confirmed: the terms page showed no text about reuse.
- **Ashby** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish.
- **BambooHR** (Whatever each employer posts): Public but undocumented; nothing grants third parties the right to republish.
- **Breezy HR** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish.
- **Greenhouse** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish.
- **Lever** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish.
- **Personio** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish.
- **Pinpoint** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish.
- **Recruitee** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish.
- **SmartRecruiters** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish.
- **Teamtailor** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish.
- **Workable** (Whatever each employer posts): Public endpoint; nothing grants third parties the right to republish. Workable also offers employers an XML feed to share with a job board.

### 3. Awaiting permission (13)

- **Moledao** (Web3 jobs, mostly Asia): Terms forbid display, distribution or reproduction without prior written consent.
- **Reed** (United Kingdom): The published terms do not cover showing API results on another job board.
- **Talent.com** (79 countries): Publishers need approval, and the API only answers live searches.
- **NGO Jobs in Africa** (NGO jobs across Africa): Its terms only grant redistribution of the alerts it sends.
- **DPSA vacancy circular** (South African public service): Vacancies are published as documents. Reuse terms are not stated.
- **ReliefWeb** (Humanitarian jobs, strong in Africa): Needs an approved application name. The site terms allow personal, non-commercial use only.
- **African Union** (African Union bodies, mostly in Addis Ababa, Nairobi and other seats): Its robots.txt asks robots to stay away from the path of the feed, and no terms on reuse were found. It needs the Commission's agreement.
- **Wadifa Info** (Morocco: public-service recruitment): Others describe its API as CC BY 4.0, commercial use included. Its own site refuses automated reading, so a person has to read the licence and confirm that the feed may be read by a server.
- **iCIMS** (Large employers): No open public feed. Only the employer can create one.
- **Oracle Recruiting** (Large employers): No open public feed. Only the employer can create one.
- **SAP SuccessFactors** (Large employers): No open public feed. Only the employer can create one.
- **Workday** (Large employers): No open public feed. Only the employer can create one.
- **Hacker News, Who is hiring** (Global): The API is open, but the site's terms forbid copying its content without permission.

### 4. Requires paid access and therefore excluded (4)

- **Adzuna** (Country by country; the list could not be verified): Matches, alerts and vacancy counts need a licence agreement.
- **Arbeitnow** (Germany and Europe): Personal use only; commercial use is for a monthly fee.
- **X** (Global): Scraping is forbidden, and reading posts is charged per post.
- **Reddit** (Global): Terms forbid commercial use of the data API without written approval, and Reddit may charge for it.

### 5. Technically or legally unsuitable (58)

- **Cryptocurrency Jobs** (Crypto jobs worldwide): No commercial use, bulk republishing or scraping.
- **Remote3** (Remote Web3 jobs): Personal, non-commercial use only; no republishing and no competing site.
- **LaborX** (Crypto-paid freelance and full-time work): The terms page returned an error, and no feed was found.
- **Blockchain Works** (Blockchain developer jobs): No feed or API terms were found.
- **4 day week** (Reduced-hours jobs): The API licence forbids filling a competing job board.
- **Careerjet** (Many countries): Publishers may not build a job database or index, and need a fixed IP address.
- **Dice** (United States technology jobs): Terms forbid automated retrieval and indexing.
- **Indeed** (Global): Personal, non-commercial use only; no job search API.
- **Jobspresso** (Remote jobs): Non-commercial use only; no public display.
- **Jora** (Australia and others): Personal, non-commercial use only; no republishing.
- **Landing.Jobs** (Technology jobs in Europe): Terms forbid copying and republishing.
- **Monster** (Mostly United States): Terms forbid robots and data extraction.
- **NoDesk** (Remote jobs): Terms forbid republishing its information in bulk.
- **Remotive** (Remote jobs): Jobs may not sit behind sign-up or be passed to third parties, which SCREED's matching and alerts would do.
- **Welcome to the Jungle** (Europe and United States): Terms forbid copying or scraping any part.
- **Wellfound** (Startups, global): Terms forbid collecting content or competing use.
- **No Fluff Jobs** (Technology jobs in Central Europe): The RSS feed (seen on 2026-12-25) gives title, employer, city and pay, mostly in Poland. Its terms page has no text that can be read without its scripts.
- **CareerBuilder** (United States): The terms page was not found.
- **FlexJobs** (Remote jobs, mostly United States): Paid membership for candidates; the terms page did not load.
- **Glassdoor** (Global): The terms page refuses automated reading.
- **Jobrapido** (58 countries): The terms page was not found.
- **Jooble** (Many countries): The terms page refuses automated reading.
- **SimplyHired** (United States): The terms page refuses automated reading.
- **The Muse** (Mostly United States): The API terms page refuses automated reading.
- **Totaljobs, CV-Library and StepStone** (United Kingdom and Europe): The terms page was not found.
- **ZipRecruiter** (Mostly United States): The terms page refuses automated reading.
- **BrighterMonday** (Kenya and Uganda): No scraping or republishing without written consent.
- **Jobberman** (Nigeria and Ghana): Clause 22 forbids automated extraction without written approval. NgCareers now redirects here.
- **Jobgurus** (Nigeria): The feed is offered to readers, but the terms forbid commercial use and public display of its content.
- **NgCareers** (Nigeria): Same operator and rules as Jobberman.
- **PNet** (South Africa): Terms forbid reproducing or distributing its data.
- **Corporate Staffing Services** (Kenya): No terms on reuse were found.
- **Joblist Nigeria** (Nigeria): The feed is out of date and there are no terms.
- **Jobs in Kenya** (Kenya): The site checks for automated visitors before it answers, also for its feed. SCREED does not work around that.
- **Opportunities for Africans** (Africa): Mostly scholarships and grants, not jobs.
- **Careers24** (South Africa): The site refuses automated reading.
- **Fuzu** (Kenya, Uganda, Nigeria): The terms page refuses automated reading; a search excerpt says scraping is not allowed.
- **JobMail** (South Africa): No terms page was found.
- **Ethiojobs** (Ethiopia): No terms page was found.
- **GreatZim Jobs** (Zimbabwe): The site did not answer.
- **Jobs in Ghana** (Ghana): No terms page was found.
- **Bundesagentur für Arbeit** (Germany): The site's terms forbid robots and similar technology, and the API is not offered to third parties.
- **Job Bank Canada** (Canada): Open data, but the files are past months, not current vacancies. Not useful as a source.
- **JobTech JobAd Links** (Sweden): Links to adverts on other Swedish sites, mostly those Platsbanken already holds. It gives no job text.
- **NAV Arbeidsplassen** (Norway): Anyone may republish, but an advert must be removed or changed at once when NAV does so, and SCREED would have to inform the contact persons named in it. Imports every few hours cannot meet that, so there is no connector.
- **State Employment Agency of Latvia** (Latvia, in Latvian): CC0, but the data names no employer (only its registration number) and holds no job text. Not useful as a source.
- **UNjobnet** (United Nations and NGO jobs): Terms forbid collecting job listings in bulk.
- **Czech Labour Office** (Czechia, in Czech): The whole country comes in one file, larger than a run may read.
- **EU Careers (EPSO)** (European Union institutions): The feed holds news and competitions, not vacancies with an employer and a closing date.
- **EURES** (European Union): No feed or reuse terms for vacancies were found.
- **Impactpool, Devex and UN Jobs** (International organisations): The sites refuse automated reading.
- **DevNetJobs** (Development jobs worldwide): No terms on reuse were found.
- **France Travail** (France): The terms are shown after sign-up.
- **LinkedIn** (Global): Terms forbid scraping, and no search feed is offered.
- **Public Telegram channels** (Global): Terms forbid scraping.
- **UN Careers** (United Nations jobs worldwide): The UN site terms allow personal, non-commercial use without redistribution. Its coverage makes it the first publisher to ask.
- **Company announcements and community posts** (Global): Each needs checking that the vacancy is real before it counts as a job.
- **UNjobs** (International organisations): The site blocks automated reading, which SCREED does not work around.

### 6. Search results only, on the owner's decision without the publisher's agreement (12)

- **CryptoJobsList** (Crypto jobs worldwide; the newest 100): Not confirmed: the feed is marked all rights reserved.
- **Authentic Jobs** (Design and technology jobs, mostly United States): Not confirmed: the terms do not mention the feed.
- **Remote OK** (Remote jobs, mostly United States): The API's own notice asks for a followed link and a mention. It does not mention commercial use or storage.
- **We Work Remotely** (Remote jobs worldwide): Its two pages disagree: the feed page lets anyone use the feed with credit, the API terms forbid copying or storing its data.
- **Flutterwave** (The employer's own jobs, most of them in Nigeria): The employer has not been heard. SCREED keeps the facts, a short extract and the link.
- **Hot Nigerian Jobs** (Nigeria): It publishes a feed of about 280 jobs, but no terms page.
- **Jobzilla Nigeria** (Nigeria; the newest 200, with the start of each text): Not confirmed: no terms about reusing the feed were found.
- **Kuda** (The employer's own jobs, most of them in Nigeria): The employer has not been heard. SCREED keeps the facts, a short extract and the link.
- **Moniepoint** (The employer's own jobs, most of them in Nigeria): The employer has not been heard. SCREED keeps the facts, a short extract and the link.
- **MyJobMag** (Nigeria, Kenya, Ghana, South Africa): It publishes aggregate feeds and a website widget. Its terms only grant redistribution of 'the service (alerts) we send to you'.
- **MyJobNigeria** (Nigeria; about 470 recent jobs): Not confirmed: the terms forbid storing or showing its content without written permission.
- **National Electronic Labour Exchange (NELEX)** (Nigeria: the labour ministry's exchange): Not confirmed: no terms page was found.

## Web3, crypto and AI

### [CryptoJobsList](https://cryptojobslist.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the feed is marked all rights reserved. |
| Coverage | Crypto jobs worldwide; the newest 100 |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://api.cryptojobslist.com/jobs.rss) |

### [web3.career](https://web3.career)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; off |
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

### [Authentic Jobs](https://authenticjobs.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the terms do not mention the feed. |
| Coverage | Design and technology jobs, mostly United States |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://authenticjobs.com/terms/) |

### [DevITjobs UK](https://devitjobs.uk)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the terms page has no text that can be read without its scripts. |
| Coverage | Developer jobs in UK |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://devitjobs.uk/terms) |

### [DevITjobs US](https://devitjobs.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the terms page has no text that can be read without its scripts. |
| Coverage | Developer jobs in the USA and Canada |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://devitjobs.com/terms) |

### [DjangoJobs](https://djangojobs.net)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Python and Django jobs worldwide; the newest 100 |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://djangojobs.net/terms) |

### [Elixir Jobs](https://elixirjobs.net)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Elixir jobs worldwide; employer in the text only |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://elixirjobs.net/terms-and-conditions) |

### [EURAXESS](https://euraxess.ec.europa.eu)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: Commission content may be reused, adverts belong to third parties. |
| Coverage | Research jobs in Europe; the newest 20 |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://euraxess.ec.europa.eu/job-feed) |

### [GermanTechJobs](https://germantechjobs.de)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the terms page has no text that can be read without its scripts. |
| Coverage | Developer jobs in Germany |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://germantechjobs.de/terms) |

### [Golangprojects](https://www.golangprojects.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the terms do not mention the feed. |
| Coverage | Go jobs, many of them remote |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.golangprojects.com/terms.html) |

### [Himalayas](https://himalayas.app)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; off |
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

### [Nature Careers](https://www.nature.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Science jobs worldwide; 20 at a time |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.nature.com/naturecareers/jobsrss/) |

### [Python Job Board](https://www.python.org)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; off |
| Permission | Permitted |
| Finding | Posts are licensed to all users of the site to reproduce, distribute and display. |
| Coverage | Python jobs worldwide; the newest 20 |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.python.org/about/legal/) |

### [Real Work From Anywhere](https://www.realworkfromanywhere.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; off |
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
| Enabled | Approved; off |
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
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | The API's own notice asks for a followed link and a mention. It does not mention commercial use or storage. |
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

### [Science Careers](https://jobs.sciencecareers.org)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Science jobs worldwide; 20 at a time |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://jobs.sciencecareers.org/jobsrss/) |

### [SwissDevJobs](https://swissdevjobs.ch)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the terms page has no text that can be read without its scripts. |
| Coverage | Developer jobs in Switzerland |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://swissdevjobs.ch/terms) |

### [VueJobs](https://vuejobs.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Developer jobs worldwide |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://app.vuejobs.com/feed/posts) |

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

### [WordPress Jobs](https://jobs.wordpress.net)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | WordPress jobs worldwide; employer in the text |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://jobs.wordpress.net/faq/) |

### [Working Nomads](https://www.workingnomads.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the page about the API could not be read. |
| Coverage | Remote jobs worldwide |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.workingnomads.com/api/exposed_jobs/) |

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

### [No Fluff Jobs](https://nofluffjobs.com)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The RSS feed (seen on 2026-12-25) gives title, employer, city and pay, mostly in Poland. Its terms page has no text that can be read without its scripts. |
| Coverage | Technology jobs in Central Europe |
| Access | RSS with about 3,500 jobs; JSON answer of 125 MB |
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

### [Flutterwave](https://flutterwavego.bamboohr.com/careers)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | The employer has not been heard. SCREED keeps the facts, a short extract and the link. |
| Coverage | The employer's own jobs, most of them in Nigeria |
| Access | Its public board on BambooHR |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://flutterwavego.bamboohr.com/careers) |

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

### [Jobweb Ghana](https://jobwebghana.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Ghana |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://jobwebghana.com/feed/?post_type=job_listing) |

### [Jobweb Kenya](https://jobwebkenya.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Kenya |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://jobwebkenya.com/feed/?post_type=job_listing) |

### [Jobzilla Nigeria](https://www.jobzilla.ng)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Nigeria; the newest 200, with the start of each text |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.jobzilla.ng/feed) |

### [Kuda](https://apply.workable.com/kuda)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | The employer has not been heard. SCREED keeps the facts, a short extract and the link. |
| Coverage | The employer's own jobs, most of them in Nigeria |
| Access | Its public board on Workable |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://apply.workable.com/kuda) |

### [Moniepoint](https://job-boards.greenhouse.io/moniepoint)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | The employer has not been heard. SCREED keeps the facts, a short extract and the link. |
| Coverage | The employer's own jobs, most of them in Nigeria |
| Access | Its public board on Greenhouse |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://job-boards.greenhouse.io/moniepoint) |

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

### [MyJobNigeria](https://www.myjobnigeria.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the terms forbid storing or showing its content without written permission. |
| Coverage | Nigeria; about 470 recent jobs |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.myjobnigeria.com/terms-of-use/) |

### [National Electronic Labour Exchange (NELEX)](https://nelex.gov.ng)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms page was found. |
| Coverage | Nigeria: the labour ministry's exchange |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://nelex.gov.ng/jobs) |

### [The Ugandan Jobline](https://theugandanjobline.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Uganda |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://theugandanjobline.com/feed) |

### [Vacancy Mail](https://vacancymail.co.zw)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: no terms about reusing the feed were found. |
| Coverage | Zimbabwe; employer in the text only |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://vacancymail.co.zw/feed/) |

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

### [Jobgurus](https://www.jobgurus.com.ng)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | The feed is offered to readers, but the terms forbid commercial use and public display of its content. |
| Coverage | Nigeria |
| Access | RSS with 70 jobs and their closing dates |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.jobgurus.com.ng/terms-and-conditions) |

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

### [Jobs in Kenya](https://www.jobsinkenya.co.ke)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The site checks for automated visitors before it answers, also for its feed. SCREED does not work around that. |
| Coverage | Kenya |
| Access | RSS with 47 jobs |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [Opportunities for Africans](https://www.opportunitiesforafricans.com)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | Mostly scholarships and grants, not jobs. |
| Coverage | Africa |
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

### [Get on Board](https://www.getonbrd.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: a public API is offered; its terms could not be read. |
| Coverage | Technology jobs in Latin America, mostly in Spanish |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.getonbrd.com/api/v0/categories) |

### [Jobs NYC (NYC Open Data)](https://cityjobs.nyc.gov)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; off |
| Permission | Permitted |
| Finding | Open data: city law allows no licence requirement or limits on use. |
| Coverage | City government jobs in New York, open to the public |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://opendata.cityofnewyork.us/open-data-law/) |

### [jobs.ly](https://jobs.ly)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; off |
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

### [MyCareersFuture](https://www.mycareersfuture.gov.sg)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the terms page has no text that can be read without its scripts. |
| Coverage | Singapore |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.mycareersfuture.gov.sg/terms-of-use) |

### [NHS Jobs](https://www.jobs.nhs.uk)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Not confirmed: the terms page showed no text about reuse. |
| Coverage | Health service jobs in England and Wales |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.jobs.nhs.uk/candidate/terms-and-conditions) |

### [Platsbanken](https://arbetsformedlingen.se/platsbanken)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; off |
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

### [Teaching Vacancies (GOV.UK)](https://teaching-vacancies.service.gov.uk)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; off |
| Permission | Permitted |
| Finding | Open Government Licence; no fee may be charged for contacting, interviewing or hiring. |
| Coverage | Schools and colleges in England |
| Access | Public feed or API |
| Cost | Free |
| Authentication | None |
| Attribution | Name the board with a link |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://teaching-vacancies.service.gov.uk/pages/terms-and-conditions) |

### [USAJOBS](https://www.usajobs.gov)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Approved; off |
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

### [JobTech JobAd Links](https://links.api.jobtechdev.se)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Permitted |
| Finding | Links to adverts on other Swedish sites, mostly those Platsbanken already holds. It gives no job text. |
| Coverage | Sweden |
| Access | JSON API |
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

### [State Employment Agency of Latvia](https://data.gov.lv/dati/lv/dataset/vakances)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Permitted |
| Finding | CC0, but the data names no employer (only its registration number) and holds no job text. Not useful as a source. |
| Coverage | Latvia, in Latvian |
| Access | Open data, about 1,080 vacancies |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://data.gov.lv/dati/lv/dataset/vakances) |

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

### [Czech Labour Office](https://data.mpsv.cz)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The whole country comes in one file, larger than a run may read. |
| Coverage | Czechia, in Czech |
| Access | One file of 17 MB compressed |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [EU Careers (EPSO)](https://eu-careers.europa.eu)

| | |
|---|---|
| Status | 3. Public endpoint or feed verified |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The feed holds news and competitions, not vacancies with an employer and a closing date. |
| Coverage | European Union institutions |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24 |

### [African Union](https://jobs.au.int)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Its robots.txt asks robots to stay away from the path of the feed, and no terms on reuse were found. It needs the Commission's agreement. |
| Coverage | African Union bodies, mostly in Addis Ababa, Nairobi and other seats |
| Access | RSS |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://jobs.au.int/robots.txt) |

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

### [Wadifa Info](https://www.wadifa-info.com)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Publisher must confirm or agree |
| Finding | Others describe its API as CC BY 4.0, commercial use included. Its own site refuses automated reading, so a person has to read the licence and confirm that the feed may be read by a server. |
| Coverage | Morocco: public-service recruitment |
| Access | JSON API, no key |
| Cost | Free |
| Authentication | None |
| Attribution | 'Source : Wadifa Info' with a link, by that description |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.wadifa-info.com/en/api) |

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

### [BambooHR](https://www.bamboohr.com)

| | |
|---|---|
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public but undocumented; nothing grants third parties the right to republish. |
| Coverage | Whatever each employer posts |
| Access | JSON behind each employer's careers page; the official API needs the employer's key |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | The employer's own feed, with their permission; or candidates add the vacancy |
| Reviewed | 2026-12-24 |

### [Breezy HR](https://breezy.hr)

| | |
|---|---|
| Status | 6. Tests passed |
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

### [Personio](https://www.personio.com)

| | |
|---|---|
| Status | 6. Tests passed |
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
| Status | 6. Tests passed |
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

### [SmartRecruiters](https://www.smartrecruiters.com)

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
| Reviewed | 2026-12-24, [source](https://developers.smartrecruiters.com/docs/posting-api) |

### [Teamtailor](https://www.teamtailor.com)

| | |
|---|---|
| Status | 6. Tests passed |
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
| Status | 6. Tests passed |
| Enabled | Not enabled |
| Permission | Each employer must agree |
| Finding | Public endpoint; nothing grants third parties the right to republish. Workable also offers employers an XML feed to share with a job board. |
| Coverage | Whatever each employer posts |
| Access | JSON behind each employer's careers widget |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the employer's own posting |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | The employer's own feed, with their permission; or candidates add the vacancy |
| Reviewed | 2026-12-24, [source](https://help.workable.com/hc/en-us/articles/4420464031767) |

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

### [UN Careers](https://careers.un.org)

| | |
|---|---|
| Status | 4. Access and permitted use assessed |
| Enabled | Not enabled |
| Permission | Terms forbid automated copying |
| Finding | The UN site terms allow personal, non-commercial use without redistribution. Its coverage makes it the first publisher to ask. |
| Coverage | United Nations jobs worldwide |
| Access | RSS with about 510 jobs |
| Cost | Free |
| Authentication | None |
| Attribution | Not stated |
| Application link | Applicants go to the source's own page for the job |
| Retention and reuse limits | Not stated |
| Last successful run | None |
| Without automated access | Candidates add the vacancy themselves (link, text, screenshot or file) |
| Reviewed | 2026-12-24, [source](https://www.un.org/en/about-us/terms-of-use) |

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

### [UNjobs](https://unjobs.org)

| | |
|---|---|
| Status | 2. Researched |
| Enabled | Not enabled |
| Permission | Terms not found or not readable |
| Finding | The site blocks automated reading, which SCREED does not work around. |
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

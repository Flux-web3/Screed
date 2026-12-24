# Global job discovery: paid feeds and research of 23 December 2026

**Status: research record.** The current list of sources, permissions and progress is [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md); where the two differ, the inventory is right. The owner has since decided (24 December) that SCREED uses free, permitted sources only: no paid feed below will be connected. Decisions 1 and 4 and build stages 1, 3, 4 and 7 are closed by that. Nothing here changes production. Prices were read on the vendors' own pages on 2026-12-23 and exclude tax. SCREED stays free for candidates.

Per-source terms are in [SOURCES.md](SOURCES.md). A connector class is not an integration: a source counts as integrated only after a verified production run.

## Where production stands (2026-12-23)
- One live source, Jobicy. First import: 1,563 fetched, 1,563 stored, 0 rejected, 453 companies.
- 17 jobs are open worldwide, 130 are limited to regions and 1,416 to named countries. **None names Nigeria.** 45 are open to candidates in Nigeria through "worldwide", EMEA or similar wording.
- The database uses 39 MB of the free 1 GB, about 18 KB for each job.
- **Pay is rounded by Jobicy.** Its feed gives whole numbers, so a job shown as $28.74 an hour on Jobicy is $28 here. SCREED stores what the feed says.
- **One vacancy can appear twice inside Jobicy.** Welo Global's Swedish translation rater is listed as 163592 and 170278, posted 16 hours apart with identical text, pay and location. Jobicy gives each its own ID and page, and nothing in the feed says whether they are a repost or two openings, so both are kept. The merge rule in PR #35 (D-076) covers copies from *different* sources only.

Jobicy alone does not serve Nigerian or African candidates well. African supply is the gap to close first.

## Permission: what is verified and what is not
Terms were re-read on 2026-12-23 from the publisher's own page. "Verified" means that page allows SCREED's use: storing jobs, matching them and showing them publicly. It is a reading of the terms, not legal advice.

**Verified, so ingestion may be proposed**

| Source | What the publisher says | SCREED must |
|---|---|---|
| Jobicy (live) | Free API; listings may be displayed; no set retention limit | Credit Jobicy, link applicants to Jobicy, start at most one pass an hour |
| Himalayas | "You can show the jobs on your own job board, site or app without asking us first", commercial use included | Show the credit, use their apply link, never pass jobs on to other boards or Google Jobs |
| Remote OK | The API's own terms ask for a followed link and a mention | Do both; never use the logo |
| jobs.ly | API and feeds are free for everyone | Link and credit; never charge applicants; under 120 requests a minute |
| Platsbanken | "Ads are licensed under CC0" | Nothing; credit is given anyway |

**Not verified, so no ingestion is recommended**

| Source | Why |
|---|---|
| We Work Remotely | Its feed page refuses automated reading; nobody has confirmed the wording |
| Greenhouse, Lever, Ashby, Recruitee and other employer systems | Endpoints are open, but no licence for third parties was found; each employer must agree |
| Adzuna | Public pages with credit are free, but matches, alerts and vacancy counts need a licence |
| Techmap, TheirStack, Fantastic.jobs | The vendor allows display, but the jobs are collected from other sites whose permission is not shown (next section) |
| MyJobMag | It publishes an aggregate feed, but its terms do not say who may use it |
| ReliefWeb | Needs an approved name, and original owners' limits on reuse apply |
| Every source marked "Not confirmed" in the matrix | Terms not read or not found |

**Prohibited without an agreement:** Jobberman (clause 22 bans robots, scraping and reproducing its information elsewhere without written approval) and Careerjet's free API (no job database or index).

## Decisions for the owner
1. **Free sources in PR #35.** Only the four verified above. Himalayas is the most useful: 1,535 remote jobs named Nigeria when it was assessed.
2. **Contact Jobberman and MyJobMag** for written permission. SCREED must not contact them without the owner's approval.
3. **Paid feeds: not recommended today.** Reconsider only after the vendor confirms in writing where the jobs come from and who carries the risk.
4. **Spending limit.** No paid source is connected until the owner names a vendor and a monthly maximum.

## Paid data: actual prices
For information only. A price here is not a recommendation to buy.

| Vendor | Price | What it buys | Does the vendor allow public display? | Watch for |
|---|---|---|---|---|
| Techmap, African Union feed | **$59/month**, one-month contract, renews automatically | About 100,000 new postings a month, 55 countries | Yes; reselling raw data is not allowed | Origin of the data (below); AWS account and possible AWS charges |
| Techmap, single countries | From $19/month Nigeria, from $39 South Africa, $9 Kenya | November 2026: Nigeria 36,449; South Africa 54,744; Kenya 10,022 | Same | Same |
| Techmap, global feed | $4,999/month | All countries | Same | Needs far more storage and processing |
| Techmap, Jobs API | $1 per 1,000 jobs; first 1,000 a month free | Search over the last 3 months | Same | Pay-per-use, so it needs a hard cap |
| TheirStack | $19 for 1,500 jobs (monthly or one-time), $85 for 20,000, $225 for 100,000; 350 credits a month free | Global search | Yes, its terms name public job boards | Nigerian volume not measured |
| Fantastic.jobs | $45/month for 5,000 jobs, $95 for 20,000, $250 for 100,000; 14-day trial with 500 jobs | 76 applicant tracking systems plus job boards | Marketed for job boards; terms page not found | Get the terms in writing first |
| Coresignal | $49 to $5,000/month | Company and job data | Not confirmed | Built for data analysis |
| X API | $0.005 per post read, $0.010 per user read, capped at 3 million post reads a month | Recruitment posts | Display rules not reviewed | 10,000 posts read a month costs $50 |

### Database cost of a large feed
100,000 jobs a month at 18 KB is about 1.8 GB a month, so an unfiltered African feed exceeds Neon Free (1 GB) within weeks. Neon Launch charges $0.35 per GB-month and $0.106 per compute hour. Holding two months of jobs (about 3.6 GB) costs about $1.30 for storage; 100 compute hours cost $10.60. **Estimate: $12 to $25 a month on top of the feed**, depending on compute. This is an estimate, not a quote.

### Where these jobs come from
These vendors collect by crawling. Their permission covers their own data product, not the rights of the original sites:

- **Techmap's** three largest Nigerian sources in November 2026 were HotNigerianJobs (8,900), Jobberman (7,800) and MyJobMag (7,400); LinkedIn is also included. Jobberman prohibits this without written approval, and the owner has ruled out scraping it.
- **TheirStack's** terms allow public job boards, but give no assurance against claims "by third parties, including without limitation the operators of source websites". The buyer "assumes all risk", with no indemnity.
- **Fantastic.jobs:** no terms page was found.

Buying the same records does not give SCREED the original site's permission. Before any purchase, the vendor should confirm in writing that a feed can be limited to employer-direct records, exclude Jobberman and LinkedIn, and state who answers a source site's claim.

## Source matrix
"Off" means the code exists and the source cannot run until it is approved and enabled.

| Source | Coverage | Access | Cost | Permission and attribution | Status | Limitation or next step |
|---|---|---|---|---|---|---|
| Jobicy | Remote, mostly US | Public API | Free | Allowed; credit and link | **Live** | Few jobs open to Africa |
| Himalayas | Remote, worldwide | Public API | Free | Allowed; credit, their apply link | Built, off (PR #35) | No onward redistribution |
| Remote OK | Remote, mostly US | Public API | Free | Allowed; followed link | Built, off (PR #35) | Newest 100 or so |
| jobs.ly | Libya | Feed | Free | Allowed; credit and link | Built, off (PR #35) | 58 jobs |
| Platsbanken | Sweden | Public API | Free | CC0 | Built, off (PR #35) | Mostly Swedish |
| We Work Remotely | Remote | RSS | Free | Not confirmed for job boards | Built, pending | Confirm terms |
| Greenhouse, Lever, Ashby, Recruitee, Breezy, Personio, Pinpoint, SmartRecruiters, Teamtailor | Chosen employers | Public board endpoints | Free | Not verified; each employer's permission | Built, pending | Owner picks employers |
| Adzuna | Several countries | API with key | Free tier; paid plans shown after sign-up | Public pages with credit need no licence; **pages behind a login do** | Built, pending | Matches, alerts and vacancy counts need a licence |
| Workable, SmartRecruiters, Teamtailor, Personio, Pinpoint, BambooHR | Chosen employers | Differs by system | Not confirmed | Employer permission expected | Not built | One generic employer-feed design |
| Workday, iCIMS, SuccessFactors, Oracle Recruiting | Large employers | No general public feed confirmed | Not confirmed | Employer permission expected | Not built | Licensed feed is more practical |
| Careerjet | Many countries | Free publisher API | Free, pays a revenue share | **May not build a job database or index**; needs a fixed IP address | Not suitable | SCREED stores and indexes jobs; Vercel and GitHub addresses change |
| Talent.com | 79 countries | Publisher API | Not stated | Partner approval | Not built | Live searches, 25 results a call |
| Jooble | Many countries | Partner API | Not confirmed | Terms page refused access | Not built | Ask for terms |
| Reed | UK | API with key | Not confirmed | Terms not reviewed | Not built | Review terms |
| USAJobs | US government | API with free key | Free | Open licence | Built, waits for the key | Mostly for US citizens |
| LinkedIn Jobs | Global | Partner API that publishes jobs, not a search feed | n/a | LinkedIn says it is not taking new Job Posting API partners | No route today | Links submitted by users only |
| Indeed | Global | No job search API found in its current documentation | n/a | Partner approval | No route today | |
| Glassdoor, Monster, ZipRecruiter, CareerBuilder, SimplyHired, Dice, FlexJobs | Mostly US | Not confirmed | Not confirmed | Not confirmed | Not assessed | |
| Google Jobs | Global | A search feature, no listings feed | n/a | n/a | Not a source | |
| Jora, Jobrapido, Totaljobs, CV-Library, StepStone, Welcome to the Jungle, Wellfound | Europe, Australia, global | Not confirmed | Not confirmed | Not confirmed | Not assessed | |
| Jobberman, BrighterMonday | Nigeria, Ghana, Kenya, Uganda | No public API found | n/a | Jobberman prohibits extraction without written approval | Permission needed | Ask for a partnership |
| MyJobMag | Nigeria, Kenya, others | RSS and aggregate XML feeds | Free | Terms do not mention feed use | Permission needed | Connector built, off until MyJobMag confirms |
| HotNigerianJobs, NgCareers, Joblist Nigeria, Fuzu, Careers24, PNet, JobMail | Africa | Not confirmed | Not confirmed | Not confirmed | Not assessed | Contact with the Jobberman group |
| Remotive | Remote | Public API | Free | Does not fit SCREED's use | Not suitable | |
| Arbeitnow | Germany, Europe | Public API | Paid for commercial use | Unclear | Not built | Ask for a price |
| ReliefWeb | Humanitarian, Africa | API with an approved name | Free | Approval needed first | Not built | Good African coverage; request approval |
| X | Global | Paid API | $0.005 per post read | Display rules not reviewed | Not built | Needs the verification pipeline and a budget |
| Facebook, Instagram, Reddit, Telegram channels | Global | Differs by platform | Not confirmed | Not confirmed | Not assessed | User-submitted links first |

## Build order
Each stage is its own pull request with tests, and nothing is activated by merging a later stage.

1. **Free supply.** Release PR #35, then enable one source at a time, starting with Himalayas. Check counts, duplicates and storage after each. Settled by D-103: the text, credit and Apply link of a job always come from one source. The question was: Jobicy and Himalayas each ask that Apply goes through their own link. When copies from both merge into one job, the Apply button follows the primary source and the other is linked and credited under Sources. Confirm that this satisfies both before enabling the second one.
2. **Location and eligibility.** Country of residence, preferred countries, remote only, relocation, visa sponsorship and time zone; explained reasons for every geographic decision; filters for source, category, salary and experience.
3. **Spending guard.** A cost class for every source, a monthly maximum and a hard stop. It must exist before the first paid connector.
4. **Licensed connector.** Only after a vendor's written answer on origin and risk, and the owner's approval; employer-direct records only, with the original source kept for each job.
5. **Employer feeds.** Owner-selected employers, Nigeria and Africa first, with their permission recorded.
6. **User-submitted and social jobs.** A separate queue with the classes *Confirmed vacancy*, *Employer recruitment announcement*, *Recruiter announcement*, *Unverified opportunity*, *Expired*, *Duplicate* and *Suspicious*. Unverified items are never shown as confirmed. This covers LinkedIn and X links at no API cost.
7. **X API.** Only after stages 3 and 6, with an approved monthly budget.

## Evidence
Prices and terms: [Techmap pricing](https://jobdatafeeds.com/pricing), [Nigeria data](https://jobdatafeeds.com/data/countries/ng), [South Africa data](https://jobdatafeeds.com/data/countries/za), [FAQ](https://jobdatafeeds.com/faq), [African Union feed](https://aws.amazon.com/marketplace/pp/prodview-jmrpqgjv7awww); [TheirStack pricing](https://theirstack.com/en/pricing), [terms](https://theirstack.com/en/docs/legal/terms-and-conditions); [Fantastic.jobs](https://fantastic.jobs/api); [Coresignal](https://docs.coresignal.com/pricing); [X API](https://docs.x.com/x-api/getting-started/pricing); [Adzuna terms](https://developer.adzuna.com/docs/terms_of_service); [Himalayas API](https://himalayas.app/docs/remote-jobs-api); [Jobicy API](https://jobicy.com/jobs-rss-feed); [jobs.ly fair use](https://jobs.ly/en/developers/terms); [Jobberman terms](https://www.jobberman.com/terms); [MyJobMag feeds](https://www.myjobmag.com/feeds); [Careerjet terms](https://www.careerjet.com/partners/api/terms-and-conditions); [LinkedIn Job Posting API](https://learn.microsoft.com/en-us/linkedin/talent/job-postings/api/overview); [Neon plans](https://neon.com/docs/introduction/plans).

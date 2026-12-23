# Global job discovery: next stage

**Status: proposal.** Nothing here approves a source, starts a paid service or changes production. Prices were read on the vendors' own pages on 2026-12-23 and exclude tax. SCREED stays free for candidates.

Per-source terms are in [SOURCES.md](SOURCES.md). A connector class is not an integration: a source counts as integrated only after a verified production run.

## Where production stands (2026-12-23)
- One live source, Jobicy. First import: 1,563 fetched, 1,563 stored, 0 rejected, 453 companies.
- 17 jobs are open worldwide, 130 are limited to regions and 1,416 to named countries. **None names Nigeria.** 45 are open to candidates in Nigeria through "worldwide", EMEA or similar wording.
- The database uses 39 MB of the free 1 GB, about 18 KB for each job.

Jobicy alone does not serve Nigerian or African candidates well. African supply is the gap to close first.

## Decisions for the owner
1. **Free sources in PR #35.** Himalayas is the most useful: 1,535 remote jobs named Nigeria when it was assessed.
2. **Licensed African feed.** See the next section: the price is low, but where the jobs come from conflicts with an existing rule.
3. **Contact Jobberman, MyJobMag and HotNigerianJobs** for permission or a feed. SCREED must not contact them without the owner's approval.
4. **Spending limit.** No paid source is connected until the owner names a vendor and a monthly maximum.

## Paid data: actual prices
| Vendor | Price | What it buys | May SCREED show the jobs publicly? | Watch for |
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

### Where licensed jobs come from
Techmap collects by crawling. Its three largest Nigerian sources in November 2026 were HotNigerianJobs (8,900), Jobberman (7,800) and MyJobMag (7,400); LinkedIn is also included. Jobberman's terms prohibit automated extraction without written approval, and the owner has ruled out scraping it. Buying the same records from a third party does not give SCREED Jobberman's permission.

**Recommendation:** take only records marked as linked directly to the employer (`isDirect`), and exclude Jobberman and LinkedIn unless they agree. That removes most of the Nigerian volume, so measure what remains on the free Jobs API allowance (1,000 jobs a month) **before** paying for a feed.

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
| Greenhouse, Lever, Ashby, Recruitee | Chosen employers | Public board endpoints | Free | Each employer's permission | Built, pending | Owner picks employers |
| Adzuna | Several countries | API with key | Free tier; paid plans shown after sign-up | Public pages with credit need no licence; **pages behind a login do** | Built, pending | Matches, alerts and vacancy counts need a licence |
| Workable, SmartRecruiters, Teamtailor, Personio, Pinpoint, BambooHR | Chosen employers | Differs by system | Not confirmed | Employer permission expected | Not built | One generic employer-feed design |
| Workday, iCIMS, SuccessFactors, Oracle Recruiting | Large employers | No general public feed confirmed | Not confirmed | Employer permission expected | Not built | Licensed feed is more practical |
| Careerjet | Many countries | Free publisher API | Free, pays a revenue share | **May not build a job database or index**; needs a fixed IP address | Not suitable | SCREED stores and indexes jobs; Vercel and GitHub addresses change |
| Talent.com | 79 countries | Publisher API | Not stated | Partner approval | Not built | Live searches, 25 results a call |
| Jooble | Many countries | Partner API | Not confirmed | Terms page refused access | Not built | Ask for terms |
| Reed | UK | API with key | Not confirmed | Terms not reviewed | Not built | Review terms |
| USAJobs | US government | API with free key | Free | Terms not reviewed | Not built | Mostly for US citizens |
| LinkedIn Jobs | Global | Partner API that publishes jobs, not a search feed | n/a | LinkedIn says it is not taking new Job Posting API partners | No route today | Links submitted by users only |
| Indeed | Global | No job search API found in its current documentation | n/a | Partner approval | No route today | |
| Glassdoor, Monster, ZipRecruiter, CareerBuilder, SimplyHired, Dice, FlexJobs | Mostly US | Not confirmed | Not confirmed | Not confirmed | Not assessed | |
| Google Jobs | Global | A search feature, no listings feed | n/a | n/a | Not a source | |
| Jora, Jobrapido, Totaljobs, CV-Library, StepStone, Welcome to the Jungle, Wellfound | Europe, Australia, global | Not confirmed | Not confirmed | Not confirmed | Not assessed | |
| Jobberman, BrighterMonday | Nigeria, Ghana, Kenya, Uganda | No public API found | n/a | Jobberman prohibits extraction without written approval | Permission needed | Ask for a partnership |
| MyJobMag | Nigeria, Kenya, others | RSS and XML feeds exist | Free | Third-party terms not reviewed | Permission needed | Ask for confirmation |
| HotNigerianJobs, NgCareers, Joblist Nigeria, Fuzu, Careers24, PNet, JobMail | Africa | Not confirmed | Not confirmed | Not confirmed | Not assessed | Contact with the Jobberman group |
| Remotive | Remote | Public API | Free | Does not fit SCREED's use | Not suitable | |
| Arbeitnow | Germany, Europe | Public API | Paid for commercial use | Unclear | Not built | Ask for a price |
| ReliefWeb | Humanitarian, Africa | API with an approved name | Free | Approval needed first | Not built | Good African coverage; request approval |
| X | Global | Paid API | $0.005 per post read | Display rules not reviewed | Not built | Needs the verification pipeline and a budget |
| Facebook, Instagram, Reddit, Telegram channels | Global | Differs by platform | Not confirmed | Not confirmed | Not assessed | User-submitted links first |

## Build order
Each stage is its own pull request with tests, and nothing is activated by merging a later stage.

1. **Free supply.** Release PR #35, then enable one source at a time, starting with Himalayas. Check counts, duplicates and storage after each.
2. **Location and eligibility.** Country of residence, preferred countries, remote only, relocation, visa sponsorship and time zone; explained reasons for every geographic decision; filters for source, category, salary and experience.
3. **Spending guard.** A cost class for every source, a monthly maximum and a hard stop. It must exist before the first paid connector.
4. **Licensed connector.** Measured on a free allowance first, employer-direct records only, with the original source kept for each job.
5. **Employer feeds.** Owner-selected employers, Nigeria and Africa first, with their permission recorded.
6. **User-submitted and social jobs.** A separate queue with the classes *Confirmed vacancy*, *Employer recruitment announcement*, *Recruiter announcement*, *Unverified opportunity*, *Expired*, *Duplicate* and *Suspicious*. Unverified items are never shown as confirmed. This covers LinkedIn and X links at no API cost.
7. **X API.** Only after stages 3 and 6, with an approved monthly budget.

## Evidence
Prices and terms: [Techmap pricing](https://jobdatafeeds.com/pricing), [Nigeria data](https://jobdatafeeds.com/data/countries/ng), [South Africa data](https://jobdatafeeds.com/data/countries/za), [FAQ](https://jobdatafeeds.com/faq), [African Union feed](https://aws.amazon.com/marketplace/pp/prodview-jmrpqgjv7awww); [TheirStack pricing](https://theirstack.com/en/pricing), [terms](https://theirstack.com/en/legal/terms-of-service); [Fantastic.jobs](https://fantastic.jobs/api); [Coresignal](https://docs.coresignal.com/pricing); [X API](https://docs.x.com/x-api/getting-started/pricing); [Adzuna terms](https://developer.adzuna.com/docs/terms_of_service); [Careerjet terms](https://www.careerjet.com/partners/api/terms-and-conditions); [LinkedIn Job Posting API](https://learn.microsoft.com/en-us/linkedin/talent/job-postings/api/overview); [Neon plans](https://neon.com/docs/introduction/plans).

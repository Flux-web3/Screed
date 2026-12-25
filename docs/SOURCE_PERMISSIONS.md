# Source permissions

What a job source must allow before SCREED may import from it, and how each kind of permission is handled. The sources themselves, with the finding and evidence for each, are in [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md). This is a reading of published terms, not legal advice.

## Rules
1. SCREED is free for candidates. No paid API, licence, proxy or scraping service is used.
2. A source is imported automatically only if its publisher's own terms, API documentation or feed page allow SCREED's use: storing jobs, matching them and showing them publicly.
3. A public page or an open endpoint is not permission. Neither is a `robots.txt` that allows crawling.
4. SCREED never works around a login, paywall, CAPTCHA, bot check, rate limit or address block. If a site refuses a request, the answer is recorded and the site is left alone.
5. When a feed page and the site's general terms disagree, the stricter one applies until the publisher answers.
6. The publisher's link, credit and removal rules are part of the permission. If SCREED cannot follow them, the source is not enabled.

## Classes
| Class (`Permission`) | Meaning | What SCREED does |
|---|---|---|
| Permitted | Published terms allow the use, free, without a key | Connector and approval in code. It stays off until an operator switches it on |
| Permitted with a free key | The same, but the publisher issues a free key or token | As above, and it cannot run before the owner has added the key |
| Employer permission | The endpoint shows one employer's jobs; the employer must agree | Reusable connector; each employer is approved separately |
| Permission needed | Terms are silent, unclear or contradictory, or ask for consent | Connector may be built and tested, but stays off. Some are listed in `OPEN_PERMISSIONS`: see below |
| Terms not verified | Terms could not be found or read | As above if the feed is usable, otherwise no connector |
| Paid licence | Only a paid plan allows the use | Not used |
| Prohibited | Terms forbid automated copying or republishing | Never automated |

For every class below "permitted", candidates can still add a vacancy themselves. That is [draft PR #38](https://github.com/Flux-web3/Screed/pull/38), which is not in production.

## Built while the permission is open
A key in `OPEN_PERMISSIONS` (`ingestion/approvals.py`) has a tested connector, but its publisher has not confirmed SCREED's use. Such a source:

- is off, is not scheduled, and shows as `permission_open` in every operator view;
- can be switched on only with `"acknowledge_open_permission": true`, which records that the owner took the decision knowing this. It does not turn the open question into a permission;
- keeps showing the open question while it runs.

The recommendation is to ask first. A source whose publisher forbids the use is never on this list.

## Listed on the owner's decision
A key in `OWNER_DECISIONS` belongs to a publisher or employer that has **not** agreed. By the owner's decision of 25 December 2026 (D-140) its jobs are shown like a search result: the facts, at most 200 characters of text, the publisher's name, and the link where people read the advert and apply. Rules 2 and 3 above do not hold for these eight sources; 4 and 6 do. The owner explicitly asked for this also where the publisher's terms forbid it, as MyJobNigeria's do, and will obtain the permission (D-146).

| Right | MyJobMag | MyJobNigeria | Hot Nigerian Jobs, Jobzilla | NELEX | Moniepoint, Flutterwave, Kuda |
|---|---|---|---|---|---|
| Store the facts | Not answered | **Forbidden without permission** | Not stated | Not stated | Not answered |
| Show an extract | Not answered | **Forbidden**: none is shown | `robots.txt` allows short extracts | None is shown | Not answered |
| Show the full text | Not done | Not done | Not done | Not done | Not done |
| Credit and link | Always | Always | Always | Always | The employer's own page |
| Structured data for search engines | Off | Off | Off | Off | Off |
| Telegram alerts | Off for all sources | Off | Off | Off | Off |
| Asked in writing | The owner sends the request | The owner sends it | The owner sends it | Not yet | The owner sends it to Moniepoint |

**When one agrees,** move its key out of `OWNER_DECISIONS` into `APPROVED_SOURCES` (an employer: `EMPLOYER_AUTHORIZATIONS`) in a reviewed change; the full text then follows with the next import. **When one refuses or asks for removal,** switch it off with `"take_down": true` the same day (`OPERATIONS.md`), then remove its key.

## Withheld until there is written permission
A key in `WITHHELD_SOURCES` has a tested connector and never runs. That is `remoteok`, by the owner's decision of 24 December 2026. The switch answers 409 with the reason, with or without `acknowledge_open_permission`, and logs the refused request. The schedule, a retry, "run now", the command line and a row switched on in the data do not start it either. To approve it, record Remote OK's written permission as described below. It has to cover commercial use, republication, attribution and application links. Then move the key to `APPROVED_SOURCES` in a reviewed change.

## Permitted, but held back
Permission is necessary, not sufficient. `pythonorg` may be shown, but part of its links lead nowhere, so its key is not in `APPROVED_SOURCES`. The switch refuses it like any source without approval (409), also with `acknowledge_open_permission`: there is no open permission to acknowledge. To approve it, check that its links work, then add the key in a reviewed change and remove `held_back` from its record in `feed_boards.py`.

## Recording a permission
**A publisher or employer agrees in writing.** Record it in the pull request that adds the approval:

- who gave it, for which site or board, on what date, and where the original message is kept (never paste private correspondence into the repository);
- what it covers: storage, public display, alerts, structured data;
- any conditions: credit text, link rules, refresh limits, removal on request, an end date.

- **A job board's publisher:** add the source key to `APPROVED_SOURCES` in `apps/api/src/screed_api/ingestion/approvals.py`.
- **An employer:** add an `EmployerAuthorization` to `EMPLOYER_AUTHORIZATIONS` in the same file. It names the recruiting system and the board, so no other setting is needed. After `expires_on` the board no longer runs, and the operator health check reports an enabled source without approval until someone switches it off.

```python
EMPLOYER_AUTHORIZATIONS = (
    EmployerAuthorization(
        family="pinpoint",
        board=EmployerBoard(token="examplecorp", company="Example Corp"),
        given_on=date(2027, 1, 5),
        evidence="Owner's mailbox, 2027-01-05",
    ),
)
```

Merging that change is the owner's approval. There is no way to approve a source from the console or the database.

**A publisher withdraws it.** Switch the source off at once (`POST /v1/admin/sources/{source_key}/status`, with the reason), then remove the key from `APPROVED_SOURCES`. With `"take_down": true` the same request also takes its listings down: the text and links go, and jobs that no other source lists are closed. Saved jobs and applications are never deleted with a source.

## Contacts that need the owner's approval first
SCREED does not write to a publisher without the owner's decision. The open questions, most useful first:

| Publisher | Question |
|---|---|
| MyJobMag (Nigeria, Ghana, Kenya, South Africa) | May SCREED import the aggregate feed? Its terms allow passing on the alerts it sends and do not mention the feed. The Nigerian site is listed meanwhile (D-140) |
| Hot Nigerian Jobs, Jobzilla | Does the public RSS feed allow a job board to store and show the jobs? Listed meanwhile (D-140) |
| MyJobNigeria | Written permission, which its terms require. Listed meanwhile without any of its text (D-140) |
| Moniepoint, Flutterwave, Kuda | May SCREED show the jobs of their own career pages in full? Listed meanwhile (D-140) |
| Jobberman, BrighterMonday | A partner feed; their terms forbid copying without written approval |
| Moledao | An API or feed; none is documented |
| We Work Remotely | Does "anyone can use the feed" include job boards, given that the API terms are narrower? |
| CryptoJobsList | Access to its partner feed (application form) |
| UN Careers | About 510 current jobs worldwide, but the site terms allow only non-commercial use. May a free job search show them with a link? |
| Working Nomads, Get on Board, VueJobs, Golangprojects, WordPress Jobs | The feed or API is public and says nothing about job boards. May SCREED store and show the jobs, commercially, with credit and a link? |
| DevITjobs (UK, US), GermanTechJobs, SwissDevJobs | The same question; one publisher runs all four |
| Nature Careers, Science Careers, EURAXESS | The same question; the adverts belong to the institutions |
| NHS Jobs, MyCareersFuture | Which licence covers the public vacancy data? |
| Jobweb Kenya, Jobweb Ghana, The Ugandan Jobline, Vacancy Mail | The same question as for Hot Nigerian Jobs |

A text for the owner to send, to be adapted to each publisher (see also [Remote OK](SOURCES.md#permission-request-remote-ok)):

> Hello, SCREED helps people find jobs, on a website and in a Telegram Mini App. It is free for candidates. We would like to include the jobs from your public feed. May we (1) use it in a commercial service, (2) store the jobs and show the title, employer, description and location on our website, in the Mini App and in job alerts, (3) read it a few times a day? Every job would name you as its source and link to its page on your site, also for applying. We do not pass jobs on to other job boards. Are there conditions or fees? Thank you.

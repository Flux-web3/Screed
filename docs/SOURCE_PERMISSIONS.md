# Source permissions

What a job source must allow before SCREED may import from it, and how each kind of permission is handled. The sources themselves, with the finding and evidence for each, are in [SOURCE_INVENTORY.md](SOURCE_INVENTORY.md). This is a reading of published terms, not legal advice.

## Rules
1. SCREED is free for candidates. No paid API, licence, proxy or scraping service is used.
2. A source is imported only if its publisher's own terms, API documentation or feed page allow SCREED's use: storing jobs, matching them and showing them publicly.
3. A public page or an open endpoint is not permission. Neither is a `robots.txt` that allows crawling.
4. SCREED never works around a login, paywall, CAPTCHA, bot check, rate limit or address block. If a site refuses a request, the answer is recorded and the site is left alone.
5. When a feed page and the site's general terms disagree, the stricter one applies until the publisher answers.
6. The publisher's link, credit and removal rules are part of the permission. If SCREED cannot follow them, the source is not enabled.

## Classes
| Class (`Permission`) | Meaning | What SCREED does |
|---|---|---|
| Permitted | Published terms allow the use, free, without a key | Connector and approval in code; an operator switches it on |
| Permitted with a free key | The same, but the publisher issues a free key or token | As above; it cannot run until the owner has added the key |
| Employer permission | The endpoint shows one employer's jobs; the employer must agree | Reusable connector; each employer is approved separately |
| Permission needed | Terms are silent, unclear or contradictory, or ask for consent | Connector may be built and tested, but stays off until the publisher answers |
| Terms not verified | Terms could not be found or read | No connector |
| Paid licence | Only a paid plan allows the use | Not used |
| Prohibited | Terms forbid automated copying or republishing | Never automated |

For every class below "permitted", candidates can still add a vacancy themselves. That belongs to the career release, which is not in production yet.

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

Merging that change is the owner's approval. It starts nothing: an operator then switches the source on. There is no way to approve a source from the console or the database.

**A publisher withdraws it.** Switch the source off at once (`POST /v1/admin/sources/{source_key}/status`, with the reason), then remove the key from `APPROVED_SOURCES`. Stored jobs stay until the owner decides whether to delete them. Saved jobs and applications are never deleted with a source.

## Contacts that need the owner's approval first
SCREED does not write to a publisher without the owner's decision. The open questions, most useful first:

| Publisher | Question |
|---|---|
| MyJobMag (Nigeria, Ghana, Kenya, South Africa) | May SCREED import the aggregate feed, given that its terms forbid redistributing the service? |
| Hot Nigerian Jobs | Does the public RSS feed allow a job board to store and show the jobs? |
| Jobberman, BrighterMonday | A partner feed; their terms forbid copying without written approval |
| Moledao | An API or feed; none is documented |
| We Work Remotely | Does "anyone can use the feed" include job boards, given that the API terms are narrower? |
| CryptoJobsList | Access to its partner feed (application form) |

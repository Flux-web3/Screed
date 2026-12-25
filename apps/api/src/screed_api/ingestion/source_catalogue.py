"""Every job source SCREED has looked at, with its permission and progress.

This is the record of source research. It approves and enables nothing: only
``approvals.APPROVED_SOURCES`` and the operator's switch decide what runs. The
operator console shows it next to live figures, and ``docs/SOURCE_INVENTORY.md``
is generated from it::

    python -m screed_api.ingestion.source_catalogue > ../../docs/SOURCE_INVENTORY.md
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from enum import IntEnum, StrEnum

from screed_api.ingestion.approvals import APPROVED_SOURCES, OPEN_PERMISSIONS, OWNER_DECISIONS
from screed_api.ingestion.connectors.feed_boards import BOARDS
from screed_api.ingestion.readiness import PROVIDERS


class Stage(IntEnum):
    """How far a source has come. Stages 7 (enabled) and 8 (verified in
    production) are facts about a deployment, so they are read from the database;
    see :func:`current_stage`."""

    DISCOVERED = 1
    RESEARCHED = 2
    ENDPOINT_VERIFIED = 3
    ACCESS_ASSESSED = 4
    IMPLEMENTED = 5
    TESTED = 6
    ENABLED = 7
    PRODUCTION_VERIFIED = 8


STAGE_LABELS = {
    Stage.DISCOVERED: "Discovered",
    Stage.RESEARCHED: "Researched",
    Stage.ENDPOINT_VERIFIED: "Public endpoint or feed verified",
    Stage.ACCESS_ASSESSED: "Access and permitted use assessed",
    Stage.IMPLEMENTED: "Implementation complete",
    Stage.TESTED: "Tests passed",
    Stage.ENABLED: "Enabled for automated ingestion",
    Stage.PRODUCTION_VERIFIED: "Verified in production",
}


class Permission(StrEnum):
    PERMITTED = "permitted"
    PERMITTED_WITH_KEY = "permitted_with_key"
    EMPLOYER = "employer_permission"
    ASK = "permission_needed"
    UNVERIFIED = "terms_not_verified"
    PAID = "paid_licence"
    PROHIBITED = "prohibited"


PERMISSION_LABELS = {
    Permission.PERMITTED: "Permitted",
    Permission.PERMITTED_WITH_KEY: "Permitted; needs a free key",
    Permission.EMPLOYER: "Each employer must agree",
    Permission.ASK: "Publisher must confirm or agree",
    Permission.UNVERIFIED: "Terms not found or not readable",
    Permission.PAID: "Needs a paid licence",
    Permission.PROHIBITED: "Terms forbid automated copying",
}


class Category(StrEnum):
    WEB3_AI = "web3_ai"
    GLOBAL = "global_remote"
    AFRICA = "africa"
    COUNTRY = "country_public"
    ATS = "employer_systems"
    SOCIAL = "social_community"


CATEGORY_LABELS = {
    Category.WEB3_AI: "Web3, crypto and AI",
    Category.GLOBAL: "Global and remote boards",
    Category.AFRICA: "African boards",
    Category.COUNTRY: "Country and public-sector sources",
    Category.ATS: "Employer career systems",
    Category.SOCIAL: "Social and community",
}

CAPTURE = "Candidates add the vacancy themselves (link, text, screenshot or file)"
OWN_FEED = "The employer's own feed, with their permission; or candidates add the vacancy"
OWN_PAGE = "Applicants go to the source's own page for the job"
EMPLOYER_PAGE = "Applicants go to the employer's own posting"
NOT_STATED = "Not stated"


@dataclass(frozen=True)
class CatalogueEntry:
    key: str
    name: str
    url: str
    category: Category
    coverage: str
    access: str
    permission: Permission
    stage: Stage
    #: What the terms say, or what is missing.
    finding: str
    cost: str = "Free"
    authentication: str = "None"
    attribution: str = NOT_STATED
    apply_link: str = OWN_PAGE
    retention: str = NOT_STATED
    #: What works without automated access.
    alternative: str = CAPTURE
    #: Page the finding rests on.
    evidence: str | None = None
    reviewed_on: str = "2026-12-24"
    #: ``ConnectorDescriptor.provider_family`` once a connector exists.
    family: str | None = None
    #: Last production import that was checked by hand, for the generated document.
    production_check: str | None = None

    def __post_init__(self) -> None:
        if (self.stage >= Stage.IMPLEMENTED) != (self.family is not None):
            raise ValueError(f"{self.key}: a connector family goes with stage 5 or later")
        if self.stage > Stage.TESTED:
            raise ValueError(f"{self.key}: stages 7 and 8 come from the database")
        if self.family is not None and self.family not in PROVIDERS:
            raise ValueError(f"{self.key}: no readiness record for {self.family!r}")


C, P, S = Category, Permission, Stage


def _web3() -> Iterable[CatalogueEntry]:
    e = CatalogueEntry
    yield e(
        "web3career",
        "web3.career",
        "https://web3.career",
        C.WEB3_AI,
        "Web3 jobs worldwide",
        "JSON API with a personal token",
        P.PERMITTED_WITH_KEY,
        S.TESTED,
        "The API documentation lets sites show the jobs if they link with the given apply_url, unchanged and followed.",
        authentication="Free token from web3.career/web3-jobs-api",
        attribution="Followed link; never nofollow",
        apply_link="The API's apply_url, unmodified",
        evidence="https://docs.bondex.app/api-reference",
        family="web3career",
    )
    yield e(
        "cryptojobslist",
        "CryptoJobsList",
        "https://cryptojobslist.com",
        C.WEB3_AI,
        "Crypto jobs worldwide",
        "RSS; API by application",
        P.ASK,
        S.ACCESS_ASSESSED,
        "The RSS feed is marked all rights reserved and API access is by application. crypto.jobs now redirects here.",
        authentication="API access is granted on application",
        evidence="https://cryptojobslist.com/api-access",
    )
    yield e(
        "moledao",
        "Moledao",
        "https://moledao.io",
        C.WEB3_AI,
        "Web3 jobs, mostly Asia",
        "Website only; no feed or API found",
        P.ASK,
        S.ACCESS_ASSESSED,
        "Terms forbid display, distribution or reproduction without prior written consent.",
        evidence="https://moledao.io/terms",
    )
    yield e(
        "remote3",
        "Remote3",
        "https://www.remote3.co",
        C.WEB3_AI,
        "Remote Web3 jobs",
        "Website only",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Personal, non-commercial use only; no republishing and no competing site.",
        evidence="https://www.remote3.co/terms",
    )
    yield e(
        "cryptocurrencyjobs",
        "Cryptocurrency Jobs",
        "https://cryptocurrencyjobs.co",
        C.WEB3_AI,
        "Crypto jobs worldwide",
        "Website",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "No commercial use, bulk republishing or scraping.",
        evidence="https://cryptocurrencyjobs.co/terms/",
    )
    yield e(
        "laborx",
        "LaborX",
        "https://laborx.com",
        C.WEB3_AI,
        "Crypto-paid freelance and full-time work",
        "Website",
        P.UNVERIFIED,
        S.RESEARCHED,
        "The terms page returned an error, and no feed was found.",
    )
    yield e(
        "blockchainworks",
        "Blockchain Works",
        "https://blockchain.works-hub.com",
        C.WEB3_AI,
        "Blockchain developer jobs",
        "Website",
        P.UNVERIFIED,
        S.DISCOVERED,
        "No feed or API terms were found.",
    )


def _global() -> Iterable[CatalogueEntry]:
    e = CatalogueEntry
    yield e(
        "jobicy",
        "Jobicy",
        "https://jobicy.com",
        C.GLOBAL,
        "Remote jobs worldwide, mostly United States",
        "JSON API",
        P.PERMITTED,
        S.TESTED,
        "Free for commercial job boards. The paid option only adds direct employer links, which SCREED does not use.",
        attribution="Credit Jobicy with a link",
        retention="No limit; keep listings in sync",
        apply_link="The original job page on Jobicy",
        evidence="https://jobicy.com/jobs-rss-feed",
        family="jobicy",
        production_check="2026-12-24 01:43 UTC",
    )
    yield e(
        "himalayas",
        "Himalayas",
        "https://himalayas.app",
        C.GLOBAL,
        "Remote jobs worldwide; SCREED reads worldwide jobs and jobs open to Nigeria, Ghana, Kenya and South Africa",
        "JSON API",
        P.PERMITTED,
        S.TESTED,
        "Job boards may show the jobs without asking. They must not be passed on to other boards or Google Jobs.",
        attribution="Name Himalayas with a visible link",
        apply_link="The API's applicationLink",
        evidence="https://himalayas.app/terms",
        family="himalayas",
    )
    yield e(
        "remoteok",
        "Remote OK",
        "https://remoteok.com",
        C.GLOBAL,
        "Remote jobs, mostly United States",
        "JSON API",
        P.ASK,
        S.TESTED,
        "The API's own notice asks for a followed link and a mention. It does not mention commercial use or storage.",
        attribution="Followed link and a mention; never the logo",
        evidence="https://remoteok.com/api",
        family="remoteok",
    )
    yield e(
        "weworkremotely",
        "We Work Remotely",
        "https://weworkremotely.com",
        C.GLOBAL,
        "Remote jobs worldwide",
        "RSS",
        P.ASK,
        S.TESTED,
        "Its two pages disagree: the feed page lets anyone use the feed with credit, the API terms forbid copying or storing its data.",
        attribution="Links must credit We Work Remotely",
        evidence="https://weworkremotely.com/remote-job-rss-feed",
        family="weworkremotely",
    )
    yield e(
        "remotefirstjobs",
        "Remote First Jobs",
        "https://remotefirstjobs.com",
        C.GLOBAL,
        "Remote jobs worldwide, including African countries",
        "JSON API",
        P.PERMITTED,
        S.TESTED,
        "The API rules are written permission to show the jobs on a job board. No onward feeds and no Google Jobs markup.",
        attribution="Name Remote First Jobs as the source",
        apply_link="The job's page on Remote First Jobs",
        evidence="https://remotefirstjobs.com/jobs-api",
        family="remotefirstjobs",
    )
    yield e(
        "realworkfromanywhere",
        "Real Work From Anywhere",
        "https://www.realworkfromanywhere.com",
        C.GLOBAL,
        "Jobs open to people anywhere in the world",
        "RSS",
        P.PERMITTED,
        S.TESTED,
        "'Can I show the jobs on my own site or app? Yes, you don't need to ask first.'",
        attribution="Link each job to its page there; do not claim a partnership",
        apply_link="The feed's link, unchanged",
        evidence="https://www.realworkfromanywhere.com/rss-feeds",
        family="realworkfromanywhere",
    )
    yield e(
        "remotive",
        "Remotive",
        "https://remotive.com",
        C.GLOBAL,
        "Remote jobs",
        "JSON API",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Jobs may not sit behind sign-up or be passed to third parties, which SCREED's matching and alerts would do.",
        attribution="Credit and link",
        evidence="https://remotive.com/remote-jobs/api",
    )
    yield e(
        "arbeitnow",
        "Arbeitnow",
        "https://www.arbeitnow.com",
        C.GLOBAL,
        "Germany and Europe",
        "JSON API",
        P.PAID,
        S.ACCESS_ASSESSED,
        "Personal use only; commercial use is for a monthly fee.",
        cost="Monthly fee for commercial use",
        evidence="https://www.arbeitnow.com/terms",
    )
    yield e(
        "fourdayweek",
        "4 day week",
        "https://4dayweek.io",
        C.GLOBAL,
        "Reduced-hours jobs",
        "JSON API",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "The API licence forbids filling a competing job board.",
        evidence="https://4dayweek.io/terms",
    )
    yield e(
        "adzuna",
        "Adzuna",
        "https://www.adzuna.com",
        C.GLOBAL,
        "Country by country; the list could not be verified",
        "JSON API with a key",
        P.PAID,
        S.TESTED,
        "Matches, alerts and vacancy counts need a licence agreement.",
        cost="Licence for SCREED's use",
        authentication="App ID and key",
        attribution="'Adzuna' label on every advert",
        apply_link="Adzuna's redirect link",
        evidence="https://developer.adzuna.com/docs/terms_of_service",
        family="adzuna",
        reviewed_on="2026-12-23",
    )
    yield e(
        "jobspresso",
        "Jobspresso",
        "https://jobspresso.co",
        C.GLOBAL,
        "Remote jobs",
        "RSS",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Non-commercial use only; no public display.",
        evidence="https://jobspresso.co/terms-and-conditions/",
    )
    yield e(
        "nodesk",
        "NoDesk",
        "https://nodesk.co",
        C.GLOBAL,
        "Remote jobs",
        "RSS",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Terms forbid republishing its information in bulk.",
        evidence="https://nodesk.co/legal/terms/",
    )
    yield e(
        "landingjobs",
        "Landing.Jobs",
        "https://landing.jobs",
        C.GLOBAL,
        "Technology jobs in Europe",
        "JSON API",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Terms forbid copying and republishing.",
        evidence="https://landing.jobs/tos",
    )
    yield e(
        "authenticjobs",
        "Authentic Jobs",
        "https://authenticjobs.com",
        C.GLOBAL,
        "Design and web jobs",
        "RSS",
        P.ASK,
        S.ACCESS_ASSESSED,
        "Terms do not mention use of the feed.",
        evidence="https://authenticjobs.com/terms/",
    )
    yield e(
        "themuse",
        "The Muse",
        "https://www.themuse.com",
        C.GLOBAL,
        "Mostly United States",
        "JSON API",
        P.UNVERIFIED,
        S.RESEARCHED,
        "The API terms page refuses automated reading.",
    )
    yield e(
        "careerjet",
        "Careerjet",
        "https://www.careerjet.com",
        C.GLOBAL,
        "Many countries",
        "Publisher search API",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Publishers may not build a job database or index, and need a fixed IP address.",
        reviewed_on="2026-12-23",
    )
    yield e(
        "jooble",
        "Jooble",
        "https://jooble.org",
        C.GLOBAL,
        "Many countries",
        "Partner API",
        P.UNVERIFIED,
        S.RESEARCHED,
        "The terms page refuses automated reading.",
        authentication="Key on request",
    )
    yield e(
        "talentcom",
        "Talent.com",
        "https://www.talent.com",
        C.GLOBAL,
        "79 countries",
        "Publisher API",
        P.ASK,
        S.RESEARCHED,
        "Publishers need approval, and the API only answers live searches.",
        authentication="Partner approval",
        reviewed_on="2026-12-23",
    )
    yield e(
        "reed",
        "Reed",
        "https://www.reed.co.uk",
        C.GLOBAL,
        "United Kingdom",
        "JSON API with a key",
        P.ASK,
        S.ACCESS_ASSESSED,
        "The published terms do not cover showing API results on another job board.",
        authentication="Free API key",
        evidence="https://www.reed.co.uk/policies",
    )
    prohibited = [
        ("indeed", "Indeed", "https://www.indeed.com", "Global", "Personal, non-commercial use only; no job search API.", "https://www.indeed.com/legal"),
        ("dice", "Dice", "https://www.dice.com", "United States technology jobs", "Terms forbid automated retrieval and indexing.", "https://www.dice.com/about/terms-and-conditions"),
        ("monster", "Monster", "https://www.monster.com", "Mostly United States", "Terms forbid robots and data extraction.", "https://www.monster.com/inside/terms-of-use"),
        ("jora", "Jora", "https://jora.com", "Australia and others", "Personal, non-commercial use only; no republishing.", "https://au.jora.com/cms/terms-of-service"),
        ("wellfound", "Wellfound", "https://wellfound.com", "Startups, global", "Terms forbid collecting content or competing use.", "https://wellfound.com/terms"),
        ("wttj", "Welcome to the Jungle", "https://www.welcometothejungle.com", "Europe and United States", "Terms forbid copying or scraping any part.", "https://www.welcometothejungle.com/en/pages/terms"),
    ]  # fmt: skip
    for key, name, url, coverage, finding, evidence in prohibited:
        yield e(key, name, url, C.GLOBAL, coverage, "Website only", P.PROHIBITED, S.ACCESS_ASSESSED,
                finding, evidence=evidence)  # fmt: skip
    unread = [
        ("flexjobs", "FlexJobs", "https://www.flexjobs.com", "Remote jobs, mostly United States", "Paid membership for candidates; the terms page did not load."),
        ("glassdoor", "Glassdoor", "https://www.glassdoor.com", "Global", "The terms page refuses automated reading."),
        ("ziprecruiter", "ZipRecruiter", "https://www.ziprecruiter.com", "Mostly United States", "The terms page refuses automated reading."),
        ("careerbuilder", "CareerBuilder", "https://www.careerbuilder.com", "United States", "The terms page was not found."),
        ("simplyhired", "SimplyHired", "https://www.simplyhired.com", "United States", "The terms page refuses automated reading."),
        ("jobrapido", "Jobrapido", "https://www.jobrapido.com", "58 countries", "The terms page was not found."),
        ("totaljobs", "Totaljobs, CV-Library and StepStone", "https://www.totaljobs.com", "United Kingdom and Europe", "The terms page was not found."),
    ]  # fmt: skip
    for key, name, url, coverage, finding in unread:
        yield e(key, name, url, C.GLOBAL, coverage, "No public feed found", P.UNVERIFIED, S.RESEARCHED,
                finding)  # fmt: skip


def _africa() -> Iterable[CatalogueEntry]:
    e = CatalogueEntry
    yield e(
        "myjobmag",
        "MyJobMag",
        "https://www.myjobmag.com",
        C.AFRICA,
        "Nigeria, Kenya, Ghana, South Africa",
        "XML aggregate feeds and RSS",
        P.ASK,
        S.TESTED,
        "It publishes aggregate feeds and a website widget. Its terms only grant redistribution of 'the service (alerts) we send to you'.",
        evidence="https://www.myjobmag.com/feeds/",
        family="myjobmag",
    )
    yield e(
        "hotnigerianjobs",
        "Hot Nigerian Jobs",
        "https://www.hotnigerianjobs.com",
        C.AFRICA,
        "Nigeria",
        "RSS",
        P.ASK,
        S.TESTED,
        "It publishes a feed of about 280 jobs, but no terms page.",
        evidence="https://www.hotnigerianjobs.com/feed/rss.xml",
        family="hotnigerianjobs",
    )
    employers = [
        ("greenhouse-moniepoint", "Moniepoint", "https://job-boards.greenhouse.io/moniepoint", "Greenhouse"),
        ("bamboohr-flutterwavego", "Flutterwave", "https://flutterwavego.bamboohr.com/careers", "BambooHR"),
        ("workable-kuda", "Kuda", "https://apply.workable.com/kuda", "Workable"),
    ]  # fmt: skip
    for key, name, url, system in employers:
        yield e(key, name, url, C.AFRICA, "The employer's own jobs, most of them in Nigeria",
                f"Its public board on {system}", P.EMPLOYER, S.TESTED,
                "The employer has not been heard. SCREED keeps the facts, a short extract and the link.",
                apply_link=EMPLOYER_PAGE, evidence=url, family=key.partition("-")[0])  # fmt: skip
    yield e(
        "ngojobsinafrica",
        "NGO Jobs in Africa",
        "https://ngojobsinafrica.com",
        C.AFRICA,
        "NGO jobs across Africa",
        "RSS",
        P.ASK,
        S.ACCESS_ASSESSED,
        "Its terms only grant redistribution of the alerts it sends.",
        evidence="https://ngojobsinafrica.com/terms-and-conditions/",
    )
    yield e(
        "jobberman",
        "Jobberman",
        "https://www.jobberman.com",
        C.AFRICA,
        "Nigeria and Ghana",
        "Website only",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Clause 22 forbids automated extraction without written approval. NgCareers now redirects here.",
        alternative="A written agreement with Jobberman; or candidates add the vacancy",
        evidence="https://www.jobberman.com/terms",
    )
    yield e(
        "ngcareers",
        "NgCareers",
        "https://ngcareers.com",
        C.AFRICA,
        "Nigeria",
        "Redirects to Jobberman",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Same operator and rules as Jobberman.",
        evidence="https://www.jobberman.com/terms",
    )
    yield e(
        "brightermonday",
        "BrighterMonday",
        "https://www.brightermonday.co.ke",
        C.AFRICA,
        "Kenya and Uganda",
        "Website only",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "No scraping or republishing without written consent.",
        alternative="A written agreement; or candidates add the vacancy",
        evidence="https://www.brightermonday.co.ke/terms",
    )
    yield e(
        "pnet",
        "PNet",
        "https://www.pnet.co.za",
        C.AFRICA,
        "South Africa",
        "Website only",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Terms forbid reproducing or distributing its data.",
        evidence="https://www.pnet.co.za/about-us/general-terms-conditions",
    )
    yield e(
        "dpsa",
        "DPSA vacancy circular",
        "https://www.dpsa.gov.za/newsroom/psvc/",
        C.AFRICA,
        "South African public service",
        "Weekly documents, no feed",
        P.ASK,
        S.RESEARCHED,
        "Vacancies are published as documents. Reuse terms are not stated.",
    )
    rest = [
        ("fuzu", "Fuzu", "https://www.fuzu.com", "Kenya, Uganda, Nigeria", "Website only", S.RESEARCHED, "The terms page refuses automated reading; a search excerpt says scraping is not allowed."),
        ("careers24", "Careers24", "https://www.careers24.com", "South Africa", "Website only", S.RESEARCHED, "The site refuses automated reading."),
        ("jobmail", "JobMail", "https://www.jobmail.co.za", "South Africa", "Website only", S.RESEARCHED, "No terms page was found."),
        ("joblistnigeria", "Joblist Nigeria", "https://joblistnigeria.com", "Nigeria", "RSS, last updated June 2025", S.ENDPOINT_VERIFIED, "The feed is out of date and there are no terms."),
        ("corporatestaffing", "Corporate Staffing Services", "https://www.corporatestaffing.co.ke", "Kenya", "RSS", S.ENDPOINT_VERIFIED, "No terms on reuse were found."),
        ("jobsinghana", "Jobs in Ghana", "https://www.jobsinghana.com", "Ghana", "Website only", S.DISCOVERED, "No terms page was found."),
        ("ethiojobs", "Ethiojobs", "https://ethiojobs.net", "Ethiopia", "Website only", S.DISCOVERED, "No terms page was found."),
        ("greatzimjobs", "GreatZim Jobs", "https://www.greatzimjobs.com", "Zimbabwe", "Not reachable", S.DISCOVERED, "The site did not answer."),
    ]  # fmt: skip
    for key, name, url, coverage, access, stage, finding in rest:
        yield e(key, name, url, C.AFRICA, coverage, access, P.UNVERIFIED, stage, finding)


def _country() -> Iterable[CatalogueEntry]:
    e = CatalogueEntry
    yield e(
        "jobsly",
        "jobs.ly",
        "https://jobs.ly",
        C.COUNTRY,
        "Libya",
        "XML feed",
        P.PERMITTED,
        S.TESTED,
        "The feed is published for job-board aggregators. Applicants must never be charged.",
        attribution="'Jobs from jobs.ly' with a link",
        evidence="https://jobs.ly",
        family="jobsly",
        reviewed_on="2026-12-23",
    )
    yield e(
        "platsbanken",
        "Platsbanken",
        "https://arbetsformedlingen.se/platsbanken",
        C.COUNTRY,
        "Sweden",
        "JSON API",
        P.PERMITTED,
        S.TESTED,
        "'Ads are licensed under CC0.'",
        attribution="Not required; given anyway",
        retention="No limit",
        evidence="https://jobsearch.api.jobtechdev.se",
        family="platsbanken",
        reviewed_on="2026-12-23",
    )
    yield e(
        "nav",
        "NAV Arbeidsplassen",
        "https://arbeidsplassen.nav.no",
        C.COUNTRY,
        "Norway",
        "JSON feed",
        P.PERMITTED_WITH_KEY,
        S.ACCESS_ASSESSED,
        "Anyone may republish, but an advert must be removed or changed at once when NAV does so, and SCREED would have to inform the contact persons named in it. Imports every few hours cannot meet that, so there is no connector.",
        authentication="Free token, by email to NAV",
        apply_link="The advert's application link or source",
        retention="Remove as soon as the feed marks an advert inactive",
        evidence="https://arbeidsplassen.nav.no/vilkar-api",
    )
    yield e(
        "usajobs",
        "USAJOBS",
        "https://www.usajobs.gov",
        C.COUNTRY,
        "United States federal jobs, mostly for US citizens",
        "JSON API with a key",
        P.PERMITTED_WITH_KEY,
        S.TESTED,
        "Commercial redistribution is allowed without approval. No government seal and no implied affiliation.",
        authentication="Free API key",
        apply_link="The official announcement on USAJOBS",
        evidence="https://developer.usajobs.gov/guides/terms-of-service",
        family="usajobs",
    )
    yield e(
        "reliefweb",
        "ReliefWeb",
        "https://reliefweb.int/jobs",
        C.COUNTRY,
        "Humanitarian jobs, strong in Africa",
        "JSON API for approved names",
        P.ASK,
        S.ACCESS_ASSESSED,
        "Needs an approved application name. The site terms allow personal, non-commercial use only.",
        authentication="Approved application name",
        evidence="https://reliefweb.int/terms-conditions",
    )
    yield e(
        "wadifainfo",
        "Wadifa Info",
        "https://www.wadifa-info.com",
        C.COUNTRY,
        "Morocco: public-service recruitment",
        "JSON API, no key",
        P.ASK,
        S.RESEARCHED,
        "Others describe its API as CC BY 4.0, commercial use included. Its own site refuses automated reading, so a person has to read the licence and confirm that the feed may be read by a server.",
        attribution="'Source : Wadifa Info' with a link, by that description",
        evidence="https://www.wadifa-info.com/en/api",
    )
    yield e(
        "africanunion",
        "African Union",
        "https://jobs.au.int",
        C.COUNTRY,
        "African Union bodies, mostly in Addis Ababa, Nairobi and other seats",
        "RSS",
        P.ASK,
        S.RESEARCHED,
        "Its robots.txt asks robots to stay away from the path of the feed, and no terms on reuse were found. It needs the Commission's agreement.",
        evidence="https://jobs.au.int/robots.txt",
    )
    yield e(
        "unjobnet",
        "UNjobnet",
        "https://www.unjobnet.org",
        C.COUNTRY,
        "United Nations and NGO jobs",
        "Website only",
        P.PROHIBITED,
        S.ACCESS_ASSESSED,
        "Terms forbid collecting job listings in bulk.",
        evidence="https://www.unjobnet.org/terms",
    )
    rest = [
        ("devnetjobs", "DevNetJobs", "https://devnetjobs.org", "Development jobs worldwide", "Website only", P.UNVERIFIED, S.DISCOVERED, "No terms on reuse were found."),
        ("impactpool", "Impactpool, Devex and UN Jobs", "https://www.impactpool.org", "International organisations", "Website only", P.UNVERIFIED, S.RESEARCHED, "The sites refuse automated reading."),
        ("bundesagentur", "Bundesagentur für Arbeit", "https://www.arbeitsagentur.de/jobsuche/", "Germany", "Unofficial API", P.PROHIBITED, S.ACCESS_ASSESSED, "The site's terms forbid robots and similar technology, and the API is not offered to third parties."),
        ("francetravail", "France Travail", "https://francetravail.io", "France", "JSON API with an account", P.UNVERIFIED, S.DISCOVERED, "The terms are shown after sign-up."),
        ("eures", "EURES", "https://eures.europa.eu", "European Union", "Website only", P.UNVERIFIED, S.RESEARCHED, "No feed or reuse terms for vacancies were found."),
        ("jobbankcanada", "Job Bank Canada", "https://www.jobbank.gc.ca", "Canada", "Monthly historical files", P.PERMITTED, S.ACCESS_ASSESSED, "Open data, but the files are past months, not current vacancies. Not useful as a source."),
    ]  # fmt: skip
    for key, name, url, coverage, access, permission, stage, finding in rest:
        yield e(key, name, url, C.COUNTRY, coverage, access, permission, stage, finding)


def _ats() -> Iterable[CatalogueEntry]:
    e = CatalogueEntry
    built = [
        ("greenhouse", "Greenhouse", "https://www.greenhouse.com", "JSON API per employer", "https://developers.greenhouse.io/job-board.html"),
        ("lever", "Lever", "https://www.lever.co", "JSON API per employer", "https://github.com/lever/postings-api"),
        ("ashby", "Ashby", "https://www.ashbyhq.com", "JSON API per employer", "https://developers.ashbyhq.com/docs/public-job-posting-api"),
        ("recruitee", "Recruitee", "https://recruitee.com", "JSON API per employer", "https://docs.recruitee.com/reference/intro-to-careers-site-api"),
    ]  # fmt: skip
    for key, name, url, access, evidence in built:
        yield e(key, name, url, C.ATS, "Whatever each employer posts", access, P.EMPLOYER, S.TESTED,
                "Public endpoint; nothing grants third parties the right to republish.",
                apply_link=EMPLOYER_PAGE, alternative=CAPTURE, evidence=evidence, family=key,
                reviewed_on="2026-12-23")  # fmt: skip
    verified = [
        ("smartrecruiters", "SmartRecruiters", "https://www.smartrecruiters.com", "JSON API per employer", "https://developers.smartrecruiters.com/docs/posting-api"),
        ("pinpoint", "Pinpoint", "https://www.pinpointhq.com", "JSON file per employer", None),
        ("personio", "Personio", "https://www.personio.com", "XML feed per employer", "https://developer.personio.de/docs/retrieving-open-job-positions"),
        ("teamtailor", "Teamtailor", "https://www.teamtailor.com", "RSS feed per employer", "https://support.teamtailor.com/en/articles/11171756-rss-feed-how-to-guide"),
        ("breezy", "Breezy HR", "https://breezy.hr", "JSON file per employer", None),
    ]  # fmt: skip
    for key, name, url, access, evidence in verified:
        yield e(key, name, url, C.ATS, "Whatever each employer posts", access, P.EMPLOYER,
                S.TESTED,
                "Public endpoint; nothing grants third parties the right to republish.",
                apply_link=EMPLOYER_PAGE, alternative=CAPTURE, evidence=evidence, family=key)  # fmt: skip
    yield e(
        "workable",
        "Workable",
        "https://www.workable.com",
        C.ATS,
        "Whatever each employer posts",
        "JSON behind each employer's careers widget",
        P.EMPLOYER,
        S.TESTED,
        "Public endpoint; nothing grants third parties the right to republish. Workable also offers employers an XML feed to share with a job board.",
        apply_link=EMPLOYER_PAGE,
        alternative=OWN_FEED,
        evidence="https://help.workable.com/hc/en-us/articles/4420464031767",
        family="workable",
    )
    yield e(
        "bamboohr",
        "BambooHR",
        "https://www.bamboohr.com",
        C.ATS,
        "Whatever each employer posts",
        "JSON behind each employer's careers page; the official API needs the employer's key",
        P.EMPLOYER,
        S.TESTED,
        "Public but undocumented; nothing grants third parties the right to republish.",
        apply_link=EMPLOYER_PAGE,
        alternative=OWN_FEED,
        family="bamboohr",
    )
    rest = [
        ("workday", "Workday", "https://www.workday.com"),
        ("icims", "iCIMS", "https://www.icims.com"),
        ("successfactors", "SAP SuccessFactors", "https://www.sap.com/products/hcm/recruiting-software.html"),
        ("oraclerecruiting", "Oracle Recruiting", "https://www.oracle.com/human-capital-management/recruiting/"),
    ]  # fmt: skip
    for key, name, url in rest:
        yield e(key, name, url, C.ATS, "Large employers", "XML feed the employer sets up for a job board",
                P.EMPLOYER, S.RESEARCHED, "No open public feed. Only the employer can create one.",
                apply_link=EMPLOYER_PAGE, alternative=OWN_FEED)  # fmt: skip


def _feeds() -> Iterable[CatalogueEntry]:
    """Boards read through one connector; what is known about each is in its record."""
    places = {
        "mycareersfuture": C.COUNTRY, "nhsjobs": C.COUNTRY, "nycjobs": C.COUNTRY,
        "teachingvacancies": C.COUNTRY, "getonboard": C.COUNTRY, "jobweb-ke": C.AFRICA,
        "jobweb-gh": C.AFRICA, "ugandanjobline": C.AFRICA, "vacancymail": C.AFRICA,
        "jobzilla": C.AFRICA, "myjobnigeria": C.AFRICA, "nelex": C.AFRICA,
    }  # fmt: skip
    for board in BOARDS:
        asked = board.commercial_use.startswith("Not confirmed")
        yield CatalogueEntry(
            board.key,
            board.name,
            f"https://{board.page_host}",
            places.get(board.key, C.GLOBAL),
            board.covers,
            "Public feed or API",
            P.ASK if asked else P.PERMITTED,
            S.TESTED,
            f"{board.commercial_use}." + (f" {board.held_back}." if board.held_back else ""),
            attribution="Name the board with a link",
            evidence=board.terms_url or board.url,
            family=board.provider_family,
        )


def _looked_at() -> Iterable[CatalogueEntry]:
    """Feeds that answer, and why no connector was built for them."""
    rows = [
        ("uncareers", "UN Careers", "https://careers.un.org", C.SOCIAL, "United Nations jobs worldwide", "RSS with about 510 jobs", P.PROHIBITED, S.ACCESS_ASSESSED, "The UN site terms allow personal, non-commercial use without redistribution. Its coverage makes it the first publisher to ask.", "https://www.un.org/en/about-us/terms-of-use"),
        ("latviavacancies", "State Employment Agency of Latvia", "https://data.gov.lv/dati/lv/dataset/vakances", C.COUNTRY, "Latvia, in Latvian", "Open data, about 1,080 vacancies", P.PERMITTED, S.ACCESS_ASSESSED, "CC0, but the data names no employer (only its registration number) and holds no job text. Not useful as a source.", "https://data.gov.lv/dati/lv/dataset/vakances"),
        ("jobadlinks", "JobTech JobAd Links", "https://links.api.jobtechdev.se", C.COUNTRY, "Sweden", "JSON API", P.PERMITTED, S.ACCESS_ASSESSED, "Links to adverts on other Swedish sites, mostly those Platsbanken already holds. It gives no job text.", None),
        ("czechvacancies", "Czech Labour Office", "https://data.mpsv.cz", C.COUNTRY, "Czechia, in Czech", "One file of 17 MB compressed", P.UNVERIFIED, S.ENDPOINT_VERIFIED, "The whole country comes in one file, larger than a run may read.", None),
        ("nofluffjobs", "No Fluff Jobs", "https://nofluffjobs.com", C.GLOBAL, "Technology jobs in Central Europe", "JSON answer of 125 MB", P.UNVERIFIED, S.ENDPOINT_VERIFIED, "The answer is larger than a run may read, and no terms for it were found.", None),
        ("epso", "EU Careers (EPSO)", "https://eu-careers.europa.eu", C.COUNTRY, "European Union institutions", "RSS", P.UNVERIFIED, S.ENDPOINT_VERIFIED, "The feed holds news and competitions, not vacancies with an employer and a closing date.", None),
        ("opportunitiesforafricans", "Opportunities for Africans", "https://www.opportunitiesforafricans.com", C.AFRICA, "Africa", "RSS", P.UNVERIFIED, S.ENDPOINT_VERIFIED, "Mostly scholarships and grants, not jobs.", None),
        ("unjobs", "UNjobs", "https://unjobs.org", C.SOCIAL, "International organisations", "Website only", P.UNVERIFIED, S.RESEARCHED, "The site blocks automated reading, which SCREED does not work around.", None),
    ]  # fmt: skip
    for key, name, url, category, coverage, access, permission, stage, finding, evidence in rows:
        yield CatalogueEntry(
            key, name, url, category, coverage, access, permission, stage, finding,
            evidence=evidence,
        )  # fmt: skip


def _social() -> Iterable[CatalogueEntry]:
    e = CatalogueEntry
    rows = [
        ("linkedin", "LinkedIn", "https://www.linkedin.com/jobs/", "Partner API that only publishes jobs", P.PROHIBITED, S.ACCESS_ASSESSED, "Terms forbid scraping, and no search feed is offered.", "https://www.linkedin.com/legal/user-agreement", "Free"),
        ("x", "X", "https://x.com", "Paid API", P.PAID, S.ACCESS_ASSESSED, "Scraping is forbidden, and reading posts is charged per post.", "https://x.com/en/tos", "$0.005 per post read"),
        ("reddit", "Reddit", "https://www.reddit.com", "API; commercial use needs written approval", P.PAID, S.RESEARCHED, "Terms forbid commercial use of the data API without written approval, and Reddit may charge for it.", "https://redditinc.com/policies/data-api-terms", "Not published"),
        ("telegram", "Public Telegram channels", "https://telegram.org", "No feed; bots read only channels that add them", P.PROHIBITED, S.ACCESS_ASSESSED, "Terms forbid scraping.", "https://telegram.org/tos", "Free"),
        ("hackernews", "Hacker News, Who is hiring", "https://news.ycombinator.com", "JSON API", P.ASK, S.ACCESS_ASSESSED, "The API is open, but the site's terms forbid copying its content without permission.", "https://www.ycombinator.com/legal/", "Free"),
        ("announcements", "Company announcements and community posts", "https://screed-flux-build.vercel.app", "No single feed", P.UNVERIFIED, S.RESEARCHED, "Each needs checking that the vacancy is real before it counts as a job.", None, "Free"),
    ]  # fmt: skip
    for key, name, url, access, permission, stage, finding, evidence, cost in rows:
        yield e(key, name, url, C.SOCIAL, "Global", access, permission, stage, finding,
                cost=cost, evidence=evidence)  # fmt: skip


CATALOGUE: tuple[CatalogueEntry, ...] = tuple(
    sorted(
        (
            *_web3(),
            *_global(),
            *_africa(),
            *_country(),
            *_ats(),
            *_social(),
            *_feeds(),
            *_looked_at(),
        ),
        key=lambda entry: (
            list(Category).index(entry.category),
            -entry.stage,
            entry.name.casefold(),
        ),
    )
)


def approved_in_code(entry: CatalogueEntry) -> bool:
    """Whether a connector of this family may run once it is switched on."""
    return entry.family is not None and any(
        key in (entry.key, entry.family) or key.startswith(f"{entry.family}-")
        for key in APPROVED_SOURCES - OWNER_DECISIONS.keys()
    )


def on_owner_decision(entry: CatalogueEntry) -> bool:
    """Whether the owner lists it as a search result without the publisher's agreement."""
    return entry.key in OWNER_DECISIONS or (
        entry.category is not Category.ATS
        and entry.family is not None
        and any(key.startswith(f"{entry.family}-") for key in OWNER_DECISIONS)
    )


class Group(IntEnum):
    """Where a source stands in the expansion roadmap."""

    READY = 1
    BUILT_NOT_APPROVED = 2
    AWAITING_PERMISSION = 3
    PAID = 4
    UNSUITABLE = 5
    OWNER_DECISION = 6


GROUP_LABELS = {
    Group.READY: "Ready and permitted",
    Group.BUILT_NOT_APPROVED: "Implemented but not approved for activation",
    Group.AWAITING_PERMISSION: "Awaiting permission",
    Group.PAID: "Requires paid access and therefore excluded",
    Group.UNSUITABLE: "Technically or legally unsuitable",
    Group.OWNER_DECISION: "Search results only, on the owner's decision without the publisher's "
    "agreement",
}


def group(entry: CatalogueEntry) -> Group:
    if entry.permission is Permission.PAID:
        return Group.PAID
    if approved_in_code(entry):
        return Group.READY
    if on_owner_decision(entry):
        return Group.OWNER_DECISION
    if entry.family is not None:
        return Group.BUILT_NOT_APPROVED
    if entry.permission is Permission.PROHIBITED:
        return Group.UNSUITABLE
    if entry.permission in (Permission.ASK, Permission.EMPLOYER):
        return Group.AWAITING_PERMISSION
    # Free to use yet not built, or nothing usable was found: the finding says why.
    return Group.UNSUITABLE


def _roadmap() -> list[str]:
    lines = [
        "## Roadmap",
        "",
        "Every source below is off until an operator switches it on. Only Jobicy is on in "
        "production.",
        "",
    ]
    for number in Group:
        members = [entry for entry in CATALOGUE if group(entry) is number]
        lines += [f"### {number.value}. {GROUP_LABELS[number]} ({len(members)})", ""]
        if number is Group.BUILT_NOT_APPROVED:
            lines += [
                "Sources marked `*` can run if the owner decides so without the publisher's "
                "answer, with an explicit acknowledgement. The others cannot run at all: the "
                "switch refuses them until a reviewed code change approves them.",
                "",
            ]
        for entry in members:
            openly = entry.family is not None and any(
                key == entry.family or key.startswith(f"{entry.family}-") or key == entry.key
                for key in OPEN_PERMISSIONS
            )
            mark = "`*`" if number is Group.BUILT_NOT_APPROVED and openly else ""
            lines.append(f"- **{entry.name}**{mark} ({entry.coverage}): {entry.finding}")
        lines.append("")
    return lines


def current_stage(entry: CatalogueEntry, *, enabled: bool, verified: bool) -> Stage:
    """The stage in this deployment: 7 and 8 come from its ``sources`` rows."""
    if entry.stage < Stage.TESTED or not enabled:
        return entry.stage
    return Stage.PRODUCTION_VERIFIED if verified else Stage.ENABLED


def markdown() -> str:
    """``docs/SOURCE_INVENTORY.md``."""
    documented = {
        entry.key: Stage.PRODUCTION_VERIFIED if entry.production_check else entry.stage
        for entry in CATALOGUE
    }
    counts = Counter(documented.values())
    lines = [
        "# Source inventory",
        "",
        "<!-- Generated from apps/api/src/screed_api/ingestion/source_catalogue.py. Do not edit:",
        "     python -m screed_api.ingestion.source_catalogue > ../../docs/SOURCE_INVENTORY.md -->",
        "",
        f"Every job source SCREED has looked at: {len(CATALOGUE)} in all. It records what each "
        "publisher's own pages say and how far the work has come. The operator console shows the "
        "same list with live figures (`GET /v1/admin/sources/catalogue`).",
        "",
        "Rules behind the permission column: [SOURCE_PERMISSIONS.md](SOURCE_PERMISSIONS.md). How "
        "connectors work: [SOURCE_INTEGRATION.md](SOURCE_INTEGRATION.md).",
        "",
        "Adding a vacancy by link, text, screenshot or file is built in draft pull request #38 and "
        "is not in production yet.",
        "",
        "| Status | Sources |",
        "|---|---|",
        *[f"| {stage.value}. {STAGE_LABELS[stage]} | {counts[stage]} |" for stage in Stage],
        "",
        "Status 7 is set by a deployment, not by this document. A source marked **Approved** "
        "may run once an operator switches it on. Nothing switches itself on.",
        "",
    ]
    lines += _roadmap()
    for category in Category:
        lines += [f"## {CATEGORY_LABELS[category]}", ""]
        for entry in (e for e in CATALOGUE if e.category is category):
            stage = documented[entry.key]
            enablement = (
                "Enabled in production"
                if entry.production_check
                else "Approved; off"
                if approved_in_code(entry)
                else "Not enabled"
            )
            lines += [
                f"### [{entry.name}]({entry.url})",
                "",
                "| | |",
                "|---|---|",
                f"| Status | {stage.value}. {STAGE_LABELS[stage]} |",
                f"| Enabled | {enablement} |",
                f"| Permission | {PERMISSION_LABELS[entry.permission]} |",
                f"| Finding | {entry.finding} |",
                f"| Coverage | {entry.coverage} |",
                f"| Access | {entry.access} |",
                f"| Cost | {entry.cost} |",
                f"| Authentication | {entry.authentication} |",
                f"| Attribution | {entry.attribution} |",
                f"| Application link | {entry.apply_link} |",
                f"| Retention and reuse limits | {entry.retention} |",
                f"| Last successful run | {entry.production_check or 'None'} |",
                f"| Without automated access | {entry.alternative} |",
                f"| Reviewed | {entry.reviewed_on}"
                + (f", [source]({entry.evidence})" if entry.evidence else "")
                + " |",
                "",
            ]
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    print(markdown(), end="")

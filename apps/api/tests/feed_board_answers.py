"""One invented entry for each board of ``connectors/feed_boards.py``, in the shape
its publisher sends (seen on 2026-12-24). ``answer(key, text)`` puts ``text`` in the
job description. Names of posters are included to show that they are never read."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from xml.sax.saxutils import escape

POSTER = "poster.zqleak"


def rss(title: str, link: str, text: str, **more: str) -> str:
    fields = {"title": title, "link": link, "guid": link, "dc:creator": POSTER} | more
    fields.setdefault("pubDate", "Wed, 23 Dec 2026 18:54:48 +0100")
    body = "".join(f"<{k}>{escape(v)}</{k}>" for k, v in fields.items() if v)
    return (
        '<rss xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>Feed</title>'
        f"<item>{body}<description>{escape(text)}</description></item></channel></rss>"
    )


def teaching(text: str) -> dict[str, Any]:
    return {
        "links": {"next": None},
        "data": [
            {
                "title": "Teaching Assistant",
                "datePosted": "2026-12-24",
                "description": f"<p>{text}</p>",
                "employmentType": ["PART_TIME"],
                "jobLocation": {"address": {"addressLocality": "Dartford"}},
                "baseSalary": {"value": {"value": "£26,016.00 - £27,274", "unitText": "YEAR"}},
                "url": "https://teaching-vacancies.service.gov.uk/jobs/teaching-assistant-1",
                "hiringOrganization": {"name": "Example Primary Academy"},
                "validThrough": "2027-01-15T09:00:00+00:00",
            }
        ],
    }


def nyc(text: str) -> list[dict[str, Any]]:
    return [
        {
            "job_id": "810170",
            "agency": "EXAMPLE AGENCY",
            "business_title": "Clerk",
            "full_time_part_time_indicator": "F",
            "salary_range_from": "41000",
            "salary_range_to": "52000.5",
            "salary_frequency": "Annual",
            "job_description": text,
            "minimum_qual_requirements": "A diploma.",
            "posting_date": "2026-12-07T00:00:00.000",
            "post_until": "06-JAN-2027",
        }
    ]


def onboard(text: str) -> dict[str, Any]:
    named = {"data": {"attributes": {"name": "Empresa Ejemplo"}}}
    return {
        "data": [
            {
                "id": "dev-1",
                "attributes": {
                    "title": "Desarrollador",
                    "description": f"<p>{text}</p>",
                    "countries": ["Brasil"],
                    "remote_modality": "hybrid",
                    "published_at": 1797463867,
                    "company": named,
                    "seniority": {"data": {"attributes": {"name": "Senior"}}},
                },
                "links": {"public_url": "https://www.getonbrd.com/jobs/dev-1"},
            }
        ]
    }


def devit(text: str) -> list[dict[str, Any]]:
    job = {
        "_id": "d1",
        "jobUrl": "Example-Engineer",
        "name": "Engineer",
        "company": "Example Ltd",
        "actualCity": "Leeds",
        "workplace": "remote",
        "remoteType": "onlycountry",
        "jobType": "Full-Time",
        "annualSalaryFrom": 50000,
        "annualSalaryTo": 60000,
        "technologies": ["Python"],
        "activeFrom": "2026-12-16T00:00:00.000+01:00",
        "isPaused": False,
    }
    return [job, {**job, "_id": "d2", "isPaused": True}]


def nhs(text: str) -> str:
    return (
        "<nhsJobs><vacancyDetails><id>1</id><reference>C1-26-1</reference><title>Nurse</title>"
        f"<description>{escape(text)}</description><employer>Example NHS Trust</employer>"
        "<type>Permanent</type><salary>£30.27</salary><closeDate>2027-01-07</closeDate>"
        "<postDate>2026-07-07T16:22:37.450927298</postDate>"
        "<url>https://beta.jobs.nhs.uk/candidate/jobadvert/C1-26-1</url>"
        "<locations><location>Poole, BH15 2JB</location></locations></vacancyDetails></nhsJobs>"
    )


def singapore(text: str) -> dict[str, Any]:
    return {
        "results": [
            {
                "uuid": "u1",
                "title": "Cook",
                "description": f"<p>{text}</p>",
                "postedCompany": {"name": "EXAMPLE PTE. LTD."},
                "employmentTypes": [{"employmentType": "Full Time"}],
                "salary": {"minimum": 3200, "maximum": 4000, "type": {"salaryType": "Monthly"}},
                "metadata": {
                    "createdBy": POSTER,
                    "originalPostingDate": "2026-12-24",
                    "expiryDate": "2027-01-23",
                    "jobDetailsUrl": "https://www.mycareersfuture.gov.sg/job/food/cook-u1",
                },
            }
        ]
    }


def nelex(text: str = "", *, posted: str | None = None, pay: str = "85000 - 90000 /") -> str:
    """One page that is both the list and the advert: the connector reads each its own way."""
    day = posted or datetime.now(UTC).strftime("%b %d, %Y")
    return f"""<div class="job-list"><h6 class="company"><a href="#">National Electronic Labour
    Exchange</a></h6><h4><a href="https://nelex.gov.ng/job/clerk-at-example">Clerk at Example &amp;
    Sons</a></h4><a href="#"><i data-feather="map-pin"></i> <small>Lagos</small></a>
    <a href="#"><i data-feather="clock"></i>Full Time</a></div>
    <a href="#"><i data-feather="clock"></i>{day}</a><span>(NGN) {pay} Monthly</span><p>{text}</p>
    <a href="https://nelex.gov.ng/jobs?page=2">2</a>"""


def answer(key: str, text: str = "Build things.") -> Any:
    """The board's answer, or ``None`` for one that gives no job text."""
    science = "job/12834735/faculty-position/?TrackID=12&utm_source=rss"
    return {
        "teachingvacancies": lambda: teaching(text),
        "nycjobs": lambda: nyc(text),
        "pythonorg": lambda: rss(
            "Backend Engineer, Data, Example, Inc.",
            "https://www.python.org/jobs/8239/",
            f"Berlin, Berlin, Germany <p>{text}</p>",
        ),
        "workingnomads": lambda: [
            {
                "url": "https://www.workingnomads.com/job/go/1/",
                "title": "Data Engineer",
                "description": f"<p>{text}</p>",
                "company_name": "Example",
                "location": "USA, South Africa",
                "pub_date": "2026-12-21T14:42:35-05:00",
            }
        ],
        "golangprojects": lambda: rss(
            "Engineer (Go) @ Example",
            "https://www.golangprojects.com/engineer.html",
            f"Copenhagen, Denmark - {text}",
        ),
        "wordpressjobs": lambda: rss(
            "Developer", "https://jobs.wordpress.net/job/developer/", f"<p>{text}</p>"
        ),
        "vuejobs": lambda: rss(
            "R&amp;D Developer",
            "https://vuejobs.com/jobs/developer?utm_source=rssfeed",
            "<p><strong>Employer:</strong> Example AG</p><p><strong>Location:</strong> "
            f"Lubbock, TX, US</p> <p>{text}</p>",
        ),
        "getonboard": lambda: onboard(text),
        "devitjobs-uk": lambda: devit(text),
        "devitjobs-us": lambda: devit(text),
        "devitjobs-de": lambda: devit(text),
        "devitjobs-ch": lambda: devit(text),
        "nhsjobs": lambda: nhs(text),
        "mycareersfuture": lambda: singapore(text),
        "euraxess": lambda: rss(
            "Researcher",
            "https://euraxess.ec.europa.eu/jobs/486220",
            text,
            **{"dc:creator": "University of Example"},
        ),
        "naturecareers": lambda: rss(
            "Example University: Faculty: Biology",
            f"https://www.nature.com/naturecareers/{science}",
            text,
        ),
        "sciencecareers": lambda: rss(
            "Example University: Professor", f"https://jobs.sciencecareers.org/{science}", text
        ),
        "vacancymail": lambda: rss(
            "Matron - Expiry Date: 2027-01-02",
            "https://vacancymail.co.zw/jobs/matron-1/",
            text,
            pubDate="",
        ),
        "jobweb-ke": lambda: rss(
            "Team Lead at Example Ltd", "https://jobwebkenya.com/jobs/team-lead/", f"<p>{text}</p>"
        ),
        "jobweb-gh": lambda: rss(
            "Engineer at Reputable Company",
            "https://jobwebghana.com/jobs/engineer/",
            f"<p>{text}</p>",
        ),
        "ugandanjobline": lambda: rss(
            "Store Incharge Jobs – Example Packaging",
            "https://theugandanjobline.com/2026/12/store-incharge.html",
            f"<p>Duty Station: Kampala, Uganda</p><p>{text}</p>",
        ),
        "djangojobs": lambda: rss(
            "Data Engineer at Example Energy",
            "https://djangojobs.net/jobs/data-engineer",
            f"<p>{text}</p>",
            company="Example Energy",
            location="Lagos, Nigeria",
            work_mode="hybrid",
            employment_type="Full-time",
            category="Data",
        ),
        "elixirjobs": lambda: rss(
            "Elixir Engineer",
            "https://elixirjobs.net/offers/elixir-engineer",
            "<font>Job place: Remote</font><br /><font>Job type: Full time</font><br />"
            f"<font>Job location: Remote, Europe</font><br /><p>{text}</p>",
        ),
        "authenticjobs": lambda: rss(
            "Designer, Look at Me at Example Studio",
            "https://authenticjobs.com/job/1/example-designer/",
            text,
        ),
        "cryptojobslist": lambda: rss(
            "Rust Engineer",
            "https://cryptojobslist.com/jobs/rust-engineer-at-example",
            f"<p>{text}</p>",
            pubDate="",
            location="Lagos, Nigeria",
            **{"dc:creator": "Example Labs"},
        ),
        "jobzilla": lambda: rss(
            "Social Media Manager at Example Ltd",
            "https://www.jobzilla.ng/jobs/social-media-manager-369182",
            f"<p>{text}</p><p>Location: Ibadan - Oyo</p>",
            pubDate="2026-12-23 11:00:43",
        ),
        "myjobnigeria": lambda: rss(
            "Receptionist via Example Recruiters – Lokogoma, Abuja",
            "https://www.myjobnigeria.com/jobs/receptionist-example/",
            f"<p>{text}</p>",
        ),
        "nelex": lambda: nelex(text),
    }[key]()

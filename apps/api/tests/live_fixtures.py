"""Sanitized provider responses for connector tests.

Shapes follow each provider's official documentation (see docs/SOURCES.md);
employers, people and identifiers are fictional and no live API is contacted.
These records exist only inside tests and are never loaded into a catalogue.
"""

from __future__ import annotations

import copy
from typing import Any

GREENHOUSE_BOARD: dict[str, Any] = {
    "jobs": [
        {
            "id": 4012345,
            "internal_job_id": 2011111,
            "title": "Senior Backend Engineer",
            "updated_at": "2026-12-15T10:55:28-05:00",
            "first_published": "2026-12-10T09:00:00Z",
            "requisition_id": "ENG-104",
            "location": {"name": "Lagos, Nigeria"},
            "absolute_url": "https://boards.greenhouse.io/examplecorp/jobs/4012345",
            "language": "en",
            "metadata": None,
            "content": (
                "&lt;p&gt;Build &lt;strong&gt;payment&lt;/strong&gt; APIs.&lt;/p&gt;"
                "&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;li&gt;PostgreSQL&lt;/li&gt;&lt;/ul&gt;"
                "&lt;script&gt;alert(1)&lt;/script&gt;"
            ),
            "departments": [{"id": 1, "name": "Engineering", "parent_id": None, "child_ids": []}],
            "offices": [{"id": 9, "name": "Lagos", "location": "Lagos, Nigeria"}],
        },
        {
            "id": 4012346,
            "internal_job_id": 2011112,
            "title": "Data Analyst",
            "updated_at": "2026-12-16T08:00:00Z",
            "location": {"name": "Remote - Africa"},
            "absolute_url": "https://boards.greenhouse.io/examplecorp/jobs/4012346",
            "content": "&lt;p&gt;Analyse things.&lt;/p&gt;",
            "departments": [],
            "offices": [],
        },
        {
            "id": 4012347,
            "title": "Office Manager",
            "updated_at": "2026-12-16T08:00:00Z",
            "location": {"name": "Nairobi (Hybrid)"},
            "absolute_url": "javascript:alert(1)",
        },
    ],
    "meta": {"total": 3},
}

LEVER_POSTINGS: list[dict[str, Any]] = [
    {
        "id": "5ac21346-8e0c-4494-8e7a-3eb92ff77901",
        "text": "Product Designer",
        "categories": {
            "location": "Accra",
            "commitment": "Full-time",
            "team": "Design",
            "department": "Product",
            "allLocations": ["Accra", "Lagos"],
        },
        "country": "GH",
        "workplaceType": "hybrid",
        "salaryRange": {
            "currency": "USD",
            "interval": "per-year-salary",
            "min": 40000,
            "max": 55000,
        },
        "hostedUrl": "https://jobs.lever.co/acme/5ac21346-8e0c-4494-8e7a-3eb92ff77901",
        "applyUrl": "https://jobs.lever.co/acme/5ac21346-8e0c-4494-8e7a-3eb92ff77901/apply",
        "descriptionPlain": "Design delightful products.",
        "lists": [{"text": "Requirements", "content": "<li>Figma</li><li>Research</li>"}],
        "additionalPlain": "We value diversity.",
        "createdAt": 1765200000000,
    },
    {
        "id": "5ac21346-8e0c-4494-8e7a-3eb92ff77902",
        "text": "Support Specialist",
        "categories": {"location": "Remote", "commitment": "Contract (6 months)"},
        "country": None,
        "workplaceType": "unspecified",
        "hostedUrl": "https://jobs.lever.co/acme/5ac21346-8e0c-4494-8e7a-3eb92ff77902",
        "descriptionPlain": "Help customers.",
    },
    {
        "id": "5ac21346-8e0c-4494-8e7a-3eb92ff77903",
        "text": "Platform Engineer",
        "categories": {"location": "Cape Town", "commitment": "Part-time"},
        "country": "ZA",
        "workplaceType": "on-site",
        "salaryRange": {"currency": "ZAR", "interval": "per-month-salary", "min": 0, "max": 0},
        "hostedUrl": "https://jobs.lever.co/acme/5ac21346-8e0c-4494-8e7a-3eb92ff77903",
        "descriptionPlain": "Run the platform.",
    },
]

ADZUNA_SEARCH: dict[str, Any] = {
    "__CLASS__": "Adzuna::API::Response::JobSearchResults",
    "count": 2,
    "mean": 410000,
    "results": [
        {
            "__CLASS__": "Adzuna::API::Response::Job",
            "id": "4400000001",
            "title": "<strong>Accountant</strong>",
            "description": "Prepare monthly accounts for a growing firm…",
            "created": "2026-12-14T07:00:00Z",
            "redirect_url": "https://www.adzuna.co.za/land/ad/4400000001?se=abc&utm_medium=api&utm_source=x",
            "company": {
                "__CLASS__": "Adzuna::API::Response::Company",
                "display_name": "Example Ledger (Pty) Ltd",
            },
            "location": {
                "__CLASS__": "Adzuna::API::Response::Location",
                "display_name": "Johannesburg, Gauteng",
                "area": ["South Africa", "Gauteng", "Johannesburg"],
            },
            "salary_min": 360000,
            "salary_max": 420000,
            "salary_is_predicted": "1",
            "contract_time": "full_time",
            "contract_type": "permanent",
            "category": {
                "__CLASS__": "Adzuna::API::Response::Category",
                "label": "Accounting & Finance Jobs",
                "tag": "accounting-finance-jobs",
            },
        },
        {
            "__CLASS__": "Adzuna::API::Response::Job",
            "id": 4400000002,
            "title": "Warehouse Supervisor",
            "description": "Lead a team.",
            "created": "2026-12-15T07:00:00Z",
            "redirect_url": "https://www.adzuna.co.za/land/ad/4400000002",
            "company": {"display_name": "Example Logistics"},
            "location": {
                "display_name": "Durban",
                "area": ["South Africa", "KwaZulu-Natal", "Durban"],
            },
            "contract_type": "contract",
        },
    ],
}

JOBICY_PAGE_1: dict[str, Any] = {
    "apiVersion": "2",
    "friendlyNotice": "Please ensure Jobicy is clearly credited with a direct link to the source.",
    "jobCount": 2,
    "hasMore": True,
    "nextCursor": "eyJvZmZzZXQiOjJ9",
    "success": True,
    "jobs": [
        {
            "id": 169998,
            "url": "https://jobicy.com/jobs/169998-enterprise-sales-engineer",
            "jobSlug": "169998-enterprise-sales-engineer",
            "jobTitle": "Enterprise Sales Engineer",
            "companyName": "Example Security Inc",
            "companySlug": "example-security",
            "jobIndustry": ["Sales"],
            "jobType": ["Full-Time"],
            "jobGeo": "EMEA",
            "jobLevel": "Senior",
            "jobDescription": "<p>Sell <b>secure</b> software.</p><style>p{}</style>",
            "pubDate": "2026-12-18T11:46:47+00:00",
            "expiryDate": "2027-01-18T23:59:59+00:00",
            "salaryMin": 90000,
            "salaryMax": 120000,
            "salaryCurrency": "EUR",
            "salaryPeriod": "yearly",
        },
        {
            "id": 169999,
            "url": "https://jobicy.com/jobs/169999-content-writer",
            "jobTitle": "Content Writer",
            "companyName": "Example Media",
            "jobType": ["Full-Time", "Contract"],
            "jobGeo": "Anywhere",
            "jobDescription": "<p>Write.</p>",
            "pubDate": "2026-12-18T10:00:00+00:00",
        },
    ],
}

JOBICY_PAGE_2: dict[str, Any] = {
    "hasMore": False,
    "nextCursor": None,
    "success": True,
    "jobs": [
        {
            "id": 170001,
            "url": "https://jobicy.com/jobs/170001-qa-engineer",
            "jobTitle": "QA Engineer",
            "companyName": "Example Apps",
            "jobType": ["Contract"],
            "jobGeo": "Africa",
            "jobDescription": "<p>Test apps.</p>",
            "pubDate": "2026-12-17T10:00:00+00:00",
            "expiryDate": "2027-01-17T23:59:59+00:00",
        }
    ],
}


def copy_of(value: Any) -> Any:
    return copy.deepcopy(value)

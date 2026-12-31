"""Which titles are a match and which are not, case by case (D-168, D-184).

``same``: the role itself. ``partial``: part of it, shown lower. ``related``: a close role.
``no``: another role; the job is not offered, whatever else about it fits.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from screed_api import geo
from screed_api.ingestion.connectors.common import who_may_apply
from screed_api.intelligence import roles
from screed_api.matching.engine import (
    DEFAULT_CONFIG,
    JobFacts,
    evaluate,
    related_titles,
    title_similarity,
)
from screed_api.preferences import Criteria

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)

EXACT = [
    ("Product Manager", "Product Manager", "same"),
    ("Accountant", "Accountant", "same"),
    ("Registered Nurse", "registered nurse", "same"),
    ("Executive Assistant", "Executive Assistant", "same"),
    ("Executive Assistant", "Executive Assistant to the CEO", "same"),
    ("Administrative Officer", "Admin Officer", "same"),
    ("Storekeeper", "Store Keeper", "same"),
]
SYNONYMS = [
    ("Software Engineer", "Software Developer", "same"),
    ("HR Manager", "Human Resources Manager", "same"),
    ("CTO", "Chief Technology Officer", "same"),
    ("Driver", "Chauffeur", "same"),
    ("Full Stack Developer", "Fullstack Engineer", "same"),
    ("Administrative Assistant", "Admin Assistant", "same"),
    ("Software Engineer", "Programmer", "related"),
    ("HR Manager", "People Operations Manager", "related"),
    ("Customer Support Specialist", "Customer Experience Associate", "related"),
    ("Sales Executive", "Business Development Executive", "related"),
    ("Sales Executive", "Sales & Marketing Officer", "related"),
    ("Business Development Manager", "Sales Manager", "related"),
    ("Social Media Manager", "Community Manager", "related"),
    ("Community Manager", "Social Media Strategist", "related"),
    ("Virtual Assistant", "Remote Executive Assistant", "related"),
    ("Procurement Officer", "Purchasing Officer", "related"),
    ("Supply Chain Manager", "Logistics Manager", "related"),
    ("Data Analyst", "Business Intelligence Analyst", "related"),
    ("Data Scientist", "Machine Learning Scientist", "related"),
    ("Blockchain Developer", "Smart Contract Engineer", "related"),
    ("Technical Writer", "Documentation Specialist", "related"),
    # The same field, under another name for the same position.
    ("IT Support Officer", "IT Support Specialist", "related"),
    ("IT Support Officer", "2nd Line IT Support Engineer / Analyst", "related"),
    ("HR Officer", "HR Executive", "related"),
    ("Customer Service Representative", "Customer Experience Officer", "related"),
    ("Procurement Officer", "Senior Purchaser", "related"),
    ("Loan Officer", "Loan Specialist - Lagos", "related"),
]
SENIORITY = [
    ("Product Manager", "Senior Product Manager", "same"),
    ("Product Manager", "Sr. Product Manager", "same"),
    ("Product Manager", "Principal Product Manager", "same"),
    ("Product Manager", "Associate Product Manager", "same"),
    ("Product Manager", "Product Manager II", "same"),
    ("Senior Software Engineer", "Software Engineer", "same"),
    ("Junior Accountant", "Senior Accountant", "same"),
    ("Product Manager", "Head of Product", "partial"),
    ("Product Manager", "Director of Product", "partial"),
    ("Marketing Manager", "Marketing Director", "partial"),
]
INDUSTRIES = [
    ("Product Manager", "Product Manager (Fintech)", "same"),
    ("Product Manager", "Insurance Product Manager", "same"),
    ("Product Manager", "Digital Product Manager - Healthcare", "same"),
    ("Project Manager", "Construction Project Manager", "same"),
    ("Accountant", "Hotel Accountant", "same"),
    ("Sales Executive", "Real Estate Sales Executive", "same"),
    ("Construction Manager", "Construction Site Manager", "same"),
    ("Sales Manager", "Regional Manager, Sales", "same"),
    ("Sales Executive", "Medical Sales Representative", "related"),
]
PRODUCT_MANAGERS = [
    ("Product Manager", "Technical Product Manager", "same"),
    ("Product Manager", "AI Product Manager", "same"),
    ("Product Manager", "Product Manager - Machine Learning Platform", "same"),
    ("Product Manager", "Telemarketer / Product Manager", "same"),
    ("Technical Product Manager", "Senior Technical Product Manager", "same"),
    ("AI Product Manager", "Product Manager, AI", "same"),
    ("Technical Product Manager", "Product Manager", "partial"),
    ("Technical Product Manager", "AI Product Manager", "partial"),
    ("AI Product Manager", "Product Manager", "partial"),
    ("AI Product Manager", "Technical Product Manager", "partial"),
    ("Product Manager", "Product Marketing Manager", "partial"),
    ("Product Manager", "Product Owner", "related"),
    ("Technical Product Manager", "Senior Technical Product Owner", "related"),
    ("AI Product Manager", "Project Manager", "related"),
    ("Product Lead", "Head of Product", "same"),
    # "Technical" and "AI" say what kind of product manager. Alone they connect nothing.
    ("Technical Product Manager", "Technical Program Manager", "no"),
    ("Technical Product Manager", "Technical Account Manager", "no"),
    ("Technical Product Manager", "Technical Manager", "no"),
    ("AI Product Manager", "AI Manager", "no"),
    ("AI Product Manager", "AI Engineer", "no"),
    # "Product" says what another role works on.
    ("Product Manager", "Customer Success Manager, Product", "no"),
    ("Product Manager", "Engineering Manager, Product Engineering", "no"),
    ("Product Manager", "Business Manager, Product Pricing", "no"),
    ("Product Manager", "Product Counsel", "no"),
    ("Product Lead", "Lead Product Designer, Growth", "no"),
    ("Product Lead", "Senior Data Scientist, Product", "no"),
]
SAME_INDUSTRY_ONLY = [
    ("Accountant", "Bank Teller", "no"),
    ("Accountant", "Financial Advisor", "no"),
    ("Accountant", "Account Officer", "no"),
    ("Nurse", "Hospital Administrator", "no"),
    ("Nurse", "Nurse Recruiter", "no"),
    ("Medical Officer", "Medical Sales Representative", "no"),
    ("Teacher", "School Accountant", "no"),
    ("Software Engineer", "IT Support Officer", "no"),
    ("Software Engineer", "Sales Engineer", "no"),
    ("Project Manager", "Property Manager", "no"),
    ("Driver", "Business Driver Analyst", "no"),
    ("Construction Manager", "Retail Store Manager", "no"),
    ("Sales Executive", "Sales Training Officer", "no"),
    ("Executive Assistant", "Sales Executive", "no"),
    ("Executive Assistant", "Assistant Executive Officer (Accounts)", "no"),
    ("Executive Assistant", "Sales Executive / Assistant Manager", "no"),
    ("Sales Manager", "Marketing Manager", "no"),
    ("Administrative Officer", "System Administrator", "no"),
    ("Administrative Officer", "Library Officer", "no"),
    ("Security Guard", "Security Analyst", "no"),
    ("IT Support Officer", "Learning Support Officer", "no"),
    ("Business Development Manager", "Business Analyst Manager", "no"),
    ("Customer Service Representative", "Sales Representative - Marketing Services", "no"),
    ("Civil Engineer", "Senior Site Reliability Engineer", "no"),
    ("Frontend Developer", "Software Engineer - Backend", "no"),
    ("Backend Developer", "Supply Chain & Backend Operations Manager", "no"),
]
PLACE_IN_THE_TITLE = [
    ("Product Manager", "Product Manager (Remote)", "same"),
    ("Product Manager", "Remote Product Manager - Worldwide", "same"),
    ("Product Manager", "Product Manager | Work from home | Africa", "same"),
    ("Product Manager", "Product Manager (Remote, EMEA, UTC+1)", "same"),
    ("Product Manager", "Product Manager (m/f/d) Hybrid Lagos", "same"),
]
UNCLEAR = [
    ("Product Manager", title, "no")
    for title in (
        "", "   ", "Job", "Vacancy", "Manager", "Various Positions", "Hiring Now!!!", "N/A",
        "Graduate Trainee", "Opportunity at Example Ltd", "产品经理",
    )
] + [("Product Manager", "Product", "partial"), ("Product Manager", "Manager, Product", "same")]  # fmt: skip

#: Known errors of the evaluation on 900 production titles (D-184), and what must not be lost
#: by correcting them.
CORRECTED = [
    # Builds or installs something: no product manager, but still a project manager.
    ("Product Manager", "Construction Project Manager (Mining)", "no"),
    ("Product Manager", "Project Manager - Interior Construction", "no"),
    ("Product Manager", "Project Manager (Mechanical / ACMV)", "no"),
    ("Product Manager", "Project Manager (Security & Surveillance Systems)", "no"),
    ("Product Manager", "Senior Project Manager - Estates", "no"),
    ("Product Manager", "Assistant Project Manager (Office Fit-Out & Renovation)", "no"),
    ("Technical Product Manager", "M&E Project Manager (Main Contractor)", "no"),
    ("AI Product Manager", "Data Center Project Manager", "no"),
    ("Construction Project Manager", "Senior Product Manager", "no"),
    ("Project Manager", "Construction Project Manager (Mining)", "same"),
    ("Product Manager", "IT Project Manager (Agile/ CMS)", "related"),
    ("Product Manager", "Senior Project Manager", "related"),
    ("Technical Product Manager", "Technical Project Manager", "related"),
    ("Product Manager", "Construction Product Manager", "same"),
    ("AI Product Manager", "Technical Product Manager", "partial"),
    ("AI Product Manager", "Senior Product Manager", "partial"),
    ("Product Manager", "AI Product Manager, Agents & Orchestration", "same"),
    # Bookkeeping and selling.
    ("Sales Executive", "Accounts Executive (Construction, 5 days)", "no"),
    ("Account Executive", "Accounts Executive (AR)", "no"),
    ("Sales Executive", "Admin cum Accounts Executive", "no"),
    ("Accountant", "Accounts Executive (Full Set / Month-End Closing)", "related"),
    ("Accountant", "Senior Accounts Officer", "related"),
    ("Accountant", "Accounts Assistant (AP & AR)", "related"),
    ("Accountant", "Key Accounts Officer", "no"),
    ("Accounts Officer", "Senior Accounts Officer - Accounts Payable", "same"),
    ("Sales Executive", "Enterprise Account Executive, DACH", "related"),
    ("Sales Executive", "Key Accounts Executive", "related"),
    ("Sales Executive", "Accounts Executive, SaaS Sales", "same"),
    # Assistants and secretaries.
    ("Executive Assistant", "Executive Secretary", "related"),
    ("Executive Assistant", "Confidential Secretary Grade I", "related"),
    ("Executive Assistant", "MD's Secretary", "related"),
    ("Executive Assistant", "Secretary to the Managing Director", "related"),
    ("Executive Assistant", "PA to the Principal", "related"),
    ("Executive Assistant", "Executive Administrative Assistant", "related"),
    ("Executive Assistant", "Company Secretary", "no"),
    ("Executive Assistant", "Medical Secretary", "no"),
    ("Executive Assistant", "Legal Secretary", "no"),
    ("Executive Assistant", "Secretary", "no"),
    ("Executive Assistant", "Oncology PA", "no"),
    ("Administrative Assistant", "Administrative Secretary", "related"),
    ("Secretary", "Corporate Secretary Executive", "no"),
    ("Secretary", "School Secretary", "same"),
    # The dash or the brackets add something; they do not name the role.
    ("Digital Marketer", "Sales Development Representative - Digital Marketing Services", "no"),
    ("Recruiter", "Fullstack Developer (Java, TypeScript) - Recruitment Tool", "no"),
    ("Recruiter", "Senior Software Developer (blind recruitment)", "no"),
    ("Teacher", "Sales Rep & Community Outreach: Tutors and Teachers", "no"),
    ("IT Support Officer", "Guest Experience Expert - Butler Service Desk", "no"),
    ("IT Support Officer", "Service Desk Technician Tier 1", "related"),
    ("Recruiter", "Technical Recruiter - Engineering", "same"),
    ("Executive Assistant", "Office Administrator - Executive Assistant", "same"),
    ("Software Engineer", "Python Developer - Data Platform", "related"),
    # Missed before.
    ("Sales Manager", "Sales Director, DACH", "partial"),
    ("Sales Manager", "Sales Director", "partial"),
    ("Sales Executive", "Sales Development Representative (SDR) - Remote", "related"),
    ("Sales Executive", "Direct Sales Agent", "related"),
    ("Sales Executive", "Business Development Associate", "related"),
    ("Administrative Officer", "Clerical Officer", "related"),
    ("Administrative Officer", "Operations Administrative Coordinator", "related"),
    ("Administrative Officer", "Rewards Program Administrator", "no"),
    ("Social Media Manager", "Social Media Executive", "related"),
    ("Digital Marketer", "Head of PPC", "related"),
    ("Nurse", "LVN - Sonora", "same"),
    ("Operations Manager", "HR & Business Operations Intern", "no"),
]

CASES = [
    *EXACT, *SYNONYMS, *SENIORITY, *INDUSTRIES, *PRODUCT_MANAGERS, *SAME_INDUSTRY_ONLY,
    *PLACE_IN_THE_TITLE, *UNCLEAR,
    *CORRECTED,
]  # fmt: skip


def test_every_target_title_accepts_itself() -> None:
    wanted = {case[0] for case in CASES} | set(roles._NEAR) | {"Principal", "Manager"}
    assert [title for title in wanted if title_similarity(title, title.upper()) < 1.0] == []


def level(wanted: str, title: str) -> str:
    score = title_similarity(wanted, title)
    if score < DEFAULT_CONFIG.related_title_score and related_titles(wanted, title):
        return "related"
    return "same" if score >= 0.75 else "partial" if score >= 0.4 else "no"


@pytest.mark.parametrize(("wanted", "title", "expected"), CASES)
def test_how_close_a_title_is(wanted: str, title: str, expected: str) -> None:
    assert level(wanted, title) == expected


@pytest.mark.parametrize(("wanted", "title", "expected"), CASES)
def test_only_the_title_decides_whether_a_job_is_offered(
    wanted: str, title: str, expected: str
) -> None:
    """The function, the skills, the place and the pay all fit. That is not enough."""
    job = JobFacts(
        title=title, status="open", listed_at=NOW - timedelta(days=1), job_function="product",
        skills=("figma", "sql"), work_mode="remote", remote_scope=geo.WORLDWIDE, quality_score=95,
    )  # fmt: skip
    criteria = Criteria(
        titles=[wanted], job_functions=["product"], required_skills=["figma", "sql"],
        work_modes=["remote"], countries=["NG"],
    )  # fmt: skip
    result = evaluate(job, criteria, NOW)
    assert (result.category == "ineligible") is (expected == "no")
    if expected == "no":
        assert [f.code for f in result.hard_failures] == ["unrelated_role"]


@pytest.mark.parametrize(
    ("place", "offered"),
    [
        ("Remote", True),  # Says nothing about who may apply: offered, and marked unknown.
        ("Work from home", True),
        ("Remote - Worldwide", True),
        ("Anywhere", True),
        ("Remote (EMEA)", True),
        ("Remote, Africa", True),
        ("Remote - Nigeria", True),
        ("Remote, United States", False),
        ("Remote - Europe", False),
    ],
)
def test_the_wording_of_a_remote_place(place: str, offered: bool) -> None:
    open_to = who_may_apply(place) or geo.Eligibility(geo.UNSPECIFIED)
    job = JobFacts(
        title="Senior Product Manager", status="open", listed_at=NOW, work_mode="remote",
        location_text=place, remote_scope=open_to.scope, eligible_countries=open_to.countries,
        eligible_regions=open_to.regions, quality_score=90,
    )  # fmt: skip
    wanted = Criteria(titles=["Product Manager"], work_modes=["remote"], countries=["NG"])
    assert (evaluate(job, wanted, NOW).category != "ineligible") is offered

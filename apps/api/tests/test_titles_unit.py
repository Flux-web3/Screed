"""Function and seniority read from titles: one test per confirmed kind of mistake (D-176).

Titles are real ones from the catalogue, Nigerian and international, unless marked.
"""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

from screed_api.intelligence import EnrichmentInput, enrich
from screed_api.intelligence.taxonomy import JOB_FUNCTIONS, SENIORITY_LEVELS

TESTS = Path(__file__).parent
EVALUATION = runpy.run_path(str(TESTS.parent / "scripts/evaluate_classification.py"))


def read(title: str, label: str | None = None):  # noqa: ANN201
    return enrich(EnrichmentInput(title=title, source_seniority=label))


@pytest.mark.parametrize(
    ("title", "label", "level"),
    [
        # The advert's own title against the job board's label.
        ("Lead Recruiter - Lagos, Nigeria", "Mid-level", "lead"),
        ("Staff Data Scientist", "Senior", "principal"),
        ("Business Operations Intern", "Entry-level", "intern"),
        ("Principal Research Scientist [Risk]", "Senior", "principal"),
        # Lead, manager, director, principal and staff are not one thing.
        ("Engineering Manager - Secure Access", "Manager", "lead"),
        ("Teamleiter IT-Service-Management (m/w/d)", None, "lead"),
        ("Head, Internal Audit and Control", None, "executive"),
        ("Senior Director, Product Management - Data", None, "executive"),
        ("Senior Manager, Financial Reporting", None, "senior"),
        ("Chief of Staff (Fully remote)", "Executive", "executive"),
        # Starting levels.
        ("Management Trainee, Kitchen", None, "junior"),
        ("Administrative Assistant (NYSC)", None, "junior"),
        ("👾Marketing Events Crews⚡️ (Entry-Level) 🚀", None, "junior"),
        ("Software Engineering Internship, Remote Vehicle Assistance (RVA)", None, "intern"),
        ("Praktikum Embedded Software (m/w/x)", None, "intern"),
        ("Ingeniero DevOps Semi Senior", None, "mid"),
    ],
)
def test_the_level_a_title_states_wins(title: str, label: str | None, level: str) -> None:
    assert read(title, label).seniority == level


@pytest.mark.parametrize(
    "title",
    [
        "Registered Community Staff Nurse - IHT 3",
        "Administrative Staff",
        "Member of Technical Staff, Robotics & Embodied AI Research",
        "Personal Assistant to the Managing Director",
        "Lead Generation Digital Marketing Specialist (Hospitality & Lifestyle)",
        "Non-Executive Director (Cyprus)",
        "Business Relationship Manager (Edo)",
        "Product Manager, Dashboard & Mobile (Prime)",
        "Sales Executives",
        "Vice Principal",  # Of a school (made up).
        "Analyst",
    ],
)
def test_no_level_is_made_up(title: str) -> None:
    job = read(title)
    assert job.seniority is None
    assert job.field_provenance["seniority"] == {"origin": "unknown", "reason": "not_stated"}


def test_years_of_experience_are_not_a_level() -> None:
    text = "Requirements:\n- 8+ years of experience\n- You will report to a senior director"
    job = enrich(EnrichmentInput(title="Accountant", description=text))
    assert job.seniority is None


def test_a_label_alone_is_kept_but_not_as_certain() -> None:
    job = read("Flutter Developer", "Mid-level")
    assert job.seniority == "mid"
    assert job.field_provenance["seniority"] == {"origin": "source", "confidence": 0.7}
    agreed = read("Senior Lifecycle Marketing Manager", "Senior")
    assert agreed.field_provenance["seniority"] == {"origin": "source", "confidence": 1.0}


def test_an_overruled_label_stays_on_record() -> None:
    job = read("Lead Recruiter - Lagos, Nigeria", "Mid-level")
    provenance = job.field_provenance["seniority"]
    assert (provenance["origin"], provenance["rule"]) == ("inferred", "title:lead")
    assert provenance["source_value"] == "mid"
    raw = read("Engineering Manager", "Manager").field_provenance["seniority"]
    assert raw["source_value"] == "Manager"  # Not in our vocabulary: as the source wrote it.


def test_an_executive_label_taken_from_the_job_name_is_dropped() -> None:
    job = read("Client Success Executive (Jewelry Industry)", "Executive")
    assert job.seniority is None
    assert job.field_provenance["seniority"] == {
        "origin": "unknown",
        "reason": "source_label_not_supported",
        "source_value": "executive",
    }
    assert read("CFO Consultant (Freelance)", "Executive").seniority == "executive"


@pytest.mark.parametrize(
    ("title", "level", "also"),
    [
        ("Senior/ Principal Product Manager", "senior", ["principal"]),
        ("Senior/Staff Software Engineer, Data Pipeline", "senior", ["principal"]),
        ("Senior - Lead ABAP Engineer - SA", "senior", ["lead"]),
        ("Sr. Frontend Engineer / Team Lead", "senior", ["lead"]),
    ],
)
def test_a_range_keeps_both_levels(title: str, level: str, also: list[str]) -> None:
    job = read(title)
    assert job.seniority == level
    provenance = job.field_provenance["seniority"]
    assert provenance["also"] == also and provenance["confidence"] < 0.7


@pytest.mark.parametrize(
    ("title", "function", "also"),
    [
        # The same work under other names and in other languages.
        ("Software Engineer I", "engineering", []),
        ("Junior Python Developer", "engineering", []),
        ("Softwareentwickler Java (w/m/d) - Coburg", "engineering", []),
        ("DESARROLLADOR BACKEND PYTHON / GCP / VUE.JS.", "engineering", []),
        ("Erfaren systemutvecklare Backend", "engineering", []),
        # The role, not the department, product or industry it is in.
        ("Senior Technical Recruiter, Data Center Infrastructure", "people", []),
        ("Staff Software Engineer, Ads Data Platform", "engineering", []),
        ("Salesforce Developer Healthcare Data Integration", "engineering", []),
        ("Senior Data Centre Engineer", "engineering", []),
        ("Legal Consultant (m/w/d) – Data Protection and IT Security", "legal", []),
        ("Enterprise Sales Engineer - UK", "sales", []),
        ("Director, Sales", "sales", []),
        ("Internal Audit Specialist", "finance", []),
        ("Social Media Manager - Lagos", "marketing", []),
        # Two functions, equally.
        ("Sales & Marketing Officer", "marketing", ["sales"]),
        ("Digital Marketer / Content Creator", "marketing", ["writing"]),
        ("AI Data Engineer", "data", ["engineering"]),
    ],
)
def test_the_function_is_the_role(title: str, function: str, also: list[str]) -> None:
    job = read(title)
    assert job.job_function == function
    assert job.field_provenance["job_function"].get("also", []) == also


@pytest.mark.parametrize(
    ("title", "function"),
    [
        # Whoever teaches, nurses or drives does so, whatever else the title names (D-181).
        ("Software Engineering Trainer", "education"),
        ("Assistant Lecturer - Data Science", "education"),
        ("Graduate Assistant (Software Engineering)", "education"),
        ("Private Tutor / Learning Support Assistant (Child Academic Support)", "education"),
        ("Registered Nurse / Midwife", "healthcare"),
        ("Health Care Support Worker - Health Checks", "healthcare"),
        ("Medical Officers", "healthcare"),
        ("Private, Commercial, Corporate and Sales Drivers", "transport"),
        ("Office Driver", "transport"),
        ("Data Entry Clerk", "administration"),  # Made up.
        ("Executive Assistant / Secretary", "administration"),
        ("Continental Sous Chef", "hospitality"),
        ("AC Technician in a Reputable Hospitality Company", "trades"),
        ("Mechanical Maintenance Officer (Lagos)", "trades"),
        ("Regional Security Officer (South West)", "facilities"),
        # A word of these fields does not take a job away from its own function.
        ("Medical Sales Representative", "sales"),  # Made up.
        ("School Accountant", "finance"),  # Made up.
        ("IT Security Officer", "engineering"),  # Made up.
        ("Mechanical Engineer", "engineering"),
        ("Administrative Officer, Human Resources", "people"),  # Made up.
    ],
)
def test_work_outside_the_office_has_a_function_too(title: str, function: str) -> None:
    assert read(title).job_function == function


def test_a_joint_role_keeps_its_second_function() -> None:
    job = read("Administrative Assistant / Accountant")
    assert job.job_function == "administration"
    assert job.field_provenance["job_function"]["also"] == ["finance"]


@pytest.mark.parametrize(
    "title",
    ["Pidgin English Presenter", "Principal Librarian", "Sports Coach", "Biology - AI Trainer"],
)
def test_work_outside_our_functions_says_so(title: str) -> None:
    job = read(title)
    assert job.job_function is None
    assert job.field_provenance["job_function"] == {
        "origin": "unknown",
        "reason": "outside_vocabulary",
    }


@pytest.mark.parametrize(
    "title",
    [
        "Consultant",
        "Stock Controller",
        "Hindi Transcription Specialist - Fully Remote | Up to $18/hr",
        "General Manager (HR Background)",
        "🎪 From Roadshows to Big Opportunities | Join Us!",
        "",
    ],
)
def test_too_little_to_tell_is_unknown(title: str) -> None:
    job = read(title)
    assert job.job_function is None
    assert job.field_provenance["job_function"]["origin"] == "unknown"


def test_a_role_that_only_contains_an_outside_word_keeps_its_function() -> None:
    assert read("Nurse Recruiter").job_function == "people"  # Made up.
    assert read("Linux Driver Developer").job_function == "engineering"  # Made up.
    assert read("Company Secretary / Legal Adviser").job_function == "legal"


@pytest.mark.parametrize(
    ("file", "precision", "recall"),
    [
        ("classification_titles.tsv", 0.97, 0.94),
        # Drawn after the rules were settled; they were then extended for a few misses.
        ("classification_titles_fresh.tsv", 0.95, 0.82),
    ],
)
def test_labelled_titles_stay_well_placed(file: str, precision: float, recall: float) -> None:
    result = EVALUATION["measure"](EVALUATION["rows"](TESTS / "data" / file))
    for field in ("job_function", "seniority"):
        assert result[field]["precision"] >= precision, result[field]["errors"]
        assert result[field]["recall"] >= recall, result[field]["errors"]


def test_every_answer_is_in_the_vocabulary() -> None:
    for file in ("classification_titles.tsv", "classification_titles_fresh.tsv"):
        for row in EVALUATION["rows"](TESTS / "data" / file):
            job = read(row[1], row[2] or None)
            function, level = (job.field_provenance[f] for f in ("job_function", "seniority"))
            assert {job.job_function, *function.get("also", [])} <= {None, *JOB_FUNCTIONS}
            assert {job.seniority, *level.get("also", [])} <= {None, *SENIORITY_LEVELS}

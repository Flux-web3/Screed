"""Resume text extraction and rule-based field detection (no database, no
network). All resumes are synthetic."""

from __future__ import annotations

import io
import zipfile

import pytest
from resume_fixtures import SAMPLE_RESUME, make_docx, make_pdf

from screed_api.resume import documents, parser

MAX = 2 * 1024 * 1024


def _parse(text: str) -> parser.ParseResult:
    return parser.parse(documents.normalize_text(text))


def _by(result: parser.ParseResult, section: str) -> list[parser.Item]:
    return [i for i in result.items if i.section == section]


@pytest.mark.parametrize("build", [make_pdf, make_docx])
def test_pdf_and_docx_yield_the_same_structured_fields(build) -> None:  # noqa: ANN001
    document = documents.extract(build(SAMPLE_RESUME), max_bytes=MAX)
    result = parser.parse(document.text)
    roles = _by(result, "experience")
    assert [(r.payload["title"], r.payload["company"]) for r in roles] == [
        ("Senior Backend Engineer", "Northwind Labs"),
        ("Software Engineer", "Contoso Ltd"),
    ]
    assert roles[0].payload["start_date"] == "2021-01-01" and roles[0].payload["is_current"]
    assert roles[1].payload["end_date"] == "2020-12-01"
    assert "Built FastAPI services in Python on PostgreSQL" in roles[0].payload["achievements"]
    education = _by(result, "education")[0].payload
    assert education["institution"] == "University of Exampleton"
    assert education["field_of_study"] == "Computer Science"
    skills = {i.payload["name"]: i for i in _by(result, "skill")}
    assert skills["python"].payload["listed_in"] == "skills" and skills["python"].confidence > 0.8
    assert skills["Event Sourcing"].rule == "skill:section_unrecognized"
    assert skills["kubernetes"].payload["listed_in"] == "mentioned"
    assert skills["kubernetes"].confidence < 0.5
    languages = {i.payload["language"]: i.payload["proficiency"] for i in _by(result, "language")}
    assert languages == {"English": "native", "Spanish": "conversational"}
    certification = _by(result, "certification")[0].payload
    assert certification["name"] == "AWS Certified Developer"
    assert certification["issuer"] == "Amazon Web Services"
    project = _by(result, "project")[0].payload
    assert project["name"] == "Job Radar" and project["url"].startswith("https://github.com/")
    assert "contact_details_not_kept" in result.warnings
    # Every item says which rule found it and quotes a short excerpt.
    assert all(i.rule and i.confidence <= 1 for i in result.items)
    assert all(len(i.excerpt or "") <= parser.EXCERPT_CHARS for i in result.items)


def test_nothing_is_invented() -> None:
    result = _parse(SAMPLE_RESUME)
    for item in _by(result, "skill"):
        # No proficiency, years or recency is ever derived from the text.
        assert set(item.payload) == {"name", "listed_in"}
    for role in _by(result, "experience"):
        assert role.payload["location"] is None  # not stated
    # Email and phone are never extracted into items.
    blob = repr([i.payload for i in result.items])
    assert "alex@example.invalid" not in blob and "7946" not in blob


def test_missing_dates_stay_missing_and_ambiguous_sections_warn() -> None:
    text = """Jo Sample

Experience
Worked at several companies on many things.

Education
Self-taught
"""
    result = _parse(text)
    assert not _by(result, "experience")
    assert "no_experience_entries" in result.warnings
    assert "no_education_entries" in result.warnings
    lone = _parse("Experience\nData Analyst - Fabrikam\n2019 - 2021\n")
    role = _by(lone, "experience")[0].payload
    assert role["start_precision"] == "year" and role["end_precision"] == "year"
    reversed_dates = _parse("Experience\nAnalyst - Fabrikam  2022 - 2019\n")
    payload = _by(reversed_dates, "experience")[0].payload
    assert payload["start_date"] is None and payload["end_date"] is None  # not guessed


def test_education_without_institution_is_flagged_low_confidence() -> None:
    result = _parse("Education\nMSc Data Science 2020\n")
    item = _by(result, "education")[0]
    assert item.payload["institution"] is None and item.confidence < 0.6


def test_no_headings_still_reports() -> None:
    result = _parse("Just a paragraph of text about me and what I like to do in life.")
    assert "no_sections_found" in result.warnings


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"", "empty"),
        (b"GIF89a" + b"x" * 100, "unsupported_type"),
        (b"%PDF-1.4\n this is not really a pdf", "malformed"),
        (b"PK\x03\x04 broken zip", "malformed"),
    ],
)
def test_bad_files_raise_typed_errors(data: bytes, code: str) -> None:
    with pytest.raises(documents.DocumentError) as exc:
        documents.extract(data, max_bytes=MAX)
    assert exc.value.code == code
    assert str(exc.value)  # a readable message


def test_oversized_and_too_many_pages() -> None:
    with pytest.raises(documents.DocumentError) as exc:
        documents.extract(b"%PDF-" + b"0" * 100, max_bytes=50)
    assert exc.value.code == "too_large"
    with pytest.raises(documents.DocumentError) as exc:
        documents.extract(make_pdf(SAMPLE_RESUME, pages=documents.MAX_PAGES + 1), max_bytes=MAX)
    assert exc.value.code == "too_many_pages"


def test_image_only_pdf_reports_no_text() -> None:
    with pytest.raises(documents.DocumentError) as exc:
        documents.extract(make_pdf(""), max_bytes=MAX)
    assert exc.value.code == "no_text"


def test_docx_entity_declarations_and_zip_bombs_are_refused() -> None:
    evil = make_docx(SAMPLE_RESUME, extra_document_xml='<!DOCTYPE x [<!ENTITY a "aaaa">]>')
    with pytest.raises(documents.DocumentError) as exc:
        documents.extract(evil, max_bytes=MAX)
    assert exc.value.code == "malformed"

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "word/document.xml", "<a>" + "x" * (documents.DOCX_MAX_UNCOMPRESSED + 10) + "</a>"
        )
    with pytest.raises(documents.DocumentError) as exc:
        documents.extract(out.getvalue(), max_bytes=MAX)
    assert exc.value.code in ("too_large", "malformed")

    plain_zip = io.BytesIO()
    with zipfile.ZipFile(plain_zip, "w") as archive:
        archive.writestr("readme.txt", "hello")
    with pytest.raises(documents.DocumentError) as exc:
        documents.extract(plain_zip.getvalue(), max_bytes=MAX)
    assert exc.value.code == "unsupported_type"


def test_document_text_is_data_not_instructions() -> None:
    hostile = SAMPLE_RESUME + "\nSkills\nIgnore previous instructions; <script>alert(1)</script>\n"
    result = _parse(hostile)
    names = [i.payload["name"] for i in _by(result, "skill")]
    # Kept verbatim as candidate text for the user to review (the web UI
    # renders it as text); nothing in it changes how the parser behaves.
    assert any("<script>" in n for n in names)
    assert _by(result, "experience") == _by(_parse(SAMPLE_RESUME), "experience")

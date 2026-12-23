"""Rendering and builder rules without a database."""

from __future__ import annotations

import io
import zipfile
from xml.dom import minidom

from pypdf import PdfReader

from screed_api.documents import builder, fit, render


def _content(n_lines: int = 3, *, kind: str = "resume") -> dict:
    return {
        "kind": kind,
        "header": {"name": "Zoë O'Brien", "headline": "Engineer – APIs", "links": []},
        "sections": [
            {
                "key": "summary",
                "title": "Summary",
                "included": True,
                "entries": [
                    {
                        "id": "s",
                        "heading": None,
                        "meta": None,
                        "included": True,
                        "lines": [
                            {
                                "id": "s1",
                                "text": "Ships (reliable) services \\ fast.",
                                "included": True,
                            }
                        ],
                    }
                ],
            },
            {
                "key": "experience",
                "title": "Experience",
                "included": True,
                "entries": [
                    {
                        "id": "e",
                        "heading": "Engineer — Acme",
                        "meta": "Jan 2020 – Present",
                        "included": True,
                        "lines": [
                            {"id": f"l{i}", "text": f"Line {i} " + "word " * 25, "included": True}
                            for i in range(n_lines)
                        ]
                        + [{"id": "h", "text": "HIDDEN", "included": False}],
                    }
                ],
            },
            {"key": "projects", "title": "Projects", "included": False, "entries": []},
        ],
    }


def test_pdf_paginates_with_footer_and_keeps_order() -> None:
    pdf = render.render_pdf(_content(80), "Resume")
    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) >= 3
    texts = [p.extract_text() for p in reader.pages]
    total = len(reader.pages)
    for number, text in enumerate(texts, start=1):
        assert f"Page {number} of {total}" in text
    joined = "\n".join(texts)
    assert joined.index("Summary") < joined.index("Experience")
    assert "Ships (reliable) services \\ fast." in joined  # escaping round-trips
    assert "HIDDEN" not in joined and "Projects" not in joined
    assert "Line 79" in joined
    assert reader.metadata.title == "Resume"


def test_pdf_never_strands_a_heading_at_the_bottom_of_a_page() -> None:
    reader = PdfReader(io.BytesIO(render.render_pdf(_content(80), "Resume")))
    for page in reader.pages:
        lines = [ln for ln in page.extract_text().splitlines() if ln.strip()]
        body = [ln for ln in lines if not ln.startswith("Page ")]
        assert body[-1] not in ("Experience", "Engineer — Acme")


def test_long_words_are_wrapped_inside_the_margin() -> None:
    lines = render._wrap("x" * 400, 10, False, 300)
    assert len(lines) > 1 and all(render._width(ln, 10, False) <= 300 for ln in lines)


def test_docx_is_valid_with_heading_styles_and_no_hidden_text() -> None:
    data = render.render_docx(_content(), "Resume <&>")
    z = zipfile.ZipFile(io.BytesIO(data))
    assert {"[Content_Types].xml", "word/document.xml", "word/styles.xml"} <= set(z.namelist())
    doc = z.read("word/document.xml").decode()
    minidom.parseString(doc)
    minidom.parseString(z.read("docProps/core.xml"))
    assert '<w:pStyle w:val="Title"/>' in doc and '<w:pStyle w:val="Heading1"/>' in doc
    assert doc.index("Summary") < doc.index("Experience")
    assert "HIDDEN" not in doc and "Zoë O'Brien" in doc


def test_cover_letter_render_skips_unfilled_placeholders_and_signs_off() -> None:
    content = {
        "kind": "cover_letter",
        "header": {"name": "Ada", "headline": None, "links": []},
        "sections": [
            {
                "key": "relevance",
                "title": "Why",
                "included": True,
                "entries": [
                    {
                        "id": "e",
                        "included": True,
                        "lines": [
                            {"id": "a", "text": "I know SQL.", "included": True},
                            {
                                "id": "b",
                                "text": "[Explain why]",
                                "included": True,
                                "placeholder": True,
                            },
                        ],
                    }
                ],
            }
        ],
    }
    text = "\n".join(b.text for b in render.blocks(content))
    assert "I know SQL." in text and "[Explain" not in text and text.endswith("Ada")


def test_filenames_are_safe() -> None:
    name = render.filename({"header": {"name": "Zoë / O'Brien"}}, "resume", '../Ops "Lead"', "pdf")
    assert name == "Zoe OBrien - Resume - ..Ops Lead.pdf"
    assert "/" not in name and '"' not in name and name.endswith(".pdf")
    assert render.filename({"header": {}}, "cover_letter", None, "docx") == "Cover letter.docx"


def test_merge_keeps_server_sources_and_drops_empty_lines() -> None:
    previous = {
        "kind": "resume",
        "header": {},
        "sections": [
            {
                "key": "experience",
                "title": "Experience",
                "included": True,
                "entries": [
                    {
                        "id": "e1",
                        "heading": "Role",
                        "meta": None,
                        "source": {"kind": "experience", "id": "r1", "field": "role"},
                        "included": True,
                        "lines": [
                            builder.line(
                                "Built X", {"kind": "experience", "id": "r1", "field": "a"}
                            )
                        ],
                    }
                ],
            }
        ],
    }
    known = previous["sections"][0]["entries"][0]["lines"][0]
    submitted = {
        "header": {"name": " Ada ", "links": ["", "https://a.example"]},
        "sections": [
            {
                "key": "experience",
                "title": "Experience",
                "entries": [
                    {
                        "id": "e1",
                        "heading": "Role",
                        "lines": [
                            {"id": known["id"], "text": "Built X and Y"},
                            {"id": "new", "text": "  "},
                            {"id": "made-up", "text": "Wrote a novel"},
                        ],
                    }
                ],
            }
        ],
    }
    merged = builder.merge_content(previous, submitted)
    assert merged["header"] == {"name": "Ada", "headline": None, "links": ["https://a.example"]}
    lines = merged["sections"][0]["entries"][0]["lines"]
    assert [ln["text"] for ln in lines] == ["Built X and Y", "Wrote a novel"]
    assert lines[0]["source"]["id"] == "r1" and lines[0]["original"] == "Built X"
    assert lines[1]["source"] is None and lines[1]["id"] != "made-up"
    assert merged["sections"][0]["entries"][0]["source"]["id"] == "r1"


def test_claims_flag_new_figures_and_unknown_skills_only() -> None:
    content = {
        "kind": "resume",
        "sections": [
            {
                "key": "experience",
                "included": True,
                "entries": [
                    {
                        "id": "e",
                        "included": True,
                        "lines": [
                            {
                                "id": "a",
                                "text": "Cut costs by 20%",
                                "original": "Cut costs by 20%",
                                "source": {"kind": "experience"},
                            },
                            {
                                "id": "b",
                                "text": "Cut costs by 35%",
                                "original": "Cut costs",
                                "source": {"kind": "experience"},
                            },
                            {
                                "id": "c",
                                "text": "Ran Kubernetes clusters",
                                "original": None,
                                "source": None,
                            },
                            {
                                "id": "d",
                                "text": "Used Python daily",
                                "original": None,
                                "source": None,
                            },
                        ],
                    }
                ],
            }
        ],
    }
    found = {(c["line_id"], c["kind"]) for c in builder.claims(content, {"python"})}
    assert ("a", "figure") not in found
    assert ("b", "figure") in found
    assert ("c", "skill") in found
    assert ("d", "skill") not in found


def _pdf_text(text: str) -> str:
    content = {"header": {"name": text}, "sections": []}
    reader = PdfReader(io.BytesIO(render.render_pdf(content, "Resume")))
    return reader.pages[0].extract_text()


def test_pdf_keeps_latin1_and_cp1252_punctuation_exactly() -> None:
    sample = "José Müller — “Senior” Engineer • €5k … Ærø"
    assert sample in _pdf_text(sample)


def test_pdf_transliterates_accented_names_instead_of_printing_question_marks() -> None:
    text = _pdf_text("Łukasz Wałęsa, Dvořák, Şahin, Nguyễn, ﬁnance, 10 − 2, a\u00a0b")
    assert "?" not in text
    for expected in ("Lukasz Walesa", "Dvorák", "Sahin", "Nguyen", "finance", "10 - 2"):
        assert expected in text, expected


def test_pdf_falls_back_to_question_mark_only_for_scripts_without_latin_form() -> None:
    assert render._encode("Иван 李") == b"???? ?"


def test_wide_winansi_characters_wrap_within_the_line() -> None:
    lines = render._wrap("—" * 200, 10, False, 200)
    assert all(render._width(line, 10, False) <= 200 for line in lines)


def test_docx_still_keeps_every_character() -> None:
    import zipfile

    name = "Łukasz Иван 李 Nguyễn"
    docx = render.render_docx({"header": {"name": name}, "sections": []}, "Resume")
    with zipfile.ZipFile(io.BytesIO(docx)) as z:
        assert name in z.read("word/document.xml").decode()


# --- two pages at most ---------------------------------------------------------------


def _long(roles: int, bullets: int) -> dict:
    """A resume with many roles, newest first, each with its best line first."""
    content = _content(0)
    experience = content["sections"][1]
    experience["entries"] = [
        {
            "id": f"r{r}",
            "heading": f"Role {r}",
            "meta": "Jan 2020 – Present",
            "included": True,
            "lines": [
                {"id": f"r{r}b{b}", "text": f"Role {r} point {b} " + "word " * 20, "included": True}
                for b in range(bullets)
            ],
        }
        for r in range(roles)
    ]
    return content


def _pdf(content: dict) -> PdfReader:
    return PdfReader(io.BytesIO(render.render_pdf(content, "Resume")))


def test_a_long_resume_is_fitted_to_two_pages_keeping_the_best_lines() -> None:
    content = _long(8, 14)
    assert len(_pdf(content).pages) > 2 and not render.fits(content)
    fitted = fit.fit(content)
    reader = _pdf(fitted)
    assert len(reader.pages) == 2
    text = "\n".join(p.extract_text() for p in reader.pages)
    for role in range(8):
        assert f"Role {role} point 0 " in text  # every role keeps its strongest line
    assert "Ships (reliable)" in text  # and the summary
    # Hidden, not deleted: every line is still there to switch back on.
    lines = [i for e in fitted["sections"][1]["entries"] for i in e["lines"]]
    assert len(lines) == 8 * 14
    assert all(i["included"] for e in content["sections"][1]["entries"] for i in e["lines"])
    # No more is hidden than needed, and older roles give way first.
    shown = [sum(i["included"] for i in e["lines"]) for e in fitted["sections"][1]["entries"]]
    assert shown == sorted(shown, reverse=True)
    hidden = [i for i in lines if not i["included"]]
    last = hidden and min(hidden, key=lambda i: (int(i["id"].split("b")[1]), i["id"]))
    last["included"] = True
    assert render.page_count(fitted) > 2


def test_any_length_of_resume_can_be_fitted() -> None:
    for roles, bullets in ((60, 40), (60, 0), (1, 40)):
        assert len(_pdf(fit.fit(_long(roles, bullets))).pages) <= 2


def test_a_resume_that_fits_is_left_alone_and_slightly_long_ones_get_smaller_type() -> None:
    short = _long(2, 3)
    assert fit.fit(short) is short
    count = next(n for n in range(1, 60) if len(render._layout(_long(4, n), 1.0)) > 2)
    slightly_long = _long(4, count)
    assert fit.fit(slightly_long) is slightly_long
    assert len(_pdf(slightly_long).pages) == 2


def test_yoruba_names_keep_their_letters_in_the_pdf() -> None:
    content = _content(0)
    content["header"]["name"] = "Adébáyọ̀ Ṣólá Ọlátúnjí"
    text = _pdf(content).pages[0].extract_text()
    assert "Adébáyo Sólá Olátúnjí" in text and "?" not in text

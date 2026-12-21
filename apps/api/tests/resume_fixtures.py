"""Synthetic resumes for tests: fictional people, built in memory.

``make_pdf`` writes a minimal valid PDF with one text line per row (Helvetica,
WinAnsi); ``make_docx`` writes a minimal WordprocessingML package.
"""

from __future__ import annotations

import io
import zipfile

SAMPLE_RESUME = """Alex Example
Backend Engineer
alex@example.invalid | +44 20 7946 0000 | github.com/alex-example

Summary
Backend engineer building APIs and data pipelines.

Experience
Senior Backend Engineer - Northwind Labs
Jan 2021 - Present
• Built FastAPI services in Python on PostgreSQL
• Led migration to Docker and Kubernetes

Software Engineer, Contoso Ltd   03/2018 - 12/2020
• Maintained Django applications

Education
BSc in Computer Science
University of Exampleton 2014 - 2017

Skills
Python, FastAPI, PostgreSQL, Docker, Event Sourcing

Certifications
AWS Certified Developer - Amazon Web Services 2022

Projects
Job Radar - open source job alert bot https://github.com/alex-example/radar
• Written in Python with Redis

Languages
English (Native), Spanish - Conversational
"""


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(text: str, *, pages: int = 1) -> bytes:
    lines = text.split("\n")
    objects: list[bytes] = []
    page_ids = [4 + 2 * i for i in range(pages)]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode())
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    for index in range(pages):
        body = ["BT", "/F1 10 Tf", "12 TL", "50 800 Td"]
        for line in lines if index == 0 else [f"Page {index + 1}"]:
            body.append(f"({_pdf_escape(line)}) Tj T*")
        body.append("ET")
        stream = "\n".join(body).encode("cp1252", errors="replace")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {page_ids[index] + 1} 0 R >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    )
    return out.getvalue()


def make_docx(text: str, *, extra_document_xml: str = "") -> bytes:
    def para(line: str) -> str:
        bullet = line.startswith("• ")
        content = line[2:] if bullet else line
        content = content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        ppr = (
            '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
            if bullet
            else ""
        )
        return f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{content}</w:t></w:r></w:p>'

    document = (
        extra_document_xml + '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        + "".join(para(line) for line in text.split("\n"))
        + "</w:body></w:document>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/></Types>',
        )
        archive.writestr("word/document.xml", document)
    return out.getvalue()

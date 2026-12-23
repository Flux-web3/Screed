"""PDF and DOCX rendering of a document version, with no third-party library.

Only what the user included is rendered: hidden sections, entries and lines,
source references, originals and notes never appear in the file. Placeholders
that were never filled are left out too.

PDF: A4, the standard Helvetica fonts (WinAnsi encoding), word-wrapped by the
font's metrics, page breaks that keep a heading with its first line, and a
"Page n of N" footer. DOCX: a minimal WordprocessingML package (zip) with
real heading styles so screen readers and ATS parsers see the structure.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from xml.sax.saxutils import escape

# Helvetica and Helvetica-Bold advance widths (1/1000 em) for ASCII 32..126.
_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278]
_HELV += [556] * 10
_HELV += [278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278]
_HELV += [500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667]
_HELV += [611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222]
_HELV += [222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500]
_HELV += [500, 334, 260, 334, 584]
_BOLD = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278]
_BOLD += [556] * 10
_BOLD += [333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278]
_BOLD += [556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667]
_BOLD += [611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278]
_BOLD += [278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556]
_BOLD += [500, 389, 280, 389, 584]

PAGE_W, PAGE_H = 595.0, 842.0
MARGIN = 56.0
FOOTER = 30.0


# --- shared: what gets printed ------------------------------------------------------


@dataclass
class Block:
    style: str  # name | headline | contact | section | heading | meta | para | bullet
    text: str


def blocks(content: dict[str, Any]) -> list[Block]:
    out: list[Block] = []
    header = content.get("header") or {}
    if header.get("name"):
        out.append(Block("name", header["name"]))
    if header.get("headline"):
        out.append(Block("headline", header["headline"]))
    if header.get("links"):
        out.append(Block("contact", " · ".join(header["links"])))
    letter = content.get("kind") == "cover_letter"
    for section in content.get("sections", []):
        if not section.get("included", True):
            continue
        body: list[Block] = []
        for e in section.get("entries", []):
            if not e.get("included", True):
                continue
            lines = [
                i["text"]
                for i in e.get("lines", [])
                if i.get("included", True) and not i.get("placeholder") and i["text"].strip()
            ]
            if e.get("heading"):
                body.append(Block("heading", e["heading"]))
            if e.get("meta"):
                body.append(Block("meta", e["meta"]))
            if letter:
                if section.get("key") == "examples":
                    body += [Block("bullet", t) for t in lines]
                elif lines:
                    body.append(Block("para", " ".join(lines)))
            elif section.get("key") in ("skills", "languages") and not e.get("heading"):
                if lines:
                    body.append(Block("para", ", ".join(lines)))
            elif section.get("key") == "summary":
                if lines:
                    body.append(Block("para", " ".join(lines)))
            else:
                body += [Block("bullet", t) for t in lines]
        if body:
            if not letter:
                out.append(Block("section", section.get("title") or ""))
            out += body
    if letter and header.get("name"):
        out.append(Block("para", "Yours sincerely,"))
        out.append(Block("para", header["name"]))
    return out


def filename(content: dict[str, Any], kind: str, job_title: str | None, ext: str) -> str:
    name = (content.get("header") or {}).get("name") or ""
    label = "Cover letter" if kind == "cover_letter" else "Resume"
    parts = [p for p in (name, label, job_title) if p]
    raw = " - ".join(parts)
    ascii_text = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode()
    safe = re.sub(r"[^A-Za-z0-9 ._-]+", "", ascii_text)
    safe = re.sub(r"\s+", " ", safe).strip(" .-")[:120] or label
    return f"{safe}.{ext}"


# --- PDF ---------------------------------------------------------------------------------


_STYLE = {
    # font size, bold, space before, space after, indent
    "name": (18, True, 0, 4, 0),
    "headline": (11, False, 0, 2, 0),
    "contact": (9, False, 0, 6, 0),
    "section": (12, True, 12, 4, 0),
    "heading": (10.5, True, 6, 1, 0),
    "meta": (9, False, 0, 2, 0),
    "para": (10, False, 2, 4, 0),
    "bullet": (10, False, 1, 1, 12),
}


#: Characters outside WinAnsi (cp1252) that have a faithful plain equivalent.
#: Everything else is first decomposed (NFKD: "ő" -> "o" + accent, "ﬁ" -> "fi",
#: full-width forms -> ASCII) and only then, if nothing remains, shown as "?".
_FALLBACK = {
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2015": "\u2014",
    "\u2212": "-",
    "\u00a0": " ",
    "\u2007": " ",
    "\u2009": " ",
    "\u200a": " ",
    "\u202f": " ",
    "\u200b": "",
    "\u200c": "",
    "\u200d": "",
    "\ufeff": "",
    "\u00ad": "",
    "\u2032": "'",
    "\u2033": '"',
    "\u2035": "'",
    "\u201b": "'",
    "\u201f": '"',
    "\u2043": "-",
    "\u25cf": "\u2022",
    "\u25aa": "\u2022",
    "\u25e6": "\u2022",
    "\u2192": "->",
    "\u2190": "<-",
    "\u2194": "<->",
    "\u2264": "<=",
    "\u2265": ">=",
    "\u2248": "~",
    "\u2260": "!=",
    "\u2713": "v",
    "\u2714": "v",
    "\u0141": "L",
    "\u0142": "l",
    "\u0110": "D",
    "\u0111": "d",
    "\u0131": "i",
    "\u0126": "H",
    "\u0127": "h",
    "\u0166": "T",
    "\u0167": "t",
    "\u014a": "N",
    "\u014b": "n",
}


def _char(ch: str) -> bytes:
    try:
        return ch.encode("cp1252")
    except UnicodeEncodeError:
        pass
    if ch in _FALLBACK:
        return _FALLBACK[ch].encode("cp1252")
    if unicodedata.combining(ch):
        return b""  # an accent of its own, as in Yoruba "ọ̀": the letter is already there
    decomposed = unicodedata.normalize("NFKD", ch)
    kept = bytearray()
    for part in decomposed:
        if unicodedata.combining(part):
            continue
        try:
            kept += part.encode("cp1252")
        except UnicodeEncodeError:
            kept = bytearray()
            break
    return bytes(kept) if kept else b"?"


def _encode(text: str) -> bytes:
    """Text in the PDF fonts' WinAnsi encoding, transliterating what it lacks.

    Characters the standard fonts can draw (all of Latin-1 plus the cp1252
    punctuation, such as curly quotes, dashes, bullets and the euro sign) are
    kept as they are; the rest get their closest plain form, so Polish, Czech,
    Turkish or Vietnamese names lose only their accents, and "?" is left only
    for scripts with no Latin form (DOCX keeps every character).
    """
    try:
        return text.encode("cp1252")
    except UnicodeEncodeError:
        return b"".join(_char(ch) for ch in text)


#: Widths (1/1000 em) of the wide WinAnsi characters above 126; others use the
#: width of their base letter ("é" as "e"), or 556 when they have none.
_WIDE = {
    "\u2014": 1000,
    "\u2026": 1000,
    "\u2030": 1000,
    "\u2122": 1000,
    "\u00c6": 1000,
    "\u0152": 1000,
    "\u00e6": 889,
    "\u0153": 944,
    "\u00a9": 737,
    "\u00ae": 737,
    "\u2022": 350,
    "\u2018": 222,
    "\u2019": 222,
    "\u201a": 222,
    "\u201c": 333,
    "\u201d": 333,
    "\u201e": 333,
    "\u00a0": 278,
}


def _byte_width(c: int, table: list[int]) -> int:
    if 32 <= c <= 126:
        return table[c - 32]
    ch = bytes([c]).decode("cp1252", "replace")
    if ch in _WIDE:
        return _WIDE[ch]
    base = unicodedata.normalize("NFKD", ch)[:1]
    return table[ord(base) - 32] if base and 32 <= ord(base) <= 126 else 556


def _width(text: bytes, size: float, bold: bool) -> float:
    table = _BOLD if bold else _HELV
    return sum(_byte_width(c, table) for c in text) * size / 1000


def _wrap(text: str, size: float, bold: bool, width: float) -> list[bytes]:
    words = _encode(text).split(b" ")
    lines: list[bytes] = []
    current = b""
    for word in words:
        trial = word if not current else current + b" " + word
        if _width(trial, size, bold) <= width or not current:
            current = trial
            while _width(current, size, bold) > width and len(current) > 1:
                # A single word longer than the line: hard-break it.
                cut = len(current)
                while cut > 1 and _width(current[:cut], size, bold) > width:
                    cut -= 1
                lines.append(current[:cut])
                current = current[cut:]
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [b""]


def _pdf_string(raw: bytes) -> bytes:
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


#: A resume or a cover letter is never longer than this (D-091).
MAX_PAGES = 2
#: Type sizes tried, largest first, to bring a document within ``MAX_PAGES``.
_SCALES = (1.0, 0.95, 0.9)


def _layout(
    content: dict[str, Any], scale: float, limit: int | None = None
) -> list[list[bytes]] | None:
    """The drawing operations of each page; None once it is over ``limit`` pages."""
    pages: list[list[bytes]] = [[]]
    y = PAGE_H - MARGIN
    bottom = MARGIN + FOOTER
    items = blocks(content)
    for index, block in enumerate(items):
        if limit is not None and len(pages) > limit:
            return None
        size, bold, before, after, indent = _STYLE[block.style]
        size, before, after = size * scale, before * scale, after * scale
        leading = size * 1.3
        lines = _wrap(block.text, size, bold, PAGE_W - 2 * MARGIN - indent)
        need = before + leading * min(len(lines), 2)
        if block.style in ("section", "heading") and index + 1 < len(items):
            need += _STYLE[items[index + 1].style][0] * scale * 1.3  # keep with the next line
        if y - need < bottom and pages[-1]:
            pages.append([])
            y = PAGE_H - MARGIN
        y -= before
        font = b"/F2" if bold else b"/F1"
        for i, raw in enumerate(lines):
            if y - leading < bottom:
                pages.append([])
                y = PAGE_H - MARGIN
            y -= leading
            x = MARGIN + indent
            ops = pages[-1]
            if block.style == "bullet" and i == 0:
                ops.append(b"BT /F1 %.1f Tf %.2f %.2f Td (\x95) Tj ET" % (size, MARGIN + 2, y))
            ops.append(
                b"BT %s %.1f Tf %.2f %.2f Td %s Tj ET" % (font, size, x, y, _pdf_string(raw))
            )
        if block.style == "section":
            pages[-1].append(
                b"0.6 G 0.5 w %.2f %.2f m %.2f %.2f l S 0 G"
                % (MARGIN, y - 3, PAGE_W - MARGIN, y - 3)
            )
            y -= 3
        y -= after
    return None if limit is not None and len(pages) > limit else pages


def _fitting(content: dict[str, Any]) -> tuple[float, list[list[bytes]]] | None:
    """Laid out at the largest type size that keeps to ``MAX_PAGES``."""
    for scale in _SCALES:
        pages = _layout(content, scale, MAX_PAGES)
        if pages is not None:
            return scale, pages
    return None


def fits(content: dict[str, Any]) -> bool:
    return _fitting(content) is not None


def _pages(content: dict[str, Any]) -> list[list[bytes]]:
    """Within ``MAX_PAGES`` if any type size allows it, else at full size (the
    caller decides what to do about a longer document)."""
    found = _fitting(content)
    return found[1] if found else (_layout(content, _SCALES[0]) or [[]])


def page_count(content: dict[str, Any]) -> int:
    return len(_pages(content))


def render_pdf(content: dict[str, Any], title: str) -> bytes:
    pages = _pages(content)
    total = len(pages)
    objects: list[bytes] = []

    def add(obj: bytes) -> int:
        objects.append(obj)
        return len(objects)

    catalog = add(b"")  # placeholder, filled below
    pages_id = add(b"")
    f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2 = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )
    kids = []
    for number, ops in enumerate(pages, start=1):
        footer = _pdf_string(_encode(f"Page {number} of {total}"))
        stream = b"\n".join(
            [*ops, b"0.4 g BT /F1 8 Tf %.2f %.2f Td %s Tj ET 0 g" % (MARGIN, MARGIN - 10, footer)]
        )
        content_id = add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        kids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] "
                b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>"
                % (pages_id, PAGE_W, PAGE_H, f1, f2, content_id)
            )
        )
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
    objects[pages_id - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % k for k in kids),
        total,
    )
    stamp = datetime.now(UTC).strftime("D:%Y%m%d%H%M%SZ").encode()
    info = add(
        b"<< /Title %s /Producer (SCREED) /CreationDate (%s) >>"
        % (_pdf_string(_encode(title)), stamp)
    )

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n%s\nendobj\n" % (number, obj))
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(
        b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
        % (len(objects) + 1, catalog, info, xref)
    )
    return out.getvalue()


# --- DOCX --------------------------------------------------------------------------------

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

_DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""


def _style(
    sid: str, name: str, size: int, bold: bool, before: int, after: int, extra: str = ""
) -> str:
    b = "<w:b/>" if bold else ""
    return (
        f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/>'
        f'<w:basedOn w:val="Normal"/><w:qFormat/>'
        f'<w:pPr><w:spacing w:before="{before}" w:after="{after}"/>{extra}</w:pPr>'
        f'<w:rPr>{b}<w:sz w:val="{size}"/></w:rPr></w:style>'
    )


def _styles(scale: float) -> str:
    """Word styles at the PDF's sizes, so both formats keep to the same length."""

    def z(half_points: int) -> int:
        return round(half_points * scale)

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{_W}">'
        '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>'
        f'<w:sz w:val="{z(20)}"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
        '<w:pPrDefault><w:pPr><w:spacing w:after="60" w:line="240" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
        + _style("Title", "Title", z(36), True, 0, 60)
        + _style("Subtitle", "Subtitle", z(22), False, 0, 40)
        + _style(
            "Heading1",
            "heading 1",
            z(24),
            True,
            200,
            80,
            '<w:keepNext/><w:pBdr><w:bottom w:val="single" w:sz="4" w:space="1" w:color="999999"/></w:pBdr><w:outlineLvl w:val="0"/>',
        )
        + _style(
            "Heading2", "heading 2", z(21), True, 120, 20, '<w:keepNext/><w:outlineLvl w:val="1"/>'
        )
        + _style("Meta", "Meta", z(18), False, 0, 40, "<w:keepNext/>")
        + _style(
            "ListBullet",
            "List Bullet",
            z(20),
            False,
            0,
            20,
            '<w:ind w:left="360" w:hanging="240"/>',
        )
        + "</w:styles>"
    )


_DOCX_STYLE = {
    "name": "Title",
    "headline": "Subtitle",
    "contact": "Meta",
    "section": "Heading1",
    "heading": "Heading2",
    "meta": "Meta",
    "para": None,
    "bullet": "ListBullet",
}

_XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _para(block: Block) -> str:
    style = _DOCX_STYLE[block.style]
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    text = escape(_XML_BAD.sub("", ("• " if block.style == "bullet" else "") + block.text))
    return f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def render_docx(content: dict[str, Any], title: str) -> bytes:
    found = _fitting(content)
    scale = found[0] if found else _SCALES[0]
    body = "".join(_para(b) for b in blocks(content))
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W}"><w:body>{body}'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/>'
        "</w:sectPr></w:body></w:document>"
    )
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"<dc:title>{escape(_XML_BAD.sub('', title))}</dc:title>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        "</cp:coreProperties>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", _styles(scale))
        z.writestr("docProps/core.xml", core)
    return buffer.getvalue()

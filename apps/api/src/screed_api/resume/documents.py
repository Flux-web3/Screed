"""Text extraction from uploaded resumes (PDF and DOCX), entirely in-process.

The bytes are untrusted: every format is checked by signature (not by the
client's file name or content type), sizes and page counts are capped, DOCX
archives are checked for zip bombs and XML entity declarations, and any parser
failure becomes a typed ``DocumentError``. Nothing here touches the network or
the filesystem, and the bytes are never kept after extraction.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from xml.etree import ElementTree

MAX_PAGES = 12
MAX_TEXT_CHARS = 60_000
DOCX_MAX_UNCOMPRESSED = 8 * 1024 * 1024
DOCX_MAX_RATIO = 100
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class DocumentError(Exception):
    """A document that cannot be read; ``code`` is shown to the user."""

    MESSAGES = {
        "unsupported_type": "Only PDF and Word (.docx) files are supported.",
        "too_large": "The file is larger than the upload limit.",
        "empty": "The file is empty.",
        "encrypted": "The PDF is password-protected. Remove the password and try again.",
        "too_many_pages": f"The document has more than {MAX_PAGES} pages.",
        "malformed": "The file could not be read. It may be damaged or not a real PDF/DOCX.",
        "no_text": (
            "No text could be found. Scanned or image-only resumes are not supported; "
            "export a text-based PDF or DOCX."
        ),
    }

    def __init__(self, code: str) -> None:
        super().__init__(self.MESSAGES.get(code, code))
        self.code = code


@dataclass(frozen=True)
class ExtractedDocument:
    file_type: str
    text: str
    page_count: int | None


def sniff(data: bytes) -> str:
    """The real file type from its leading bytes."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return "docx"
    raise DocumentError("unsupported_type")


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    # Drop control characters other than newline and tab (PDF extraction noise).
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    text = text.replace("\t", " ")
    lines = [re.sub(r"[ \u00a0]+", " ", line).strip() for line in text.split("\n")]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()[:MAX_TEXT_CHARS]


def _pdf(data: bytes) -> ExtractedDocument:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise DocumentError("encrypted")
        count = len(reader.pages)
        if count > MAX_PAGES:
            raise DocumentError("too_many_pages")
        parts: list[str] = []
        total = 0
        for page in reader.pages:
            chunk = page.extract_text() or ""
            parts.append(chunk)
            total += len(chunk)
            if total > MAX_TEXT_CHARS:
                break
    except DocumentError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        raise DocumentError("malformed") from exc
    except Exception as exc:  # noqa: BLE001 - untrusted input: never surface a crash
        raise DocumentError("malformed") from exc
    return ExtractedDocument("pdf", normalize_text("\n".join(parts)), count)


def _docx_xml(archive: zipfile.ZipFile, name: str) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > DOCX_MAX_UNCOMPRESSED:
        raise DocumentError("too_large")
    if info.compress_size and info.file_size / info.compress_size > DOCX_MAX_RATIO:
        raise DocumentError("malformed")
    raw = archive.read(name)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise DocumentError("malformed")
    return raw


def _docx(data: bytes) -> ExtractedDocument:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if "word/document.xml" not in archive.namelist():
                raise DocumentError("unsupported_type")
            total = sum(i.file_size for i in archive.infolist())
            if total > DOCX_MAX_UNCOMPRESSED * 4:
                raise DocumentError("too_large")
            root = ElementTree.fromstring(_docx_xml(archive, "word/document.xml"))
    except DocumentError:
        raise
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError, OSError) as exc:
        raise DocumentError("malformed") from exc
    lines: list[str] = []
    body = root.find(f"{_W}body")
    for para in (body if body is not None else root).iter(f"{_W}p"):
        pieces: list[str] = []
        for node in para.iter():
            if node.tag == f"{_W}t" and node.text:
                pieces.append(node.text)
            elif node.tag == f"{_W}tab":
                pieces.append(" ")
            elif node.tag in (f"{_W}br", f"{_W}cr"):
                pieces.append("\n")
        is_bullet = para.find(f"{_W}pPr/{_W}numPr") is not None
        text = "".join(pieces)
        lines.append(("• " + text) if is_bullet and text.strip() else text)
    return ExtractedDocument("docx", normalize_text("\n".join(lines)), None)


def extract(data: bytes, *, max_bytes: int) -> ExtractedDocument:
    if not data:
        raise DocumentError("empty")
    if len(data) > max_bytes:
        raise DocumentError("too_large")
    kind = sniff(data)
    document = _pdf(data) if kind == "pdf" else _docx(data)
    if len(re.sub(r"\W", "", document.text)) < 40:
        raise DocumentError("no_text")
    return document

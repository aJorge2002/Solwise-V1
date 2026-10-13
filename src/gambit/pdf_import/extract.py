"""Offline text extraction from a PDF (pypdf; no network, nothing executed). Refuses what it cannot read safely, in plain
words. Returns pages as numbered lines so every later figure can cite page and line."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 20
MAX_CHARS = 60_000
MIN_TEXT_CHARS = 40


class PdfRefused(Exception):
    """The PDF cannot be read. ``message`` is plain English for the owner; it never quotes the file."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True, slots=True)
class PdfText:
    pages: tuple[tuple[str, ...], ...]  # pages[p - 1][l - 1] is page p, line l (both 1-based for the owner)

    def line(self, page: int, line: int) -> str | None:
        if 1 <= page <= len(self.pages) and 1 <= line <= len(self.pages[page - 1]):
            return self.pages[page - 1][line - 1]
        return None

    def numbered(self) -> str:
        return "\n".join(f"p{p}:l{n} {text}" for p, lines in enumerate(self.pages, 1) for n, text in enumerate(lines, 1))

    def flat(self) -> str:
        return "\n".join(text for lines in self.pages for text in lines)

    @property
    def chars(self) -> int:
        return sum(len(text) for lines in self.pages for text in lines)


def _lines(text: str) -> tuple[str, ...]:
    cleaned = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    return tuple(line for line in cleaned if line)


def extract(data: bytes) -> PdfText:
    if not data.startswith(b"%PDF"):
        raise PdfRefused("not_pdf", "That file is not a PDF.")
    if len(data) > MAX_BYTES:
        raise PdfRefused("too_large", f"That PDF is larger than {MAX_BYTES // (1024 * 1024)} MB. Upload only the pages you need.")
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError:
        raise PdfRefused("unavailable", "Reading PDFs is not available on this server. Export a CSV or Excel file instead.") from None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise PdfRefused("encrypted", "That PDF is password protected. Save an unprotected copy and upload that.")
        if len(reader.pages) > MAX_PAGES:
            raise PdfRefused("too_many_pages", f"That PDF has more than {MAX_PAGES} pages. Upload only the pages with the statement.")
        pages = tuple(_lines(page.extract_text() or "") for page in reader.pages)
    except PdfRefused:
        raise
    except (PyPdfError, ValueError, OSError, KeyError, TypeError, RecursionError):
        raise PdfRefused("unreadable", "That PDF could not be read. Save it again, or export a CSV or Excel file instead.") from None
    text = PdfText(pages)
    if sum(len(t.replace(" ", "")) for lines in pages for t in lines) < MIN_TEXT_CHARS:
        raise PdfRefused("scanned", "That PDF has no text to read (it looks like a scan or a photo). Solwise cannot read "
                                    "scanned documents yet. Export a CSV or Excel file, or a PDF saved from your accounting software.")
    if text.chars > MAX_CHARS:
        raise PdfRefused("too_long", "That PDF has too much text to read at once. Upload only the pages with the statement.")
    return text

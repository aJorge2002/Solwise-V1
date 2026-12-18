"""Read the text of an uploaded résumé (2026-12-18): a PDF through Solwise's own pypdf extractor, a Word .docx through
python-docx. Everything runs on this computer: no network, no OCR, no AI. The caller passes the bytes and drops them
afterwards; nothing here writes a file. A refusal says what to do next in plain words and always offers paste.

The text that comes back is only shown to the user for review. It is saved (and its excerpts found) only when they
press Save, and every excerpt then starts unapproved.
"""

from __future__ import annotations

import io
import zipfile

__all__ = ["MAX_UPLOAD_BYTES", "UploadRefused", "read_upload"]

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_DOCX_ENTRIES = 1_000
MAX_DOCX_UNPACKED = 25 * 1024 * 1024   # a .docx is a zip: refuse one that would unpack into far more than it weighs
PASTE = "You can paste the text of your résumé instead."
_OLE = bytes.fromhex("D0CF11E0A1B11AE1")   # an encrypted .docx, or an old .doc


class UploadRefused(Exception):
    """The file was not read. ``message`` is plain English for the owner and never quotes the file."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def _refuse(code: str, text: str) -> UploadRefused:
    return UploadRefused(code, f"{text} {PASTE}")


def _pdf(data: bytes) -> str:
    from gambit.pdf_import.extract import PdfRefused, extract
    try:
        return extract(data).flat()
    except PdfRefused as refused:
        message = {
            "encrypted": "That PDF is password protected, so it was not read.",
            "too_many_pages": "That PDF has more than 20 pages, so it was not read.",
            "scanned": "That PDF has no text to read. It looks like a scan or a photo, and Solwise does not read those.",
            "too_long": "That PDF has too much text to read at once.",
            "too_large": "That file is larger than 5 MB, so it was not read.",
        }.get(refused.code, "That PDF could not be read.")
        raise _refuse(refused.code, message) from None


def _is_list(paragraph) -> bool:
    """A Word bulleted or numbered paragraph: numbering on the paragraph itself or on its style (or a base style)."""
    p_pr = paragraph._p.pPr
    if p_pr is not None and p_pr.numPr is not None:
        return True
    style = paragraph.style
    while style is not None:
        s_pr = style.element.pPr
        if s_pr is not None and s_pr.numPr is not None:
            return True
        style = style.base_style
    return False


def _docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
            if (len(entries) > MAX_DOCX_ENTRIES or sum(entry.file_size for entry in entries) > MAX_DOCX_UNPACKED
                    or "word/document.xml" not in names):
                raise _refuse("unreadable", "That Word file could not be read.")
    except zipfile.BadZipFile:
        raise _refuse("unreadable", "That Word file could not be read.") from None
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError:
        raise _refuse("unavailable", "Reading Word files is not available here.") from None
    try:
        document = docx.Document(io.BytesIO(data))
        lines: list[str] = []

        def add(paragraph: Paragraph) -> None:
            text = paragraph.text.strip()
            if text:
                lines.append(f"- {text}" if _is_list(paragraph) else text)

        for block in document.iter_inner_content():   # paragraphs and tables in the order they appear
            if isinstance(block, Table):
                for row in block.rows:
                    for cell in row.cells:
                        for paragraph in cell.paragraphs:
                            add(paragraph)
            else:
                add(block)
    except UploadRefused:
        raise
    except Exception:  # noqa: BLE001 - any parser failure on an untrusted file is "could not be read"
        raise _refuse("unreadable", "That Word file could not be read.") from None
    return "\n".join(lines)


def read_upload(filename: str, data: bytes, max_chars: int) -> str:
    """The text of a PDF or .docx résumé, for the user to review. Raises ``UploadRefused`` for anything else."""
    name = (filename or "").lower()
    if not data:
        raise _refuse("empty", "Choose a PDF or Word .docx file to upload.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise _refuse("too_large", "That file is larger than 5 MB, so it was not read.")
    if data.startswith(b"%PDF"):
        text = _pdf(data)
    elif data.startswith(b"PK\x03\x04") and name.endswith(".docx"):
        text = _docx(data)
    elif data.startswith(_OLE) and name.endswith(".docx"):
        raise _refuse("encrypted", "That Word file is password protected, so it was not read.")
    else:
        raise _refuse("unsupported", "Upload a PDF or a Word .docx file. Other kinds of file, including older .doc "
                                     "files, are not read.")
    if not text.strip():
        raise _refuse("no_text", "That file has no text to read.")
    if len(text) > max_chars:
        raise _refuse("too_long", f"That file has more than {max_chars:,} characters of text.")
    return text

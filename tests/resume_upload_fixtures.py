"""Fictional résumé files for the upload tests (2026-12-18), built in memory: a text PDF, an image-only PDF, an
encrypted PDF and Word .docx files. Nothing here is a real person's document."""

from __future__ import annotations

import io

LINES = (
    "JORDAN ELLIS, Independent Program Evaluator, Fresno, CA",
    "Experience",
    "- Led a mixed-methods evaluation of a three-year adult literacy program for a regional nonprofit, 2023–2025.",
    "- Facilitated strategy retreats for the boards of four community organizations.",
    "- Completed the AEA Summer Evaluation Institute (2022).",
    "- Spanish (conversational).",
)


FILLED_CIRCLE = "\u25cf"   # ●, the bullet many word processors export to PDF
NBSP = "\u00a0"
_CIRCLE_BYTE = b"\x80"       # in filled_circle_pdf's font, byte 0x80 is the glyph for ●


def _escape(line: str) -> bytes:
    # WinAnsiEncoding: the en dash is byte 0x96 and the nonbreaking space 0xA0; ● uses filled_circle_pdf's byte 0x80
    raw = _CIRCLE_BYTE.join(part.encode("cp1252") for part in line.split(FILLED_CIRCLE))
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def filled_circle_pdf(lines: tuple[str, ...]) -> bytes:
    """Like ``text_pdf``, with a font whose byte 0x80 draws ● (glyph H18533 in the Adobe glyph list)."""
    return text_pdf(lines, encoding=b"<< /Type /Encoding /BaseEncoding /WinAnsiEncoding /Differences [128 /H18533] >>")


def text_pdf(lines: tuple[str, ...] = LINES, encoding: bytes = b"/WinAnsiEncoding") -> bytes:
    """A one-page PDF whose text layer is ``lines``, one per row, in Helvetica with WinAnsiEncoding."""
    body = b"BT /F1 10 Tf 40 780 Td 14 TL " + b" ".join(b"(" + _escape(line) + b") '" for line in lines) + b" ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(body)).encode() + b" >>\nstream\n" + body + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding " + encoding + b" >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def blank_pdf() -> bytes:
    """A PDF with one page and no text layer, as a scan or photo would have."""
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(612, 792)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def encrypted_pdf() -> bytes:
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(text_pdf())))
    writer.encrypt("fictional-password")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def docx(lines: tuple[str, ...] = LINES, *, word_bullets: bool = True) -> bytes:
    """A .docx with a heading and the bullets as a real Word bulleted list (no dash typed in the text)."""
    import docx as python_docx
    document = python_docx.Document()
    for line in lines:
        if line.startswith("- ") and word_bullets:
            document.add_paragraph(line[2:], style="List Bullet")
        else:
            document.add_paragraph(line)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def empty_docx() -> bytes:
    import docx as python_docx
    out = io.BytesIO()
    python_docx.Document().save(out)
    return out.getvalue()


ENCRYPTED_OFFICE = bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 504   # how Word saves a password-protected file

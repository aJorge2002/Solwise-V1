"""Real PDFs for tests, built here with no extra dependency (2026-10-19). Synthetic content only.

Unlike ``pdf_support.make_pdf`` (one text string per line), these place every cell at its own position, the way accounting software
prints a statement: labels on the left, figures right-aligned under their column headings. Options cover what real files do: several
pages, a running header and page-number footer, a table that continues on the next page, rotated text, a text layer with no usable font
map (garbled), an image-only (scanned) page, and encryption."""

from __future__ import annotations

import io
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "pdf"
CHAR = 5.0   # Helvetica 10 pt averages about 5 points a character


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def cells_for(rows, *, columns=(330, 430, 530), top=740, step=14, label_x=40, indent=12):
    """rows: tuples (label, value, value, ...). A label's leading spaces indent it; values are right-aligned at ``columns``; an
    empty value is simply not printed (a blank cell, never a zero)."""
    cells, y = [], top
    for row in rows:
        label, values = row[0], row[1:]
        depth = len(label) - len(label.lstrip(" "))
        if label.strip():
            cells.append((label_x + indent * depth, y, label.strip(), "l"))
        for x, value in zip(columns, values):
            if value:
                cells.append((x, y, value, "r"))
        y -= step
    return cells


class Page:
    def __init__(self, cells=(), *, rotated_text=False, garbled=False, image: bytes | None = None, image_size=(1200, 1600)):
        self.cells, self.rotated_text, self.garbled, self.image, self.image_size = list(cells), rotated_text, garbled, image, image_size

    def content(self) -> bytes:
        if self.image is not None:
            return b"q 540 0 0 720 36 36 cm /Im1 Do Q"
        parts = ["BT /F1 10 Tf"]
        for x, y, text, align in self.cells:
            if align == "r":
                x -= len(text) * CHAR
            if self.garbled:
                hexed = "".join(f"{0x4100 + ord(c):04X}" for c in text)   # 2-byte codes with no map back to characters
                parts.append(f"1 0 0 1 {x:.1f} {y:.1f} Tm <{hexed}> Tj")
            elif self.rotated_text:
                parts.append(f"0 1 -1 0 {792 - y:.1f} {x:.1f} Tm ({_escape(text)}) Tj")
            else:
                parts.append(f"1 0 0 1 {x:.1f} {y:.1f} Tm ({_escape(text)}) Tj")
        parts.append("ET")
        return " ".join(parts).encode("latin-1")


def build_pdf(pages: list[Page]) -> bytes:
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    font_plain = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    font_cid = (b"<< /Type /Font /Subtype /Type0 /BaseFont /Unmapped /Encoding /Identity-H /DescendantFonts [<< /Type /Font "
                b"/Subtype /CIDFontType2 /BaseFont /Unmapped /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
                b"/DW 500 >>] >>")
    kids = []
    for page in pages:
        content = page.content()
        content_id = len(objects) + 1
        objects.append(b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream")
        resources = b""
        if page.image is not None:
            w, h = page.image_size
            image_id = len(objects) + 1
            objects.append(f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceGray /BitsPerComponent 8 "
                           f"/Filter /DCTDecode /Length {len(page.image)} >>".encode() + b"\nstream\n" + page.image + b"\nendstream")
            resources = f"/XObject << /Im1 {image_id} 0 R >>".encode()
        else:
            font_id = len(objects) + 1
            objects.append(font_cid if page.garbled else font_plain)
            resources = f"/Font << /F1 {font_id} 0 R >>".encode()
        rotate = b"/Rotate 90 " if page.rotated_text else b""
        page_id = len(objects) + 1
        kids.append(page_id)
        objects.append(b"<< /Type /Page /Parent 2 0 R " + rotate + b"/MediaBox [0 0 612 792] /Contents " + str(content_id).encode()
                       + b" 0 R /Resources << " + resources + b" >> >>")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def encrypted(pdf: bytes, user_password: str) -> bytes:
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(pdf)).pages:
        writer.add_page(page)
    writer.encrypt(user_password=user_password, owner_password="owner-only", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def scan_jpeg() -> bytes:
    """A real greyscale JPEG (a photographed page), committed as a fixture so tests need no image library."""
    return (FIXTURES / "scan_page.jpg").read_bytes()


# ---------------------------------------------------------------- statements used across the PDF tests

PL_ROWS = [
    ("Harbor Cafe Ltd",), ("Profit and Loss",), ("For the years ended 31 December",),
    ("Account", "FY2024", "FY2025"),
    ("Revenue",),
    (" Food sales", "300,000", "330,000"),
    (" Drink sales", "120,000", "126,000"),
    ("Total revenue", "420,000", "456,000"),
    ("Cost of goods sold", "(168,000)", "(182,400)"),
    ("Gross profit", "252,000", "273,600"),
    ("Operating expenses",),
    (" Wages", "(150,000)", "(160,000)"),
    (" Rent", "(48,000)", "(48,000)"),
    (" Marketing", "(12,000)", "-"),
    ("Total operating expenses", "(210,000)", "(208,000)"),
    ("Net profit", "42,000", "65,600"),
]

BALANCE_ROWS = [
    ("Harbor Supply LLC",), ("Balance Sheet",), ("As at 30 September 2026",), ("Currency: USD; amounts in whole dollars",),
    ("Account", "30 Sep 2026", "30 Sep 2025"),
    ("ASSETS",), ("Current Assets",),
    (" Business Checking", "42,000", "30,500"),
    (" Accounts Receivable", "28,000", "25,000"),
    (" Inventory", "35,000", "31,000"),
    ("Total Current Assets", "105,000", "86,500"),
    ("Non-current Assets",),
    (" Equipment", "80,000", "80,000"),
    (" Less: Accumulated Depreciation", "(20,000)", "(12,000)"),
    ("Total Non-current Assets", "60,000", "68,000"),
    ("TOTAL ASSETS", "165,000", "154,500"),
    ("LIABILITIES",), ("Current Liabilities",),
    (" Accounts Payable", "22,000", "19,500"),
    (" Sales Tax Payable", "3,000", "2,000"),
    ("Total Current Liabilities", "25,000", "21,500"),
    ("Non-current Liabilities",),
    (" Bank Loan", "45,000", "55,000"),
    ("Total Non-current Liabilities", "45,000", "55,000"),
    ("TOTAL LIABILITIES", "70,000", "76,500"),
    ("EQUITY",),
    (" Owner Capital", "60,000", "60,000"),
    (" Retained Earnings", "35,000", "18,000"),
    ("TOTAL EQUITY", "95,000", "78,000"),
]

CASHFLOW_ROWS = [
    ("Statement of Cash Flows",), ("For the year ended 31 December",),
    ("", "2025", "2024"),
    ("Cash flows from operating activities",),
    (" Net income", "100,000", "80,000"),
    (" Depreciation", "20,000", "18,000"),
    (" Increase in accounts receivable", "(10,000)", "(5,000)"),
    ("Net cash provided by operating activities", "110,000", "93,000"),
    ("Cash flows from investing activities",),
    (" Purchase of equipment", "(40,000)", "(30,000)"),
    ("Net cash used in investing activities", "(40,000)", "(30,000)"),
    ("Cash flows from financing activities",),
    (" Repayment of loan", "(20,000)", "(10,000)"),
    ("Net cash used in financing activities", "(20,000)", "(10,000)"),
    ("Net increase in cash", "50,000", "53,000"),
    ("Cash at beginning of year", "75,000", "22,000"),
    ("Cash at end of year", "125,000", "75,000"),
]

AR_ROWS = [
    ("A/R Aging Summary",), ("As of September 30, 2026",),
    ("Customer", "Current", "1 - 30", "31 - 60", "61 - 90", "91 and over", "Total"),
    ("Acme Corp", "1,200.00", "300.00", "", "", "", "1,500.00"),
    ("Beta LLC", "", "", "250.00", "", "", "250.00"),
    ("Gamma Inc", "400.00", "", "", "", "1,000.00", "1,400.00"),
    ("TOTAL", "1,600.00", "300.00", "250.00", "0.00", "1,000.00", "3,150.00"),
]
AR_COLUMNS = (230, 290, 350, 410, 470, 540)

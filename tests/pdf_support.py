"""Hand-built text PDFs for tests: synthetic content only, no real customer file, no extra dependency."""

from __future__ import annotations

PNL_LINES = [
    "Harbor Cafe Ltd - FICTIONAL TEST DATA",
    "Profit and Loss",
    "Account FY2023 FY2024",
    "Sales 100,000 90,000",
    "Cost of goods sold 40,000 45,000",
    "Payroll 20,000 30,000",
    "Marketing 10,000 10,000",
]
BALANCE_LINES = [
    "Harbor Supply LLC - FICTIONAL TEST DATA",
    "Balance Sheet",
    "As at 30 September 2026",
    "Currency: USD; accrual basis; amounts in whole dollars",
    "Account 30 Sep 2026",
    "ASSETS",
    "Current Assets",
    "Business Checking 42000",
    "Accounts Receivable 28000",
    "Inventory 35000",
    "Prepayments 5000",
    "Total Current Assets 110000",
    "Non-current Assets",
    "Equipment 80000",
    "Less: Accumulated Depreciation -20000",
    "Total Non-current Assets 60000",
    "TOTAL ASSETS 170000",
    "LIABILITIES",
    "Current Liabilities",
    "Accounts Payable 22000",
    "Sales Tax Payable 3000",
    "Current Portion of Loan 10000",
    "Total Current Liabilities 35000",
    "Non-current Liabilities",
    "Bank Loan Long Term 45000",
    "Total Non-current Liabilities 45000",
    "TOTAL LIABILITIES 80000",
    "EQUITY",
    "Owner Capital 60000",
    "Retained Earnings 20000",
    "Current Year Earnings 10000",
    "TOTAL EQUITY 90000",
]


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages: list[list[str]]) -> bytes:
    """One Helvetica line per row, top to bottom. Text only (ASCII)."""
    objects: list[bytes] = []
    n_pages = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n_pages))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    font_id = 3 + 2 * n_pages
    for i, lines in enumerate(pages):
        content = "BT /F1 10 Tf 12 TL 40 760 Td " + " ".join(f"({_escape(line)}) Tj T*" for line in lines) + " ET"
        page_id, content_id = 3 + 2 * i, 4 + 2 * i
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
                       f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode())
        stream = content.encode("latin-1")
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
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

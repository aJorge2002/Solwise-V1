"""Representative files for the intervention measure (2026-10-19): clean ones must save with no question, recoverable ones must save
on their own where the evidence allows, ambiguous ones must ask only what is needed, and unusable ones must be refused plainly.
Shared by tests/test_ingestion_outcomes.py (which pins every outcome) and scripts/ingestion_outcomes.py (which prints the table)."""
from __future__ import annotations

import io
import re
from pathlib import Path

from pdf_layout_support import (AR_COLUMNS, AR_ROWS, BALANCE_ROWS, CASHFLOW_ROWS, FIXTURES as PDF_FIXTURES, Page, build_pdf,
                                cells_for, encrypted)
from test_aging import AP_SUMMARY, AR_DETAIL, AR_SUMMARY
from test_cashflow_statements import IFRS, INDIRECT, MONTHLY_SUBTOTAL
from test_xlsx_formulas import pl_book
from xlsx_support import make_xlsx

FIX = Path(__file__).parent / "fixtures"
BANK = b"Date,Description,Money In,Money Out,Balance\n2026-09-01,Card sales,500,,1500\n2026-09-02,Rent,,1000,500\n2026-09-03,Card sales,700,,1200\n2026-09-04,Supplies,,100,1100\n"
NO_DIRECTION = b"Aging\nName,Current,1-30,31-60,Total\nNorth,100,50,0,150\nSouth,0,0,75,75\n"
AR_CLASH = AR_DETAIL.replace(b"Total for Current,,,,,,300.00,300.00",
                             b"2026-09-10,Invoice,1005,Beta LLC,2026-10-10,0,300.00,350.00\nTotal for Current,,,,,,300.00,300.00")


def _multipage_balance() -> bytes:
    header = [(40, 770, "Harbor Supply LLC  -  Confidential", "l")]
    first = cells_for(BALANCE_ROWS[:18]) + header + [(280, 30, "Page 1 of 2", "l")]
    second = cells_for([("Balance Sheet (continued)",), ("Account", "30 Sep 2026", "30 Sep 2025")] + BALANCE_ROWS[18:]) + header + \
        [(280, 30, "Page 2 of 2", "l")]
    return build_pdf([Page(first), Page(second)])


def _wrong_total_pdf() -> bytes:
    rows = [r if r[0] != "TOTAL EQUITY" else ("TOTAL EQUITY", "96,000", "78,000") for r in BALANCE_ROWS]
    return build_pdf([Page(cells_for(rows))])


def _stacked() -> bytes:
    from test_sheet_statements import STACKED
    return STACKED


def _uncached_book() -> bytes:
    rows = [["Account", "2025-01", "2025-02"], ["Sales", 3000, 3300], ["Cost of goods sold", 1000, 1100], ["Rent", 500, 550],
            ["Gross profit", ("formula", None, "B2-B3"), ("formula", 2200, "C2-C3")]]
    return make_xlsx({"P&L": rows})


# (group, name, file name, bytes factory, expected outcome)
# outcomes: "saved" (a report, no question), "batch" (several reports), "check" (the check page: a question or a confirmation),
#           "refused" (a plain refusal, nothing held)
CASES = [
    ("clean", "Receivables aging summary (CSV)", "export.csv", lambda: AR_SUMMARY, "saved"),
    ("clean", "Receivables aging detail, QuickBooks style (CSV)", "report.csv", lambda: AR_DETAIL, "saved"),
    ("clean", "Payables aging summary (CSV)", "export.csv", lambda: AP_SUMMARY, "saved"),
    ("clean", "Cash flow, US indirect yearly (CSV)", "cf.csv", lambda: INDIRECT, "saved"),
    ("clean", "Cash flow, IFRS with FX line (CSV)", "cf.csv", lambda: IFRS, "saved"),
    ("clean", "P&L + balance sheet + cash flow workbook (XLSX)", "statements.xlsx",
     lambda: (FIX / "pl_workbooks" / "HarborPine_Financial_Statements.xlsx").read_bytes(), "batch"),
    ("clean", "P&L, balance sheet and cash flow stacked in one CSV", "statements.csv", lambda: _stacked(), "batch"),
    ("clean", "Balance sheet (text PDF)", "bs.pdf", lambda: build_pdf([Page(cells_for(BALANCE_ROWS))]), "saved"),
    ("clean", "Cash flow statement (text PDF)", "cf.pdf", lambda: build_pdf([Page(cells_for(CASHFLOW_ROWS))]), "saved"),
    ("clean", "Receivables aging (text PDF)", "ar.pdf", lambda: build_pdf([Page(cells_for(AR_ROWS, columns=AR_COLUMNS))]), "saved"),
    ("recoverable", "Monthly cash flow, subtotal with no headings (CSV)", "cf.csv", lambda: MONTHLY_SUBTOTAL, "saved"),
    ("recoverable", "Balance sheet over two pages, running header/footer (PDF)", "bs.pdf", _multipage_balance, "saved"),
    ("recoverable", "Balance sheet PDF encrypted with no password", "bs.pdf",
     lambda: encrypted(build_pdf([Page(cells_for(BALANCE_ROWS))]), ""), "saved"),
    ("recoverable", "Balance sheet with rotated text (PDF)", "bs.pdf",
     lambda: build_pdf([Page(cells_for(BALANCE_ROWS), rotated_text=True)]), "saved"),
    ("recoverable", "P&L workbook, a formula with no saved result (XLSX)", "pl.xlsx", _uncached_book, "saved"),
    ("recoverable", "Receivables detail, one invoice listed twice differently (CSV)", "ar.csv", lambda: AR_CLASH, "saved"),
    ("recoverable", "Text P&L + scanned balance sheet, no OCR (PDF)", "mixed.pdf",
     lambda: (PDF_FIXTURES / "mixed_text_and_scan.pdf").read_bytes(), "saved"),   # its P&L's totals settle its questions
    ("ambiguous", "Aging report that does not say whose money it is (CSV)", "export.csv", lambda: NO_DIRECTION, "check"),
    ("ambiguous", "Balance sheet PDF whose equity total does not add up", "bs.pdf", _wrong_total_pdf, "check"),
    ("ambiguous", "Workbook saved without recalculating (stale SUM)", "pl.xlsx",
     lambda: pl_book(b5=("formula", 1400, "SUM(B3:B4)"), c5=("formula", 1650, "C3+C4")), "check"),
    ("invalid", "Scanned balance sheet, no OCR on this server (PDF)", "scan.pdf",
     lambda: (PDF_FIXTURES / "scanned_balance_sheet.pdf").read_bytes(), "refused"),
    ("invalid", "PDF with a garbled text layer", "bad.pdf", lambda: build_pdf([Page(cells_for(BALANCE_ROWS), garbled=True)]), "refused"),
    ("invalid", "PDF with a password", "locked.pdf", lambda: encrypted(build_pdf([Page(cells_for(BALANCE_ROWS))]), "secret"), "refused"),
    ("invalid", "Bank statement (CSV)", "bank.csv", lambda: BANK, "refused"),
]


def run(env, client, name: str, data: bytes) -> tuple[str, str]:
    """(outcome, location or status) for one upload through the real route."""
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), name)}
    response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    if response.status_code >= 400:
        return "refused", str(response.status_code)
    location = response.headers.get("Location", "")
    if "/financials/batch/" in location:
        return "batch", location
    if "/financials/check/" in location:
        return "check", location
    if re.search(r"/financials/(reports|balance|documents)/|/sales/", location):
        return "saved", location
    return "other", location

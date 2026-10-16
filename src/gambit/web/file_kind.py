"""What a refused file looks like, from its column headings only (2026-10-12). Used to word a refusal plainly ("This
looks like a sales pipeline") instead of listing cells that are not amounts. It decides nothing about the file and
quotes nothing from it: it only picks the wording."""

from __future__ import annotations

import csv
import io
import re

# (kind shown to the owner, what Solwise reads instead, heading words that must all appear in one heading row)
_KINDS = (
    ("a list of contacts or leads", "Contacts and leads are not sales yet.", ({"email"}, {"first name", "last name", "phone"})),
    ("a sales pipeline (deals, not completed sales)", "A pipeline shows hoped-for sales; upload the sales you have "
     "actually made instead.", ({"deal stage", "deal name", "probability", "close date"},)),
    ("supplier bills (costs you pay)", "Bills are costs; your profit and loss already includes them.",
     ({"supplier", "vendor"}, {"invoice no", "invoice", "inv date", "net", "gross", "due date"})),
    ("a stock report", "Solwise reads stock reports that have a SKU column and a quantity-on-hand column, and this one is missing one of them.", ({"qty on hand", "on hand", "reorder pt", "reorder point",
                                                                  "bin loc", "stock"},)),
    ("sales targets or commission", "Targets and commission are about your team, not your sales or profit.",
     ({"commission", "comm rate", "comm earned", "annual target", "quota", "target"},)),
)


BALANCE_SHEET_MESSAGE = ("A balance sheet shows what you own and owe on one day, not profit. Solwise cannot analyse balance "
                         "sheets from this page yet; upload a profit and loss or a sales export instead.")


def is_balance_sheet(data: bytes) -> bool:
    """A balance sheet (any accounting package's style), told by its own total lines: it has both "total assets" and
    "total liabilities" (or "total equity"). The words "balance sheet" alone are not enough. Quotes nothing."""
    text = data[:200000].decode("utf-8", errors="replace").casefold()
    return "total assets" in text and ("total liabilities" in text or "total equity" in text)


def looks_like(data: bytes) -> str | None:
    """'a sales pipeline (...)' etc. with what to upload instead, or None when the headings do not say."""
    text = data[:20000].decode("utf-8", errors="replace")
    try:
        rows = list(csv.reader(io.StringIO(text, newline="")))[:15]
    except csv.Error:
        return None  # not a table at all: the importer's own message stands
    for row in rows:
        headings = {re.sub(r"\s+", " ", cell.strip().casefold()) for cell in row if cell.strip()}
        if len(headings) < 3:
            continue
        for kind, instead, groups in _KINDS:
            if all(headings & group for group in groups):
                return f"{kind}. {instead}"
    return None



TRANSACTION_LIST_MESSAGE = (
    "This looks like a list of transactions (one row for each payment or bank entry), not a profit and loss. Solwise needs a "
    "summarised profit and loss, with accounts or categories as rows and periods (months, quarters or years) as columns; "
    "export a Profit and Loss report from your accounting software. If every row is a sale, upload a sales export with one "
    "row per sale instead. Solwise does not turn bank or payment activity into a profit and loss.")

_DATE_HEADING = re.compile(r"(?<![a-z])date(?![a-z])")
_DESCRIPTION_HEADINGS = frozenset({"description", "details", "memo", "narrative", "payee", "particulars", "reference",
                                   "transaction type", "type", "name", "merchant"})
_AMOUNT_HEADINGS = frozenset({"amount", "debit", "credit", "gross", "net", "balance", "withdrawal", "withdrawals", "deposit",
                              "deposits", "money in", "money out", "paid in", "paid out"})
_DATE_VALUE = re.compile(r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{1,2}[ -][A-Za-z]{3,9}[ -]\d{2,4}|"
                         r"[A-Za-z]{3,9} \d{1,2},? \d{4})(?:[ T]\d{1,2}:\d{2}(?::\d{2})?.*)?")
_MIN_DATED_ROWS = 3
_MIN_DATED_SHARE = 0.75


def _norm(cell: str) -> str:
    return re.sub(r"\s+", " ", cell.strip().casefold())


def is_transaction_list(data: bytes) -> bool:
    """True only when several independent signs agree (step 4, 2026-10-14): a heading row with a date heading, a
    description-like heading and an amount-like heading, and at least three data rows (three quarters of them) holding a
    date in the date column. A title date, one incidental date, a monthly summary, or a layout the headings do not name is
    never enough. Decides nothing else about the file and quotes nothing from it."""
    text = data[:200000].decode("utf-8", errors="replace")
    try:
        rows = list(csv.reader(io.StringIO(text, newline="")))[:400]
    except csv.Error:
        return False
    for heading_at, row in enumerate(rows[:15]):   # a title row above the headings is skipped, not mistaken for them
        cells = [c.strip() for c in row if c.strip()]
        if len(cells) < 3:
            continue
        headings = [_norm(c) for c in row]
        if not (any(h in _DESCRIPTION_HEADINGS for h in headings) and any(h in _AMOUNT_HEADINGS for h in headings)):
            continue
        body = [r for r in rows[heading_at + 1:] if sum(1 for c in r if c.strip()) >= 2]
        for column, heading in enumerate(headings):
            if not _DATE_HEADING.search(heading):
                continue
            dated = sum(1 for r in body if column < len(r) and _DATE_VALUE.fullmatch(r[column].strip()))
            if dated >= _MIN_DATED_ROWS and dated / len(body) >= _MIN_DATED_SHARE:
                return True
    return False

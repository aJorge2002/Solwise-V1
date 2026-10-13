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
    ("a stock report", "Stock levels are not sales or profit.", ({"qty on hand", "on hand", "reorder pt", "reorder point",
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

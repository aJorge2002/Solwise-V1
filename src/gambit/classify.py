"""What kind of business document a table is, decided from its content (2026-10-19).

One decision used by every path that receives a table: upload intake, choosing another workbook sheet, scoring a workbook's sheets and
each section of a PDF. Before this, intake and sheet scoring asked different questions in different orders, so a balance sheet or a
cash flow inside a workbook was scored as a profit and loss and a receivables aging report could pass as sales.

Content decides. Order: documents with their own readers (pipeline, targets, receivables/payables aging, stock, cash flow) by their
headings and lines -> sales exports -> balance sheets by their own total lines -> a list of transactions (refused for the P&L path) ->
the profit and loss reader, which decides the rest. A file name is supporting evidence only: it can pick between readers when the
content alone ends in the lenient P&L fallback AND the named reader reads the table cleanly; it never overrides a content decision.
Pure: bytes in, a decision out. Nothing is logged."""

from __future__ import annotations

import re
from dataclasses import dataclass

KINDS = ("pl", "sales", "balance", "cashflow", "stock", "pipeline", "targets", "receivables", "payables")
NAMES = {"pl": "profit and loss", "sales": "sales export", "balance": "balance sheet", "cashflow": "cash flow statement",
         "stock": "stock report", "pipeline": "sales pipeline", "targets": "sales targets and commission",
         "receivables": "receivables aging", "payables": "payables aging"}

_FILENAME_HINTS = (
    ("cashflow", re.compile(r"cash ?flows?|statement of cash|\bcf\b")),
    ("balance", re.compile(r"balance ?sheet|financial position|\bbs\b")),
    ("receivables", re.compile(r"\b(a ?r|receivables?|debtors?)\b.*\bag(e)?ing\b|\bag(e)?(ing|d)\b.*\b(receivables?|debtors?)\b")),
    ("payables", re.compile(r"\b(a ?p|payables?|creditors?)\b.*\bag(e)?ing\b|\bag(e)?(ing|d)\b.*\b(payables?|creditors?)\b")),
    ("pl", re.compile(r"profit|loss|p ?& ?l|\bpnl\b|income statement")),
)


@dataclass(frozen=True, slots=True)
class Classification:
    kind: str | None          # one of KINDS, or None when the table is refused before any reader
    reason: str               # short code naming the evidence that decided it
    refusal: str | None = None   # "transaction_list" when the P&L path must refuse it
    hint: str | None = None      # the kind the file name suggests, when it suggests one


def filename_hint(filename: str | None) -> str | None:
    if not filename:
        return None
    name = re.sub(r"[_.\-/\\]+", " ", filename.casefold())
    for kind, pattern in _FILENAME_HINTS:
        if pattern.search(name):
            return kind
    return None


def _reads_cleanly(kind: str, data: bytes) -> bool:
    """The named reader reads this table with no refusal (used only to let a file name pick between readers)."""
    if kind == "cashflow":
        from gambit.crm_import.cashflow import analyze_cashflow, read_cashflow
        result = read_cashflow(data)
        if result.status != "ready":
            return False
        months = analyze_cashflow(result)["months"]
        return bool(months) and any(m["status"] in ("balanced", "partial_check") for m in months)
    if kind == "balance":
        from gambit.balance.api import analyze_balance_sheet
        return analyze_balance_sheet(data).status == "ready"
    if kind in ("receivables", "payables"):
        from gambit.crm_import.aging import read_aging
        return read_aging(data).status == "ready"
    return False


def classify_table(data: bytes, *, filename: str | None = None, sales: bool = True, docs: bool = True,
                   balance: bool = True) -> Classification:
    """The kind of document this table is. ``sales``, ``docs`` and ``balance`` say which readers this server has switched on."""
    from gambit.crm_import.detect import crm_kind
    from gambit.web.file_kind import is_balance_sheet, is_transaction_list
    hint = filename_hint(filename)
    if docs and (found := crm_kind(data, filename)):
        return Classification(found, "document_headings", hint=hint)
    if sales:
        from gambit.web import sales_flow   # local import: sales_flow is a web module
        if sales_flow.is_sales_file(data):
            return Classification("sales", "sales_headings", hint=hint)
    if balance and is_balance_sheet(data):
        return Classification("balance", "balance_total_lines", hint=hint)
    if is_transaction_list(data):
        return Classification(None, "transaction_list", refusal="transaction_list", hint=hint)
    if hint in ("cashflow", "balance") and ((hint == "cashflow" and docs) or (hint == "balance" and balance)) and _reads_cleanly(hint, data):
        return Classification(hint, "file_name_and_reader", hint=hint)
    return Classification("pl", "pl_reader", hint=hint)


# ---------------------------------------------------------------- several statements on one sheet (2026-10-19)

MIN_FIGURE_ROWS = 3
_NUMBERISH = re.compile(r"^[-+(]?[$£€]?\s?-?\d[\d,]*(\.\d+)?\)?%?$")


@dataclass(frozen=True, slots=True)
class TablePart:
    """One statement of a sheet that holds several. ``data`` holds only its rows (readers look for headings near the top), so row N
    of a report on it is row N + ``first_row`` - 1 of the owner's sheet; the report says so."""

    title: str
    kind_hint: str | None
    first_row: int
    last_row: int
    data: bytes

    @property
    def label(self) -> str:
        return f"{self.title}, rows {self.first_row}-{self.last_row}"

    def note(self) -> str:
        return (f'This report is the statement under "{self.title}", rows {self.first_row}-{self.last_row} of your file, which holds '
                f"more than one statement. Row numbers in this report count from its first row: row 1 here is row {self.first_row} of "
                "your file.")


def table_parts(data: bytes) -> list[TablePart]:
    """The statements of one sheet, cut at statement titles ("Balance Sheet", "Statement of Cash Flows" ...) whose kind differs from
    the statement being read. Empty unless the sheet holds two or more statements that each have figures on at least three rows."""
    import csv
    import io

    from gambit.books_import.contracts import ImportLimits
    from gambit.books_import.grid import GridError, read_grid
    from gambit.pdf_import.tables import title_kind
    try:
        grid = read_grid(data, ImportLimits())
    except GridError:
        return []
    rows = [list(r) for r in grid.rows]
    starts: list[tuple[int, str, str | None]] = []   # (0-based row, title, kind)
    current: str | None = None
    for index, row in enumerate(rows):
        filled = [c.strip() for c in row if c.strip()]
        if len(filled) != 1 or len(filled[0]) > 90:
            continue
        kind = title_kind(filled[0])
        if kind is None or "continued" in filled[0].casefold():
            continue
        if current is None:
            starts.append((index, filled[0], kind))
            current = kind
        elif kind != current:
            starts.append((index, filled[0], kind))
            current = kind
    if len(starts) < 2:
        return []
    # a statement's title block (a company name just above its title) goes with it
    bounds = []
    for n, (index, title, kind) in enumerate(starts):
        begin = 0 if n == 0 else index
        while n and begin > starts[n - 1][0] + 1 and sum(1 for c in rows[begin - 1] if c.strip()) == 1 and \
                not any(_NUMBERISH.match(c.strip()) for c in rows[begin - 1] if c.strip()) and index - begin < 2:
            begin -= 1
        bounds.append([begin, title, kind])
    parts = []
    for n, (begin, title, kind) in enumerate(bounds):
        end = bounds[n + 1][0] if n + 1 < len(bounds) else len(rows)
        figures = sum(1 for r in rows[begin:end] if any(_NUMBERISH.match(c.strip()) for c in r if c.strip()))
        if figures < MIN_FIGURE_ROWS:
            return []   # a title with no table under it: not two statements, so the sheet is read whole as before
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        last = max((i for i in range(begin, end) if any(c.strip() for c in rows[i])), default=begin)
        writer.writerows(rows[begin:last + 1])
        parts.append(TablePart(title, kind, begin + 1, last + 1, out.getvalue().encode("utf-8")))
    return parts

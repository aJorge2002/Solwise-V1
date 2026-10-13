"""Turn verified rows into the CSV text the existing readers already understand. Nothing is added: amounts stay exactly as
printed, a missing amount stays blank (never zero), and the reader's own checks (units, totals, dates) run afterwards."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from gambit.pdf_import.verify import Row


@dataclass(frozen=True, slots=True)
class Source:
    label: str
    column: str
    amount: str
    where: str  # "page 2, line 14"


def _where(row: Row) -> str:
    return f"page {row.page}, line {row.line}"


def _csv(rows: list[list[str]]) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _columns(rows: list[Row]) -> list[str]:
    seen: list[str] = []
    for row in rows:
        if row.amount and row.column not in seen:
            seen.append(row.column)
    return seen


def build_pl(rows: list[Row]) -> tuple[bytes, list[Source]]:
    """Accounts down the side, periods across the top (a layout the P&L importer reads). Headings are left out."""
    ordered = sorted((r for r in rows if r.amount), key=lambda r: (r.page, r.line))
    columns = _columns(ordered)
    table: dict[tuple[int, int, str], dict[str, str]] = {}
    for row in ordered:
        table.setdefault((row.page, row.line, row.label), {})[row.column] = row.amount
    grid = [["Account", *columns]] + [[label, *(cells.get(c, "") for c in columns)] for (_p, _l, label), cells in table.items()]
    return _csv(grid), [Source(r.label, r.column, r.amount, _where(r)) for r in ordered]


def build_balance(rows: list[Row]) -> tuple[bytes, list[Source]]:
    """Headings and lines in document order, one amount column per as-at date, with the title the balance reader looks for."""
    ordered = sorted(rows, key=lambda r: (r.page, r.line))
    columns = _columns(ordered)
    table: dict[tuple[int, int, str], dict[str, str]] = {}
    for row in ordered:
        table.setdefault((row.page, row.line, row.label), {})
        if row.amount:
            table[(row.page, row.line, row.label)][row.column] = row.amount
    grid = [["Balance Sheet"], ["Account", *columns]] + [[label, *(cells.get(c, "") for c in columns)] for (_p, _l, label), cells in table.items()]
    return _csv(grid), [Source(r.label, r.column, r.amount, _where(r)) for r in ordered if r.amount]

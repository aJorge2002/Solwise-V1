"""Zero-input import (2026-10-15): which sheets of a workbook hold data, and which one to read first. Pure: bytes in,
scores out. A sheet is scored by what Solwise can read from it, never by its name, so "Dashboard" or "Read Me" lose
because they hold no table, not because of what they are called."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from gambit.crm_import import stock
from gambit.books_import import ImportOptions, ImportStatus as PlStatus, import_statement
from gambit.sales_import import ImportStatus, SalesOptions
from gambit.sales_import.reader import import_sales


@dataclass(frozen=True, slots=True)
class SheetScore:
    kind: str | None   # "sales" | "pl" | "stock" | None (nothing readable)
    ready: bool        # reads with no question at all
    rows: int          # data rows read
    clean: bool = False   # a P&L whose only open questions are period/currency/units (none about what an account is)

    @property
    def offerable(self) -> bool:
        """Worth offering as its own upload: it reads with no question, or only asks things a real statement asks."""
        return self.ready or self.clean

    @property
    def key(self) -> tuple[int, int, int]:
        return (self.kind is not None, self.ready, self.rows)


def stock_rows(data: bytes) -> int | None:
    """Stock lines in a sheet whose headings name a stock report (a SKU and a quantity on hand), else None."""
    if stock.stock_kind(data) is None:
        return None
    result = stock.read_stock(data)
    return len(result.lines) if result.status == "ready" else None


def score_sheet(data: bytes, today: date) -> SheetScore:
    from gambit.web import sales_flow   # local import: sales_flow imports financials helpers
    if (rows := stock_rows(data)) is not None:
        return SheetScore("stock", True, rows)
    if sales_flow.is_sales_file(data):
        result = import_sales(data, SalesOptions(today=today))
        if result.lines or result.status is ImportStatus.READY:
            return SheetScore("sales", result.status is ImportStatus.READY, result.counts.rows_read)
    pl = import_statement(data, ImportOptions())
    if pl.status is not PlStatus.REJECTED:
        unknown_accounts = any(q.id.startswith("category:") for q in pl.blocking_clarifications)
        return SheetScore("pl", pl.status is PlStatus.READY, len(pl.records), clean=not unknown_accounts)
    return SheetScore(None, False, 0)


def pick_sheets(scored: list[tuple[int, SheetScore]]) -> tuple[int, tuple[int, ...]]:
    """(the sheet to read, other readable sheets of a DIFFERENT kind to offer as their own uploads). A second sheet of
    the same kind (a monthly summary of the order list) is not read again, and one that needs answers is not offered."""
    readable = [(i, s) for i, s in scored if s.kind is not None]
    if not readable:
        return scored[0][0] if scored else 0, ()
    best_index, best = max(readable, key=lambda item: (item[1].key, -item[0]))
    # An extra sheet becomes its own upload only when it reads cleanly (no question, or only period/currency/units): a stale pivot or a scrap of totals
    # beside the real data reads as "a P&L that needs answers" and would turn one upload into a two-file batch.
    extra = tuple(i for i, s in readable if i != best_index and s.kind != best.kind and s.offerable)
    return best_index, extra

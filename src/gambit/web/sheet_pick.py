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
    kind: str | None   # a gambit.classify kind ("sales", "pl", "balance", "cashflow", "stock", ...) or None (nothing readable)
    ready: bool        # reads with no question at all
    rows: int          # data rows read
    clean: bool = False   # a P&L whose only open questions are period/currency/units (none about what an account is)

    @property
    def offerable(self) -> bool:
        """Worth offering as its own upload: it reads with no question, or only asks things a real statement asks."""
        return self.ready or self.clean

    @property
    def key(self) -> tuple[int, int, int, int]:
        # 2026-10-19: the sheet read first stays a sales, P&L or stock sheet whenever the workbook has one (as before); balance sheets,
        # cash flows, aging reports, pipelines and targets are offered beside it as their own reports, and read first only when the
        # workbook has nothing else.
        return (self.kind is not None, self.kind in ("sales", "pl", "stock"), self.ready, self.rows)


def stock_rows(data: bytes) -> int | None:
    """Stock lines in a sheet whose headings name a stock report (a SKU and a quantity on hand), else None."""
    if stock.stock_kind(data) is None:
        return None
    result = stock.read_stock(data)
    return len(result.lines) if result.status == "ready" else None


def _document_score(kind: str, data: bytes) -> SheetScore | None:
    """Balance sheets, cash flows, pipelines, targets and aging reports (2026-10-19): each scored by its own reader, so a workbook holding
    a P&L, a balance sheet and a cash flow offers all three instead of reading one and calling the rest a P&L."""
    if kind == "balance":
        from gambit.balance.api import analyze_balance_sheet
        result = analyze_balance_sheet(data)
        if result.status == "rejected":
            return None
        return SheetScore("balance", result.status == "ready", len(result.dates), clean=result.status == "ready")
    if kind == "cashflow":
        from gambit.crm_import.cashflow import read_cashflow
        result = read_cashflow(data)
        return SheetScore("cashflow", True, len(result.rows)) if result.status == "ready" else None
    if kind in ("receivables", "payables"):
        from gambit.crm_import.aging import read_aging
        result = read_aging(data)
        if result.status == "refused":
            return None
        return SheetScore(kind, result.status == "ready", len(result.items), clean=True)
    if kind == "pipeline":
        from gambit.crm_import.pipeline import read_pipeline
        result = read_pipeline(data)
        return SheetScore("pipeline", True, len(result.deals)) if result.status == "ready" else None
    if kind == "targets":
        from gambit.crm_import.targets import read_targets
        result = read_targets(data)
        return SheetScore("targets", True, len(result.reps)) if result.status == "ready" else None
    return None


def score_sheet(data: bytes, today: date) -> SheetScore:
    from gambit.classify import classify_table
    if (rows := stock_rows(data)) is not None:
        return SheetScore("stock", True, rows)
    found = classify_table(data)
    if found.kind in ("balance", "cashflow", "receivables", "payables", "pipeline", "targets"):
        scored = _document_score(found.kind, data)
        if scored is not None:
            return scored
    if found.kind == "sales":
        result = import_sales(data, SalesOptions(today=today))
        if not result.lines and result.status is not ImportStatus.READY:
            # 2026-10-19 (owner's HarborPine sales workbook): read with the same recorded defaults the upload uses (detail vs
            # summary, repeated rows, date order), so an order-line sheet that only "asks" a defaultable question is scored by
            # its real lines instead of losing to a summary sheet beside it.
            from gambit.sales_import.defaults import apply_defaults
            chosen, _assumed = apply_defaults(data, SalesOptions(today=today), result)
            result = import_sales(data, chosen)
        if result.lines or result.status is ImportStatus.READY:
            return SheetScore("sales", result.status is ImportStatus.READY, result.counts.rows_read)
    if found.refusal:
        return SheetScore(None, False, 0)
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

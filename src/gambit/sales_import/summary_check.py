"""A workbook's own monthly summary as evidence for one sales default (2026-10-19, owner's HarborPine sales workbook). Pure.

An order-line sheet can hold rows that repeat an earlier row exactly. Counting them once or each is normally a recorded default.
When the same workbook has a monthly summary sheet that states net sales month by month, that summary decides it: the choice whose
monthly totals equal the summary in every month is used, and the report says so. If both or neither match, nothing changes."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from decimal import Decimal

from gambit.books_import.contracts import ImportLimits
from gambit.books_import.grid import GridError, read_grid
from gambit.sales_import.contracts import SalesOptions
from gambit.sales_import.reader import import_sales
from gambit.sales_import.values import read_money

TOLERANCE = Decimal("0.005")
NET_LABELS = frozenset({"net sales", "net product sales", "net item sales", "net merchandise sales", "total net sales",
                        "net sales total"})


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def monthly_rows(data: bytes) -> dict[str, dict[str, Decimal]]:
    """{row label key: {"2026-01": value}} for a table with month columns; empty when there is none."""
    from gambit.crm_import.cashflow import period_of
    try:
        grid = read_grid(data, ImportLimits())
    except GridError:
        return {}
    for h, header in enumerate(grid.rows[:20]):
        months = {i: p for i, c in enumerate(header) if i > 0 and (p := period_of(c)) and re.fullmatch(r"\d{4}-\d{2}", p)}
        if len(months) < 2:
            continue
        out: dict[str, dict[str, Decimal]] = {}
        for row in grid.rows[h + 1:]:
            if not row or not row[0].strip():
                continue
            values = {}
            for i, month in months.items():
                if i < len(row):
                    money = read_money(row[i])
                    if money.kind == "number":
                        values[month] = money.value
            if values:
                out.setdefault(_key(row[0]), values)
        return out
    return {}


def _monthly_net(data: bytes, options: SalesOptions) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for line in import_sales(data, options).lines:
        if line.sale_date is not None:
            totals[line.sale_date.strftime("%Y-%m")] += line.amount
    return dict(totals)


def copies_from_summary(data: bytes, options: SalesOptions, amount_heading: str,
                        summaries: list[tuple[str, bytes]]) -> tuple[str, str] | None:
    """("once" | "each", evidence) when exactly one choice reproduces a summary sheet's monthly net sales, else None."""
    wanted = _key(amount_heading)
    for name, sheet in summaries:
        rows = monthly_rows(sheet)
        label = wanted if wanted in rows else next((k for k in rows if k in NET_LABELS), None)
        if label is None:
            continue
        stated = rows[label]
        matches = []
        for choice in ("once", "each"):
            got = _monthly_net(data, replace(options, exact_copies=choice))
            common = [m for m in stated if m in got]
            if common and len(common) == len(stated) and all(abs(got[m] - stated[m]) <= TOLERANCE for m in common):
                matches.append(choice)
        if len(matches) == 1:
            months = len(stated)
            return matches[0], (f"counting {'every copy' if matches[0] == 'each' else 'each copy once'} gives the same net sales as "
                                f"the workbook's own \"{name}\" sheet in all {months} months")
    return None

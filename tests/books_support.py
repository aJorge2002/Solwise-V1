"""Shared helpers for the Phase 3 financial-engine tests. Everything is synthetic.

Expected values in the tests are computed here with plain integers and ``fractions.Fraction``,
never by calling the production calculation code.
"""

from __future__ import annotations

import csv
import io
from fractions import Fraction
from pathlib import Path

from gambit.books.contracts import MetricResult

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "books"
HEADER = [
    "period_start", "period_end", "account", "category", "subcategory", "amount", "currency",
    "unit_scale", "line_role", "accounting_basis",
]
PA = "P2023-01-01_2023-12-31"
PB = "P2024-01-01_2024-12-31"


def load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def row(
    account: str,
    category: str,
    amount: object,
    *,
    sub: str = "",
    start: str = "2024-01-01",
    end: str = "2024-12-31",
    currency: str = "USD",
    scale: object = "1",
    role: str = "detail",
    basis: str = "accrual",
) -> list[str]:
    return [start, end, account, category, sub, str(amount), currency, str(scale), role, basis]


def build(
    rows: list[list[str]],
    *,
    header: list[str] | None = None,
    delimiter: str = ",",
    newline: str = "\n",
    bom: bool = False,
) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator=newline)
    writer.writerow(HEADER if header is None else header)
    writer.writerows(rows)
    data = buffer.getvalue().encode("utf-8")
    return b"\xef\xbb\xbf" + data if bom else data


def cents(minor: int) -> str:
    """Integer cents as decimal text, e.g. 123456 -> '1234.56', without any float."""
    whole, fraction = divmod(abs(minor), 100)
    return f"{'-' if minor < 0 else ''}{whole}.{fraction:02d}"


def pnl_rows(
    *,
    revenue: int,
    adjustments: int,
    cogs: int,
    opex: int,
    other_income: int,
    other_expense: int,
    tax: int,
    start: str = "2024-01-01",
    end: str = "2024-12-31",
    basis: str = "accrual",
) -> list[list[str]]:
    """One detail line per category, amounts in integer cents. Zeros are written explicitly."""
    kw = {"start": start, "end": end, "basis": basis}
    return [
        row("Sales", "Revenue", cents(revenue), sub="Sales", **kw),
        row("Refunds", "Revenue adjustments", cents(adjustments), sub="Refunds", **kw),
        row("Materials", "Cost of goods sold", cents(cogs), sub="Materials", **kw),
        row("Operating costs", "Operating expenses", cents(opex), sub="Operating costs", **kw),
        row("Other income", "Other income", cents(other_income), **kw),
        row("Other expenses", "Other expenses", cents(other_expense), **kw),
        row("Income tax", "Taxes", cents(tax), **kw),
    ]


def round_ratio(numerator: int, denominator: int) -> str:
    """Independent oracle: the fraction to 6 places, round-half-even, via fractions.Fraction."""
    scaled = round(Fraction(numerator, denominator) * 10**6)  # Fraction rounds half to even
    sign = "-" if scaled < 0 else ""
    whole, fraction = divmod(abs(scaled), 10**6)
    return f"{sign}{whole}.{fraction:06d}"


def find(
    analysis,
    key: str,
    period_id: str | None = None,
    *,
    earlier: str | None = None,
    subject: str | None = None,
) -> MetricResult:
    matches = [
        m for m in analysis.metrics
        if m.formula_id == f"{key}.v1"
        and (period_id is None or m.period_id == period_id)
        and m.comparison_period_id == earlier
        and (subject is None or m.subject == subject)
    ]
    assert len(matches) == 1, f"{key} {period_id} {subject}: {len(matches)} matches"
    return matches[0]


def money(metric: MetricResult) -> int:
    assert metric.value is not None, metric.reason
    return metric.value.minor


def codes(analysis) -> list[str]:
    return [issue.error_code for issue in analysis.issues]

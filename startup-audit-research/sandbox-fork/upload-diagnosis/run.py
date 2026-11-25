"""Offline diagnosis of owner-supplied P&L and sales CSVs.

Prints structural and arithmetic summaries only. It does not copy source rows or
write application state.
"""

from __future__ import annotations

import csv
import hashlib
import io
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from gambit.books.report import analyze_csv
from gambit.books_import import ImportOptions, import_statement
from gambit.sales_import import Field, SalesKind, SalesOptions
from gambit.sales_import.reader import import_sales


def money(text: str) -> Decimal:
    return Decimal(text or "0")


def pl(path: Path) -> None:
    data = path.read_bytes()
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    by_account = {row["account"]: row for row in rows}
    periods = [key for key in rows[0] if key not in {"account", "currency"}]
    gaps = {
        period: money(by_account["Net Revenue"][period])
        - (money(by_account["Gross Sales"][period])
           - money(by_account["Sales Discounts"][period])
           - money(by_account["Sales Refunds"][period]))
        for period in periods
    }
    result = import_statement(data, ImportOptions(
        currency="USD", unit_scale=1, statement_complete=True,
    ))
    refunds = [(record.source.ref, record.amount, record.category) for record in result.records
               if record.account == "Sales Refunds"]
    print("P&L", hashlib.sha256(data).hexdigest()[:12], len(rows), "source_net_gaps", gaps)
    print("P&L import", result.status, result.layout, "questions", [q.id for q in result.clarifications])
    print("P&L canonical refunds", refunds)
    if result.canonical_csv:
        analysis = analyze_csv(result.canonical_csv)
        print("P&L engine", analysis.result_status, "issues",
              [(issue.error_code, issue.period_id) for issue in analysis.issues])


def sales(path: Path) -> None:
    data = path.read_bytes()
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    monthly = defaultdict(lambda: [Decimal(0), Decimal(0), Decimal(0), Decimal(0)])
    identities = []
    for number, row in enumerate(rows, 2):
        key = row["order_date"][:7]
        values = [money(row[name]) for name in ("gross_sales", "discount_amount", "refund_amount", "net_sales")]
        for i, value in enumerate(values):
            monthly[key][i] += value
        if values[0] - values[1] - values[2] != values[3]:
            identities.append(number)
    headings = next(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    result = import_sales(data, SalesOptions(today=date(2026, 12, 31)))
    print("Sales", hashlib.sha256(data).hexdigest()[:12], len(rows), "source_identity_failures", identities)
    print("Sales monthly gross/discount/refund/net", dict(monthly))
    print("Sales import", result.status, result.layout, "questions", [q.question_id for q in result.questions])
    print("Sales fields", sorted(field.value for field in result.columns.values()))
    print("Sales failed checks", [(check.name, check.detail, check.rows) for check in result.checks if not check.passed])
    print("Sales net", result.counts.net_sales, "lines", len(result.lines), "rows", result.counts.rows_read)


if __name__ == "__main__":
    pl(Path(sys.argv[1]))
    sales(Path(sys.argv[2]))

"""Offline structural, arithmetic, importer and engine checks for supplied P&L CSVs."""

from __future__ import annotations

import csv
import hashlib
import io
import sys
from decimal import Decimal
from pathlib import Path

from gambit.books.report import analyze_csv
from gambit.books_import import ImportOptions, import_statement


CORE = ("net_revenue", "gross_profit", "operating_expenses", "operating_profit", "net_profit")


def amount(value: str) -> Decimal | None:
    value = value.strip().replace("$", "").replace(",", "")
    if not value:
        return None
    if value.startswith("(") and value.endswith(")"):
        return -Decimal(value[1:-1])
    return Decimal(value)


def source_check(data: bytes) -> tuple[dict[str, list[str]], list[str]]:
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    header_index = next(i for i, row in enumerate(rows) if row and row[0].strip().casefold() == "account")
    header = rows[header_index]
    periods = header[1:-1]
    accounts = {row[0].strip(): row for row in rows[header_index + 1:] if row and row[0].strip()}
    checks: dict[str, list[str]] = {}
    blanks: list[str] = []
    for i, period in enumerate(periods, 1):
        values = {name: amount(row[i]) for name, row in accounts.items() if len(row) > i}
        for name, value in values.items():
            if value is None:
                blanks.append(f"{period}:{name}")
        identities = {
            "net_revenue": (values.get("Gross Sales"), values.get("Discounts and Returns"), values.get("Net Revenue")),
            "gross_profit": (values.get("Net Revenue"), values.get("Cost of Goods Sold"), values.get("Gross Profit")),
            "operating_profit": (values.get("Gross Profit"), values.get("Total Operating Expenses"), values.get("Operating Profit")),
            "net_profit": (values.get("Operating Profit"), values.get("Interest Expense"), values.get("Income Tax"), values.get("Net Profit")),
        }
        failures = []
        a, b, stated = identities["net_revenue"]
        if None not in (a, b, stated) and a - b != stated:
            failures.append("net_revenue")
        a, b, stated = identities["gross_profit"]
        if None not in (a, b, stated) and a - b != stated:
            failures.append("gross_profit")
        a, b, stated = identities["operating_profit"]
        if None not in (a, b, stated) and a - b != stated:
            failures.append("operating_profit")
        a, interest, tax, stated = identities["net_profit"]
        if None not in (a, interest, tax, stated) and a - interest - tax != stated:
            failures.append("net_profit")
        checks[period] = failures
    return checks, blanks


def metric_rows(analysis) -> list[tuple[str, str, str, str | None]]:
    out = []
    for metric in analysis.metrics:
        key = metric.formula_id.rsplit(".", 1)[0]
        if key not in CORE or metric.comparison_period_id is not None or metric.subject is not None:
            continue
        value = None
        if metric.value is not None and hasattr(metric.value, "minor"):
            value = str(Decimal(metric.value.minor) / Decimal(100))
        out.append((metric.period_id, key, metric.status.value, value))
    return out


def test(path: Path) -> None:
    data = path.read_bytes()
    checks, blanks = source_check(data)
    first = import_statement(data)
    answered = import_statement(data, ImportOptions(currency="USD", unit_scale=1))
    complete = import_statement(data, ImportOptions(currency="USD", unit_scale=1, statement_complete=True))
    print("FILE", path.name, hashlib.sha256(data).hexdigest()[:12], len(data), "bytes")
    print("SOURCE identity failures", {period: failures for period, failures in checks.items() if failures})
    print("SOURCE blanks", blanks)
    print("INITIAL", first.status.value, first.layout.value if first.layout else None,
          "blocking", [q.id for q in first.clarifications if q.blocking],
          "optional", [q.id for q in first.clarifications if not q.blocking])
    print("ANSWERED", answered.status.value, "questions", [q.id for q in answered.clarifications])
    print("IMPORT issues", [(issue.code, issue.severity) for issue in answered.issues])
    if answered.canonical_csv:
        analysis = analyze_csv(answered.canonical_csv)
        print("ENGINE", analysis.result_status.value,
              "issues", [(issue.error_code, issue.period_id) for issue in analysis.issues])
        print("METRICS", metric_rows(analysis))
    if complete.canonical_csv:
        analysis = analyze_csv(complete.canonical_csv)
        print("OWNER COMPLETE", complete.status.value, "questions", [q.id for q in complete.clarifications],
              "engine", analysis.result_status.value)
        print("OWNER COMPLETE METRICS", metric_rows(analysis))
    print()


if __name__ == "__main__":
    for name in sys.argv[1:]:
        test(Path(name))

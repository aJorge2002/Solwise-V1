"""Rule-based findings, each with finding / evidence / impact / next action / uncertainty.

States arithmetic and what to check. Never a cause, a benchmark or a prediction.
"""
from __future__ import annotations

from decimal import Decimal

from .model import Change, DateResult, Finding, Issue

_UNCERTAINTY = "This comes only from the balance sheet supplied; it is not audited and shows one day, not why."


def _money(amount: Decimal) -> str:
    if amount == amount.to_integral():
        return f"{amount:,.0f}"
    return f"{amount:,.2f}"


def _row_label(issue: Issue) -> str:
    start = issue.message.find('"')
    end = issue.message.find('"', start + 1)
    name = issue.message[start + 1:end] if start >= 0 and end > start else "a line"
    return f'"{name}" (row {issue.row})'


def build_findings(
    dates: tuple[DateResult, ...], issues: tuple[Issue, ...], changes: tuple[Change, ...]
) -> dict[str, tuple[Finding, ...]]:
    out: dict[str, list[Finding]] = {d.as_at: [] for d in dates}
    for d in dates:
        found = out[d.as_at]
        metrics = d.metrics
        if d.balance_check == "not_balanced":
            found.append(Finding(
                "This balance sheet does not balance.",
                f"Assets less liabilities and equity is {_money(d.difference)} on {d.as_at}.",
                "Every figure that depends on the sections cannot be trusted until this is resolved.",
                "Check the lines and totals against your accounting system and upload the corrected file. "
                "Nothing was changed to force a match.",
                _UNCERTAINTY,
            ))
        wc, ca, cl = metrics["working_capital"], metrics["current_assets"], metrics["current_liabilities"]
        if wc.status == "ok" and wc.value < 0:
            found.append(Finding(
                "Current liabilities exceed current assets.",
                f"On {d.as_at}, current assets are {_money(ca.value)} and current liabilities are "
                f"{_money(cl.value)}; working capital is {_money(wc.value)}.",
                f"Bills due within a year are larger than the short-term assets the file lists, by {_money(-wc.value)}.",
                "Check when the largest current liabilities fall due and which current assets can be turned into "
                "cash in that time.",
                _UNCERTAINTY,
            ))
        equity = metrics["equity"]
        if equity.status == "ok" and equity.value < 0:
            found.append(Finding(
                "Equity is negative.",
                f"Equity is {_money(equity.value)} on {d.as_at}.",
                "The file lists more owed than owned.",
                "Review the equity lines (capital, retained profits, drawings, current-period result) with your accountant.",
                _UNCERTAINTY,
            ))
        core_missing = [n for n in ("total_assets", "working_capital", "current_ratio") if metrics[n].status == "missing"]
        if core_missing:
            gaps = [i for i in issues if i.code == "MISSING_VALUE" and i.as_at == d.as_at]
            names = "; ".join(_row_label(i) for i in gaps) or "the lines flagged on the check page"
            found.append(Finding(
                "Some figures cannot be calculated.",
                f"For {d.as_at}, these are unavailable: {', '.join(n.replace('_', ' ') for n in core_missing)}.",
                "Without them the balance check and liquidity figures for this date are not shown.",
                f"Supply the {d.as_at} amount for {names}, or the schedule behind it, and upload the file again.",
                "A printed total is not used when its lines are incomplete, and a blank is never treated as zero.",
            ))
    for c in changes:
        if c.metric == "current_ratio" and c.change < 0:
            out[c.to_date].append(Finding(
                "The current ratio fell.",
                f"It moved by {c.change:f} between {c.from_date} and {c.to_date}.",
                "Short-term assets cover short-term bills by less than at the earlier date.",
                "Compare the current asset and current liability lines at the two dates to see which moved.",
                _UNCERTAINTY,
            ))
    return {iso: tuple(items) for iso, items in out.items()}

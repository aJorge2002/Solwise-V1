"""Cross-check stated subtotals and totals against the detail lines. Exact; no tolerance.

For every stated line the engine recomputes the same figure from the detail lines only and
compares them to the minor unit. A single cent of difference is a mismatch. Stated lines are
never added into any metric, so they cannot be counted twice.

A mismatch does not say which side is wrong, so the period is blocked from calculation (see
``RECONCILIATION_MISMATCH``) rather than guessing. If the figure cannot be recomputed because
detail lines are missing, the check is reported as skipped and the gap is disclosed.

No rounding tolerance exists yet. When a future data source declares rounded amounts, a bound
derived from the declared rounding unit (never a flat amount) can be added here with a test.
"""

from __future__ import annotations

from collections.abc import Mapping

from gambit.books.contracts import (
    Category,
    FinancialSnapshot,
    Issue,
    LineRole,
    MetricResult,
    MetricStatus,
    Money,
    StatedMeasure,
    make_issue,
)
from gambit.books.metrics import FORMULAS, make_result, period_metrics

STATED_TO_KEY: dict[Category | StatedMeasure, str] = {
    Category.REVENUE: "total_revenue",
    Category.REVENUE_ADJUSTMENT: "revenue_adjustments",
    Category.COGS: "cost_of_goods_sold",
    Category.OPEX: "operating_expenses",
    Category.OTHER_EXPENSE: "other_expenses",
    Category.OTHER_INCOME: "other_income",
    Category.TAX: "tax_expense",
    StatedMeasure.NET_REVENUE: "net_revenue",
    StatedMeasure.GROSS_PROFIT: "gross_profit",
    StatedMeasure.OPERATING_PROFIT: "operating_profit",
    StatedMeasure.NET_PROFIT: "net_profit",
}


def reconcile(
    snapshot: FinancialSnapshot, blocked: Mapping[str, tuple[str, ...]]
) -> tuple[list[MetricResult], list[Issue]]:
    """Return one reconciliation_check result per stated line, plus any issues."""
    results: list[MetricResult] = []
    issues: list[Issue] = []
    cache: dict[str, dict[str, MetricResult]] = {}
    for line in snapshot.lines:
        if line.line_role is LineRole.DETAIL or line.category is None:
            continue
        if line.period_id in blocked:
            continue
        key = STATED_TO_KEY[line.category]
        label = FORMULAS[key].label.lower()
        computed = cache.setdefault(line.period_id, period_metrics(snapshot, line.period_id))[key]
        line_ref = f"line:{line.line_id}"
        inputs = (line_ref, f"metric:{computed.metric_id}")

        def result(status: MetricStatus, value: bool | None, reason: str) -> MetricResult:
            return make_result(
                snapshot, "reconciliation_check", line.period_id, status, value=value,
                inputs=inputs, reason=reason, extra=(line.line_id,),
            )

        if line.amount is None:
            results.append(result(
                MetricStatus.MISSING, None, f"The stated {label} has no value, so it cannot be checked."
            ))
            continue
        if computed.status is not MetricStatus.OK:
            reason = f"The stated {label} could not be cross-checked: {computed.reason}"
            results.append(result(MetricStatus.MISSING, None, reason))
            issues.append(make_issue(
                "RECONCILIATION_SKIPPED", reason,
                period_id=line.period_id, source_ref=line.source_ref, line_id=line.line_id,
            ))
            continue

        stated = line.amount.minor
        if line.category is Category.REVENUE_ADJUSTMENT:
            stated = abs(stated)  # adjustments reduce revenue whichever sign style is used
        expected = computed.value.minor
        if stated == expected:
            results.append(result(
                MetricStatus.OK, True, f"The stated {label} equals the sum of its detail lines."
            ))
            continue
        shown = lambda minor: Money(minor, snapshot.currency).display()  # noqa: E731
        reason = (
            f"The stated {label} is {shown(stated)} but the detail lines give {shown(expected)} "
            f"(difference {shown(stated - expected)}). An exact match is required."
        )
        results.append(result(MetricStatus.FAILED, False, reason))
        issues.append(make_issue(
            "RECONCILIATION_MISMATCH", reason,
            period_id=line.period_id, source_ref=line.source_ref, line_id=line.line_id,
        ))
    return results, issues

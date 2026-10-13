"""Deterministic financial metrics. Integer arithmetic only; no float, no AI, no estimation.

Rules every metric follows:

* A category total exists only when its lines are present. No lines, or any blank line, means
  the total is MISSING. A missing category is never assumed to be zero; an explicit ``0`` line is
  a real, established zero.
* A derived metric needs every input to be OK. Otherwise it reports the weakest honest status and
  names the root requirements that are not established.
* Ratios use a positive denominator. A zero or negative base returns INVALID with a reason.
* Periods are compared only when :func:`gambit.books.validate.compare_periods` allows it. Nothing
  is annualised.
* Every result lists its direct inputs (``line:``, ``metric:`` or ``period:``), so a number can be
  traced back to the source rows (see :func:`trace_lines`).
"""

from __future__ import annotations

import decimal
from collections.abc import Mapping
from decimal import Decimal

from gambit.books.contracts import (
    EXPENSE_CATEGORIES,
    Category,
    FinancialLine,
    FinancialSnapshot,
    LineRole,
    MetricResult,
    MetricStatus,
    Money,
    ReportingPeriod,
    ValueKind,
)
from gambit.books.mapping import normalize_label
from gambit.books.validate import compare_periods

FORMULA_VERSION = "v1"
RATIO_PLACES = 6
_EXACT = decimal.Context(prec=80)


class Formula:
    __slots__ = ("key", "kind", "label", "expression")

    def __init__(self, key: str, kind: ValueKind, label: str, expression: str) -> None:
        self.key = key
        self.kind = kind
        self.label = label
        self.expression = expression

    @property
    def formula_id(self) -> str:
        return f"{self.key}.{FORMULA_VERSION}"


_M, _R, _F = ValueKind.MONEY, ValueKind.RATIO, ValueKind.FLAG
FORMULAS: dict[str, Formula] = {
    f.key: f
    for f in (
        Formula("total_revenue", _M, "Total revenue (gross)", "sum of revenue detail lines"),
        Formula("revenue_adjustments", _M, "Revenue adjustments",
                "sum of the absolute amounts of revenue_adjustment detail lines"),
        Formula("net_revenue", _M, "Net revenue", "total_revenue - revenue_adjustments"),
        Formula("cost_of_goods_sold", _M, "Cost of goods sold", "sum of cogs detail lines"),
        Formula("operating_expenses", _M, "Operating expenses", "sum of opex detail lines"),
        Formula("other_expenses", _M, "Other expenses", "sum of other_expense detail lines"),
        Formula("total_expenses", _M, "Total expenses (before tax)",
                "cost_of_goods_sold + operating_expenses + other_expenses (tax excluded)"),
        Formula("other_income", _M, "Other income", "sum of other_income detail lines"),
        Formula("tax_expense", _M, "Tax expense", "sum of tax detail lines"),
        Formula("gross_profit", _M, "Gross profit", "net_revenue - cost_of_goods_sold"),
        Formula("gross_margin", _R, "Gross margin",
                "gross_profit / net_revenue (net_revenue must be > 0)"),
        Formula("operating_profit", _M, "Operating profit", "gross_profit - operating_expenses"),
        Formula("operating_margin", _R, "Operating margin",
                "operating_profit / net_revenue (net_revenue must be > 0)"),
        Formula("net_profit", _M, "Net profit",
                "operating_profit + other_income - other_expenses - tax_expense"),
        Formula("net_margin", _R, "Net margin", "net_profit / net_revenue (net_revenue must be > 0)"),
        Formula("expense_category_total", _M, "Expense category total",
                "sum of the detail lines in one expense group"),
        Formula("expense_category_contribution", _R, "Expense category contribution",
                "expense_category_total / total_expenses (total_expenses must be > 0)"),
        Formula("period_comparability", _F, "Period comparability",
                "same period type, same accounting basis, no overlap; never annualised"),
        Formula("revenue_absolute_change", _M, "Net revenue change",
                "net_revenue(later) - net_revenue(earlier), comparable periods only"),
        Formula("revenue_percentage_change", _R, "Net revenue change (%)",
                "revenue_absolute_change / net_revenue(earlier) (earlier must be > 0)"),
        Formula("expense_category_change", _M, "Expense category change",
                "expense_category_total(later) - expense_category_total(earlier)"),
        Formula("reconciliation_check", _F, "Reconciliation check",
                "stated subtotal/total equals the value recomputed from detail lines (exact)"),
    )
}

BASE_KEYS = {
    "total_revenue": Category.REVENUE,
    "revenue_adjustments": Category.REVENUE_ADJUSTMENT,
    "cost_of_goods_sold": Category.COGS,
    "operating_expenses": Category.OPEX,
    "other_expenses": Category.OTHER_EXPENSE,
    "other_income": Category.OTHER_INCOME,
    "tax_expense": Category.TAX,
}
CORE_PERIOD_KEYS = (
    "total_revenue", "revenue_adjustments", "net_revenue", "cost_of_goods_sold",
    "operating_expenses", "other_expenses", "total_expenses", "other_income", "tax_expense",
    "gross_profit", "gross_margin", "operating_profit", "operating_margin", "net_profit",
    "net_margin",
)
CORE_COMPARISON_KEYS = ("period_comparability", "revenue_absolute_change", "revenue_percentage_change")


def ratio(numerator: int, denominator: int) -> Decimal:
    """numerator / denominator to 6 places, round-half-even, with integer arithmetic only."""
    if denominator <= 0:
        raise ValueError("ratio needs a positive denominator")
    quotient, remainder = divmod(abs(numerator) * 10**RATIO_PLACES, denominator)
    twice = remainder * 2
    if twice > denominator or (twice == denominator and quotient % 2 == 1):
        quotient += 1
    if numerator < 0:
        quotient = -quotient
    return Decimal(quotient).scaleb(-RATIO_PLACES, context=_EXACT)


def group_slug(label: str) -> str:
    return normalize_label(label).replace(" ", "-") or "unnamed"


def metric_id(key: str, *parts: str) -> str:
    return ":".join((FORMULAS[key].formula_id, *parts))


def _label(key: str) -> str:
    formula = FORMULAS.get(key)
    return formula.label.lower() if formula else key


def _unit(snapshot: FinancialSnapshot, kind: ValueKind) -> str:
    if kind is ValueKind.MONEY:
        return snapshot.currency or "n/a"
    return "ratio" if kind is ValueKind.RATIO else "boolean"


class _Index:
    """Detail lines grouped by period and category, in file order."""

    def __init__(self, snapshot: FinancialSnapshot) -> None:
        self.by_category: dict[tuple[str, Category], list[FinancialLine]] = {}
        self.groups: dict[str, dict[tuple[Category, str], tuple[str, list[FinancialLine]]]] = {}
        for line in snapshot.lines:
            if line.line_role is not LineRole.DETAIL or not isinstance(line.category, Category):
                continue
            self.by_category.setdefault((line.period_id, line.category), []).append(line)
            if line.category in EXPENSE_CATEGORIES:
                groups = self.groups.setdefault(line.period_id, {})
                key = (line.category, group_slug(line.group_label))
                groups.setdefault(key, (line.group_label, []))[1].append(line)


def make_result(
    snapshot: FinancialSnapshot,
    key: str,
    period_id: str,
    status: MetricStatus,
    *,
    value: Money | Decimal | bool | None = None,
    inputs: tuple[str, ...] = (),
    reason: str | None = None,
    missing: tuple[str, ...] = (),
    earlier: str | None = None,
    extra: tuple[str, ...] = (),
    subject: str | None = None,
    exact: tuple[int, int] | None = None,
) -> MetricResult:
    formula = FORMULAS[key]
    parts = ((earlier,) if earlier else ()) + (period_id,) + extra
    return MetricResult(
        metric_id=metric_id(key, *parts),
        formula_id=formula.formula_id,
        value_kind=formula.kind,
        value=value,
        status=status,
        unit=_unit(snapshot, formula.kind),
        period_id=period_id,
        comparison_period_id=earlier,
        inputs=inputs,
        reason=reason,
        missing=missing,
        subject=subject,
        exact=exact,
    )


_PRECEDENCE = (
    MetricStatus.BLOCKED,
    MetricStatus.NOT_COMPARABLE,
    MetricStatus.INVALID,
    MetricStatus.MISSING,
)


def _propagate(
    snapshot: FinancialSnapshot,
    key: str,
    period_id: str,
    deps: Mapping[str, MetricResult],
    **kwargs: object,
) -> MetricResult | None:
    """If any dependency is not OK, return this metric with the weakest honest status."""
    bad = [(name, m) for name, m in deps.items() if m.status is not MetricStatus.OK]
    if not bad:
        return None
    inputs = tuple(f"metric:{m.metric_id}" for m in deps.values())
    for status in _PRECEDENCE:
        chosen = [(name, m) for name, m in bad if m.status is status]
        if not chosen:
            continue
        if status is MetricStatus.MISSING:
            roots: list[str] = []
            for name, m in bad:
                for root in m.missing or (name,):
                    if root not in roots:
                        roots.append(root)
            reason = "Needs " + ", ".join(_label(r) for r in roots) + ", which could not be established."
            return make_result(snapshot, key, period_id, status, inputs=inputs, reason=reason,
                         missing=tuple(roots), **kwargs)
        return make_result(snapshot, key, period_id, status, inputs=inputs, reason=chosen[0][1].reason, **kwargs)
    return None  # unreachable: every non-OK status is in _PRECEDENCE


def _base_total(
    snapshot: FinancialSnapshot,
    index: _Index,
    key: str,
    period_id: str,
    blocked_by: tuple[str, ...],
) -> MetricResult:
    if blocked_by:
        return make_result(
            snapshot, key, period_id, MetricStatus.BLOCKED,
            reason="Not calculated: this period has blocking validation issues ("
            + ", ".join(blocked_by) + ").",
        )
    lines = index.by_category.get((period_id, BASE_KEYS[key]), [])
    inputs = tuple(f"line:{line.line_id}" for line in lines)
    label = _label(key)
    if not lines:
        return make_result(
            snapshot, key, period_id, MetricStatus.MISSING, missing=(key,),
            reason=f"No {label} lines were provided. A category that is not stated is not assumed "
            "to be zero; an explicit 0 line would establish it.",
        )
    if any(line.amount is None for line in lines):
        count = sum(1 for line in lines if line.amount is None)
        return make_result(
            snapshot, key, period_id, MetricStatus.MISSING, inputs=inputs, missing=(key,),
            reason=f"{count} {label} line(s) have no value. A blank is not zero, so the total "
            "cannot be established.",
        )
    if key == "revenue_adjustments":
        total = sum(abs(line.amount.minor) for line in lines)
    else:
        total = sum(line.amount.minor for line in lines)
    return make_result(snapshot, key, period_id, MetricStatus.OK, value=Money(total, snapshot.currency), inputs=inputs)


def _money_from(
    snapshot: FinancialSnapshot, key: str, period_id: str, deps: dict[str, MetricResult], fn
) -> MetricResult:
    bad = _propagate(snapshot, key, period_id, deps)
    if bad is not None:
        return bad
    minor = fn(*(m.value.minor for m in deps.values()))
    return make_result(
        snapshot, key, period_id, MetricStatus.OK, value=Money(minor, snapshot.currency),
        inputs=tuple(f"metric:{m.metric_id}" for m in deps.values()),
    )


def _margin(
    snapshot: FinancialSnapshot, key: str, period_id: str, numerator: MetricResult, net: MetricResult
) -> MetricResult:
    deps = {numerator.formula_id.rsplit(".", 1)[0]: numerator, "net_revenue": net}
    bad = _propagate(snapshot, key, period_id, deps)
    if bad is not None:
        return bad
    inputs = tuple(f"metric:{m.metric_id}" for m in deps.values())
    if net.value.minor <= 0:
        return make_result(
            snapshot, key, period_id, MetricStatus.INVALID, inputs=inputs,
            reason="Net revenue is zero or negative, so a margin is undefined.",
        )
    return make_result(
        snapshot, key, period_id, MetricStatus.OK,
        value=ratio(numerator.value.minor, net.value.minor), inputs=inputs,
        exact=(numerator.value.minor, net.value.minor),
    )


def period_metrics(
    snapshot: FinancialSnapshot,
    period_id: str,
    *,
    blocked_by: tuple[str, ...] = (),
    index: _Index | None = None,
) -> dict[str, MetricResult]:
    """The per-period metrics, keyed by formula key, in calculation order."""
    index = index or _Index(snapshot)
    out: dict[str, MetricResult] = {}
    for key in BASE_KEYS:
        out[key] = _base_total(snapshot, index, key, period_id, blocked_by)

    out["net_revenue"] = _money_from(
        snapshot, "net_revenue", period_id,
        {"total_revenue": out["total_revenue"], "revenue_adjustments": out["revenue_adjustments"]},
        lambda gross, adjustments: gross - adjustments,
    )
    out["total_expenses"] = _money_from(
        snapshot, "total_expenses", period_id,
        {k: out[k] for k in ("cost_of_goods_sold", "operating_expenses", "other_expenses")},
        lambda cogs, opex, other: cogs + opex + other,
    )
    out["gross_profit"] = _money_from(
        snapshot, "gross_profit", period_id,
        {"net_revenue": out["net_revenue"], "cost_of_goods_sold": out["cost_of_goods_sold"]},
        lambda net, cogs: net - cogs,
    )
    out["operating_profit"] = _money_from(
        snapshot, "operating_profit", period_id,
        {"gross_profit": out["gross_profit"], "operating_expenses": out["operating_expenses"]},
        lambda gross, opex: gross - opex,
    )
    out["net_profit"] = _money_from(
        snapshot, "net_profit", period_id,
        {k: out[k] for k in ("operating_profit", "other_income", "other_expenses", "tax_expense")},
        lambda operating, income, expenses, tax: operating + income - expenses - tax,
    )
    out["gross_margin"] = _margin(snapshot, "gross_margin", period_id, out["gross_profit"], out["net_revenue"])
    out["operating_margin"] = _margin(snapshot, "operating_margin", period_id, out["operating_profit"], out["net_revenue"])
    out["net_margin"] = _margin(snapshot, "net_margin", period_id, out["net_profit"], out["net_revenue"])
    return {key: out[key] for key in CORE_PERIOD_KEYS}


def _group_metrics(
    snapshot: FinancialSnapshot, index: _Index, period_id: str, total_expenses: MetricResult
) -> tuple[dict[tuple[Category, str], MetricResult], list[MetricResult]]:
    totals: dict[tuple[Category, str], MetricResult] = {}
    results: list[MetricResult] = []
    for (category, slug), (label, lines) in index.groups.get(period_id, {}).items():
        subject = f"{label} ({category})"
        inputs = tuple(f"line:{line.line_id}" for line in lines)
        if any(line.amount is None for line in lines):
            total = make_result(
                snapshot, "expense_category_total", period_id, MetricStatus.MISSING, inputs=inputs,
                missing=("expense_category_total",), extra=(str(category), slug), subject=subject,
                reason="A line in this group has no value. A blank is not zero.",
            )
        else:
            total = make_result(
                snapshot, "expense_category_total", period_id, MetricStatus.OK, inputs=inputs,
                value=Money(sum(line.amount.minor for line in lines), snapshot.currency),
                extra=(str(category), slug), subject=subject,
            )
        totals[(category, slug)] = total
        results.append(total)

        deps = {"expense_category_total": total, "total_expenses": total_expenses}
        extra = (str(category), slug)
        contribution = _propagate(
            snapshot, "expense_category_contribution", period_id, deps, extra=extra, subject=subject
        )
        if contribution is None:
            inputs_c = tuple(f"metric:{m.metric_id}" for m in deps.values())
            if total_expenses.value.minor <= 0:
                contribution = make_result(
                    snapshot, "expense_category_contribution", period_id, MetricStatus.INVALID,
                    inputs=inputs_c, extra=extra, subject=subject,
                    reason="Total expenses are zero, so a contribution share is undefined.",
                )
            else:
                contribution = make_result(
                    snapshot, "expense_category_contribution", period_id, MetricStatus.OK,
                    value=ratio(total.value.minor, total_expenses.value.minor), inputs=inputs_c,
                    extra=extra, subject=subject,
                    exact=(total.value.minor, total_expenses.value.minor),
                )
        results.append(contribution)
    return totals, results


def _comparison_metrics(
    snapshot: FinancialSnapshot,
    earlier: ReportingPeriod,
    later: ReportingPeriod,
    per_period: dict[str, dict[str, MetricResult]],
    group_totals: dict[str, dict[tuple[Category, str], MetricResult]],
    index: _Index,
    both_calculable: bool,
) -> list[MetricResult]:
    result = compare_periods(earlier, later)
    comparability = make_result(
        snapshot, "period_comparability", later.period_id,
        MetricStatus.OK if result.comparable else MetricStatus.NOT_COMPARABLE,
        value=result.comparable, reason=result.reason, earlier=earlier.period_id,
        inputs=(f"period:{earlier.period_id}", f"period:{later.period_id}"),
    )
    net_earlier = per_period[earlier.period_id]["net_revenue"]
    net_later = per_period[later.period_id]["net_revenue"]
    change = _propagate(
        snapshot, "revenue_absolute_change", later.period_id,
        {"period_comparability": comparability, "net_revenue": net_later,
         "net_revenue (earlier period)": net_earlier},
        earlier=earlier.period_id,
    )
    if change is None:
        change = make_result(
            snapshot, "revenue_absolute_change", later.period_id, MetricStatus.OK,
            value=Money(net_later.value.minor - net_earlier.value.minor, snapshot.currency),
            earlier=earlier.period_id,
            inputs=tuple(f"metric:{m.metric_id}" for m in (comparability, net_later, net_earlier)),
        )
    percentage = _propagate(
        snapshot, "revenue_percentage_change", later.period_id,
        {"revenue_absolute_change": change, "net_revenue (earlier period)": net_earlier},
        earlier=earlier.period_id,
    )
    if percentage is None:
        inputs = tuple(f"metric:{m.metric_id}" for m in (change, net_earlier))
        if net_earlier.value.minor <= 0:
            percentage = make_result(
                snapshot, "revenue_percentage_change", later.period_id, MetricStatus.INVALID,
                earlier=earlier.period_id, inputs=inputs,
                reason="The earlier period's net revenue is zero or negative, so a percentage "
                "change is undefined.",
            )
        else:
            percentage = make_result(
                snapshot, "revenue_percentage_change", later.period_id, MetricStatus.OK,
                value=ratio(change.value.minor, net_earlier.value.minor),
                earlier=earlier.period_id, inputs=inputs,
                exact=(change.value.minor, net_earlier.value.minor),
            )
    out = [comparability, change, percentage]

    if not both_calculable:
        return out
    earlier_groups = group_totals[earlier.period_id]
    later_groups = group_totals[later.period_id]
    for key in list(earlier_groups) + [k for k in later_groups if k not in earlier_groups]:
        category, slug = key
        a, b = earlier_groups.get(key), later_groups.get(key)
        sample = a or b
        extra = (str(category), slug)
        subject = sample.subject
        if not result.comparable:
            out.append(_propagate(
                snapshot, "expense_category_change", later.period_id,
                {"period_comparability": comparability}, earlier=earlier.period_id, extra=extra,
                subject=subject,
            ))
        elif a is None or b is None:
            out.append(make_result(
                snapshot, "expense_category_change", later.period_id, MetricStatus.MISSING,
                earlier=earlier.period_id, extra=extra, subject=subject,
                inputs=(f"metric:{sample.metric_id}",),
                reason="This expense group appears in only one of the two periods (new or "
                "discontinued), so no change is calculated.",
            ))
        else:
            deps = {"period_comparability": comparability, "expense_category_total": b,
                    "expense_category_total (earlier period)": a}
            change_metric = _propagate(
                snapshot, "expense_category_change", later.period_id, deps,
                earlier=earlier.period_id, extra=extra, subject=subject,
            )
            if change_metric is None:
                change_metric = make_result(
                    snapshot, "expense_category_change", later.period_id, MetricStatus.OK,
                    value=Money(b.value.minor - a.value.minor, snapshot.currency),
                    earlier=earlier.period_id, extra=extra, subject=subject,
                    inputs=tuple(f"metric:{m.metric_id}" for m in deps.values()),
                )
            out.append(change_metric)
    return out


def compute_metrics(
    snapshot: FinancialSnapshot, blocked: Mapping[str, tuple[str, ...]]
) -> list[MetricResult]:
    """All metrics in a deterministic order. ``blocked`` maps period ids to blocking issue codes."""
    index = _Index(snapshot)
    periods = sorted(snapshot.periods, key=lambda p: (p.start_date, p.end_date))
    per_period: dict[str, dict[str, MetricResult]] = {}
    group_totals: dict[str, dict[tuple[Category, str], MetricResult]] = {}
    results: list[MetricResult] = []
    for period in periods:
        blocked_by = tuple(blocked.get(period.period_id, ()))
        metrics = period_metrics(snapshot, period.period_id, blocked_by=blocked_by, index=index)
        per_period[period.period_id] = metrics
        results.extend(metrics.values())
        if not blocked_by:
            totals, group_results = _group_metrics(snapshot, index, period.period_id, metrics["total_expenses"])
            group_totals[period.period_id] = totals
            results.extend(group_results)
    for earlier, later in zip(periods, periods[1:]):
        results.extend(_comparison_metrics(
            snapshot, earlier, later, per_period, group_totals, index,
            both_calculable=earlier.period_id in group_totals and later.period_id in group_totals,
        ))
    return results


def trace_lines(metric_id_: str, by_id: Mapping[str, MetricResult]) -> frozenset[str]:
    """Every source line a metric ultimately depends on (follows ``metric:`` inputs)."""
    seen: set[str] = set()
    lines: set[str] = set()
    stack = [metric_id_]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        metric = by_id.get(current)
        if metric is None:
            continue
        for ref in metric.inputs:
            kind, _, value = ref.partition(":")
            if kind == "line":
                lines.add(value)
            elif kind == "metric":
                stack.append(value)
    return frozenset(lines)

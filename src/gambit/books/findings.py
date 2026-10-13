"""Evidence-linked findings in plain language, built only from computed metrics.

Every finding names the metrics it rests on and the source lines behind them. A finding is marked
``verified`` only when each metric it cites is OK and traces back to real, existing source lines;
otherwise it is ``incomplete``. A hypothesis is never verified: it points at something worth
examining and says so.

"Verified" here means parsed, validated and calculated by fixed formulas from the file the owner
supplied. It does not mean audited, and it does not establish that the records are complete or
authentic.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import ROUND_HALF_EVEN, Decimal

from gambit.books.contracts import (
    FinancialSnapshot,
    Finding,
    FindingClass,
    FindingStatus,
    Issue,
    MetricResult,
    MetricStatus,
    ReportingPeriod,
    ValueKind,
)
from gambit.books.metrics import BASE_KEYS, CORE_PERIOD_KEYS, FORMULAS, trace_lines

LIMIT_SUPPLIED = (
    "Based on values supplied in the file. They have not been audited, and their completeness "
    "and authenticity have not been verified."
)
LIMIT_NO_CAUSE = "This describes what the numbers show, not why they changed."
LIMIT_BASIS = "The accounting basis (cash or accrual) is not stated for this period."


def period_label(period: ReportingPeriod) -> str:
    return f"{period.start_date.isoformat()} to {period.end_date.isoformat()}"


def percent_text(value: Decimal) -> str:
    """A ratio such as 0.252632 as '25.26%'."""
    return format((value * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN), "f") + "%"


def _signed_percent(value: Decimal) -> str:
    text = percent_text(abs(value))
    return f"-{text}" if value < 0 else f"+{text}"


class _Builder:
    def __init__(self, snapshot: FinancialSnapshot, metrics: list[MetricResult]) -> None:
        self.snapshot = snapshot
        self.by_id = {m.metric_id: m for m in metrics}
        self.line_ids = {line.line_id for line in snapshot.lines}
        self.findings: list[Finding] = []

    def traceable(self, metric: MetricResult | None) -> bool:
        if metric is None or metric.status is not MetricStatus.OK:
            return False
        if metric.value_kind is ValueKind.FLAG:
            return bool(metric.inputs)
        lines = trace_lines(metric.metric_id, self.by_id)
        return bool(lines) and lines <= self.line_ids

    def add(
        self,
        classification: FindingClass,
        text: str,
        metric_ids: tuple[str, ...],
        limitations: tuple[str, ...] = (),
        *,
        hypothesis: bool = False,
        incomplete: bool = False,
    ) -> None:
        metrics = [self.by_id.get(mid) for mid in metric_ids]
        lines: set[str] = set()
        periods: set[str] = set()
        for mid in metric_ids:
            lines |= trace_lines(mid, self.by_id)
            metric = self.by_id.get(mid)
            if metric is not None:
                periods.add(metric.period_id)
                if metric.comparison_period_id:
                    periods.add(metric.comparison_period_id)
        evidence = tuple(f"line:{x}" for x in sorted(lines)) + tuple(f"period:{x}" for x in sorted(periods))
        if hypothesis:
            status = FindingStatus.UNVERIFIED
        elif incomplete or not metrics or not all(self.traceable(m) for m in metrics):
            status = FindingStatus.INCOMPLETE
        else:
            status = FindingStatus.VERIFIED
        self.findings.append(Finding(
            finding_id=f"F{len(self.findings) + 1:03d}",
            classification=classification,
            text=text,
            metric_ids=metric_ids,
            evidence_refs=evidence,
            limitations=(LIMIT_SUPPLIED,) + limitations,
            status=status,
        ))


def structural_finding(issue: Issue) -> Finding:
    """The single finding for a file that could not be read at all."""
    return Finding(
        finding_id="F001",
        classification=FindingClass.MISSING_INFORMATION,
        text=f"The file could not be analysed ({issue.error_code}): {issue.explanation}",
        metric_ids=(),
        evidence_refs=(),
        limitations=("No financial values were read from this file.",),
        status=FindingStatus.INCOMPLETE,
    )


def build_findings(
    snapshot: FinancialSnapshot,
    metrics: list[MetricResult],
    blocked: Mapping[str, tuple[str, ...]],
) -> tuple[Finding, ...]:
    builder = _Builder(snapshot, metrics)
    by_key: dict[tuple[str, str], MetricResult] = {}
    for metric in metrics:
        if metric.comparison_period_id is None and metric.subject is None:
            by_key[(metric.formula_id.rsplit(".", 1)[0], metric.period_id)] = metric
    periods = sorted(snapshot.periods, key=lambda p: (p.start_date, p.end_date))
    basis_unknown = [p for p in periods if p.accounting_basis == "unknown"]

    for period in periods:
        label = period_label(period)
        pid = period.period_id
        notes = (LIMIT_BASIS,) if period.accounting_basis == "unknown" else ()
        if pid in blocked:
            builder.add(
                FindingClass.MISSING_INFORMATION,
                f"The period {label} was not analysed because of blocking validation issues "
                f"({', '.join(blocked[pid])}). See the validation summary for details.",
                (by_key[("total_revenue", pid)].metric_id,), incomplete=True,
            )
            continue
        m = {key: by_key[(key, pid)] for key in CORE_PERIOD_KEYS}

        if m["net_revenue"].status is MetricStatus.OK:
            builder.add(
                FindingClass.CALCULATION,
                f"In {label}, total revenue was {m['total_revenue'].value.display()} and revenue "
                f"adjustments were {m['revenue_adjustments'].value.display()}, so net revenue was "
                f"{m['net_revenue'].value.display()}. Revenue is not profit.",
                tuple(m[k].metric_id for k in ("total_revenue", "revenue_adjustments", "net_revenue")),
                notes,
            )
        for profit, margin, phrase in (
            ("gross_profit", "gross_margin", "Gross profit (net revenue less cost of goods sold)"),
            ("operating_profit", "operating_margin", "Operating profit (gross profit less operating expenses)"),
            ("net_profit", "net_margin", "Net profit (operating profit plus other income, less other expenses and tax)"),
        ):
            if m[profit].status is not MetricStatus.OK:
                continue
            amount = m[profit].value
            text = f"In {label}, {phrase[0].lower()}{phrase[1:]} was {amount.display()}"
            if amount.minor < 0:
                text += " (a loss)"
            ids = [m[profit].metric_id]
            margin_name = FORMULAS[margin].label.lower()
            article = "an" if margin_name[0] in "aeiou" else "a"
            if m[margin].status is MetricStatus.OK:
                text += f", {article} {margin_name} of {percent_text(m[margin].value)} of net revenue"
                ids.append(m[margin].metric_id)
            else:
                text += f". {article.capitalize()} {margin_name} is not available"
            builder.add(FindingClass.CALCULATION, text + ".", tuple(ids), notes)

        checks = [
            x for x in metrics
            if x.formula_id.startswith("reconciliation_check") and x.period_id == pid
            and x.status is MetricStatus.OK
        ]
        if checks:
            builder.add(
                FindingClass.VERIFIED_FACT,
                f"In {label}, {len(checks)} stated subtotal or total line(s) in the file match the "
                "sum of their detail lines exactly.",
                tuple(x.metric_id for x in checks), notes,
            )

        missing_roots = [m[k] for k in BASE_KEYS if m[k].status is MetricStatus.MISSING]
        if missing_roots:
            unavailable = [
                FORMULAS[k].label.lower() for k in CORE_PERIOD_KEYS
                if m[k].status is MetricStatus.MISSING and k not in BASE_KEYS
            ]
            details = " ".join(x.reason for x in missing_roots)
            text = f"For {label}, some required information is missing. {details}"
            if unavailable:
                text += " Not available as a result: " + ", ".join(unavailable) + "."
            builder.add(
                FindingClass.MISSING_INFORMATION, text,
                tuple(x.metric_id for x in missing_roots), notes, incomplete=True,
            )

    for earlier, later in zip(periods, periods[1:]):
        if earlier.period_id in blocked or later.period_id in blocked:
            continue
        pair = f"{period_label(earlier)} and {period_label(later)}"
        comparability = next(
            x for x in metrics
            if x.formula_id.startswith("period_comparability")
            and x.period_id == later.period_id and x.comparison_period_id == earlier.period_id
        )
        if comparability.status is not MetricStatus.OK:
            builder.add(
                FindingClass.MISSING_INFORMATION,
                f"The periods {pair} cannot be compared. {comparability.reason}",
                (comparability.metric_id,), incomplete=True,
            )
            continue
        change = next(
            (x for x in metrics
             if x.formula_id.startswith("revenue_absolute_change")
             and x.period_id == later.period_id and x.comparison_period_id == earlier.period_id),
            None,
        )
        if change is not None and change.status is MetricStatus.OK:
            percentage = next(
                x for x in metrics
                if x.formula_id.startswith("revenue_percentage_change")
                and x.period_id == later.period_id and x.comparison_period_id == earlier.period_id
            )
            net_a = by_key[("net_revenue", earlier.period_id)].value.display()
            net_b = by_key[("net_revenue", later.period_id)].value.display()
            sign = "+" if change.value.minor >= 0 else ""
            text = (
                f"Net revenue went from {net_a} ({period_label(earlier)}) to {net_b} "
                f"({period_label(later)}), a change of {sign}{change.value.display()}"
            )
            ids = [change.metric_id]
            if percentage.status is MetricStatus.OK:
                text += f" ({_signed_percent(percentage.value)})"
                ids.append(percentage.metric_id)
            builder.add(FindingClass.CALCULATION, text + ".", tuple(ids), (LIMIT_NO_CAUSE,))

        increases = [
            x for x in metrics
            if x.formula_id.startswith("expense_category_change")
            and x.period_id == later.period_id and x.comparison_period_id == earlier.period_id
            and x.status is MetricStatus.OK and x.value.minor > 0
        ]
        if increases:
            top = max(increases, key=lambda x: x.value.minor)
            later_total = builder.by_id[top.inputs[1].partition(":")[2]]
            earlier_total = builder.by_id[top.inputs[2].partition(":")[2]]
            builder.add(
                FindingClass.HYPOTHESIS,
                f"Between {pair}, the largest increase among expense groups was {top.subject}: up "
                f"{top.value.display()} (from {earlier_total.value.display()} to "
                f"{later_total.value.display()}). The statement shows how much it changed, not why. "
                "What drove this group's cost may be worth examining; this is a hypothesis to "
                "check, not an established cause.",
                (top.metric_id,), (LIMIT_NO_CAUSE,), hypothesis=True,
            )

    if basis_unknown:
        builder.add(
            FindingClass.MISSING_INFORMATION,
            "The accounting basis (cash or accrual) is not stated for "
            + ", ".join(period_label(p) for p in basis_unknown)
            + ". It is not inferred, so results should be read with that in mind.",
            (), incomplete=True,
        )
    return tuple(builder.findings)

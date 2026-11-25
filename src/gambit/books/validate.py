"""Financial validation of a normalised snapshot, and the period comparability rules.

Row-level parsing problems are raised by :mod:`gambit.books.normalize`. This module checks what
the lines mean together: result lines used as detail lines, ambiguous signs, repeated source
identities, repeated stated totals, blank values, overlapping periods and unsupported
comparisons.

Duplicates are deliberately narrow. Two expense lines that share an account or category are NOT
duplicates: real statements repeat accounts. Only an explicit repeated ``source_id`` (a duplicate
source identity) or a second stated total for the same period and measure is reported. A repeated
*import* is a property of the whole file and is detected by comparing snapshot content hashes
(see :func:`is_duplicate_import`).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from gambit.books.contracts import (
    AccountingBasis,
    Category,
    FinancialLine,
    FinancialSnapshot,
    Issue,
    LineRole,
    PeriodType,
    ReportingPeriod,
    Severity,
    StatedMeasure,
    ValidationStatus,
    ValueState,
    make_issue,
)


@dataclass(frozen=True, slots=True)
class Comparability:
    comparable: bool
    code: str | None
    reason: str


def compare_periods(a: ReportingPeriod, b: ReportingPeriod) -> Comparability:
    """Decide whether two periods may be compared. Never annualises or pro-rates."""
    first, second = sorted((a, b), key=lambda p: (p.start_date, p.end_date))
    if second.start_date <= first.end_date:
        return Comparability(False, "OVERLAPPING_PERIODS", "The two periods overlap.")
    if first.accounting_basis != second.accounting_basis:
        return Comparability(
            False,
            "ACCOUNTING_BASIS_MISMATCH",
            f"The periods use different accounting bases ({first.accounting_basis} and "
            f"{second.accounting_basis}).",
        )
    if first.period_type != second.period_type:
        return Comparability(
            False,
            "PERIOD_TYPE_MISMATCH",
            f"The periods have different lengths ({first.period_type} and {second.period_type}). "
            "Solwise does not annualise or pro-rate periods.",
        )
    if first.period_type is PeriodType.OTHER and first.days != second.days:
        return Comparability(
            False,
            "PERIOD_LENGTH_MISMATCH",
            f"The periods are {first.days} and {second.days} days long and are not standard "
            "month, quarter or year periods.",
        )
    note = ""
    if first.accounting_basis is AccountingBasis.UNKNOWN:
        note = " The accounting basis is not stated for either period."
    return Comparability(
        True, None, f"Both periods are a {first.period_type}, in the same currency and units.{note}"
    )


def is_duplicate_import(snapshot: FinancialSnapshot, seen_content_hashes: set[str]) -> bool:
    """A repeated import has the same normalised content as one already seen."""
    return snapshot.content_hash in seen_content_hashes


def _net_revenue_includes_negatives(snapshot: FinancialSnapshot) -> set[str]:
    """Periods whose stated net revenue equals the revenue lines as signed (negatives netted) minus the revenue
    adjustments, with every amount present: the file's own structure says a negative revenue line is a reduction."""
    stated: dict[str, list[int]] = {}
    revenue: dict[str, list[int | None]] = {}
    adjustments: dict[str, list[int | None]] = {}
    for line in snapshot.lines:
        amount = line.amount.minor if line.amount is not None else None
        if line.line_role is not LineRole.DETAIL and line.category is StatedMeasure.NET_REVENUE:
            if amount is not None:
                stated.setdefault(line.period_id, []).append(amount)
        elif line.line_role is LineRole.DETAIL and line.category is Category.REVENUE:
            revenue.setdefault(line.period_id, []).append(amount)
        elif line.line_role is LineRole.DETAIL and line.category is Category.REVENUE_ADJUSTMENT:
            adjustments.setdefault(line.period_id, []).append(amount)
    proven: set[str] = set()
    for period_id, values in stated.items():
        sales = revenue.get(period_id, [])
        returns = adjustments.get(period_id, [])
        if len(values) != 1 or not sales or None in sales or None in returns:
            continue
        if sum(sales) - sum(abs(v) for v in returns) == values[0]:  # type: ignore[arg-type]
            proven.add(period_id)
    return proven


def validate_snapshot(snapshot: FinancialSnapshot) -> list[Issue]:
    issues: list[Issue] = []
    detail_by_period: dict[str, list[FinancialLine]] = {}
    seen_source_ids: dict[str, str] = {}
    stated_keys: dict[tuple[str, str], str] = {}
    netted_revenue = _net_revenue_includes_negatives(snapshot)

    for line in snapshot.lines:
        if line.line_role is LineRole.DETAIL:
            detail_by_period.setdefault(line.period_id, []).append(line)
            if isinstance(line.category, StatedMeasure):
                issues.append(make_issue(
                    "STATED_MEASURE_AS_DETAIL",
                    "A result such as gross profit or net income cannot be a detail line. "
                    "Mark it stated_subtotal or stated_total so it is checked, not added up.",
                    period_id=line.period_id, source_ref=line.source_ref, line_id=line.line_id,
                ))
        elif line.category is not None:
            key = (line.period_id, str(line.category))
            if key in stated_keys:
                issues.append(make_issue(
                    "DUPLICATE_STATED_TOTAL",
                    f"A second stated total for the same measure and period (first at "
                    f"{stated_keys[key]}). Solwise cannot tell which one is intended.",
                    period_id=line.period_id, source_ref=line.source_ref, line_id=line.line_id,
                ))
            else:
                stated_keys[key] = line.source_ref

        if line.source_id:
            if line.source_id in seen_source_ids:
                issues.append(make_issue(
                    "DUPLICATE_SOURCE_IDENTITY",
                    f"This source_id was already used at {seen_source_ids[line.source_id]}. "
                    "A source identity must appear once.",
                    period_id=line.period_id, source_ref=line.source_ref, line_id=line.line_id,
                ))
            else:
                seen_source_ids[line.source_id] = line.source_ref

        if line.value_state is ValueState.BLANK:
            if line.line_role is LineRole.DETAIL:
                issues.append(make_issue(
                    "BLANK_AMOUNT",
                    "No amount was provided. A blank is not treated as zero, so results that "
                    "need this line are unavailable.",
                    period_id=line.period_id, source_ref=line.source_ref, line_id=line.line_id,
                ))
            else:
                issues.append(make_issue(
                    "STATED_VALUE_BLANK",
                    "A stated subtotal or total has no value, so it cannot be cross-checked.",
                    period_id=line.period_id, source_ref=line.source_ref, line_id=line.line_id,
                ))

        # Sign convention: magnitudes are positive. Revenue adjustments may be written either way
        # (both reduce revenue) but must be consistent within a period; results may be negative.
        # A negative revenue line is accepted as written only when the file's own stated net revenue
        # includes it as a reduction; it is then flagged for review, never moved or re-signed.
        if (
            line.amount is not None
            and line.amount.minor < 0
            and line.line_role is LineRole.DETAIL
            and line.category is Category.REVENUE
            and line.period_id in netted_revenue
        ):
            issues.append(make_issue(
                "NEGATIVE_REVENUE_RECONCILED",
                "A negative amount in the 'revenue' category. Your stated net revenue includes it as a "
                "reduction, so it is counted as written. If it is a refund, return or discount, mark it as one "
                "so it is reported as such.",
                period_id=line.period_id, source_ref=line.source_ref, line_id=line.line_id,
            ))
        elif (
            line.amount is not None
            and line.amount.minor < 0
            and isinstance(line.category, Category)
            and line.category is not Category.REVENUE_ADJUSTMENT
        ):
            issues.append(make_issue(
                "AMBIGUOUS_SIGN",
                f"A negative amount in the '{line.category}' category. Solwise cannot tell "
                "whether this is a credit, a reversal or a sign mistake, so it was not netted.",
                period_id=line.period_id, source_ref=line.source_ref, line_id=line.line_id,
            ))

    for period_id, lines in detail_by_period.items():
        signs = {
            line.amount.minor < 0
            for line in lines
            if line.category is Category.REVENUE_ADJUSTMENT
            and line.amount is not None
            and line.amount.minor != 0
        }
        if len(signs) > 1:
            issues.append(make_issue(
                "AMBIGUOUS_SIGN",
                "Revenue adjustments mix positive and negative amounts. Write them all as "
                "positive amounts or all as negative amounts.",
                period_id=period_id,
            ))

    periods = sorted(snapshot.periods, key=lambda p: (p.start_date, p.end_date))
    for period in periods:
        if period.accounting_basis is AccountingBasis.UNKNOWN:
            issues.append(make_issue(
                "ACCOUNTING_BASIS_UNKNOWN",
                "The accounting basis (cash or accrual) is not stated. It is disclosed as "
                "unknown and is never inferred.",
                period_id=period.period_id,
            ))
    for index, later in enumerate(periods):
        for earlier in periods[:index]:
            if later.start_date <= earlier.end_date:
                issues.append(make_issue(
                    "OVERLAPPING_PERIODS",
                    f"This period overlaps {earlier.period_id}. Overlapping periods cannot be "
                    "compared.",
                    period_id=later.period_id,
                ))
    for earlier, later in zip(periods, periods[1:]):
        result = compare_periods(earlier, later)
        if not result.comparable and result.code != "OVERLAPPING_PERIODS":
            issues.append(make_issue(
                "UNSUPPORTED_COMPARISON",
                f"{earlier.period_id} and {later.period_id} cannot be compared. {result.reason}",
                period_id=later.period_id,
            ))

    if not any(line.line_role is not LineRole.DETAIL for line in snapshot.lines):
        issues.append(make_issue(
            "NO_STATED_TOTALS",
            "The file has no stated subtotals or totals, so the detail lines could not be "
            "cross-checked.",
        ))
    return issues


def blocked_periods(
    snapshot: FinancialSnapshot, issues: list[Issue] | tuple[Issue, ...]
) -> dict[str, tuple[str, ...]]:
    """Map each period that must not be calculated to the issue codes that block it.

    An issue that names no period blocks every period.
    """
    global_codes: list[str] = []
    by_period: dict[str, list[str]] = {}
    for issue in issues:
        if not issue.blocks_calculation:
            continue
        target = global_codes if issue.period_id is None else by_period.setdefault(issue.period_id, [])
        if issue.error_code not in target:
            target.append(issue.error_code)
    result: dict[str, tuple[str, ...]] = {}
    for period in snapshot.periods:
        codes = list(global_codes)
        codes.extend(code for code in by_period.get(period.period_id, []) if code not in codes)
        # Defence in depth: nothing can be calculated without one established currency and unit.
        if not codes and snapshot.currency is None:
            codes.append("CURRENCY_NOT_ESTABLISHED")
        if not codes and snapshot.unit_scale is None:
            codes.append("UNIT_SCALE_NOT_ESTABLISHED")
        if codes:
            result[period.period_id] = tuple(codes)
    return result


def apply_line_statuses(
    lines: tuple[FinancialLine, ...], issues: list[Issue] | tuple[Issue, ...]
) -> tuple[FinancialLine, ...]:
    """Return lines whose validation_status reflects the issues that name them."""
    by_line: dict[str, list[Issue]] = {}
    for issue in issues:
        if issue.line_id:
            by_line.setdefault(issue.line_id, []).append(issue)
    updated: list[FinancialLine] = []
    for line in lines:
        related = by_line.get(line.line_id, [])
        if any(issue.blocks_calculation for issue in related):
            status = ValidationStatus.BLOCKED
        elif any(issue.severity is Severity.WARNING for issue in related):
            status = ValidationStatus.WARNING
        else:
            status = line.validation_status
        updated.append(line if status is line.validation_status else replace(line, validation_status=status))
    return tuple(updated)

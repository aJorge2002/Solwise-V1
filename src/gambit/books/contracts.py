"""Immutable contracts for Gambit's offline financial engine (Phase 3).

Everything in ``gambit.books`` is pure Python: no Flask, no database, no network and no AI.
Money is always an integer count of minor currency units (cents for USD) and ratios are
``Decimal`` values produced with integer arithmetic. Binary floating point is never used for a
financial amount; a test enforces this for the whole package.

These dataclasses are the vocabulary shared by the CSV reader, normaliser, validator,
reconciler, metric engine, findings and report. They are frozen, so a snapshot cannot be edited
after it has been built.
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

SNAPSHOT_SCHEMA_VERSION = "gambit.books.snapshot.v1"
REPORT_SCHEMA_VERSION = "gambit.books.report.v1"
PARSER_VERSION = "gambit.books.csv.v1"

# Only USD is supported. Unsupported currencies are reported, never converted.
CURRENCY_EXPONENTS: dict[str, int] = {"USD": 2, "GBP": 2, "EUR": 2}  # never converted (2026-10-12)
SUPPORTED_CURRENCIES = frozenset(CURRENCY_EXPONENTS)
CURRENCY_SYMBOLS: dict[str, str] = {"USD": "$", "GBP": "£", "EUR": "€"}

# Declared units of the amounts in a file. The scale is a declaration, never a guess.
UNIT_SCALES = (1, 1_000, 1_000_000)

MAX_PERIODS = 12

_EXACT = decimal.Context(prec=80)


# --------------------------------------------------------------------------- enumerations


class Category(StrEnum):
    """The controlled taxonomy for detail lines."""

    REVENUE = "revenue"
    REVENUE_ADJUSTMENT = "revenue_adjustment"
    COGS = "cogs"
    OPEX = "opex"
    OTHER_INCOME = "other_income"
    OTHER_EXPENSE = "other_expense"
    TAX = "tax"


class StatedMeasure(StrEnum):
    """Results a statement may state (as a subtotal or total) but never as a detail line."""

    NET_REVENUE = "net_revenue"
    GROSS_PROFIT = "gross_profit"
    OPERATING_PROFIT = "operating_profit"
    NET_PROFIT = "net_profit"


EXPENSE_CATEGORIES = (Category.COGS, Category.OPEX, Category.OTHER_EXPENSE)


class PeriodType(StrEnum):
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    OTHER = "other"


class AccountingBasis(StrEnum):
    CASH = "cash"
    ACCRUAL = "accrual"
    UNKNOWN = "unknown"  # disclosed, never inferred


class LineRole(StrEnum):
    DETAIL = "detail"
    STATED_SUBTOTAL = "stated_subtotal"
    STATED_TOTAL = "stated_total"


class ValueState(StrEnum):
    PRESENT = "present"
    BLANK = "blank"  # no value supplied; this is NOT zero
    EXPLICIT_ZERO = "explicit_zero"  # the file said 0
    OWNER_DECLARED_ZERO = "owner_declared_zero"  # reserved for owner confirmation (not built yet)
    UNPARSEABLE = "unparseable"  # a blocking issue prevented reading the value


class MappingStatus(StrEnum):
    MAPPED = "mapped"
    SUGGESTED = "suggested"  # ambiguous: needs a person to choose
    UNMAPPED = "unmapped"


class ValidationStatus(StrEnum):
    VALID = "valid"
    WARNING = "warning"
    BLOCKED = "blocked"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class MetricStatus(StrEnum):
    OK = "ok"
    MISSING = "missing"  # a needed input was not provided
    INVALID = "invalid"  # inputs exist but the calculation is undefined (e.g. zero base)
    BLOCKED = "blocked"  # a blocking validation issue prevents the calculation
    NOT_COMPARABLE = "not_comparable"
    FAILED = "failed"  # a reconciliation check did not match


class ValueKind(StrEnum):
    MONEY = "money"
    RATIO = "ratio"  # a fraction such as 0.25, not a percentage
    FLAG = "flag"


class FindingClass(StrEnum):
    VERIFIED_FACT = "VERIFIED_FACT"
    CALCULATION = "CALCULATION"
    HYPOTHESIS = "HYPOTHESIS"
    MISSING_INFORMATION = "MISSING_INFORMATION"


class FindingStatus(StrEnum):
    VERIFIED = "verified"  # traceable, validated inputs; still not an audit
    UNVERIFIED = "unverified"  # a hypothesis
    INCOMPLETE = "incomplete"  # information is missing or could not be traced


class SnapshotState(StrEnum):
    VALIDATED = "validated"
    PARTIAL = "partial"
    BLOCKED = "blocked"


class ResultStatus(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    BLOCKED = "blocked"


# --------------------------------------------------------------------------- money


@dataclass(frozen=True, slots=True)
class Money:
    """An exact amount: an integer number of minor units plus a supported currency."""

    minor: int
    currency: str

    def __post_init__(self) -> None:
        if isinstance(self.minor, bool) or not isinstance(self.minor, int):
            raise TypeError("Money.minor must be an int of minor currency units, never a float.")
        if self.currency not in CURRENCY_EXPONENTS:
            raise ValueError(f"Unsupported currency {self.currency!r}.")

    def to_decimal(self) -> Decimal:
        """The exact decimal value, e.g. 9500000 minor USD -> Decimal('95000.00')."""
        return Decimal(self.minor).scaleb(-CURRENCY_EXPONENTS[self.currency], context=_EXACT)

    def format(self) -> str:
        """Plain machine-readable decimal text, e.g. '95000.00' (used in JSON)."""
        return format(self.to_decimal(), "f")

    def display(self) -> str:
        """Human text such as '$95,000.00' or '-$1,200.00'."""
        symbol = CURRENCY_SYMBOLS[self.currency]
        text = format(abs(self.to_decimal()), ",.2f")
        return f"-{symbol}{text}" if self.minor < 0 else f"{symbol}{text}"


# --------------------------------------------------------------------------- periods and lines


def period_id_for(start: date, end: date) -> str:
    return f"P{start.isoformat()}_{end.isoformat()}"


@dataclass(frozen=True, slots=True)
class ReportingPeriod:
    period_id: str
    start_date: date
    end_date: date
    period_type: PeriodType
    accounting_basis: AccountingBasis

    @property
    def days(self) -> int:
        return (self.end_date - self.start_date).days + 1


@dataclass(frozen=True, slots=True)
class FinancialLine:
    """One row of the source statement, normalised but never altered.

    ``line_id`` and ``source_ref`` both come from the CSV record number, so a value in a report
    can always be traced to the row it came from. ``original_category_label`` keeps what the
    owner wrote; ``category`` is only what Gambit could map it to.
    """

    line_id: str
    period_id: str
    account_label: str
    category: Category | StatedMeasure | None
    subcategory: str | None
    original_category_label: str
    amount: Money | None
    currency: str
    source_ref: str
    line_role: LineRole
    validation_status: ValidationStatus
    mapping_status: MappingStatus
    value_state: ValueState
    suggested_categories: tuple[str, ...] = ()
    source_id: str | None = None

    @property
    def group_label(self) -> str:
        """Expense-group label: the subcategory if given, otherwise the account label."""
        return self.subcategory or self.account_label


# --------------------------------------------------------------------------- issues

# error_code -> (severity, blocks_confirmation, blocks_calculation).
# "blocks_calculation" stops calculation for the affected period, or for every period when the
# issue names no period.
ISSUE_SPECS: dict[str, tuple[Severity, bool, bool]] = {
    # structural: nothing can be read
    "INPUT_TOO_LARGE": (Severity.ERROR, True, True),
    "EMPTY_FILE": (Severity.ERROR, True, True),
    "INVALID_ENCODING": (Severity.ERROR, True, True),
    "UNSUPPORTED_ENCODING": (Severity.ERROR, True, True),
    "TOO_MANY_ROWS": (Severity.ERROR, True, True),
    "TOO_MANY_COLUMNS": (Severity.ERROR, True, True),
    "FIELD_TOO_LONG": (Severity.ERROR, True, True),
    "MALFORMED_CSV": (Severity.ERROR, True, True),
    "MALFORMED_ROW": (Severity.ERROR, True, True),
    "MISSING_REQUIRED_HEADER": (Severity.ERROR, True, True),
    "DUPLICATE_HEADER": (Severity.ERROR, True, True),
    "INVALID_HEADER": (Severity.ERROR, True, True),
    "NO_DATA_ROWS": (Severity.ERROR, True, True),
    # row and period level
    "INVALID_DATE": (Severity.ERROR, True, True),
    "INVALID_PERIOD_BOUNDARY": (Severity.ERROR, True, True),
    "TOO_MANY_PERIODS": (Severity.ERROR, True, True),
    "MISSING_REQUIRED_VALUE": (Severity.ERROR, True, True),
    "INVALID_CHARACTERS": (Severity.ERROR, True, True),
    "INVALID_AMOUNT": (Severity.ERROR, True, True),
    "EXCESS_PRECISION": (Severity.ERROR, True, True),
    "MISSING_CURRENCY": (Severity.ERROR, True, True),
    "UNSUPPORTED_CURRENCY": (Severity.ERROR, True, True),
    "MIXED_CURRENCY": (Severity.ERROR, True, True),
    "UNKNOWN_UNIT_SCALE": (Severity.ERROR, True, True),
    "MIXED_UNIT_SCALE": (Severity.ERROR, True, True),
    "INVALID_LINE_ROLE": (Severity.ERROR, True, True),
    "INVALID_ACCOUNTING_BASIS": (Severity.ERROR, True, True),
    "CONFLICTING_ACCOUNTING_BASIS": (Severity.ERROR, True, True),
    "UNMAPPED_CATEGORY": (Severity.ERROR, True, True),
    "AMBIGUOUS_CATEGORY": (Severity.ERROR, True, True),
    "STATED_MEASURE_AS_DETAIL": (Severity.ERROR, True, True),
    "AMBIGUOUS_SIGN": (Severity.ERROR, True, True),
    "DUPLICATE_SOURCE_IDENTITY": (Severity.ERROR, True, True),
    "DUPLICATE_STATED_TOTAL": (Severity.ERROR, True, True),
    "RECONCILIATION_MISMATCH": (Severity.ERROR, True, True),
    # disclosed, but the engine can still calculate whatever is established
    "BLANK_AMOUNT": (Severity.WARNING, False, False),
    "STATED_VALUE_BLANK": (Severity.WARNING, False, False),
    "RECONCILIATION_SKIPPED": (Severity.WARNING, False, False),
    "NEGATIVE_REVENUE_RECONCILED": (Severity.WARNING, False, False),
    "OVERLAPPING_PERIODS": (Severity.WARNING, False, False),
    "UNSUPPORTED_COMPARISON": (Severity.WARNING, False, False),
    "ACCOUNTING_BASIS_UNKNOWN": (Severity.INFO, False, False),
    "NO_STATED_TOTALS": (Severity.INFO, False, False),
    "UNRECOGNIZED_COLUMN": (Severity.INFO, False, False),
}


@dataclass(frozen=True, slots=True)
class Issue:
    """A structured validation result. Explanations never quote source rows."""

    error_code: str
    severity: Severity
    explanation: str
    period_id: str | None
    source_ref: str | None
    line_id: str | None
    blocks_confirmation: bool
    blocks_calculation: bool


def make_issue(
    error_code: str,
    explanation: str,
    *,
    period_id: str | None = None,
    source_ref: str | None = None,
    line_id: str | None = None,
) -> Issue:
    severity, blocks_confirmation, blocks_calculation = ISSUE_SPECS[error_code]
    return Issue(
        error_code=error_code,
        severity=severity,
        explanation=explanation,
        period_id=period_id,
        source_ref=source_ref,
        line_id=line_id,
        blocks_confirmation=blocks_confirmation,
        blocks_calculation=blocks_calculation,
    )


# --------------------------------------------------------------------------- snapshot


@dataclass(frozen=True, slots=True)
class Provenance:
    source_kind: str
    source_sha256: str
    record_count: int
    parser_version: str
    # Nothing in this milestone confirms values with the owner or an accountant.
    owner_confirmation: str = "not_confirmed"
    unrecognized_columns: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FinancialSnapshot:
    snapshot_id: str
    periods: tuple[ReportingPeriod, ...]
    lines: tuple[FinancialLine, ...]
    currency: str | None  # None when the file did not establish one supported currency
    unit_scale: int | None  # None when the file did not declare one consistent scale
    validation_state: SnapshotState
    provenance: Provenance
    content_hash: str
    schema_version: str = SNAPSHOT_SCHEMA_VERSION

    def period(self, period_id: str) -> ReportingPeriod:
        for period in self.periods:
            if period.period_id == period_id:
                return period
        raise KeyError(period_id)


# --------------------------------------------------------------------------- results


@dataclass(frozen=True, slots=True)
class MetricResult:
    """A deterministic result with its formula and inputs.

    ``inputs`` are direct dependencies: ``line:<line_id>``, ``metric:<metric_id>`` or
    ``period:<period_id>``.
    ``missing`` names the root requirements that are not established.
    """

    metric_id: str
    formula_id: str
    value_kind: ValueKind
    value: Money | Decimal | bool | None
    status: MetricStatus
    unit: str
    period_id: str
    comparison_period_id: str | None = None
    inputs: tuple[str, ...] = ()
    reason: str | None = None
    missing: tuple[str, ...] = field(default=())
    subject: str | None = None  # e.g. the expense group a metric is about
    # Ratios only: the exact value as (numerator, denominator) in minor units, denominator > 0.
    # ``value`` is this fraction rounded to 6 places (half-even) for display and sorting.
    exact: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class Finding:
    finding_id: str
    classification: FindingClass
    text: str
    metric_ids: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    limitations: tuple[str, ...]
    status: FindingStatus

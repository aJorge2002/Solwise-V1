"""Types for the balance sheet reader and engine. Pure data; no I/O."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType
from typing import Mapping

from gambit.assumptions import Assumption

SECTIONS = ("current_asset", "non_current_asset", "current_liability", "non_current_liability", "equity")
SECTION_LABELS = {
    "current_asset": "current assets",
    "non_current_asset": "non-current assets",
    "current_liability": "current liabilities",
    "non_current_liability": "non-current liabilities",
    "equity": "equity",
    "total": "None of these: it is a total or subtotal (leave it out of the sums)",
}
# A row can also be marked a total or subtotal by the owner (for example Xero's "Net Assets"): it is then not a line at all.
ROW_CHOICES = SECTIONS + ("total",)
UNIT_SCALES = (1, 1000, 1000000)


class BalanceReject(Exception):
    """The file cannot be read as a balance sheet. ``message`` is plain English for the owner."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class BalanceOptions:
    """The owner's answers. None means "not answered"; the reader then asks."""

    unit_scale: int | None = None
    currency: str | None = None
    date_order: str | None = None  # "DMY" or "MDY"
    row_sections: Mapping[int, str] = field(default_factory=lambda: MappingProxyType({}))
    # the owner says the sheet lists everything: parts with no lines and no printed total are counted as zero (None: not asked)
    sections_complete: bool | None = None


@dataclass(frozen=True, slots=True)
class Question:
    id: str  # "units", "currency", "date_order" or "section:<row>"
    prompt: str
    choices: tuple[str, ...]
    row: int | None = None


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    severity: str  # "blocking", "warning" or "info"
    message: str
    row: int | None = None
    as_at: str | None = None


@dataclass(frozen=True, slots=True)
class Ignored:
    row: int
    text: str
    reason: str  # "memo", "page artifact", "repeated header", "note"


@dataclass(frozen=True, slots=True)
class Value:
    """One cell for one date. kind: number, unknown (blank), not_applicable (dash) or invalid."""

    kind: str
    amount: Decimal | None = None


@dataclass(frozen=True, slots=True)
class Line:
    row: int  # first file row of this line (1-based, as the owner sees it in a spreadsheet)
    code: str | None
    label: str
    role: str  # "detail" or "total"
    section: str | None
    values: tuple[Value, ...]  # one per date, in Statement.dates order, in whole currency units
    total_key: str | None = None  # e.g. "total_current_assets", or "group:<heading>" for a nested subtotal
    scope_rows: tuple[int, ...] | None = None  # for a nested subtotal: the detail rows it must equal
    notes: tuple[str, ...] = ()
    source_rows: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Statement:
    entity: str
    currency: str | None
    unit_scale: int | None
    basis: str  # "accrual", "cash" or "not recorded"
    decimal_comma: bool
    dates: tuple[str, ...]  # ISO as-at dates, in file column order
    lines: tuple[Line, ...]
    ignored: tuple[Ignored, ...]
    issues: tuple[Issue, ...]
    questions: tuple[Question, ...]
    optional_questions: tuple[Question, ...] = ()   # never block saving; the report is the same without an answer
    assumptions: tuple[Assumption, ...] = ()        # 2026-10-15: defaults used because the file did not say
    unsplit: tuple[str, ...] = ()                   # 2026-10-19: sides with a line Solwise could not place as current or non-current
    listed_without_split: tuple[str, ...] = ()      # 2026-10-19: sides the file lists with no current / non-current split at all
    rounding_unit: Decimal | None = None            # 2026-10-19: declared rounding tolerance (one printed unit), or None: exact


@dataclass(frozen=True, slots=True)
class Metric:
    status: str  # "ok", "missing" or "invalid"
    value: Decimal | None = None
    exact: str | None = None  # a ratio's exact fraction, e.g. "110000/35000"
    reason: str | None = None
    evidence: tuple[int, ...] = ()  # file rows


@dataclass(frozen=True, slots=True)
class Finding:
    finding: str
    evidence: str
    impact: str
    next_action: str
    uncertainty: str


@dataclass(frozen=True, slots=True)
class Change:
    metric: str
    from_date: str
    to_date: str
    change: Decimal


@dataclass(frozen=True, slots=True)
class DateResult:
    as_at: str
    state: str  # "analysed", "partial" or "blocked"
    sections: Mapping[str, Decimal | None]
    metrics: Mapping[str, Metric]
    balance_check: str  # "balanced", "not_balanced" or "cannot_be_confirmed"
    difference: Decimal | None
    findings: tuple[Finding, ...] = ()


@dataclass(frozen=True, slots=True)
class BalanceResult:
    status: str  # "ready", "needs_clarification" or "rejected"
    entity: str
    currency: str | None
    unit_scale: int | None
    basis: str
    dates: tuple[DateResult, ...]
    questions: tuple[Question, ...]
    issues: tuple[Issue, ...]
    ignored: tuple[Ignored, ...]
    changes: tuple[Change, ...] = ()
    reject_reason: str | None = None
    optional_questions: tuple[Question, ...] = ()
    assumptions: tuple[Assumption, ...] = ()
    rounding_unit: Decimal | None = None   # 2026-10-19: the declared rounding tolerance used, or None (exact)

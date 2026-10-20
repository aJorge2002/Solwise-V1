"""Intermediate, mutable structures shared by the layout readers and the finishing step.

A layout reader only *reads*: it turns the grid into draft lines, totals and period references
with everything it could recognise. All decisions that depend on the owner's answers (periods,
categories, currency, units, signs, missing categories) are made in ``finish``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from gambit.books.contracts import Category, LineRole, StatedMeasure
from gambit.books_import.contracts import (
    Clarification,
    DetectedColumn,
    ExcludedItem,
    ImportIssue,
    Layout,
    SourceCell,
)
from gambit.books_import.values import AmountCell, PeriodParse


@dataclass
class PeriodRef:
    key: str  # unique within the draft
    label: str  # as written (header, row label or date text)
    label_key: str  # key for period_overrides
    refs: list[str] = field(default_factory=list)
    parse: PeriodParse | None = None
    fixed: tuple[date, date] | None = None  # from explicit start/end dates
    pending_dates: bool = False  # date order not yet known
    from_preamble: bool = False
    # set by finish
    resolved: tuple[date, date] | None = None
    source: str = ""
    ignored: bool = False


@dataclass
class DraftLine:
    order: int
    period_key: str
    label: str
    mapping_key: str  # the key an owner's category answer applies to
    mapping_label: str  # the text shown when asking about it
    role: LineRole
    target: Category | StatedMeasure | None
    basis: str
    candidates: tuple[str, ...] = ()
    conflict: bool = False  # the label and its section disagree
    account_code: str | None = None
    section: tuple[str, ...] = ()
    subcategory: str | None = None
    cell: AmountCell | None = None
    source: SourceCell | None = None
    source_id: str | None = None
    row_basis: str | None = None
    total_like: bool = False  # a "Total ..." account filed as a detail line (long layouts)
    role_explicit: bool = False  # the file gave a line role for this row
    notes: list[str] = field(default_factory=list)
    # set by finish
    amount: Decimal | None = None
    value_state: str = "blank"
    excluded: bool = False


@dataclass
class DraftTotal:
    """A stated total row (per period). finish decides how it is used."""

    kind: str  # group (closes a section or group) or category ("Total X" with no open group)
    order: int
    period_key: str
    label: str
    mapping_key: str
    target: Category | StatedMeasure | None
    is_section: bool
    children: list[DraftLine]
    cell: AmountCell
    source: SourceCell
    section: tuple[str, ...] = ()
    subcategory: str | None = None


@dataclass
class CrossCheck:
    """A total that must equal the sum of other cells (a Total column or a Total row)."""

    what: str
    source: SourceCell
    total: AmountCell
    parts: list[AmountCell]
    period_keys: list[str]


@dataclass
class Signals:
    currencies: dict[str, str] = field(default_factory=dict)  # code, "$" or "¥" -> first cell ref
    units: dict[int, str] = field(default_factory=dict)
    bases: dict[str, str] = field(default_factory=dict)


@dataclass
class Draft:
    layout: Layout
    columns: list[DetectedColumn] = field(default_factory=list)
    periods: dict[str, PeriodRef] = field(default_factory=dict)
    lines: list[DraftLine] = field(default_factory=list)
    totals: list[DraftTotal] = field(default_factory=list)
    checks: list[CrossCheck] = field(default_factory=list)
    aggregate_columns: dict[int, tuple[int, ...]] = field(default_factory=dict)
    ratios: list[tuple[str, str, SourceCell, tuple[str, ...]]] = field(default_factory=list)
    excluded: list[ExcludedItem] = field(default_factory=list)
    issues: list[ImportIssue] = field(default_factory=list)
    clarifications: list[Clarification] = field(default_factory=list)
    signals: Signals = field(default_factory=Signals)
    distinct_periods: bool = True  # two period columns/rows may not be the same period
    date_order_pending: bool = False
    # the one period (start, end, title text) the statement's title states, month-aligned and unique; used for hints only
    title_period: tuple[date, date, str] | None = None
    # the month a title's "For the years ended 31 December" closes every year in; dates "FY 2024" columns when not answered
    title_year_end: int | None = None
    # result rows Solwise does not calculate (EBITDA, EBIT): kept only as evidence for the lines above them
    result_rows: list[tuple[int, str, dict[str, object]]] = field(default_factory=list)
    next_order: int = 0

    def order(self) -> int:
        self.next_order += 1
        return self.next_order

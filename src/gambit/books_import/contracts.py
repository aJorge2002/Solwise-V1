"""Contracts for the financial statement importer (M4.1).

The importer turns common profit-and-loss CSV layouts into the canonical long-format CSV that
``gambit.books`` already reads. It never changes the engine. Its output is engine input plus:

* lineage: where every canonical line came from (row, column, original text);
* mapping decisions: how each label was placed in a category, and why;
* issues: structured errors and warnings that never quote whole rows;
* clarifications: the questions a person must answer before an analysis can run.

Nothing here is guessed. A missing value stays missing, an ambiguous label or period becomes a
question, and every owner answer is an explicit :class:`ImportOptions` field.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from types import MappingProxyType

from gambit.books.contracts import UNIT_SCALES, Category, Severity, StatedMeasure
from gambit.books.mapping import normalize_label

RESULT_SCHEMA_VERSION = "gambit.books_import.result.v1"
IGNORE = "ignore"
CATEGORY_VALUES: tuple[str, ...] = tuple(str(c) for c in Category)
MEASURE_VALUES: tuple[str, ...] = tuple(str(m) for m in StatedMeasure)
OVERRIDE_VALUES: tuple[str, ...] = CATEGORY_VALUES + MEASURE_VALUES + (IGNORE,)
COST_CATEGORIES = frozenset({Category.COGS, Category.OPEX, Category.OTHER_EXPENSE, Category.TAX})
# Currencies written with a bare "$". A "$" alone never decides which one.
DOLLAR_CURRENCIES = frozenset({"USD", "CAD", "AUD", "NZD", "SGD", "HKD", "MXN"})
YEN_YUAN_CURRENCIES = frozenset({"JPY", "CNY"})

CANONICAL_HEADER = (
    "period_start", "period_end", "account", "category", "subcategory", "amount", "currency",
    "unit_scale", "line_role", "accounting_basis", "source_id",
)

# Text written to the canonical CSV category column. The engine maps each back exactly (a test
# checks this), so the importer's decision is the one the engine uses.
CANONICAL_CATEGORY_TEXT: dict[Category | StatedMeasure, str] = {
    Category.REVENUE: "Revenue",
    Category.REVENUE_ADJUSTMENT: "Revenue adjustments",
    Category.COGS: "Cost of goods sold",
    Category.OPEX: "Operating expenses",
    Category.OTHER_INCOME: "Other income",
    Category.OTHER_EXPENSE: "Other expenses",
    Category.TAX: "Taxes",
    StatedMeasure.NET_REVENUE: "Net revenue",
    StatedMeasure.GROSS_PROFIT: "Gross profit",
    StatedMeasure.OPERATING_PROFIT: "Operating profit",
    StatedMeasure.NET_PROFIT: "Net profit",
}

DISPLAY_NAMES: dict[str, str] = {
    "revenue": "Revenue (sales)",
    "revenue_adjustment": "Refunds, returns and discounts",
    "cogs": "Cost of goods sold",
    "opex": "Operating expenses",
    "other_income": "Other income",
    "other_expense": "Other expenses",
    "tax": "Taxes",
    "net_revenue": "Net revenue (a stated total)",
    "gross_profit": "Gross profit (a stated total)",
    "operating_profit": "Operating profit (a stated total)",
    "net_profit": "Net profit (a stated total)",
    IGNORE: "Not part of the profit and loss (leave it out)",
}


def target_from_value(value: str) -> Category | StatedMeasure:
    try:
        return Category(value)
    except ValueError:
        return StatedMeasure(value)


class Layout(StrEnum):
    GAMBIT_LONG = "gambit_long"  # the engine's own format; passed through unchanged when possible
    LONG_VARIANT = "long_variant"  # one row per line, different headings or date formats
    ACCOUNTS_BY_PERIOD = "accounts_by_period"  # accounts in rows, periods in columns (incl. exports)
    PERIODS_BY_CATEGORY = "periods_by_category"  # periods in rows, categories in columns


class ImportStatus(StrEnum):
    READY = "ready"  # canonical_csv can be given to the engine
    NEEDS_CLARIFICATION = "needs_clarification"  # a person must answer the blocking questions
    REJECTED = "rejected"  # the file cannot be imported as it is


# code -> (severity, blocks the import)
ISSUE_SPECS: dict[str, tuple[Severity, bool]] = {
    # the file itself
    "INPUT_TOO_LARGE": (Severity.ERROR, True),
    "EMPTY_FILE": (Severity.ERROR, True),
    "UNSUPPORTED_FILE_TYPE": (Severity.ERROR, True),
    "UNSUPPORTED_ENCODING": (Severity.ERROR, True),
    "INVALID_ENCODING": (Severity.ERROR, True),
    "MALFORMED_CSV": (Severity.ERROR, True),
    "MALFORMED_ROW": (Severity.ERROR, True),
    "TOO_MANY_ROWS": (Severity.ERROR, True),
    "TOO_MANY_COLUMNS": (Severity.ERROR, True),
    "TOO_MANY_CELLS": (Severity.ERROR, True),
    "FIELD_TOO_LONG": (Severity.ERROR, True),
    "MISSING_REQUIRED_HEADER": (Severity.ERROR, True),
    "DUPLICATE_HEADER": (Severity.ERROR, True),
    "INVALID_HEADER": (Severity.ERROR, True),
    "NO_DATA_ROWS": (Severity.ERROR, True),
    "UNRECOGNIZED_LAYOUT": (Severity.ERROR, True),
    "TOO_MANY_RECORDS": (Severity.ERROR, True),
    "CANONICAL_OUTPUT_INVALID": (Severity.ERROR, True),
    # periods
    "NO_PERIODS": (Severity.ERROR, True),
    "TOO_MANY_PERIODS": (Severity.ERROR, True),
    "DUPLICATE_PERIOD": (Severity.ERROR, True),
    "INVALID_DATE": (Severity.ERROR, True),
    "INVALID_PERIOD_BOUNDARY": (Severity.ERROR, True),
    "CONFLICTING_PERIOD": (Severity.ERROR, True),
    "CONFLICTING_DATE_ORDER": (Severity.ERROR, True),
    # values and labels
    "INVALID_AMOUNT": (Severity.ERROR, True),
    "EXCESS_PRECISION": (Severity.ERROR, True),
    "AMOUNT_OUT_OF_RANGE": (Severity.ERROR, True),
    "UNLABELED_VALUES": (Severity.ERROR, True),
    "INVALID_CHARACTERS": (Severity.ERROR, True),
    "INVALID_DECLARATION": (Severity.ERROR, True),
    # declarations
    "CONFLICTING_CURRENCY": (Severity.ERROR, True),
    "UNSUPPORTED_CURRENCY": (Severity.ERROR, True),
    "CONFLICTING_UNIT_SCALE": (Severity.ERROR, True),
    "CONFLICTING_BASIS": (Severity.ERROR, True),
    # financial relationships
    "CONFLICTING_TOTAL": (Severity.ERROR, True),
    "SIGN_CONVENTION_MISMATCH": (Severity.ERROR, True),
    # disclosed, not blocking
    "UNMATCHED_TOTAL": (Severity.WARNING, False),
    "TOTAL_NOT_CHECKED": (Severity.WARNING, False),
    "RATIO_MISMATCH": (Severity.WARNING, False),
    "RATIO_NOT_CHECKED": (Severity.WARNING, False),
    "DECODED_AS_WINDOWS_1252": (Severity.INFO, False),
    "COLUMN_IGNORED": (Severity.INFO, False),
    "ROW_EXCLUDED": (Severity.INFO, False),
    "MONTHS_FROM_DATES": (Severity.INFO, False),
    "SUBTOTAL_FROM_ARITHMETIC": (Severity.INFO, False),
    "LAYOUT_FINDING": (Severity.INFO, False),
    "TOTAL_USED_AS_LINE": (Severity.INFO, False),
    "INFERRED_FROM_TOTAL": (Severity.INFO, False),
    "ALL_COSTS_TOTAL": (Severity.INFO, False),
    "NET_REVENUE_TOTAL": (Severity.INFO, False),
    "ZERO_FROM_NET_PROFIT": (Severity.INFO, False),
    "SIGNS_REVERSED": (Severity.INFO, False),
    "DECLARED_ZERO": (Severity.INFO, False),
    "PLACED_BY_PRINTED_TOTAL": (Severity.INFO, False),
    "NOT_AVAILABLE_AS_BLANK": (Severity.INFO, False),
    "CELL_SET_ASIDE": (Severity.WARNING, False),   # a cell that is not an amount: kept as unknown, never zero
    "DASH_RESOLVED": (Severity.INFO, False),
    "DASH_PROVED_ZERO": (Severity.INFO, False),             # a stated total adds up only with the dash as zero
    "FISCAL_YEAR_END_FROM_TITLE": (Severity.INFO, False),   # "For the years ended 31 December" dates the FY columns
    "PASSED_THROUGH": (Severity.INFO, False),
}


def column_letter(index: int) -> str:
    """1 -> A, 26 -> Z, 27 -> AA (spreadsheet column names)."""
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def cell_ref(row: int, column: int) -> str:
    return f"{column_letter(column)}{row}"


# --------------------------------------------------------------------------- results


@dataclass(frozen=True, slots=True)
class SourceCell:
    """A cell of the uploaded file. ``row`` is the CSV record number (the spreadsheet row)."""

    row: int
    column: int
    text: str

    @property
    def ref(self) -> str:
        return cell_ref(self.row, self.column)

    def to_dict(self) -> dict[str, object]:
        return {"ref": self.ref, "row": self.row, "column": self.column, "text": self.text}


@dataclass(frozen=True, slots=True)
class ImportIssue:
    code: str
    severity: Severity
    message: str  # never quotes a whole row
    row: int | None
    column: int | None
    blocking: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "severity": str(self.severity),
            "message": self.message,
            "ref": cell_ref(self.row, self.column) if self.row and self.column else None,
            "row": self.row,
            "column": self.column,
            "blocking": self.blocking,
        }


def make_issue(code: str, message: str, *, row: int | None = None, column: int | None = None) -> ImportIssue:
    severity, blocking = ISSUE_SPECS[code]
    return ImportIssue(code, severity, message, row, column, blocking)


@dataclass(frozen=True, slots=True)
class ClarificationOption:
    value: str
    label: str


@dataclass(frozen=True, slots=True)
class Clarification:
    """A question for the owner. Answer it by setting ``answer_field`` (and ``answer_key``)."""

    id: str
    kind: str
    question: str
    subject: str | None  # the label or header being asked about, as written in the file
    options: tuple[ClarificationOption, ...]
    answer_field: str  # the ImportOptions field the answer goes into
    answer_key: str | None  # the key inside that field, for mapping fields
    locations: tuple[str, ...]  # cell references, at most 20
    blocking: bool
    suggestion: str | None = None  # shown as a hint only; never applied automatically
    free_text: bool = False  # True when the answer may be a value not in ``options``

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "kind": self.kind,
            "question": self.question,
            "subject": self.subject,
            "options": [{"value": o.value, "label": o.label} for o in self.options],
            "answer_field": self.answer_field,
            "answer_key": self.answer_key,
            "locations": list(self.locations),
            "blocking": self.blocking,
            "suggestion": self.suggestion,
            "free_text": self.free_text,
        }


@dataclass(frozen=True, slots=True)
class DetectedColumn:
    index: int  # 1-based
    header: str
    role: str  # label, account_code, period, total, category, measure, ignored, canonical, ...
    period_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {"index": self.index, "letter": column_letter(self.index), "header": self.header,
                "role": self.role, "period_id": self.period_id}


@dataclass(frozen=True, slots=True)
class DetectedPeriod:
    period_id: str
    start: date
    end: date
    label: str
    source: str  # label, preamble, dates, calendar (owner-approved), override

    def to_dict(self) -> dict[str, object]:
        return {"period_id": self.period_id, "start": self.start.isoformat(),
                "end": self.end.isoformat(), "label": self.label, "source": self.source}


@dataclass(frozen=True, slots=True)
class MappingDecision:
    key: str
    label: str
    target: str | None
    basis: str  # label, section, column_header, category_column, override, total_as_line, ...
    rows: tuple[int, ...]
    status: str  # mapped, needs_answer, ignored

    def to_dict(self) -> dict[str, object]:
        return {"key": self.key, "label": self.label, "target": self.target, "basis": self.basis,
                "rows": list(self.rows), "status": self.status}


@dataclass(frozen=True, slots=True)
class CanonicalRecord:
    """One line given to the engine, and exactly where it came from."""

    engine_line_id: str  # the engine's line id for this record (L00002 is the first data row)
    canonical_row: int
    period_id: str
    account: str
    category: str
    subcategory: str | None
    line_role: str
    amount: str  # canonical decimal text; "" means no value (never zero)
    value_state: str  # present, blank, explicit_zero
    source: SourceCell | None  # None only for a line the owner declared (see notes)
    original_label: str
    section: tuple[str, ...]
    mapping_basis: str
    notes: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "engine_line_id": self.engine_line_id,
            "canonical_row": self.canonical_row,
            "period_id": self.period_id,
            "account": self.account,
            "category": self.category,
            "subcategory": self.subcategory,
            "line_role": self.line_role,
            "amount": self.amount,
            "value_state": self.value_state,
            "source": self.source.to_dict() if self.source else None,
            "original_label": self.original_label,
            "section": list(self.section),
            "mapping_basis": self.mapping_basis,
            "notes": list(self.notes),
        }


@dataclass(frozen=True, slots=True)
class ExcludedItem:
    """A row, column or cell that was read but deliberately not given to the engine."""

    ref: str | None
    label: str
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {"ref": self.ref, "label": self.label, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class Declaration:
    value: str | int | None
    source: str  # file, option, per_row, none

    def to_dict(self) -> dict[str, object]:
        return {"value": self.value, "source": self.source}


@dataclass(frozen=True, slots=True)
class ImportResult:
    status: ImportStatus
    layout: Layout | None
    canonical_csv: bytes | None  # engine input; only when status is READY
    passthrough: bool  # True when canonical_csv is the uploaded file, byte for byte
    records: tuple[CanonicalRecord, ...]
    periods: tuple[DetectedPeriod, ...]
    columns: tuple[DetectedColumn, ...]
    mapping: tuple[MappingDecision, ...]
    excluded: tuple[ExcludedItem, ...]
    issues: tuple[ImportIssue, ...]
    clarifications: tuple[Clarification, ...]
    currency: Declaration
    unit_scale: Declaration
    accounting_basis: Declaration
    source_sha256: str
    encoding: str | None
    delimiter: str | None
    schema_version: str = RESULT_SCHEMA_VERSION

    @property
    def ready(self) -> bool:
        return self.status is ImportStatus.READY

    @property
    def blocking_clarifications(self) -> tuple[Clarification, ...]:
        return tuple(c for c in self.clarifications if c.blocking)

    def lineage(self) -> dict[str, CanonicalRecord]:
        """Engine line id -> canonical record, to join an engine report back to the upload."""
        return {record.engine_line_id: record for record in self.records}

    def to_dict(self) -> dict[str, object]:
        """Plain JSON-safe data: strings, ints, bools, None, lists and dicts. No floats."""
        return {
            "schema_version": self.schema_version,
            "status": str(self.status),
            "layout": str(self.layout) if self.layout else None,
            "passthrough": self.passthrough,
            "source_sha256": self.source_sha256,
            "encoding": self.encoding,
            "delimiter": self.delimiter,
            "currency": self.currency.to_dict(),
            "unit_scale": self.unit_scale.to_dict(),
            "accounting_basis": self.accounting_basis.to_dict(),
            "periods": [p.to_dict() for p in self.periods],
            "columns": [c.to_dict() for c in self.columns],
            "mapping": [m.to_dict() for m in self.mapping],
            "excluded": [e.to_dict() for e in self.excluded],
            "issues": [i.to_dict() for i in self.issues],
            "clarifications": [c.to_dict() for c in self.clarifications],
            "records": [r.to_dict() for r in self.records],
        }


# --------------------------------------------------------------------------- options and limits


@dataclass(frozen=True, slots=True)
class ImportLimits:
    max_bytes: int = 5 * 1024 * 1024
    max_rows: int = 5000  # CSV records, including titles and blank rows
    max_columns: int = 64
    max_field_chars: int = 256
    max_cells: int = 200_000
    header_scan_rows: int = 30
    max_clarifications: int = 100


_DATE_ORDERS = ("MDY", "DMY")
_ROW_ROLES = ("detail", "subtotal")
_DUPLICATE_ANSWERS = ("once", "both")
_BASES = ("cash", "accrual")


def _tri(value: object, name: str) -> bool | None:
    if value is None or isinstance(value, bool):
        return value
    raise ValueError(f"{name} must be True, False or None.")


@dataclass(frozen=True, slots=True)
class ImportOptions:
    """Explicit, owner-approved decisions. The defaults decide nothing.

    ``category_overrides`` and ``period_overrides`` are keyed by the label as written (they are
    normalised the same way the importer normalises labels). A period override is a
    ``(start, end)`` pair of dates or ``"ignore"``.
    """

    currency: str | None = None
    unit_scale: int | None = None
    accounting_basis: str | None = None
    date_order: str | None = None
    calendar_periods: bool | None = None  # bare years/quarters are calendar periods (True) or not
    fiscal_year_end: int | None = None  # month (1-12) every "FY 2024" column ends in; FY named by the year it ends
    costs_are_negative: bool | None = None
    dash_is_zero: bool | None = None
    category_overrides: Mapping[str, str] = field(default_factory=dict)
    period_overrides: Mapping[str, object] = field(default_factory=dict)
    row_roles: Mapping[int, str] = field(default_factory=dict)
    declared_zero_categories: frozenset[str] = frozenset()
    statement_complete: bool | None = None  # the owner says the file lists all income and costs: unmentioned categories are zero
    # an identical row directly below its twin that no printed total settles: the later row's number -> "once" (count it
    # once) or "both" (two real lines)
    duplicate_rows: Mapping[int, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.currency is not None:
            if not isinstance(self.currency, str) or not re.fullmatch(r"[A-Z]{3}", self.currency):
                raise ValueError("currency must be a three-letter code such as USD.")
        if self.unit_scale is not None and (
            isinstance(self.unit_scale, bool) or self.unit_scale not in UNIT_SCALES
        ):
            raise ValueError("unit_scale must be 1, 1000 or 1000000.")
        if self.accounting_basis is not None and self.accounting_basis not in _BASES:
            raise ValueError("accounting_basis must be cash, accrual or None.")
        if self.date_order is not None and self.date_order not in _DATE_ORDERS:
            raise ValueError("date_order must be MDY, DMY or None.")
        _tri(self.calendar_periods, "calendar_periods")
        if self.fiscal_year_end is not None and (isinstance(self.fiscal_year_end, bool)
                                                 or self.fiscal_year_end not in range(1, 13)):
            raise ValueError("fiscal_year_end must be a month number from 1 to 12.")
        _tri(self.costs_are_negative, "costs_are_negative")
        _tri(self.dash_is_zero, "dash_is_zero")

        categories: dict[str, str] = {}
        for key, value in dict(self.category_overrides).items():
            if not isinstance(key, str) or value not in OVERRIDE_VALUES:
                raise ValueError("category_overrides values must be categories, measures or 'ignore'.")
            categories[normalize_label(key)] = value
        periods: dict[str, object] = {}
        for key, value in dict(self.period_overrides).items():
            if not isinstance(key, str):
                raise ValueError("period_overrides keys must be labels.")
            if value != IGNORE:
                if (
                    not isinstance(value, tuple) or len(value) != 2
                    or not all(isinstance(d, date) for d in value) or value[1] < value[0]
                ):
                    raise ValueError("period_overrides values must be (start, end) dates or 'ignore'.")
            periods[normalize_label(key)] = value
        roles: dict[int, str] = {}
        for key, value in dict(self.row_roles).items():
            if isinstance(key, bool) or not isinstance(key, int) or key < 1 or value not in _ROW_ROLES:
                raise ValueError("row_roles maps a row number to 'detail' or 'subtotal'.")
            roles[key] = value
        duplicates: dict[int, str] = {}
        for key, value in dict(self.duplicate_rows).items():
            if isinstance(key, bool) or not isinstance(key, int) or key < 1 or value not in _DUPLICATE_ANSWERS:
                raise ValueError("duplicate_rows maps a row number to 'once' or 'both'.")
            duplicates[key] = value
        zeros = frozenset(self.declared_zero_categories)
        if not zeros <= set(CATEGORY_VALUES):
            raise ValueError("declared_zero_categories must be categories.")
        object.__setattr__(self, "duplicate_rows", MappingProxyType(duplicates))
        object.__setattr__(self, "category_overrides", MappingProxyType(categories))
        object.__setattr__(self, "period_overrides", MappingProxyType(periods))
        object.__setattr__(self, "row_roles", MappingProxyType(roles))
        object.__setattr__(self, "declared_zero_categories", zeros)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ImportOptions:
        """Build options from JSON-like data (for example a submitted form). Raises ValueError."""
        if not isinstance(data, Mapping):
            raise ValueError("options must be a mapping.")
        known = {
            "currency", "unit_scale", "accounting_basis", "date_order", "calendar_periods",
            "costs_are_negative", "dash_is_zero", "category_overrides", "period_overrides",
            "row_roles", "declared_zero_categories", "statement_complete", "duplicate_rows",
        }
        unknown = set(data) - known
        if unknown:
            raise ValueError("Unknown option(s): " + ", ".join(sorted(map(str, unknown))) + ".")
        values: dict[str, object] = {}
        for name in ("currency", "accounting_basis", "date_order"):
            if data.get(name) not in (None, ""):
                values[name] = str(data[name]).strip()
        if data.get("unit_scale") not in (None, ""):
            text = str(data["unit_scale"]).strip()
            if not text.isdigit():
                raise ValueError("unit_scale must be 1, 1000 or 1000000.")
            values["unit_scale"] = int(text)
        for name in ("calendar_periods", "costs_are_negative", "dash_is_zero", "statement_complete"):
            values[name] = parse_yes_no(data.get(name), name)
        values["category_overrides"] = dict(data.get("category_overrides") or {})
        periods: dict[str, object] = {}
        for key, value in dict(data.get("period_overrides") or {}).items():
            periods[key] = parse_period_answer(value)
        values["period_overrides"] = periods
        roles: dict[int, str] = {}
        for key, value in dict(data.get("row_roles") or {}).items():
            if not str(key).isdigit():
                raise ValueError("row_roles keys must be row numbers.")
            roles[int(key)] = str(value)
        values["row_roles"] = roles
        duplicates: dict[int, str] = {}
        for key, value in dict(data.get("duplicate_rows") or {}).items():
            if not str(key).isdigit():
                raise ValueError("duplicate_rows keys must be row numbers.")
            duplicates[int(key)] = str(value)
        values["duplicate_rows"] = duplicates
        values["declared_zero_categories"] = frozenset(str(v) for v in data.get("declared_zero_categories") or ())
        return cls(**values)


def parse_yes_no(value: object, name: str) -> bool | None:
    if value is None or value == "" or isinstance(value, bool):
        return value if isinstance(value, bool) else None
    text = str(value).strip().casefold()
    if text in ("yes", "true", "1"):
        return True
    if text in ("no", "false", "0"):
        return False
    raise ValueError(f"{name} must be yes or no.")


_PERIOD_EXAMPLE = "Write the dates like 1 Jan 2025 to 31 Dec 2025 (or 2025-01-01/2025-12-31)."
_ISO_RANGE = re.compile(r"\s*(\d{4}-\d{2}-\d{2})\s*/\s*(\d{4}-\d{2}-\d{2})\s*")


def parse_period_answer(value: object) -> object:
    """``"ignore"``, ``"YYYY-MM-DD/YYYY-MM-DD"``, a written range such as ``"1 Jan 2025 to 31 Dec 2025"`` or
    ``"Year ended 31 Dec 2025"``, ``[start, end]`` or a ``(date, date)`` pair. A written range is accepted only when the
    heading parser reads it with exactly one meaning (an explicit start and end); a single date, a bare year, a quarter
    or numeric dates that read two ways are refused."""
    if value == IGNORE:
        return IGNORE
    if isinstance(value, tuple) and len(value) == 2 and all(isinstance(d, date) for d in value):
        return value
    if isinstance(value, str):
        if (m := _ISO_RANGE.fullmatch(value)) is None:
            from gambit.books_import.values import parse_period  # the same reader the column headings use

            read = parse_period(value)
            if read is None or read.kind != "exact":
                raise ValueError("That is not a period with a clear start and end. " + _PERIOD_EXAMPLE)
            return (read.start, read.end)
        parts = [m[1], m[2]]
    elif isinstance(value, (list, tuple)):
        parts = list(value)
    else:
        raise ValueError("A period answer must be 'ignore' or a start and end date.")
    if len(parts) != 2:
        raise ValueError("A period answer must be 'ignore' or a start and end date.")
    try:
        start, end = (date.fromisoformat(str(p).strip()) for p in parts)
    except ValueError:
        raise ValueError("That is not a real date. " + _PERIOD_EXAMPLE) from None
    if end < start:
        raise ValueError("A period cannot end before it starts.")
    return (start, end)

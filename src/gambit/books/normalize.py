"""Turn parsed CSV text into exact, typed financial lines.

Money is parsed from text straight into :class:`decimal.Decimal` and then into integer minor
units; a binary float is never involved. A value that cannot be represented exactly (too many
decimals for the declared units) is an issue, never silently rounded. A blank cell stays BLANK
and is never treated as zero; an explicit ``0`` is kept as EXPLICIT_ZERO.

This module reports problems of a single row and consistency of file-level declarations
(currency, units, accounting basis). Financial meaning (signs, duplicates, comparability) is
checked in :mod:`gambit.books.validate`.
"""

from __future__ import annotations

import decimal
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from gambit.books.contracts import (
    CURRENCY_EXPONENTS,
    MAX_PERIODS,
    PARSER_VERSION,
    SNAPSHOT_SCHEMA_VERSION,
    SUPPORTED_CURRENCIES,
    AccountingBasis,
    FinancialLine,
    FinancialSnapshot,
    Issue,
    LineRole,
    MappingStatus,
    Money,
    Provenance,
    ReportingPeriod,
    SnapshotState,
    ValidationStatus,
    ValueState,
    make_issue,
    period_id_for,
)
from gambit.books.csv_reader import CsvTable
from gambit.books.mapping import (
    classify_period,
    map_category,
    parse_accounting_basis,
    parse_line_role,
    parse_unit_scale,
)

_MAX_AMOUNT_CHARS = 40
_MAX_ABS_MINOR = 10**15

# Exact arithmetic: any operation that would round raises instead of silently losing digits.
_EXACT = decimal.Context(
    prec=60, traps=[decimal.Inexact, decimal.InvalidOperation, decimal.Overflow]
)

_PLAIN = re.compile(r"[0-9]+(?:\.[0-9]+)?|\.[0-9]+")
_GROUPED = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_CURRENCY_SHAPE = re.compile(r"[A-Z]{3}")


class AmountError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def parse_amount(text: str) -> Decimal | None:
    """Parse an amount cell. Blank returns None. Anything ambiguous raises AmountError.

    Accepted: ``1234.50``, ``1,234.50`` (grouping must be exact), ``$1,234.50``,
    ``-1,234.50``, ``(1,234.50)`` and ``($1,234.50)``. Not accepted: exponents, spreadsheet
    formulas, a lone dash, trailing minus, other currency symbols, or mixed ``.``/``,`` styles.
    """
    cell = text.strip()
    if not cell:
        return None
    if len(cell) > _MAX_AMOUNT_CHARS:
        raise AmountError("INVALID_AMOUNT", "The amount is not a recognised number.")
    negative = False
    if cell.startswith("(") and cell.endswith(")"):
        negative, cell = True, cell[1:-1].strip()
    elif cell.startswith("-"):
        negative, cell = True, cell[1:].strip()
    if cell.startswith("$"):
        cell = cell[1:].strip()
    if not (_GROUPED.fullmatch(cell) or _PLAIN.fullmatch(cell)):
        raise AmountError("INVALID_AMOUNT", "The amount is not a recognised number.")
    value = Decimal(cell.replace(",", ""))
    return -value if negative and value != 0 else value


def to_minor(value: Decimal, unit_scale: int, currency: str) -> int:
    """Exact minor units for ``value`` expressed in ``unit_scale`` units, or AmountError."""
    multiplier = 10 ** CURRENCY_EXPONENTS[currency]
    scaled = _EXACT.multiply(_EXACT.multiply(value, Decimal(unit_scale)), Decimal(multiplier))
    try:
        whole = scaled.to_integral_exact(context=_EXACT)
    except decimal.Inexact:
        raise AmountError(
            "EXCESS_PRECISION",
            "The amount has more decimal places than the currency and declared units allow. "
            "It was not rounded.",
        ) from None
    minor = int(whole)
    if abs(minor) > _MAX_ABS_MINOR:
        raise AmountError("INVALID_AMOUNT", "The amount is outside the supported range.")
    return minor


def _parse_date(text: str) -> date | None:
    cell = text.strip()
    if not _DATE.fullmatch(cell):
        return None
    try:
        return date.fromisoformat(cell)
    except ValueError:
        return None


def _clean_label(text: str) -> tuple[str, bool]:
    """Collapse whitespace. Returns (label, ok); ok is False when control characters remain."""
    collapsed = re.sub(r"\s+", " ", text).strip()
    bad = any(unicodedata.category(ch) in ("Cc", "Cf") for ch in collapsed)
    return collapsed, not bad


@dataclass(frozen=True, slots=True)
class Normalized:
    lines: tuple[FinancialLine, ...]
    periods: tuple[ReportingPeriod, ...]
    currency: str | None
    unit_scale: int | None
    issues: tuple[Issue, ...]
    unrecognized_columns: tuple[str, ...]


def normalize(table: CsvTable) -> Normalized:
    issues: list[Issue] = []
    lines: list[FinancialLine] = []
    period_bounds: dict[str, tuple[date, date]] = {}
    period_bases: dict[str, dict[AccountingBasis, str]] = {}
    currencies: dict[str, int] = {}
    unit_scales: dict[int, int] = {}

    for row in table.rows:
        values = row.values
        record = row.record
        source_ref = f"csv:row {record}"
        line_id = f"L{record:05d}"

        start = _parse_date(values["period_start"])
        end = _parse_date(values["period_end"])
        if start is None or end is None:
            issues.append(make_issue(
                "INVALID_DATE",
                "period_start and period_end must be real dates written as YYYY-MM-DD. "
                "The row could not be placed in a reporting period.",
                source_ref=source_ref,
            ))
            continue
        if end < start:
            issues.append(make_issue(
                "INVALID_PERIOD_BOUNDARY",
                "period_end is earlier than period_start. The row could not be placed in a "
                "reporting period.",
                source_ref=source_ref,
            ))
            continue
        period_id = period_id_for(start, end)
        period_bounds[period_id] = (start, end)

        blocked = False

        def flag(code: str, text: str) -> None:
            nonlocal blocked
            blocked = True
            issues.append(make_issue(
                code, text, period_id=period_id, source_ref=source_ref, line_id=line_id
            ))

        account, account_ok = _clean_label(values["account"])
        category_label, category_ok = _clean_label(values["category"])
        subcategory_text, subcategory_ok = _clean_label(values.get("subcategory", ""))
        source_id_text, source_id_ok = _clean_label(values.get("source_id", ""))
        if not account:
            flag("MISSING_REQUIRED_VALUE", "The account name is empty.")
        if not category_label:
            flag("MISSING_REQUIRED_VALUE", "The category is empty.")
        if not (account_ok and category_ok and subcategory_ok and source_id_ok):
            flag("INVALID_CHARACTERS", "A text field contains control or invisible characters.")

        currency = values["currency"].strip().upper()
        currency_ok = False
        if not currency:
            flag("MISSING_CURRENCY", "The currency is empty. Each row must declare one.")
        else:
            if _CURRENCY_SHAPE.fullmatch(currency):
                currencies.setdefault(currency, record)
            if currency in SUPPORTED_CURRENCIES:
                currency_ok = True
            else:
                shown = currency if _CURRENCY_SHAPE.fullmatch(currency) else "an unrecognised value"
                flag(
                    "UNSUPPORTED_CURRENCY",
                    f"Currency {shown} is not supported. Only USD is supported and Solwise "
                    "does not convert currencies.",
                )

        unit_scale = parse_unit_scale(values["unit_scale"])
        if unit_scale is None:
            flag(
                "UNKNOWN_UNIT_SCALE",
                "unit_scale is blank or not recognised. Declare 1 (units), 1000 (thousands) "
                "or 1000000 (millions). Units are never guessed from the size of the numbers.",
            )
        else:
            unit_scales.setdefault(unit_scale, record)

        role = parse_line_role(values.get("line_role", ""))
        if role is None:
            flag("INVALID_LINE_ROLE", "line_role must be detail, stated_subtotal or stated_total.")
            role = LineRole.DETAIL

        basis = parse_accounting_basis(values.get("accounting_basis", ""))
        if basis is None:
            flag("INVALID_ACCOUNTING_BASIS", "accounting_basis must be cash, accrual or unknown.")
            basis = AccountingBasis.UNKNOWN
        elif basis is not AccountingBasis.UNKNOWN:
            period_bases.setdefault(period_id, {}).setdefault(basis, record)

        mapping = map_category(category_label) if category_label else None
        mapping_status = mapping.status if mapping else MappingStatus.UNMAPPED
        suggestions: tuple[str, ...] = ()
        if mapping and mapping.status is MappingStatus.SUGGESTED:
            suggestions = mapping.suggestions
            flag(
                "AMBIGUOUS_CATEGORY",
                "The category could belong to more than one category: "
                + ", ".join(suggestions)
                + ". A person must choose; nothing was assumed.",
            )
        elif mapping and mapping.status is MappingStatus.UNMAPPED:
            flag(
                "UNMAPPED_CATEGORY",
                "The category is not one Solwise recognises. It was not placed in any category.",
            )

        amount: Money | None = None
        value_state = ValueState.UNPARSEABLE
        try:
            parsed = parse_amount(values["amount"])
        except AmountError as exc:
            flag(exc.code, exc.message)
        else:
            if parsed is None:
                value_state = ValueState.BLANK
            elif unit_scale is not None and currency_ok:
                try:
                    minor = to_minor(parsed, unit_scale, currency)
                except AmountError as exc:
                    flag(exc.code, exc.message)
                else:
                    amount = Money(minor, currency)
                    value_state = ValueState.EXPLICIT_ZERO if minor == 0 else ValueState.PRESENT

        lines.append(FinancialLine(
            line_id=line_id,
            period_id=period_id,
            account_label=account,
            category=mapping.category if mapping else None,
            subcategory=subcategory_text or None,
            original_category_label=category_label,
            amount=amount,
            # Only a three-letter code is ever carried forward, never arbitrary cell text.
            currency=currency if _CURRENCY_SHAPE.fullmatch(currency) else "",
            source_ref=source_ref,
            line_role=role,
            validation_status=ValidationStatus.BLOCKED if blocked else ValidationStatus.VALID,
            mapping_status=mapping_status,
            value_state=value_state,
            suggested_categories=suggestions,
            source_id=source_id_text or None,
        ))

    # ----- declarations that must agree across the whole file
    if len(currencies) > 1:
        issues.append(make_issue(
            "MIXED_CURRENCY",
            "More than one currency appears in the file ("
            + ", ".join(sorted(currencies))
            + "). Solwise does not convert currencies.",
        ))
    if len(unit_scales) > 1:
        issues.append(make_issue(
            "MIXED_UNIT_SCALE",
            "The file declares more than one unit scale. A statement must use one.",
        ))

    periods: list[ReportingPeriod] = []
    for period_id, (start, end) in sorted(period_bounds.items(), key=lambda kv: kv[1]):
        bases = period_bases.get(period_id, {})
        if len(bases) > 1:
            issues.append(make_issue(
                "CONFLICTING_ACCOUNTING_BASIS",
                "Rows for the same reporting period declare different accounting bases.",
                period_id=period_id,
            ))
        basis = next(iter(bases)) if len(bases) == 1 else AccountingBasis.UNKNOWN
        periods.append(ReportingPeriod(period_id, start, end, classify_period(start, end), basis))
    if len(periods) > MAX_PERIODS:
        issues.append(make_issue(
            "TOO_MANY_PERIODS", f"The file has more than {MAX_PERIODS} reporting periods."
        ))
    if table.unrecognized_headers:
        issues.append(make_issue(
            "UNRECOGNIZED_COLUMN",
            "Ignored column(s) Solwise does not use: " + ", ".join(table.unrecognized_headers) + ".",
        ))

    supported = [code for code in currencies if code in SUPPORTED_CURRENCIES]
    return Normalized(
        lines=tuple(lines),
        periods=tuple(periods),
        currency=supported[0] if len(currencies) == 1 and supported else None,
        unit_scale=next(iter(unit_scales)) if len(unit_scales) == 1 else None,
        issues=tuple(issues),
        unrecognized_columns=table.unrecognized_headers,
    )


def build_snapshot(
    normalized: Normalized,
    *,
    source_sha256: str,
    record_count: int,
    validation_state: SnapshotState = SnapshotState.BLOCKED,
    lines: tuple[FinancialLine, ...] | None = None,
) -> FinancialSnapshot:
    """Assemble a snapshot with a deterministic identity derived from its normalised content."""
    content = {
        "schema": SNAPSHOT_SCHEMA_VERSION,
        "currency": normalized.currency,
        "unit_scale": normalized.unit_scale,
        "periods": [
            [p.period_id, str(p.period_type), str(p.accounting_basis)] for p in normalized.periods
        ],
        "lines": [
            [
                line.line_id,
                line.period_id,
                line.account_label,
                str(line.category) if line.category else None,
                line.subcategory,
                line.original_category_label,
                line.amount.minor if line.amount else None,
                line.currency,
                str(line.line_role),
                str(line.value_state),
                line.source_id,
            ]
            for line in normalized.lines
        ],
    }
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    content_hash = hashlib.sha256(canonical.encode("ascii")).hexdigest()
    return FinancialSnapshot(
        snapshot_id=f"snap_{content_hash[:16]}",
        periods=normalized.periods,
        lines=normalized.lines if lines is None else lines,
        currency=normalized.currency,
        unit_scale=normalized.unit_scale,
        validation_state=validation_state,
        provenance=Provenance(
            source_kind="csv",
            source_sha256=source_sha256,
            record_count=record_count,
            parser_version=PARSER_VERSION,
            unrecognized_columns=normalized.unrecognized_columns,
        ),
        content_hash=content_hash,
    )

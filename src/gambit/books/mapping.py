"""Deterministic category and metadata mapping. No AI and no fuzzy matching.

A category label maps only when, after light normalisation, it is an exact known alias. A label
that could legitimately belong to more than one category (for example "Payroll", which may be a
cost of goods sold or an operating expense) is reported as SUGGESTED with the candidates, and a
person must choose. A label Gambit does not know is UNMAPPED. Nothing is silently placed in a
supported category.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

from gambit.books.contracts import (
    UNIT_SCALES,
    AccountingBasis,
    Category,
    LineRole,
    MappingStatus,
    PeriodType,
    StatedMeasure,
)


def normalize_label(label: str) -> str:
    """Casefold, treat '&' as 'and', and reduce punctuation and spacing to single spaces."""
    text = label.casefold().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _aliases(target: Category | StatedMeasure, *labels: str) -> dict[str, Category | StatedMeasure]:
    return {normalize_label(label): target for label in labels}


_KNOWN: dict[str, Category | StatedMeasure] = {}
for _mapping in (
    _aliases(Category.REVENUE, "revenue", "revenues", "sales", "gross revenue", "gross sales",
             "service revenue", "product revenue"),
    _aliases(Category.REVENUE_ADJUSTMENT, "revenue adjustment", "revenue adjustments",
             "contra revenue", "contra-revenue", "refunds", "refunds and returns",
             "returns and allowances", "sales returns and allowances", "discounts",
             "sales discounts", "refunds and discounts"),
    _aliases(Category.COGS, "cogs", "cost of goods sold", "cost of sales", "cost of revenue",
             "cost of services"),
    _aliases(Category.OPEX, "opex", "operating expense", "operating expenses",
             "selling general and administrative", "sg&a", "general and administrative"),
    _aliases(Category.OTHER_INCOME, "other income", "non-operating income", "interest income"),
    _aliases(Category.OTHER_EXPENSE, "other expense", "other expenses", "non-operating expense",
             "non-operating expenses", "interest expense"),
    _aliases(Category.TAX, "tax", "taxes", "income tax", "income taxes", "tax expense",
             "provision for income taxes"),
    _aliases(StatedMeasure.NET_REVENUE, "net revenue", "net sales"),
    _aliases(StatedMeasure.GROSS_PROFIT, "gross profit"),
    _aliases(StatedMeasure.OPERATING_PROFIT, "operating profit", "operating income",
             "income from operations"),
    _aliases(StatedMeasure.NET_PROFIT, "net profit", "net income", "net earnings",
             "profit after tax"),
):
    _KNOWN.update(_mapping)

# Labels that fit several categories. Each lists the candidates a person could choose from.
_AMBIGUOUS: dict[str, tuple[Category, ...]] = {
    normalize_label(label): candidates
    for label, candidates in {
        "payroll": (Category.OPEX, Category.COGS),
        "salaries": (Category.OPEX, Category.COGS),
        "wages": (Category.OPEX, Category.COGS),
        "expenses": (Category.OPEX, Category.COGS, Category.OTHER_EXPENSE),
        "costs": (Category.COGS, Category.OPEX),
        "other": (Category.OTHER_INCOME, Category.OTHER_EXPENSE),
        "income": (Category.REVENUE, Category.OTHER_INCOME),
        "interest": (Category.OTHER_INCOME, Category.OTHER_EXPENSE),
        "miscellaneous": (Category.OTHER_INCOME, Category.OTHER_EXPENSE),
        "misc": (Category.OTHER_INCOME, Category.OTHER_EXPENSE),
    }.items()
}


@dataclass(frozen=True, slots=True)
class CategoryMapping:
    category: Category | StatedMeasure | None
    status: MappingStatus
    suggestions: tuple[str, ...] = ()


def map_category(label: str) -> CategoryMapping:
    key = normalize_label(label)
    known = _KNOWN.get(key)
    if known is not None:
        return CategoryMapping(known, MappingStatus.MAPPED)
    candidates = _AMBIGUOUS.get(key)
    if candidates is not None:
        return CategoryMapping(None, MappingStatus.SUGGESTED, tuple(str(c) for c in candidates))
    return CategoryMapping(None, MappingStatus.UNMAPPED)


def parse_line_role(text: str) -> LineRole | None:
    """Blank means a detail line. An unrecognised role returns None (an issue)."""
    key = re.sub(r"[^a-z]+", "_", text.strip().casefold()).strip("_")
    if not key:
        return LineRole.DETAIL
    try:
        return LineRole(key)
    except ValueError:
        return None


def parse_accounting_basis(text: str) -> AccountingBasis | None:
    """Blank means unknown (disclosed, not inferred). An unrecognised value returns None."""
    key = text.strip().casefold()
    if not key:
        return AccountingBasis.UNKNOWN
    try:
        return AccountingBasis(key)
    except ValueError:
        return None


_UNIT_WORDS = {
    "1": 1,
    "unit": 1,
    "units": 1,
    "ones": 1,
    "dollars": 1,
    "dollar": 1,
    "pounds": 1,
    "euros": 1,
    "exact": 1,
    "whole": 1,
    "wholeunits": 1,
    "wholedollars": 1,
    "actual": 1,
    "000s": 1_000,
    "$000s": 1_000,
    "$000": 1_000,
    "thousandsofdollars": 1_000,
    "millionsofdollars": 1_000_000,
    "1000": 1_000,
    "thousand": 1_000,
    "thousands": 1_000,
    "1000000": 1_000_000,
    "million": 1_000_000,
    "millions": 1_000_000,
}


def parse_unit_scale(text: str) -> int | None:
    """The declared units of the amounts. Blank or unrecognised returns None (never guessed)."""
    scale = _UNIT_WORDS.get(text.strip().casefold().replace(",", "").replace(" ", ""))
    return scale if scale in UNIT_SCALES else None


def classify_period(start: date, end: date) -> PeriodType:
    """Calendar-month aligned spans of 1, 3 or 12 months are month, quarter or year."""
    aligned = start.day == 1 and end.day == calendar.monthrange(end.year, end.month)[1]
    if not aligned:
        return PeriodType.OTHER
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    return {1: PeriodType.MONTH, 3: PeriodType.QUARTER, 12: PeriodType.YEAR}.get(
        months, PeriodType.OTHER
    )

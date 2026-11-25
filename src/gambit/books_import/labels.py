"""Deterministic recognition of row labels, section headings and column headings.

Category labels go through the engine's own ``gambit.books.mapping.map_category`` first, so a
label means the same thing here as it does to the engine. On top of that this module knows:

* section headings in accounting exports ("Income", "Cost of Goods Sold", "Expenses", ...);
* "Total ..." rows and their scope;
* a few stated results the engine knows under other names ("Net Operating Income");
* results the engine does not calculate ("EBITDA"), which are left out and disclosed.

No fuzzy matching and no AI. A label that is not exactly known is "unknown"; a label the engine
calls ambiguous stays ambiguous unless its section decides it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from gambit.books.contracts import Category, MappingStatus, StatedMeasure
from gambit.books.mapping import map_category, normalize_label

_ACCOUNT_CODE = re.compile(r"^\s*(\d[\d.\-]*)(?:\s*[\u00b7:|]\s*|\s+-\s+|\s+)(?=\S)")
_PURE_CODE = re.compile(r"\d[\d.\-]*")
_PARENS = re.compile(r"\([^)]*\)")


def clean_text(text: str) -> tuple[str, bool]:
    """Collapse whitespace. Returns (text, ok); ok is False when control characters remain."""
    collapsed = re.sub(r"\s+", " ", text).strip()
    ok = not any(unicodedata.category(ch) in ("Cc", "Cf") for ch in collapsed)
    return collapsed, ok


def split_code(label: str) -> tuple[str | None, str]:
    """'4000 Sales' -> ('4000', 'Sales'); '6010 · Wages' -> ('6010', 'Wages')."""
    m = _ACCOUNT_CODE.match(label)
    if m and label[m.end():].strip():
        return m[1], label[m.end():].strip()
    return None, label.strip()


def is_account_code(text: str) -> bool:
    return bool(_PURE_CODE.fullmatch(text.strip()))


def label_key(label: str) -> str:
    """The key used for owner answers and for matching totals to their sections."""
    return normalize_label(split_code(label)[1])


# --------------------------------------------------------------------------- vocabularies


def _keys(*labels: str) -> frozenset[str]:
    return frozenset(normalize_label(label) for label in labels)


SECTION_HEADINGS: dict[Category, frozenset[str]] = {
    Category.REVENUE: _keys("income", "revenue", "revenues", "sales", "sales revenue", "trading income",
                            "operating revenue", "operating revenues", "turnover"),
    Category.COGS: _keys("cost of goods sold", "cost of sales", "cogs", "cost of revenue", "cost of services",
                         "less cost of sales", "less cost of goods sold", "direct costs"),
    Category.OPEX: _keys("expenses", "expense", "operating expenses", "operating expense",
                         "less operating expenses", "overheads", "operating costs",
                         "selling general and administrative expenses", "general and administrative expenses"),
    Category.OTHER_INCOME: _keys("other income", "non-operating income", "other revenue", "other revenues"),
    Category.OTHER_EXPENSE: _keys("other expenses", "other expense", "non-operating expenses",
                                  "non-operating expense"),
    Category.TAX: _keys("taxes", "tax", "income taxes", "income tax", "income tax expense",
                        "provision for income taxes"),
}
CONTAINER_HEADINGS = _keys("ordinary income/expense", "other income/expense", "profit and loss", "profit & loss",
                           "income statement", "statement of operations", "statement of profit or loss",
                           "trading account",
                           # 2026-10-19 (owner's HarborPine P&L): a heading that only names the results below it ("OPERATING
                           # RESULT" over operating profit, interest, profit before tax, tax and net profit) groups them;
                           # each line is still read by its own name, and an unknown one is still asked about.
                           "operating result", "operating results", "result", "results", "net result", "results summary",
                           "summary", "profit summary", "bottom line", "profit and loss summary")

_EXTRA_CATEGORIES: dict[str, Category | StatedMeasure] = {
    **dict.fromkeys(_keys("sales revenue", "turnover", "revenue from sales", "sales income", "gross product sales", "product sales",
                          "product revenue", "service sales"), Category.REVENUE),
    **dict.fromkeys(_keys("returns", "sales returns", "sales refunds", "returns and discounts", "sales returns and discounts",
                          "returns and credits", "credits", "credit notes", "returns and refunds",
                          "discounts and returns", "discounts & promotions", "discounts and promotions",
                          "promotions and discounts", "allowances", "sales allowances", "returns and refunds"),
                    Category.REVENUE_ADJUSTMENT),  # everyday names for returns (owner's statements, 2026-10-12)
    **dict.fromkeys(_keys("operating costs", "overheads", "overhead expenses"), Category.OPEX),
    **dict.fromkeys(_keys("income tax expense", "taxes on income", "corporation tax"), Category.TAX),
    **dict.fromkeys(_keys("net operating income", "net ordinary income", "operating earnings"),
                    StatedMeasure.OPERATING_PROFIT),
    **dict.fromkeys(_keys("profit for the year", "profit for the period", "net profit after tax"),
                    StatedMeasure.NET_PROFIT),
}
# Everyday overhead names that are operating expenses in a small business (owner's monthly table, 2026-10-12). A soft
# signal: used when no section heading says otherwise; a heading such as "Other Expenses" wins. Payroll and wages are
# left out on purpose (some businesses count them as cost of goods sold).
SOFT_OPEX = _keys("rent", "rent and occupancy", "occupancy", "rent and utilities", "utilities", "insurance",
                          "marketing", "advertising", "marketing and advertising", "advertising and marketing",
                          "software", "software and subscriptions", "subscriptions", "office supplies", "office and supplies",
                          "office expenses", "supplies", "professional services", "professional fees",
                          "legal and professional", "legal and professional fees", "accounting fees", "bank fees",
                          "bank charges", "payment processing fees", "payment processing", "processing fees", "merchant fees", "merchant processing fees",
                          "credit card fees", "credit card processing fees", "transaction fees", "stripe fees", "paypal fees", "telephone", "phone and internet", "internet", "repairs and maintenance",
                          "travel", "meals and entertainment", "depreciation", "other operating expenses",
                          "other operating expense", "dues and subscriptions", "licenses and permits",
                  "rent and rates", "rates", "software saas", "vehicle", "vehicles", "vehicle expenses", "motor expenses")

# Results the engine does not calculate. They are read, checked by nobody, and left out.
UNSUPPORTED_MEASURES = _keys(
    "ebitda", "ebit", "earnings before interest and taxes", "profit before tax", "profit before taxes",
    "income before taxes", "income before income taxes", "income before tax", "pre-tax income",
    "pretax income", "earnings before tax", "earnings before taxes", "net income before taxes",
    "profit before income tax", "profit before income taxes", "income before income tax", "earnings before income tax",
    "earnings before income taxes", "net income before income taxes",
    "net other income", "net other income/expense", "net other income (expense)", "total other income/expense",
    "operational indicators", "operational metrics", "operating metrics", "orders exported", "order count",
    "orders", "units sold", "customer count", "average order value", "aov",
)
# A heading over counts rather than money ("Key metrics"): the unknown rows under it are left out, not asked about.
METRICS_HEADINGS = _keys("key metrics", "metrics", "kpis", "kpi", "key performance indicators", "operating statistics",
                         "statistics", "non-financial metrics", "nonfinancial metrics", "non financial metrics")
PERCENT_MEASURES = _keys("gross margin", "gross margin percentage", "operating margin",
                         "operating margin percentage", "net margin", "net profit margin")
TOTAL_HEADERS = _keys("total", "amount", "amounts", "balance", "value", "net", "total amount", "ytd total", "ytd",
                      "year to date", "full year", "fy total")  # a YTD column beside month columns totals them
IGNORED_HEADER_WORDS = ("budget", "variance", "change", "forecast", "target", "plan", "difference", "percent",
                        "pct", "of income", "of revenue", "of sales", "of total")

_TOTAL_PATTERNS = (
    re.compile(r"total(?: for| of)? (.+)"),
    re.compile(r"(.+) total"),
)


def _section_of(key: str) -> Category | None:
    return next((category for category, names in SECTION_HEADINGS.items() if key in names), None)


def _joins_sections(key: str) -> bool:
    """'Other income and expenses', 'Other income (expense)', 'Income and expenses': a heading naming two sections, so
    it groups them and its lines are read by their own names (five owner test files, 2026-10-19). The second name may
    share the first one's leading words ('other income and expenses' = other income + other expenses)."""
    parts = key.split(" and ", 1) if " and " in key else key.rsplit(" ", 1) if key.endswith(" expense") else []
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return False
    first, second = parts
    if _section_of(first) is None:
        return False
    lead = first.split()[:-1]
    candidates = [second] + [" ".join(lead[:n] + [second]) for n in range(1, len(lead) + 1)]
    return any(_section_of(c) is not None and _section_of(c) != _section_of(first) for c in candidates)


def section_heading(label: str) -> Category | str | None:
    """A section heading's category, 'container' for a heading that groups sections, or None."""
    key = label_key(label)
    for keys in (key, normalize_label(_PARENS.sub(" ", split_code(label)[1]))):
        if keys in CONTAINER_HEADINGS or _joins_sections(keys):
            return "container"
        if (category := _section_of(keys)) is not None:
            return category
    return None


@dataclass(frozen=True, slots=True)
class LabelInfo:
    """kind: category, measure, ambiguous, unknown, unsupported, total or percent."""

    kind: str
    target: Category | StatedMeasure | None = None
    candidates: tuple[str, ...] = ()
    inner_key: str | None = None  # for totals: the key of what is totalled ("" for a bare "Total")
    inner_target: Category | StatedMeasure | None = None
    soft: bool = False  # an everyday-name guess that a section heading in the file overrides


# Contra-revenue and income-tax accounts named in the owner's own words ("Promotional discounts", "Product refunds",
# "Entity income tax expense"; Harbor & Pine, 2026-10-19). Read by their words, never by their sign: a word that names
# the reduction, and none that makes it a cost, a balance or income instead ("Return shipping costs", "Purchase
# discounts", "Discount income received"). Only for labels that are otherwise unknown; a section heading that disagrees
# still turns it into a question.
_CONTRA_WORDS = frozenset({"discount", "discounts", "refund", "refunds", "return", "returns", "allowance", "allowances",
                           "rebate", "rebates", "chargeback", "chargebacks", "markdown", "markdowns", "comps", "credit",
                           "credits"})
_NOT_CONTRA_WORDS = frozenset({"cost", "costs", "fee", "fees", "expense", "expenses", "shipping", "freight", "postage",
                               "processing", "purchase", "purchases", "supplier", "suppliers", "vendor", "vendors",
                               "income", "received", "earned", "interest", "tax", "taxes", "payable", "receivable",
                               "materials", "reserve", "liability", "card", "cards", "line", "facility", "loan"})
_INCOME_TAX = re.compile(r"\b(?:income tax(?:es)?|corporation tax|corporate tax(?:es)?)\b")
_NOT_TAX_EXPENSE_WORDS = frozenset({"payable", "receivable", "liability", "liabilities", "collected", "asset", "assets",
                                    "sales"})


def _by_words(key: str) -> LabelInfo | None:
    words = set(key.split())
    if _INCOME_TAX.search(key) and not words & _NOT_TAX_EXPENSE_WORDS:
        return LabelInfo("category", Category.TAX)
    if words & _CONTRA_WORDS and not words & _NOT_CONTRA_WORDS:
        return LabelInfo("category", Category.REVENUE_ADJUSTMENT)
    return None


def _lookup(name: str) -> LabelInfo:
    key = normalize_label(name)
    if key in UNSUPPORTED_MEASURES:
        return LabelInfo("unsupported")
    if key in _EXTRA_CATEGORIES:
        target = _EXTRA_CATEGORIES[key]
        return LabelInfo("measure" if isinstance(target, StatedMeasure) else "category", target)
    mapping = map_category(name)
    if mapping.status is not MappingStatus.MAPPED and key in SOFT_OPEX:
        return LabelInfo("category", Category.OPEX, soft=True)
    if mapping.status is MappingStatus.MAPPED:
        target = mapping.category
        return LabelInfo("measure" if isinstance(target, StatedMeasure) else "category", target)
    if mapping.status is MappingStatus.SUGGESTED:
        return LabelInfo("ambiguous", candidates=mapping.suggestions)
    return _by_words(key) or LabelInfo("unknown")


def classify_label(label: str) -> LabelInfo:
    name = split_code(label)[1]
    if "%" in name:
        return LabelInfo("percent")
    key = normalize_label(name)
    if key in PERCENT_MEASURES:
        return LabelInfo("percent")
    if key == "total":
        return LabelInfo("total", inner_key="")
    for pattern in _TOTAL_PATTERNS:
        if m := pattern.fullmatch(key):
            inner = m[1].strip()
            if inner in UNSUPPORTED_MEASURES:
                return LabelInfo("unsupported")
            section = section_heading(inner)
            inner_target = section if isinstance(section, Category) else None
            if inner_target is None and section != "container":
                info = _lookup(inner)
                inner_target = info.target if info.kind in ("category", "measure") else None
            if section == "container":
                return LabelInfo("unsupported")
            return LabelInfo("total", inner_key=inner, inner_target=inner_target)
    info = _lookup(name)
    if info.kind == "unknown":
        stripped = _PARENS.sub(" ", name)
        if stripped.strip() and stripped != name:
            info = _lookup(stripped)
    if info.kind == "unknown":
        info = _prefixed(name) or info
    return info


# "Cost of Goods Sold - Products", "Expenses: Rent", "Cost of Sales / Freight": a sub-account written after the name of
# its category (owner's statement, 2026-10-12). Only a known section heading before the separator decides it; anything
# else ("Smith - Johnson Ltd") stays unknown and is asked about.
_PREFIX_SPLIT = re.compile(r"\s+[-–—/]\s+|\s*:\s*")


def _prefixed(name: str) -> LabelInfo | None:
    parts = _PREFIX_SPLIT.split(name, maxsplit=1)
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        return None
    heading = section_heading(parts[0])
    if not isinstance(heading, Category):
        return None
    if heading is Category.REVENUE:  # "Sales - Returns" is an adjustment, not a sale
        for inner in (_lookup(parts[1]), _lookup(f"{parts[0]} {parts[1]}")):
            if inner.kind == "category" and inner.target is Category.REVENUE_ADJUSTMENT:
                return inner
    return LabelInfo("category", heading)


# --------------------------------------------------------------------------- long-format headers

LONG_HEADER_ALIASES: dict[str, frozenset[str]] = {
    "period_start": _keys("period_start", "period start", "start", "start date", "from", "from date", "begin",
                          "begin date", "period from", "period begin", "period start date"),
    "period_end": _keys("period_end", "period end", "end", "end date", "to", "to date", "through",
                        "period to", "period end date"),
    "period": _keys("period", "month", "year", "quarter", "fiscal period", "reporting period", "period label"),
    "account": _keys("account", "account name", "line item", "item", "description", "name", "label",
                     "gl account", "ledger account", "line"),
    "category": _keys("category", "type", "account type", "class", "classification", "group",
                      "statement category", "financial category"),
    "subcategory": _keys("subcategory", "sub category", "subgroup", "sub group", "detail type"),
    "amount": _keys("amount", "value", "balance", "net amount"),
    "currency": _keys("currency", "ccy", "currency code"),
    "unit_scale": _keys("unit_scale", "unit scale", "units", "unit", "scale"),
    "line_role": _keys("line_role", "line role", "role", "line type", "row type"),
    "accounting_basis": _keys("accounting_basis", "accounting basis", "basis"),
    "source_id": _keys("source_id", "source id", "line id", "entry id"),
    "account_code": _keys("account code", "account number", "account no", "acct", "acct no", "code",
                          "gl code", "account id"),
}
PERIOD_HEADER_KEYS = _keys("period", "periods", "month", "year", "quarter", "date", "fiscal period",
                           "reporting period")


def long_header_field(header: str) -> str | None:
    """The canonical field a long-format heading stands for, ignoring '(USD)'-style hints."""
    base = normalize_label(_PARENS.sub(" ", header))
    for name, aliases in LONG_HEADER_ALIASES.items():
        if base in aliases:
            return name
    return None


# "6-month total", "12 months total", "Total (12 months)", "Total for 3 months": a column that totals the months beside
# it (2026-10-18). It is checked against them like any total column and never becomes a period of its own.
_MONTHS_TOTAL = re.compile(
    r"(?:\d{1,2} ?(?:m|mo|mos|months?) total|total(?: for| of)? \d{1,2} ?(?:m|mo|mos|months?)|total (?:fy ?)?\d{4}"
    r"|(?:fy ?)?\d{4} total)")  # "12M Total" (Harbor & Pine, 2026-10-19)


def header_kind(header: str) -> str:
    """For an accounts-by-period header cell: total, ignored or other."""
    key = normalize_label(_PARENS.sub(" ", header))
    if "%" in header:
        return "ignored"
    if key in TOTAL_HEADERS or _MONTHS_TOTAL.fullmatch(normalize_label(header).replace("-", " ")):
        return "total"
    if any(re.search(rf"\b{re.escape(word)}\b", key) for word in IGNORED_HEADER_WORDS):
        return "ignored"
    return "other"

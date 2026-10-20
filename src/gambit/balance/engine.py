"""Exact checks and metrics for each as-at date. Decimal and Fraction only; no floats, no I/O.

Rules: a blank is unknown (never zero) and makes its section incomplete; a dash is excluded;
printed totals are checked against the lines and never used in place of them; an unknown is never
solved from the balance equation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal
from fractions import Fraction

from .model import SECTION_LABELS, SECTIONS, Change, DateResult, Issue, Line, Metric, Statement

_SIX_PLACES = Decimal("0.000001")
_CONTEXT = Context(prec=80)

_STATED_SECTION = {
    "total_current_assets": "current_asset",
    "total_non_current_assets": "non_current_asset",
    "total_current_liabilities": "current_liability",
    "total_non_current_liabilities": "non_current_liability",
    "total_equity": "equity",
}
_STATED_COMBINED = {
    "total_assets": ("current_asset", "non_current_asset"),
    "total_liabilities": ("current_liability", "non_current_liability"),
    "total_liabilities_and_equity": ("current_liability", "non_current_liability", "equity"),
}
_CASH_WORDS = ("bank", "cash", "checking", "clearing")
_DEBT_WORDS = ("loan", "borrowing", "debt", "mortgage", "notes payable", "lease liab")
_INVENTORY_WORDS = ("inventory", "stock")
_CORE_METRICS = ("total_assets", "total_liabilities", "equity", "working_capital", "current_ratio")
_METRIC_NAMES = (
    "current_assets", "non_current_assets", "current_liabilities", "non_current_liabilities", "total_assets",
    "total_liabilities", "equity", "working_capital", "current_ratio", "quick_ratio", "cash_position",
    "restricted_cash", "debt_to_equity", "equity_ratio",
)


@dataclass(frozen=True, slots=True)
class Evaluation:
    dates: tuple[DateResult, ...]
    issues: tuple[Issue, ...]


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", text.casefold()).strip()


def _text(amount: Decimal) -> str:
    return format(amount.normalize(), "f") if amount != amount.to_integral() else format(amount.to_integral(), "f")


def _missing(reason: str) -> Metric:
    return Metric("missing", reason=reason)


def _ok(value: Decimal, rows: tuple[int, ...] = ()) -> Metric:
    return Metric("ok", value, evidence=rows)


def _ratio(numerator: Decimal | None, denominator: Decimal | None, what: str, rows: tuple[int, ...],
           missing_reason: str) -> Metric:
    if numerator is None or denominator is None:
        return _missing(missing_reason)
    if denominator <= 0:
        return Metric("invalid", reason=f"{what} needs a positive amount to divide by, and it is {_text(denominator)}.", evidence=rows)
    fraction = Fraction(numerator) / Fraction(denominator)
    value = _CONTEXT.divide(Decimal(fraction.numerator), Decimal(fraction.denominator))
    value = value.quantize(_SIX_PLACES, rounding=ROUND_HALF_EVEN)
    return Metric("ok", value, f"{_text(numerator)}/{_text(denominator)}", evidence=rows)


def _counted(line: Line, k: int):
    """('number', amount) counts; ('na', None) is excluded; ('unknown', None) makes a section incomplete."""
    value = line.values[k]
    if value.kind == "number":
        return "number", value.amount
    if value.kind == "not_applicable":
        return "na", None
    return "unknown", None  # blank or invalid


def evaluate(statement: Statement) -> Evaluation:
    issues: list[Issue] = []
    results: list[DateResult] = []
    details = [item for item in statement.lines if item.role == "detail"]
    totals = [item for item in statement.lines if item.role == "total"]

    for k, iso in enumerate(statement.dates):
        sums: dict[str, Decimal | None] = {}
        reasons: dict[str, str] = {}
        section_rows: dict[str, tuple[int, ...]] = {}
        invalid_here = False
        for section in SECTIONS:
            members = [item for item in details if item.section == section]
            section_rows[section] = tuple(item.row for item in members)
            total_amount = Decimal(0)
            problem: str | None = None
            for item in members:
                kind, amount = _counted(item, k)
                if kind == "number":
                    total_amount += amount
                elif kind == "unknown":
                    if item.values[k].kind == "invalid":
                        invalid_here = True
                        problem = problem or f'"{item.label}" (row {item.row}) has an amount that could not be read.'
                    else:
                        message = f'"{item.label}" (row {item.row}) has no amount for {iso}.'
                        issues.append(Issue("MISSING_VALUE", "warning", message + " Please supply it; a blank is not treated as zero.", item.row, iso))
                        problem = problem or message
            if problem:
                sums[section], reasons[section] = None, f"{SECTION_LABELS[section].capitalize()} is incomplete: {problem}"
            elif members:
                sums[section] = total_amount
            else:
                stated = next((t for t in totals if _STATED_SECTION.get(t.total_key or "") == section and t.values[k].kind == "number"), None)
                if stated is not None:
                    sums[section] = stated.values[k].amount
                    section_rows[section] = (stated.row,)
                    issues.append(Issue("SECTION_FROM_PRINTED_TOTAL", "info", f"{SECTION_LABELS[section].capitalize()} comes from its printed total (row {stated.row}); no lines were listed.", stated.row, iso))
                elif section != "equity" and section.rsplit("_", 1)[1] in statement.listed_without_split:
                    sums[section] = Decimal(0)   # the file lists this side without a split: every line of it is in the other part
                else:
                    sums[section] = None
                    reasons[section] = (f"No lines are listed for {SECTION_LABELS[section]}. If there are none, add a line with 0.00.")

        blocked = invalid_here
        # ---- printed totals are checked, never trusted ----
        def combined(names: tuple[str, ...]) -> Decimal | None:
            parts = [sums[n] for n in names]
            return None if any(p is None for p in parts) else sum(parts, Decimal(0))

        for item in totals:
            stated = item.values[k]
            if stated.kind != "number":
                continue
            key = item.total_key or ""
            if key in _STATED_SECTION:
                section = _STATED_SECTION[key]
                has_lines = bool(section_rows[section]) and section_rows[section] != (item.row,)
                computed = sums[section] if has_lines else None
                scope_text = SECTION_LABELS[section]
                rows_involved = section_rows[section]
            elif key in _STATED_COMBINED:
                computed = combined(_STATED_COMBINED[key])
                scope_text = key.replace("_", " ")
                rows_involved = tuple(r for n in _STATED_COMBINED[key] for r in section_rows[n])
            elif item.scope_rows is not None:
                group_lines = [d for d in details if d.row in item.scope_rows]
                states = [_counted(d, k) for d in group_lines]
                computed = None if any(s[0] == "unknown" for s in states) else sum((s[1] for s in states if s[0] == "number"), Decimal(0))
                scope_text = item.label
                rows_involved = item.scope_rows
            else:
                continue
            if computed is not None and computed != stated.amount and statement.rounding_unit is not None \
                    and abs(computed - stated.amount) <= statement.rounding_unit:
                issues.append(Issue("TOTAL_WITHIN_ROUNDING", "info", f'The printed total "{item.label}" (row {item.row}) is {_text(stated.amount)} '
                                    f'and its lines add up to {_text(computed)} for {iso}: within one printed unit, the rounding this file '
                                    'declares. The lines are used; nothing was changed.', item.row, iso))
            elif computed is None:
                issues.append(Issue("TOTAL_NOT_VERIFIABLE", "warning", f'The printed total "{item.label}" (row {item.row}) cannot be verified for {iso} because some of its lines are missing; it is treated as unverified and is not used.', item.row, iso))
            elif computed != stated.amount:
                blocked = True
                issues.append(Issue("TOTAL_MISMATCH", "blocking", f'The printed total "{item.label}" (row {item.row}) is {_text(stated.amount)} but its lines add up to {_text(computed)} for {iso}. Lines used: rows {", ".join(map(str, rows_involved))}.', item.row, iso))

        # ---- balance check ----
        assets = combined(("current_asset", "non_current_asset"))
        liabilities = combined(("current_liability", "non_current_liability"))
        equity = sums["equity"]
        difference: Decimal | None = None
        if assets is not None and liabilities is not None and equity is not None:
            difference = assets - (liabilities + equity)
            if difference == 0:
                check = "balanced"
            elif statement.rounding_unit is not None and abs(difference) <= statement.rounding_unit:
                check = "balanced"
                issues.append(Issue("BALANCED_WITHIN_ROUNDING", "info", f"For {iso} assets {_text(assets)} and liabilities plus equity "
                                    f"{_text(liabilities + equity)} are {_text(abs(difference))} apart: within one printed unit, the rounding "
                                    "this file declares, so it is treated as balanced. Nothing was changed to make it balance.", None, iso))
            else:
                check = "not_balanced"
                blocked = True
                issues.append(Issue("NOT_BALANCED", "blocking", f"This balance sheet does not balance for {iso}: assets {_text(assets)} against liabilities plus equity {_text(liabilities + equity)} (difference {_text(difference)}). Nothing was changed to make it balance.", None, iso))
        else:
            check = "cannot_be_confirmed"

        metrics = _metrics(details, k, sums, reasons, section_rows, assets, liabilities)
        shown_sections = dict(sums)
        for side in statement.unsplit:
            # The file never splits this side: its total is real, its current / non-current split is not, so liquidity is withheld.
            why = f"The file does not split {'assets' if side == 'asset' else 'liabilities'} into current and non-current, so this is not worked out."
            for name in ((("current_assets", "non_current_assets") if side == "asset" else ("current_liabilities", "non_current_liabilities"))
                         + ("working_capital", "current_ratio", "quick_ratio")):
                metrics[name] = _missing(why)
            shown_sections[f"{side}_total"] = assets if side == "asset" else liabilities
        incomplete = any(metrics[name].status != "ok" for name in _CORE_METRICS)
        state = "blocked" if blocked else ("partial" if incomplete or check == "cannot_be_confirmed" else "analysed")
        results.append(DateResult(iso, state, shown_sections, metrics, check, difference))
    return Evaluation(tuple(results), tuple(issues))


def _section_metric(section: str, sums, reasons, section_rows) -> Metric:
    value = sums[section]
    return _ok(value, section_rows[section]) if value is not None else _missing(reasons.get(section, "Not available."))


def _metrics(details, k, sums, reasons, section_rows, assets, liabilities) -> dict[str, Metric]:
    ca, cl, eq = sums["current_asset"], sums["current_liability"], sums["equity"]

    def rows_of(*sections: str) -> tuple[int, ...]:
        return tuple(r for s in sections for r in section_rows[s])

    def lines_with(words, sections, exclude=("restricted",)):
        found = []
        for item in details:
            key = _key(item.label)
            if item.section in sections and any(w in key for w in words) and not any(x in key for x in exclude):
                found.append(item)
        return found

    def total_of(items) -> Decimal | None:
        total = Decimal(0)
        for item in items:
            kind, amount = _counted(item, k)
            if kind == "unknown":
                return None
            if kind == "number":
                total += amount
        return total

    m: dict[str, Metric] = {
        "current_assets": _section_metric("current_asset", sums, reasons, section_rows),
        "non_current_assets": _section_metric("non_current_asset", sums, reasons, section_rows),
        "current_liabilities": _section_metric("current_liability", sums, reasons, section_rows),
        "non_current_liabilities": _section_metric("non_current_liability", sums, reasons, section_rows),
        "equity": _section_metric("equity", sums, reasons, section_rows),
    }

    def need(*sections: str) -> str:
        return " ".join(reasons[s] for s in sections if s in reasons) or "An input is not available."

    m["total_assets"] = _ok(assets, rows_of("current_asset", "non_current_asset")) if assets is not None else _missing(need("current_asset", "non_current_asset"))
    m["total_liabilities"] = _ok(liabilities, rows_of("current_liability", "non_current_liability")) if liabilities is not None else _missing(need("current_liability", "non_current_liability"))
    m["working_capital"] = (_ok(ca - cl, rows_of("current_asset", "current_liability")) if ca is not None and cl is not None
                            else _missing(need("current_asset", "current_liability")))
    m["current_ratio"] = _ratio(ca, cl, "The current ratio", rows_of("current_asset", "current_liability"), need("current_asset", "current_liability"))

    inventory = lines_with(_INVENTORY_WORDS, ("current_asset",), exclude=())
    if not inventory:
        m["quick_ratio"] = _missing("No inventory line is identified in this file, so the quick ratio is not calculated.")
    else:
        inventory_total = total_of(inventory)
        quick_top = None if (ca is None or inventory_total is None) else ca - inventory_total
        m["quick_ratio"] = _ratio(quick_top, cl, "The quick ratio", rows_of("current_asset", "current_liability") + tuple(i.row for i in inventory),
                                  need("current_asset", "current_liability"))

    cash = lines_with(_CASH_WORDS, ("current_asset",))
    cash_total = total_of(cash) if cash else None
    m["cash_position"] = _ok(cash_total, tuple(i.row for i in cash)) if cash_total is not None else _missing("No cash lines are identified, or one has no amount.")
    restricted = [i for i in details if i.section == "current_asset" and "restricted" in _key(i.label) and "cash" in _key(i.label)]
    restricted_total = total_of(restricted) if restricted else None
    m["restricted_cash"] = _ok(restricted_total, tuple(i.row for i in restricted)) if restricted_total is not None else _missing("No restricted cash line.")

    debt = lines_with(_DEBT_WORDS, ("current_liability", "non_current_liability"))
    debt_total = total_of(debt) if debt else None
    if not debt:
        m["debt_to_equity"] = _missing("No loan or lease lines are identified in this file.")
    elif liabilities is None or debt_total is None or eq is None:
        m["debt_to_equity"] = _missing("Debt cannot be totalled because some liabilities or equity are not available.")
    else:
        m["debt_to_equity"] = _ratio(debt_total, eq, "Debt to equity", tuple(i.row for i in debt) + rows_of("equity"), "")
    m["equity_ratio"] = _ratio(eq, assets, "The equity ratio", rows_of("equity") + rows_of("current_asset", "non_current_asset"),
                               "Equity or total assets is not available.")
    return m


def compare(evaluation: Evaluation) -> tuple[Change, ...]:
    """Absolute changes between consecutive dates, only where both dates have the metric."""
    ordered = sorted(evaluation.dates, key=lambda d: d.as_at)
    changes: list[Change] = []
    for earlier, later in zip(ordered, ordered[1:]):
        for name in _METRIC_NAMES:
            a, b = earlier.metrics.get(name), later.metrics.get(name)
            if a and b and a.status == "ok" and b.status == "ok":
                changes.append(Change(name, earlier.as_at, later.as_at, b.value - a.value))
    return tuple(changes)

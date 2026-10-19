"""Exact analysis of one saved profit-and-loss report across two of its periods (2026-10-19).

The report chat and Sol used to see only one period's headline figures at a time, and their arithmetic refused figures
from two periods, so a question such as "reconcile the fall in net profit from April to September" had nothing to
cite. These tools answer it in code, from the report's verified figures only:

* ``compare``: one metric in two periods, the change and the % change with the earlier period as the baseline;
* ``profit_bridge``: the change in net profit split into net revenue, cost of goods sold, operating expenses, other
  income less other expenses, and tax. It is ``reconciled`` only when every part is verified and they add up to the
  change in net profit to the cent; a part that is not verified makes it ``incomplete`` (the supported parts are still
  shown); verified parts that do not add up, or a stated subtotal that disagrees with its lines, make it
  ``does_not_reconcile`` (Partial Analysis Policy A: never called reconciled unless it is);
* ``rank_cost_increases``: individual expense lines (detail lines in cost of goods sold, operating or other expenses),
  ranked by dollar increase; a subtotal, total or margin row is never a category;
* ``margin_change``: a margin in two periods in percentage points, calculated exactly from its money figures.

"Verified" means a metric the engine calculated with status ``ok``, or a detail line that is present, valid and mapped.
Nothing is estimated, and a missing figure is never zero. Every result keeps its sources (metric or line, period and
where the line is in the owner's file). Pure: no I/O, no AI, Decimal only.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any

from gambit.insights.patterns import money_text

COST_CATEGORIES = ("cogs", "opex", "other_expense")
_CATEGORY_WORDS = {"cogs": "cost of goods sold", "opex": "operating expense", "other_expense": "other expense",
                   "revenue": "revenue", "revenue_adjustment": "revenue adjustment", "other_income": "other income",
                   "tax": "tax"}
# A detail line is never a subtotal, but a label that says it is one is left out too, whatever its role.
_NOT_A_CATEGORY = re.compile(r"\b(total|totals|subtotal|margin|gross profit|net profit|operating profit|net income)\b", re.I)
_CENT = Decimal("0.01")
_HUNDRED = Decimal(100)
_MARGINS = {"gross_margin": "gross_profit", "operating_margin": "operating_profit", "net_margin": "net_profit"}
SIGNS = ("Amounts are as stated in the file. Costs are positive amounts: a cost that rises lowers net profit. "
         "Effect on net profit: revenue changes count as they are, cost and tax changes count with the opposite sign.")


@dataclass(frozen=True, slots=True)
class Source:
    """One verified figure behind a result."""
    ref: str          # "metric:<metric id>" or "line:<line id>"
    label: str
    period_id: str
    amount: Decimal
    where: str        # where it is in the owner's file, or how Solwise calculated it


@dataclass(frozen=True, slots=True)
class Change:
    """One figure in two periods. ``start``/``end`` are None when that period's figure is not verified."""
    key: str
    label: str
    kind: str                     # "money" | "ratio" (a ratio is a fraction: 0.4276 = 42.76%)
    start: Decimal | None
    end: Decimal | None
    sign: int = 1                 # +1: adds to net profit as it rises; -1: lowers it (costs, tax)
    category: str = ""            # a line's category ("cogs", "opex", ...); "" for a metric
    sources: tuple[Source, ...] = ()
    check: str = ""               # what was verified, in words
    contradiction: str = ""       # a stated subtotal that disagrees with its lines, in words

    @property
    def verified(self) -> bool:
        return self.start is not None and self.end is not None

    @property
    def change(self) -> Decimal | None:
        return self.end - self.start if self.verified else None  # type: ignore[operator]

    @property
    def effect(self) -> Decimal | None:
        """The change's effect on net profit."""
        return None if self.change is None else self.change * self.sign

    @property
    def percent(self) -> Decimal | None:
        """The change as a % of the baseline (the start); None when the baseline is not positive or this is a ratio."""
        if self.change is None or self.kind != "money" or self.start is None or self.start <= 0:
            return None
        with localcontext() as context:
            context.prec = 40
            return context.divide(self.change, self.start) * _HUNDRED

    @property
    def points(self) -> Decimal | None:
        """A ratio's change in percentage points."""
        return None if self.change is None or self.kind != "ratio" else self.change * _HUNDRED


@dataclass(frozen=True, slots=True)
class Bridge:
    start: str
    end: str
    outcome: Change               # net profit
    parts: tuple[Change, ...]
    status: str                   # reconciled | incomplete | does_not_reconcile
    explained: Decimal            # the sum of the verified parts' effects
    difference: Decimal | None    # outcome change minus explained, when the outcome is verified
    missing: tuple[str, ...]      # what is not verified, in words
    contradictions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Analysis:
    start: str                    # period ids; ``start`` is the baseline
    end: str
    start_words: str
    end_words: str
    bridge: Bridge
    ranking: tuple[Change, ...]
    margins: tuple[Change, ...]
    lines: tuple[Change, ...]     # every individual line in both periods, largest move first
    currency: str = "USD"
    not_in_both: tuple[str, ...] = field(default_factory=tuple)


# ---------------------------------------------------------------- reading verified figures


def _dec(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except ArithmeticError:
        return None
    return number if number.is_finite() else None


class Facts:
    """A report's verified metrics and detail lines, and where each line is in the owner's file."""

    def __init__(self, report: Mapping[str, Any], line_refs: Mapping[str, str] | None = None) -> None:
        self.report = report
        self.metrics = {m["id"]: m for m in report.get("metrics") or []}
        self.lines: dict[str, dict[str, Any]] = dict((report.get("provenance_summary") or {}).get("lines") or {})
        self.line_refs = dict(line_refs or {})
        self.currency = str((report.get("snapshot") or {}).get("currency") or "USD")

    def metric(self, formula: str, period_id: str) -> Decimal | None:
        found = self.metrics.get(f"{formula}.v1:{period_id}")
        if found is None or found.get("status") != "ok" or found.get("value_kind") not in ("money", "ratio"):
            return None
        return _dec(found.get("value"))

    def label(self, formula: str, fallback: str) -> str:
        for metric in self.metrics.values():
            if str(metric.get("formula_id", "")).split(".")[0] == formula and metric.get("label"):
                return str(metric["label"])
        return fallback

    def where(self, line_id: str) -> str:
        if line_id in self.line_refs:
            return self.line_refs[line_id]
        line = self.lines.get(line_id) or {}
        found = re.fullmatch(r"csv:row ([1-9][0-9]*)", str(line.get("source_ref") or ""))
        return f"row {found.group(1)} of the file Solwise made from yours" if found else str(line.get("source_ref") or line_id)

    def leaf_lines(self, metric_id: str, seen: frozenset[str] = frozenset()) -> list[str]:
        if metric_id in seen:
            return []
        out: list[str] = []
        for ref in (self.metrics.get(metric_id) or {}).get("evidence_refs") or []:
            if ref.startswith("line:"):
                out.append(ref[5:])
            elif ref.startswith("metric:"):
                out.extend(self.leaf_lines(ref[7:], seen | {metric_id}))
        return list(dict.fromkeys(out))

    def metric_source(self, formula: str, period_id: str, label: str) -> Source | None:
        value = self.metric(formula, period_id)
        if value is None:
            return None
        metric_id = f"{formula}.v1:{period_id}"
        places = [self.where(line) for line in self.leaf_lines(metric_id)]
        shown = ", ".join(places[:4]) + (f" and {len(places) - 4} more" if len(places) > 4 else "")
        where = f"calculated by Solwise from {len(places)} line{'s' if len(places) != 1 else ''}: {shown}" if places \
            else "calculated by Solwise"
        return Source("metric:" + metric_id, label, period_id, value, where)

    def stated_check(self, formula: str, period_id: str) -> tuple[str, str]:
        """(what matched, what disagreed): the engine's checks of a stated subtotal against this metric."""
        metric_id = f"{formula}.v1:{period_id}"
        matched, disagreed = [], []
        for check in self.metrics.values():
            if not str(check.get("formula_id", "")).startswith("reconciliation_check.") or check.get("period_id") != period_id:
                continue
            refs = check.get("evidence_refs") or []
            if "metric:" + metric_id not in refs:
                continue
            lines = [r[5:] for r in refs if r.startswith("line:")]
            place = self.where(lines[0]) if lines else "your file"
            if check.get("status") == "ok" and check.get("value") is True:
                matched.append(place)
            elif check.get("status") == "ok" and check.get("value") is False:
                stated = _dec((self.lines.get(lines[0]) or {}).get("amount")) if lines else None
                disagreed.append(f"the stated figure at {place}" + (f" ({money_text(stated, self.currency)})" if stated is not None else "")
                                 + " does not match the lines it should total")
        return ", ".join(matched), "; ".join(disagreed)

    def detail_lines(self, period_id: str) -> dict[tuple[str, str], list[str]]:
        """{(category, account): [line ids]} for the period's verified detail lines (never a subtotal or total)."""
        out: dict[tuple[str, str], list[str]] = {}
        for line_id, line in self.lines.items():
            if (line.get("period_id") != period_id or line.get("line_role") != "detail"
                    or line.get("value_state") not in ("present", "explicit_zero") or line.get("validation_status") != "valid"
                    or line.get("mapping_status") != "mapped" or _dec(line.get("amount")) is None):
                continue
            account = " ".join(str(line.get("account") or "").split())
            if not account or _NOT_A_CATEGORY.search(account):
                continue
            out.setdefault((str(line.get("category") or ""), account), []).append(line_id)
        return out


# ---------------------------------------------------------------- the tools


def compare(facts: Facts, formula: str, start: str, end: str, *, label: str | None = None, sign: int = 1,
            words: Mapping[str, str] | None = None) -> Change:
    """One metric in two periods (``start`` is the baseline)."""
    name = label or facts.label(formula, formula.replace("_", " ").capitalize())
    words = words or {}
    sources = tuple(s for s in (facts.metric_source(formula, p, name) for p in (start, end)) if s is not None)
    matched = [m for m in (facts.stated_check(formula, p)[0] for p in (start, end)) if m]
    disagreed = [d for d in (facts.stated_check(formula, p)[1] for p in (start, end)) if d]
    a, b = facts.metric(formula, start), facts.metric(formula, end)
    missing = [words.get(p, p) for p, v in ((start, a), (end, b)) if v is None]
    if missing:
        check = f"not verified for {' and '.join(missing)}"
    elif matched:
        check = f"verified: matches your stated figure ({'; '.join(matched)})"
    else:
        check = "verified: calculated from your lines"
    kind = "ratio" if formula in _MARGINS else "money"
    return Change(formula, name, kind, a, b, sign, "", sources, check, "; ".join(disagreed))


def _other(facts: Facts, start: str, end: str, words: Mapping[str, str]) -> Change:
    """Other income less other expenses as one bridge part, named for what its lines are (for example net interest)."""
    accounts = [account for p in (start, end) for (category, account) in facts.detail_lines(p)
                if category in ("other_income", "other_expense")]
    label = "Net interest" if accounts and all("interest" in a.casefold() for a in accounts) else "Other income less other expenses"
    income = compare(facts, "other_income", start, end, words=words)
    expense = compare(facts, "other_expenses", start, end, words=words)
    a = income.start - expense.start if income.start is not None and expense.start is not None else None
    b = income.end - expense.end if income.end is not None and expense.end is not None else None
    check = income.check if income.check == expense.check else f"{income.label}: {income.check}; {expense.label}: {expense.check}"
    named = f"{label} ({', '.join(dict.fromkeys(accounts))})" if accounts and label == "Net interest" else label
    return Change("other_income_less_expenses", named, "money", a, b, 1, "", income.sources + expense.sources, check,
                  "; ".join(c for c in (income.contradiction, expense.contradiction) if c))


def profit_bridge(facts: Facts, start: str, end: str, words: Mapping[str, str] | None = None) -> Bridge:
    """The change in net profit from ``start`` to ``end`` split into its parts; reconciled only to the cent."""
    words = words or {}
    outcome = compare(facts, "net_profit", start, end, words=words)
    parts = (
        compare(facts, "net_revenue", start, end, words=words),
        compare(facts, "cost_of_goods_sold", start, end, sign=-1, words=words),
        compare(facts, "operating_expenses", start, end, sign=-1, words=words),
        _other(facts, start, end, words),
        compare(facts, "tax_expense", start, end, sign=-1, words=words),
    )
    explained = sum((p.effect for p in parts if p.effect is not None), Decimal(0))
    missing = tuple(f"{p.label}: {p.check}" for p in (outcome, *parts) if not p.verified)
    contradictions = tuple(f"{p.label}: {p.contradiction}" for p in (outcome, *parts) if p.contradiction)
    difference = outcome.change - explained if outcome.change is not None else None
    if missing:
        status = "incomplete"
    elif contradictions or difference != 0:
        status = "does_not_reconcile"
    else:
        status = "reconciled"
    return Bridge(start, end, outcome, parts, status, explained, difference, missing, contradictions)


def line_changes(facts: Facts, start: str, end: str) -> tuple[list[Change], list[str]]:
    """(every individual line present in both periods, the accounts present in only one of them)."""
    a, b = facts.detail_lines(start), facts.detail_lines(end)
    out: list[Change] = []
    for key in sorted(set(a) & set(b), key=lambda k: (k[0], k[1])):
        category, account = key
        ids = a[key] + b[key]
        start_value = sum((_dec(facts.lines[i]["amount"]) or Decimal(0) for i in a[key]), Decimal(0))
        end_value = sum((_dec(facts.lines[i]["amount"]) or Decimal(0) for i in b[key]), Decimal(0))
        sources = tuple(Source("line:" + i, account, str(facts.lines[i]["period_id"]), _dec(facts.lines[i]["amount"]) or Decimal(0),
                               facts.where(i)) for i in ids)
        sign = -1 if category in COST_CATEGORIES + ("tax",) else 1
        out.append(Change("line:" + category + ":" + account.casefold(), account, "money", start_value, end_value, sign,
                          category, sources, "verified: a detail line in your file"))
    only = sorted({account for (_c, account) in set(a) ^ set(b)})
    return out, only


def rank_cost_increases(lines: Sequence[Change], count: int = 3) -> tuple[Change, ...]:
    """The individual cost lines that rose most, in dollars (largest first; equal rises by name)."""
    rising = [c for c in lines if c.category in COST_CATEGORIES and c.change is not None and c.change > 0]
    return tuple(sorted(rising, key=lambda c: (-c.change, c.label))[:count])  # type: ignore[operator]


def margin_change(facts: Facts, margin: str, start: str, end: str, words: Mapping[str, str] | None = None) -> Change:
    """A margin in two periods, calculated exactly from its money figures (numerator / net revenue)."""
    words = words or {}
    numerator = _MARGINS[margin]
    values: list[Decimal | None] = []
    for period in (start, end):
        top, revenue = facts.metric(numerator, period), facts.metric("net_revenue", period)
        if top is None or revenue is None or revenue <= 0 or facts.metric(margin, period) is None:
            values.append(None)
            continue
        with localcontext() as context:
            context.prec = 40
            values.append(context.divide(top, revenue))
    label = facts.label(margin, margin.replace("_", " ").capitalize())
    sources = tuple(s for p in (start, end) for s in (facts.metric_source(numerator, p, facts.label(numerator, numerator)),
                                                      facts.metric_source("net_revenue", p, facts.label("net_revenue", "Net revenue")))
                    if s is not None)
    missing = [words.get(p, p) for p, v in zip((start, end), values) if v is None]
    check = f"not verified for {' and '.join(missing)}" if missing else \
        f"verified: {facts.label(numerator, numerator)} divided by net revenue, both verified"
    return Change(margin, label, "ratio", values[0], values[1], 1, "", sources, check)


def analyse(report: Mapping[str, Any], start: str, end: str, *, words: Mapping[str, str] | None = None,
            line_refs: Mapping[str, str] | None = None) -> Analysis:
    """Every tool above for one pair of periods (``start`` is the baseline)."""
    words = dict(words or {})
    facts = Facts(report, line_refs)
    lines, only = line_changes(facts, start, end)
    lines.sort(key=lambda c: (-abs(c.change or 0), c.label))
    margins = tuple(margin_change(facts, m, start, end, words) for m in _MARGINS)
    return Analysis(start, end, words.get(start, start), words.get(end, end), profit_bridge(facts, start, end, words),
                    rank_cost_increases(lines), margins, tuple(lines), facts.currency, tuple(only))


# ---------------------------------------------------------------- words (Solwise's, never the model's)


def signed_money(value: Decimal, currency: str) -> str:
    return ("+" if value.quantize(_CENT, rounding=ROUND_HALF_EVEN) > 0 else "") + money_text(value, currency)


def percent_words(value: Decimal) -> str:
    rounded = value.quantize(_CENT, rounding=ROUND_HALF_EVEN)
    return ("+" if rounded > 0 else "") + f"{rounded:.2f}%"


def ratio_words(value: Decimal) -> str:
    return f"{(value * _HUNDRED).quantize(_CENT, rounding=ROUND_HALF_EVEN):.2f}%"


def points_words(value: Decimal) -> str:
    rounded = value.quantize(_CENT, rounding=ROUND_HALF_EVEN)
    return ("+" if rounded > 0 else "") + f"{rounded:.2f} percentage points"


def value_words(change: Change, value: Decimal | None, currency: str) -> str:
    if value is None:
        return "not verified"
    return ratio_words(value) if change.kind == "ratio" else money_text(value, currency)


def change_words(change: Change, currency: str) -> str:
    if change.change is None:
        return "not verified"
    return points_words(change.points) if change.kind == "ratio" else signed_money(change.change, currency)  # type: ignore[arg-type]


STATUS_WORDS = {
    "reconciled": "Reconciled to the cent: the parts add up exactly to the change in net profit.",
    "incomplete": "Incomplete: not every part could be verified, so this bridge is not reconciled. The verified parts are shown.",
    "does_not_reconcile": "Does not reconcile: the verified parts do not add up to the change in net profit, or a stated "
                          "subtotal disagrees with its lines. Check your file before relying on it.",
}


def summary_lines(analysis: Analysis) -> list[str]:
    """Solwise's own sentences for an analysis, in the order they are shown."""
    cur, a, b = analysis.currency, analysis.start_words, analysis.end_words
    bridge = analysis.bridge
    out = []
    np = bridge.outcome
    if np.verified:
        out.append(f"Outcome: net profit went from {money_text(np.start, cur)} in {a} to {money_text(np.end, cur)} in {b}, "  # type: ignore[arg-type]
                   f"a change of {signed_money(np.change, cur)}.")  # type: ignore[arg-type]
    else:
        out.append(f"Outcome: net profit is not verified for both {a} and {b} ({np.check}), so its change is unknown.")
    parts = "; ".join(f"{p.label} {signed_money(p.effect, cur)}" for p in bridge.parts if p.effect is not None)
    out.append(f"Profit bridge, {a} to {b} (effect on net profit): {parts or 'no verified parts'}; "
               f"verified parts total {signed_money(bridge.explained, cur)}. {STATUS_WORDS[bridge.status]}")
    if bridge.status == "does_not_reconcile" and bridge.difference not in (None, Decimal(0)):
        out.append(f"Difference left unexplained: {signed_money(bridge.difference, cur)}.")  # type: ignore[arg-type]
    for item in bridge.missing + bridge.contradictions:
        out.append(f"Not verified: {item}." if item in bridge.missing else f"Contradiction: {item}.")
    if analysis.ranking:
        ranked = "; ".join(f"{n}. {c.label} {signed_money(c.change, cur)} ({money_text(c.start, cur)} to {money_text(c.end, cur)}"  # type: ignore[arg-type]
                           + (f", {percent_words(c.percent)} vs {a}" if c.percent is not None else ", no % change: the baseline is not positive")
                           + ")" for n, c in enumerate(analysis.ranking, start=1))
        out.append(f"Largest individual cost increases, {a} to {b}: {ranked}.")
    else:
        out.append(f"No individual cost line rose from {a} to {b}.")
    moved = [m for m in analysis.margins if m.verified]
    if moved:
        out.append("Margins (outcomes, not causes): " + "; ".join(
            f"{m.label} {ratio_words(m.start)} to {ratio_words(m.end)} ({points_words(m.points)})" for m in moved) + ".")  # type: ignore[arg-type]
    return out

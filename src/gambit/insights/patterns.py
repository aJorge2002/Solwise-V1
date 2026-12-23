"""Notable patterns: deterministic rules over a report's own metrics.

Each rule compares numbers the engine has already calculated and verified. The thresholds are
Gambit rules for "worth a look", not accounting standards, and every pattern says so. A pattern is
raised only when every metric it needs is ``ok``; a missing value yields no pattern, never a guess.
Arithmetic uses ``Decimal`` and plain text: there is no binary floating point anywhere in here.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, getcontext

from gambit.books.contracts import CURRENCY_SYMBOLS

_CENT = Decimal("0.01")
_SEVERITY_ORDER = ("high", "medium")

THRESHOLDS_TEXT = (
    "Flagged by a Solwise rule ({rule}). The threshold is a rule of thumb for what is worth a closer "
    "look, not an accounting standard, and it does not say why the change happened."
)


@dataclass(frozen=True, slots=True)
class Pattern:
    id: str
    rule: str
    severity: str  # "high" | "medium"
    text: str
    metric_ids: tuple[str, ...]
    rule_text: str


# The currency the page being built is in (2026-10-12): set once per page from the report or the sales upload, so
# every figure on it shows that currency. US dollars when nothing is set. Never a conversion.
_CURRENCY: ContextVar[str] = ContextVar("solwise_currency", default="USD")


@contextmanager
def currency_context(currency: str | None) -> Iterator[None]:
    token = _CURRENCY.set(currency if currency in CURRENCY_SYMBOLS else "USD")
    try:
        yield
    finally:
        _CURRENCY.reset(token)


def report_currency(report: object) -> str:
    """The currency a stored report is in (its snapshot says), USD when it does not say."""
    snapshot = report.get("snapshot") if isinstance(report, dict) else None
    return (snapshot or {}).get("currency") or "USD"


def current_currency() -> str:
    return _CURRENCY.get()


def money_text(value: Decimal, currency: str | None = None) -> str:
    """'$1,234.50', '£1,234.50' or '€1,234.50': the amount in its own currency, never converted."""
    code = currency or _CURRENCY.get()
    rounded = value.quantize(_CENT, rounding=ROUND_HALF_EVEN)
    sign = "-" if rounded < 0 else ""
    return f"{sign}{CURRENCY_SYMBOLS.get(code, code + ' ')}{abs(rounded):,.2f}"


def percent_text(fraction: Decimal) -> str:
    return f"{(fraction * 100).quantize(_CENT, rounding=ROUND_HALF_EVEN) + 0:.2f}%"   # + 0: never "-0.00%"


def points_text(delta_fraction: Decimal) -> str:
    return f"{abs(delta_fraction * 100).quantize(_CENT, rounding=ROUND_HALF_EVEN):.2f} percentage points"


class _Index:
    """Looks up OK metrics of a report by formula, period and subject."""

    def __init__(self, report: dict[str, object]) -> None:
        self.metrics = {m["id"]: m for m in report["metrics"]}  # type: ignore[index, union-attr]
        self.periods = [p for p in report["reporting_periods"] if p["status"] == "analyzed"]  # type: ignore[union-attr, index]
        self.periods.sort(key=lambda p: (p["start_date"], p["end_date"]))
        self.labels = {p["period_id"]: p["label"] for p in self.periods}

    def ok(self, formula: str, period: str, *, cmp: str | None = None, subject_key: str | None = None):
        parts = [f"{formula}.v1:{cmp}:{period}" if cmp else f"{formula}.v1:{period}"]
        if subject_key:
            parts.append(subject_key)
        metric = self.metrics.get(":".join(parts))
        return metric if metric is not None and metric["status"] == "ok" else None

    def group_keys(self, period: str) -> list[tuple[str, str]]:
        """(metric id suffix, label) of every expense group with a total in ``period``."""
        prefix = f"expense_category_total.v1:{period}:"
        return [(mid[len(prefix):], m["subject"]) for mid, m in self.metrics.items() if mid.startswith(prefix)]


def _dec(metric) -> Decimal:
    """A metric's value. A ratio comes from its exact fraction (``value_exact``): the 6-place value is already rounded, and rounding
    it again for display is wrong by 0.01 about once in 300 percentages (2026-12-22). Reports without the fraction use the value."""
    exact = metric.get("value_exact") if metric.get("value_kind") == "ratio" else None
    if exact:
        top, _, bottom = str(exact).partition("/")
        return getcontext().divide(Decimal(top), Decimal(bottom))
    return Decimal(str(metric["value"]))


def notable_patterns(report: dict[str, object]) -> list[Pattern]:
    with currency_context(report_currency(report)):  # 2026-10-12: figures in the report's own currency
        return _notable_patterns(report)


def _notable_patterns(report: dict[str, object]) -> list[Pattern]:
    """Patterns worth a closer look, most serious first. Empty for a blocked or single-period report."""
    if not report.get("metrics") or report.get("result_status") == "blocked":
        return []
    idx = _Index(report)
    found: list[tuple[str, str, str, tuple[str, ...]]] = []  # (rule, severity, text, metric ids)

    # --- a loss in any analysed period
    for position, period in enumerate(idx.periods):
        profit = idx.ok("net_profit", period["period_id"])
        if profit is not None and _dec(profit) < 0:
            text = f"Net profit in {period['label']} was negative: a loss of {money_text(abs(_dec(profit)))}."
            ids = [profit["id"]]
            if position:
                before = idx.ok("net_profit", idx.periods[position - 1]["period_id"])
                if before is not None and _dec(before) > 0:
                    text += f" The previous period showed a profit of {money_text(_dec(before))}."
                    ids.append(before["id"])
            found.append(("net_loss", "high", text, tuple(ids)))

    # --- comparisons between consecutive periods
    for older, newer in zip(idx.periods, idx.periods[1:]):
        po, pn = older["period_id"], newer["period_id"]
        if idx.metrics.get(f"period_comparability.v1:{po}:{pn}", {}).get("value") is not True:
            continue
        lo, ln = older["label"], newer["label"]

        nr_old, nr_new = idx.ok("net_revenue", po), idx.ok("net_revenue", pn)
        pct = idx.ok("revenue_percentage_change", pn, cmp=po)
        if pct is not None and nr_old is not None and nr_new is not None and _dec(pct) < 0:
            severity = "high" if _dec(pct) <= Decimal("-0.10") else "medium"
            found.append(("revenue_decline", severity,
                          f"Net revenue fell {percent_text(abs(_dec(pct)))} between {lo} and {ln}, "
                          f"from {money_text(_dec(nr_old))} to {money_text(_dec(nr_new))}.",
                          (pct["id"], nr_old["id"], nr_new["id"])))

        for formula, name in (("gross_margin", "Gross margin"), ("net_margin", "Net margin")):
            m_old, m_new = idx.ok(formula, po), idx.ok(formula, pn)
            if m_old is None or m_new is None:
                continue
            drop = _dec(m_old) - _dec(m_new)
            if drop >= Decimal("0.02"):
                severity = "high" if drop >= Decimal("0.05") else "medium"
                found.append(("margin_compression", severity,
                              f"{name} fell from {percent_text(_dec(m_old))} to {percent_text(_dec(m_new))} "
                              f"({points_text(drop)}) between {lo} and {ln}.", (m_old["id"], m_new["id"])))

        e_old, e_new = idx.ok("total_expenses", po), idx.ok("total_expenses", pn)
        if e_old is not None and e_new is not None and nr_old is not None and nr_new is not None \
                and _dec(e_old) > 0 and _dec(nr_old) > 0:
            exp_growth = (_dec(e_new) - _dec(e_old)) / _dec(e_old)
            rev_growth = (_dec(nr_new) - _dec(nr_old)) / _dec(nr_old)
            gap = exp_growth - rev_growth
            if exp_growth > 0 and gap >= Decimal("0.05"):
                direction = "grew" if rev_growth >= 0 else "fell"
                found.append(("expenses_outpace_revenue", "high" if gap >= Decimal("0.15") else "medium",
                              f"Total expenses (before tax) grew {percent_text(exp_growth)} between {lo} and {ln}, "
                              f"while net revenue {direction} {percent_text(abs(rev_growth))}.",
                              (e_old["id"], e_new["id"], nr_old["id"], nr_new["id"])))

        for suffix, label in idx.group_keys(pn):
            g_new = idx.ok("expense_category_total", pn, subject_key=suffix)
            g_old = idx.ok("expense_category_total", po, subject_key=suffix)
            share = idx.ok("expense_category_contribution", pn, subject_key=suffix)
            if g_new is None or g_old is None or share is None or _dec(g_old) <= 0:
                continue
            growth = (_dec(g_new) - _dec(g_old)) / _dec(g_old)
            if growth >= Decimal("0.25") and _dec(share) >= Decimal("0.10"):
                found.append(("expense_group_increase", "medium",
                              f"{label} rose {percent_text(growth)} from {money_text(_dec(g_old))} to "
                              f"{money_text(_dec(g_new))} between {lo} and {ln}, and is now {percent_text(_dec(share))} "
                              f"of total expenses.", (g_old["id"], g_new["id"], share["id"])))

    order = {name: i for i, name in enumerate(_SEVERITY_ORDER)}
    ranked = sorted(enumerate(found), key=lambda pair: (order[pair[1][1]], pair[0]))
    return [
        Pattern(f"N{n:03d}", rule, severity, text, ids, THRESHOLDS_TEXT.format(rule=rule.replace("_", " ")))
        for n, (_, (rule, severity, text, ids)) in enumerate(ranked, start=1)
    ]

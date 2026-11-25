"""What changed since last month, and per-product warning signals (capability steps 2 and 4). Pure: no I/O, no float.

``build_changes``: the last two complete calendar months of one sales upload side by side: total, the biggest rises and falls by
product, and refunds and discounts when the file has them. A month the file only partly covers is never compared. ``build_signals``:
rules that say "look at this" about a product or the whole file (a refund or discount jump, a rising unit cost, sales piled on a few
products, one month standing out). Wording states what the numbers show, never why. Every signal carries its formula and rows."""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, getcontext

from gambit.insights.patterns import money_text
from gambit.sales_store.store import StoredLine

ZERO = Decimal(0)
TOP_MOVERS = 3
MIN_SALE_LINES = 3                      # a product needs this many sale lines in a month to be judged on that month
REFUND_RATE_FLOOR = Decimal("0.10")     # refund spike: at least this share of the month's gross sales was refunded...
REFUND_RATE_MULTIPLE = Decimal(2)       # ...and at least this many times the product's earlier rate
DISCOUNT_JUMP = Decimal("0.10")         # discount spike: the discount rate rose by 10 percentage points
COST_RISE = Decimal("0.10")             # cost drift: the cost of each unit rose by 10%
CONCENTRATION = Decimal("0.70")         # the top three products make up this share of sales
MIN_PRODUCTS_FOR_CONCENTRATION = 4
SEASON_MONTHS = 6                       # fewer months than this and "a month stands out" is not claimed
SEASON_MULTIPLE = Decimal("1.5")
MAX_ROWS = 8


@dataclass(frozen=True, slots=True)
class Mover:
    name: str
    before: Decimal
    now: Decimal
    change: Decimal
    rows: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ChangeView:
    month: str
    before: str
    total_now: Decimal
    total_before: Decimal
    change: Decimal
    change_percent: Decimal | None      # None when last month had no sales to compare with
    rises: tuple[Mover, ...]
    falls: tuple[Mover, ...]
    refunds_now: Decimal | None         # None: the file has no refund data (never shown as zero)
    refunds_before: Decimal | None
    discounts_now: Decimal | None
    discounts_before: Decimal | None


@dataclass(frozen=True, slots=True)
class Signal:
    kind: str       # "refund_spike" | "discount_spike" | "cost_drift" | "concentration" | "seasonality"
    product: str | None
    text: str
    formula: str
    rows: tuple[int, ...]


def _div(a: Decimal, b: Decimal) -> Decimal:
    return getcontext().divide(a, b)


def _pct(fraction: Decimal) -> str:
    return f"{(fraction * 100).quantize(Decimal('0.1'))}%"


def _key(item: str) -> str:
    return " ".join(item.split()).casefold()


def _month_name(ym: tuple[int, int]) -> str:
    return f"{calendar.month_name[ym[1]]} {ym[0]}"


def _complete_months(lines: Sequence[StoredLine]) -> list[tuple[int, int]]:
    """The calendar months in the file, without the last one when the file stops before that month's last day."""
    days = [l.sale_date for l in lines if l.sale_date is not None]
    if not days:
        return []
    months = sorted({(d.year, d.month) for d in days})
    last = max(days)
    if last.day < calendar.monthrange(last.year, last.month)[1] and len(months) > 1:
        months = months[:-1]
    return months


def _by_month(lines: Sequence[StoredLine]) -> dict[tuple[int, int], list[StoredLine]]:
    out: dict[tuple[int, int], list[StoredLine]] = defaultdict(list)
    for l in lines:
        if l.sale_date is not None:
            out[(l.sale_date.year, l.sale_date.month)].append(l)
    return out


def _rows(lines: Sequence[StoredLine]) -> tuple[int, ...]:
    return tuple(list(dict.fromkeys(l.source_row for l in lines))[:MAX_ROWS])


def _refunds(lines: Sequence[StoredLine]) -> Decimal:
    return -sum((l.amount for l in lines if l.refund), ZERO)


def _gross(lines: Sequence[StoredLine]) -> Decimal:
    return sum((l.amount for l in lines), ZERO) + _refunds(lines)


def build_changes(lines: Sequence[StoredLine]) -> ChangeView | None:
    months = _complete_months(lines)
    if len(months) < 2:
        return None
    buckets = _by_month(lines)
    before_ym, now_ym = months[-2], months[-1]
    now, before = buckets[now_ym], buckets[before_ym]
    total_now, total_before = sum((l.amount for l in now), ZERO), sum((l.amount for l in before), ZERO)

    def per_product(rows: Sequence[StoredLine]) -> dict[str, tuple[str, Decimal, list[StoredLine]]]:
        grouped: dict[str, list[StoredLine]] = defaultdict(list)
        for l in rows:
            if l.item and l.item.strip():
                grouped[_key(l.item)].append(l)
        return {k: (" ".join((v[0].item or "").split()), sum((l.amount for l in v), ZERO), v) for k, v in grouped.items()}

    a, b = per_product(before), per_product(now)
    movers = []
    for k in a.keys() | b.keys():
        name = (b.get(k) or a[k])[0]
        was, is_now = (a[k][1] if k in a else ZERO), (b[k][1] if k in b else ZERO)
        movers.append(Mover(name, was, is_now, is_now - was, _rows((a[k][2] if k in a else []) + (b[k][2] if k in b else []))))
    rises = tuple(sorted((m for m in movers if m.change > 0), key=lambda m: (-m.change, m.name))[:TOP_MOVERS])
    falls = tuple(sorted((m for m in movers if m.change < 0), key=lambda m: (m.change, m.name))[:TOP_MOVERS])

    has_refunds = any(l.refund for l in lines)
    has_discounts = any(l.discount is not None for l in lines)

    def discounts(rows: Sequence[StoredLine]) -> Decimal:
        return sum((l.discount for l in rows if l.discount is not None), ZERO)

    return ChangeView(
        _month_name(now_ym), _month_name(before_ym), total_now, total_before, total_now - total_before,
        _div((total_now - total_before) * 100, total_before).quantize(Decimal("0.1")) if total_before > 0 else None, rises, falls,
        _refunds(now) if has_refunds else None, _refunds(before) if has_refunds else None,
        discounts(now) if has_discounts else None, discounts(before) if has_discounts else None)


def build_signals(lines: Sequence[StoredLine]) -> list[Signal]:
    signals: list[Signal] = []
    months = _complete_months(lines)
    buckets = _by_month(lines)
    named = [l for l in lines if l.item and l.item.strip()]

    # Concentration: the top three products make up most of the sales.
    by_product: dict[str, list[StoredLine]] = defaultdict(list)
    for l in named:
        by_product[_key(l.item or "")].append(l)
    totals = sorted(((sum((l.amount for l in v), ZERO), k) for k, v in by_product.items()), reverse=True)
    whole = sum((t for t, _ in totals), ZERO)
    if len(totals) >= MIN_PRODUCTS_FOR_CONCENTRATION and whole > 0:
        top = totals[:3]
        share = _div(sum((t for t, _ in top), ZERO), whole)
        if share >= CONCENTRATION:
            names = ", ".join(" ".join((by_product[k][0].item or "").split()) for _, k in top)
            signals.append(Signal("concentration", None, f"Three products ({names}) make up {_pct(share)} of sales, so a problem with "
                                  "one of them would show quickly.", "sales of the top 3 products / sales of all products",
                                  _rows([l for _, k in top for l in by_product[k]])))

    # A month that stands out (needs enough months to call it a pattern).
    if len(months) >= SEASON_MONTHS:
        sums = {ym: sum((l.amount for l in buckets[ym]), ZERO) for ym in months}
        for ym in months:
            others = [v for k, v in sums.items() if k != ym]
            average = _div(sum(others, ZERO), Decimal(len(others)))
            if average > 0 and sums[ym] >= average * SEASON_MULTIPLE:
                signals.append(Signal("seasonality", None, f"{_month_name(ym)} stands out: {money_text(sums[ym])} of sales against "
                                      f"{money_text(average)} in an average other month.",
                                      "sales that month / average of the other months (a pattern across months, not a cause)",
                                      _rows(buckets[ym])))

    # Per-product signals compare the last complete month with the months before it.
    if len(months) >= 2:
        last = months[-1]
        for k, product_lines in by_product.items():
            name = " ".join((product_lines[0].item or "").split())
            now = [l for l in product_lines if l.sale_date and (l.sale_date.year, l.sale_date.month) == last]
            earlier = [l for l in product_lines if l.sale_date and (l.sale_date.year, l.sale_date.month) in months[:-1]]
            now_sales, earlier_sales = [l for l in now if not l.refund], [l for l in earlier if not l.refund]
            if len(now_sales) < MIN_SALE_LINES or len(earlier_sales) < MIN_SALE_LINES:
                continue
            # refund spike
            if any(l.refund for l in lines):
                rate_now = _div(_refunds(now), _gross(now)) if _gross(now) > 0 else ZERO
                rate_before = _div(_refunds(earlier), _gross(earlier)) if _gross(earlier) > 0 else ZERO
                if rate_now >= REFUND_RATE_FLOOR and rate_now >= rate_before * REFUND_RATE_MULTIPLE:
                    signals.append(Signal("refund_spike", name, f"{name}: {_pct(rate_now)} of last month's sales were refunded, against "
                                          f"{_pct(rate_before)} in the months before.",
                                          "refunds / (net sales + refunds), last complete month against the months before",
                                          _rows(now)))
            # discount spike
            if any(l.discount is not None for l in product_lines):
                def disc_rate(rows: Sequence[StoredLine]) -> Decimal:
                    d = sum((l.discount for l in rows if l.discount is not None), ZERO)
                    base = _gross(rows) + d
                    return _div(d, base) if base > 0 else ZERO
                if disc_rate(now) - disc_rate(earlier) >= DISCOUNT_JUMP:
                    signals.append(Signal("discount_spike", name, f"{name}: discounts took {_pct(disc_rate(now))} off its price last month, "
                                          f"against {_pct(disc_rate(earlier))} in the months before.",
                                          "discounts / (net sales + refunds + discounts), last month against the months before",
                                          _rows(now)))
            # cost drift: the cost of each unit, only where every sale line has both a cost and a quantity
            def unit_cost(rows: Sequence[StoredLine]) -> Decimal | None:
                if any(l.product_cost is None or l.quantity is None for l in rows):
                    return None
                units = sum((l.quantity for l in rows if l.quantity), ZERO)
                return _div(sum((l.product_cost for l in rows if l.product_cost is not None), ZERO), units) if units > 0 else None
            c_now, c_before = unit_cost(now_sales), unit_cost(earlier_sales)
            if c_now is not None and c_before is not None and c_before > 0 and c_now >= c_before * (1 + COST_RISE):
                signals.append(Signal("cost_drift", name, f"{name}: each unit cost {money_text(c_now)} last month against "
                                      f"{money_text(c_before)} in the months before ({_pct(_div(c_now - c_before, c_before))} more).",
                                      "product cost / units sold, last month against the months before", _rows(now_sales)))
    return signals

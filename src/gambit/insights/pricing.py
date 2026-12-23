"""M9.2 Pricing: price history per item, what happened after price changes, why sales changed between two months
(volume, mix, price), discounts, the "1% more" arithmetic, and prices worth testing. Pure: one saved sales upload in,
a view out; nothing is stored or sent.

Never guessed: an item's price is its sales before discounts / its quantity, only when every one of its sale rows has a quantity;
refunds are left out of prices. A price change is a move of 5% or more in an item's monthly average price (owner
decision D5, 2026-10-12). Wording describes what happened and what is worth testing, never cause or instruction.
(The insights package allows no "/" operator: division goes through the Decimal context.)"""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, getcontext

from gambit.insights.patterns import money_text
from gambit.insights.sales_lines import same_names
from gambit.sales_import.contracts import SalesKind
from gambit.sales_store.store import SavedUpload, StoredLine

CHANGE = Decimal("0.05")
SIDE_MONTHS = 3
HELD = Decimal("0.90")  # quantity after a rise at least 90% of before: "held steady"
NO_CHANGE_MONTHS = 6
TOP_ITEMS = 5
OFTEN_DISCOUNTED = Decimal("0.30")
ONE_PERCENT = Decimal("0.01")
MAX_ROWS = 20
CENT = Decimal("0.01")
ZERO = Decimal("0")


@dataclass(frozen=True, slots=True)
class MonthPrice:
    month: str
    price: Decimal          # as shown, to the cent
    quantity: Decimal
    sales: Decimal
    changed: bool
    exact: Decimal = ZERO   # the unrounded price: every comparison uses this one


@dataclass(frozen=True, slots=True)
class ItemHistory:
    item: str
    sales: Decimal
    months: tuple[MonthPrice, ...]


@dataclass(frozen=True, slots=True)
class Change:
    item: str
    month: str
    direction: str  # "up" | "down"
    move: str  # e.g. "10.0%"
    old_price: Decimal
    new_price: Decimal
    before_months: tuple[str, ...]
    before: tuple[Decimal, ...]
    after_months: tuple[str, ...]
    after: tuple[Decimal, ...]


@dataclass(frozen=True, slots=True)
class Split:
    first: str
    last: str
    first_sales: Decimal
    last_sales: Decimal
    volume: Decimal
    mix: Decimal
    price: Decimal
    new: Decimal
    dropped: Decimal
    source: str


@dataclass(frozen=True, slots=True)
class DiscountItem:
    item: str
    amount: Decimal
    rows_share: str


@dataclass(frozen=True, slots=True)
class Discounts:
    rows_share: str
    average: str
    total: Decimal
    items: tuple[DiscountItem, ...]
    source: str


@dataclass(frozen=True, slots=True)
class OnePercent:
    item: str
    month: str
    extra: Decimal


@dataclass(frozen=True, slots=True)
class Idea:
    rule: str  # "rise_held" | "no_change" | "often_discounted"
    item: str
    text: str
    formula: str
    source: str


@dataclass(frozen=True, slots=True)
class Finding:
    area_key: str
    area_title: str
    text: str
    formula: str
    source: str


@dataclass(frozen=True, slots=True)
class PricingView:
    reason: str | None
    no_quantity: str = ""
    items: tuple[ItemHistory, ...] = ()
    changes: tuple[Change, ...] = ()
    split: Split | None = None
    split_note: str = ""
    discounts: Discounts | None = None
    one_percent: tuple[OnePercent, ...] = ()
    one_percent_note: str = ""
    worth_testing: tuple[Idea, ...] = ()
    findings: tuple[Finding, ...] = ()


def _div(a: Decimal, b: Decimal) -> Decimal:
    return getcontext().divide(a, b)


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_EVEN)


def _pct1(fraction: Decimal) -> str:
    return f"{(fraction * 100).quantize(Decimal('0.1')) + 0}%"


def _rows_text(rows: Sequence[int]) -> str:
    rows = sorted(rows)
    shown = ", ".join(str(r) for r in rows[:MAX_ROWS])
    more = f" and {len(rows) - MAX_ROWS} more" if len(rows) > MAX_ROWS else ""
    return f"Sales file rows {shown}{more} ({len(rows)} row{'s' if len(rows) != 1 else ''})"


def _month(d: date) -> str:
    return d.strftime("%Y-%m")


def _full_months(start: date, end: date) -> set[str]:
    months, y, m = set(), start.year, start.month
    while (y, m) <= (end.year, end.month):
        last = calendar.monthrange(y, m)[1]
        if start <= date(y, m, 1) and end >= date(y, m, last):
            months.add(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def build_pricing(upload: SavedUpload | None, lines: Sequence[StoredLine]) -> PricingView:
    if upload is None:
        return PricingView("Pricing needs a sales file with one row per sale, including the item and the quantity.")
    if upload.kind is SalesKind.SUMMARY:
        return PricingView("This is a summary report (one row per period), so prices per item over time cannot be shown. "
                           "A detail export (one row per sale, with item and quantity) can.")
    lines = same_names(lines)
    sales = [l for l in lines if l.item and l.sale_date and not l.refund]
    if not sales:
        return PricingView("This file has no item names with dated sales, so prices cannot be shown.")

    discounts = _discounts(sales)
    by_item: dict[str, list[StoredLine]] = defaultdict(list)
    for l in sales:
        by_item[l.item].append(l)
    priced = {item: rows for item, rows in by_item.items() if all(l.quantity is not None and l.quantity > 0 for l in rows)}
    full = _full_months(upload.date_from, upload.date_to)
    one_percent, one_note = _one_percent(by_item, full)

    if not priced:
        return PricingView(None, no_quantity="This file has no quantity column (or some sales have no quantity), so "
                           "prices per item cannot be worked out. A sales export that includes quantity (Square item "
                           "sales, Toast item details) can.", discounts=discounts, one_percent=one_percent,
                           one_percent_note=one_note,
                           worth_testing=_often_discounted(by_item), findings=_findings(_often_discounted(by_item)))

    items = []
    for item, rows in priced.items():
        months: dict[str, list[StoredLine]] = defaultdict(list)
        for l in rows:
            months[_month(l.sale_date)].append(l)
        history, previous = [], None
        for m in sorted(months):
            amount = sum((l.amount for l in months[m]), ZERO)
            listed = sum((l.amount + (l.discount or ZERO) for l in months[m]), ZERO)  # the price set, before discounts
            qty = sum((l.quantity for l in months[m]), ZERO)
            price = _div(listed, qty)
            # Compared as whole products, not as divided prices: a move of exactly 5% must not be lost to a repeating decimal
            changed = (previous is not None and previous[0] > 0
                       and abs(listed * previous[1] - previous[0] * qty) >= CHANGE * previous[0] * qty)
            history.append(MonthPrice(m, _cents(price), qty, amount, changed, price))
            previous = (listed, qty)
        items.append(ItemHistory(item, sum((l.amount for l in rows), ZERO), tuple(history)))
    items.sort(key=lambda h: (-h.sales, h.item))

    open_months = sorted({_month(l.sale_date) for l in lines if l.sale_date} & full)
    changes = []
    for h in items:
        for i, mp in enumerate(h.months):
            if not mp.changed:
                continue
            # Whole months the file has sales in; a month without this item is a month it sold none, never skipped (2026-12-22)
            sold = {m.month: m.quantity for m in h.months}
            around = [m for m in open_months if m >= h.months[0].month]
            n = min(SIDE_MONTHS, sum(1 for m in around if m < mp.month), sum(1 for m in around if m >= mp.month))
            before = [m for m in around if m < mp.month][-n:] if n else []
            after = [m for m in around if m >= mp.month][:n]
            old = h.months[i - 1]
            changes.append(Change(h.item, mp.month, "up" if mp.exact > old.exact else "down",
                                  _pct1(abs(_div(mp.exact - old.exact, old.exact))), old.price, mp.price,
                                  tuple(before), tuple(sold.get(m, ZERO) for m in before),
                                  tuple(after), tuple(sold.get(m, ZERO) for m in after)))

    split, split_note = _split(priced, by_item, full)
    ideas = _rise_held(changes, priced) + _no_change(items, priced) + _often_discounted(by_item)
    return PricingView(None, "", tuple(items), tuple(changes), split, split_note, discounts, one_percent, one_note,
                       tuple(ideas), _findings(ideas))


def _discounts(sales: list[StoredLine]) -> Discounts | None:
    discounted = [l for l in sales if l.discount is not None and l.discount > 0]
    if not any(l.discount is not None for l in sales):
        return None
    total = sum((l.discount for l in discounted), ZERO)
    before = sum((l.amount for l in discounted), ZERO) + total
    per_item: dict[str, list[StoredLine]] = defaultdict(list)
    for l in sales:
        per_item[l.item].append(l)
    ranked = []
    for item, rows in per_item.items():
        off = [l for l in rows if l.discount is not None and l.discount > 0]
        if off:
            ranked.append(DiscountItem(item, sum((l.discount for l in off), ZERO),
                                       _pct1(_div(Decimal(len(off)), Decimal(len(rows))))))
    ranked.sort(key=lambda d: (-d.amount, d.item))
    return Discounts(_pct1(_div(Decimal(len(discounted)), Decimal(len(sales)))),
                     _pct1(_div(total, before)) if before > 0 else "0.0%", total, tuple(ranked[:5]),
                     _rows_text([l.source_row for l in discounted]))


def _one_percent(by_item: dict[str, list[StoredLine]], full: set[str]) -> tuple[tuple[OnePercent, ...], str]:
    months = sorted({_month(l.sale_date) for rows in by_item.values() for l in rows} & full)
    if not months:
        return (), "The \"1% more\" arithmetic needs at least one full month of sales."
    last = months[-1]
    totals = {item: sum((l.amount for l in rows if _month(l.sale_date) == last), ZERO) for item, rows in by_item.items()}
    top = sorted(((s, i) for i, s in totals.items() if s > 0), key=lambda t: (-t[0], t[1]))[:3]
    return (tuple(OnePercent(item, last, _cents(s * ONE_PERCENT)) for s, item in top),
            f"Arithmetic, not a forecast: 1% of what each item sold in {last}, assuming the same quantities and "
            "nothing else changing. It assumes what each item costs you, and any charges tied to sales (card fees, "
            "commission), stay the same; such charges would take part of the extra.")


def _split(priced: dict[str, list[StoredLine]], by_item: dict[str, list[StoredLine]],
           full: set[str]) -> tuple[Split | None, str]:
    months = sorted({_month(l.sale_date) for rows in priced.values() for l in rows} & full)
    if len(months) < 2:
        return None, "Explaining a change in sales needs two full months with item quantities."
    first, last = months[0], months[-1]

    def totals(month: str) -> dict[str, tuple[Decimal, Decimal]]:
        out: dict[str, tuple[Decimal, Decimal]] = {}
        for item, rows in priced.items():
            here = [l for l in rows if _month(l.sale_date) == month]
            if here:
                out[item] = (sum((l.amount for l in here), ZERO), sum((l.quantity for l in here), ZERO))
        return out

    t0, t1 = totals(first), totals(last)
    common = sorted(set(t0) & set(t1))
    new = sum((t1[i][0] for i in set(t1) - set(t0)), ZERO)
    dropped = sum((t0[i][0] for i in set(t0) - set(t1)), ZERO)
    r0 = sum((t0[i][0] for i in common), ZERO)
    r1 = sum((t1[i][0] for i in common), ZERO)
    q0 = sum((t0[i][1] for i in common), ZERO)
    q1 = sum((t1[i][1] for i in common), ZERO)
    volume = mix = price = ZERO
    if common and q0 > 0:
        old_price = {i: _div(t0[i][0], t0[i][1]) for i in common}
        at_old = sum((t1[i][1] * old_price[i] for i in common), ZERO)  # last month's quantities at first month's prices
        volume_raw = _div((q1 - q0) * r0, q0)  # more or fewer items at the old average price
        volume = _cents(volume_raw)
        price = _cents(r1 - at_old)
        mix = (r1 - r0) - volume - price  # the rest, so the three parts add up exactly
    rows = [l.source_row for rows in by_item.values() for l in rows if _month(l.sale_date) in (first, last)]
    return Split(first, last, r0 + dropped, r1 + new, volume, mix, price, new, dropped, _rows_text(rows)), ""


def _rise_held(changes: list[Change], priced: dict[str, list[StoredLine]]) -> list[Idea]:
    ideas = []
    for c in changes:
        if c.direction != "up" or not c.before:
            continue
        before = _div(sum(c.before, ZERO), Decimal(len(c.before)))
        after = _div(sum(c.after, ZERO), Decimal(len(c.after)))
        if before > 0 and after >= before * HELD:
            rows = [l.source_row for l in priced[c.item] if _month(l.sale_date) in c.before_months + c.after_months]
            ideas.append(Idea("rise_held", c.item,
                              f"After {c.item}'s price rose {c.move} in {c.month}, quantity held steady "
                              f"({_fmt(before)} a month before, {_fmt(after)} after). Consider testing a small rise on "
                              "similar items.",
                              f"average monthly quantity in the {len(c.after)} month(s) from the change vs the "
                              f"{len(c.before)} before; held = at least 90% of before", _rows_text(rows)))
    return ideas


def _no_change(items: list[ItemHistory], priced: dict[str, list[StoredLine]]) -> list[Idea]:
    ideas = []
    for h in items[:TOP_ITEMS]:
        first, last = h.months[0].exact, h.months[-1].exact
        # Small monthly moves can add up (five 4% rises = +21.67%), so the whole span must stay within 5% as well.
        if len(h.months) >= NO_CHANGE_MONTHS and not any(m.changed for m in h.months) \
                and first > 0 and abs(_div(last - first, first)) < CHANGE:
            span = money_text(last) if _cents(first) == _cents(last) else f"{money_text(first)} to {money_text(last)}"
            ideas.append(Idea("no_change", h.item,
                              f"{h.item} is one of your top sellers and its average price before discounts stayed within 5% "
                              f"over {len(h.months)} months ({span}). Consider testing a small rise.",
                              "monthly average price (sales before discounts / quantity) moved less than 5% every month, "
                              "and less than 5% from the first month to the last",
                              _rows_text([l.source_row for l in priced[h.item]])))
    return ideas


def _often_discounted(by_item: dict[str, list[StoredLine]]) -> list[Idea]:
    ideas = []
    for item in sorted(by_item):
        rows = by_item[item]
        off = [l for l in rows if l.discount is not None and l.discount > 0]
        if rows and _div(Decimal(len(off)), Decimal(len(rows))) > OFTEN_DISCOUNTED:
            ideas.append(Idea("often_discounted", item,
                              f"{item} is discounted on {_pct1(_div(Decimal(len(off)), Decimal(len(rows))))} of its "
                              "sales. Consider testing fewer discounts on it.",
                              "sales rows with a discount / all sales rows for this item",
                              _rows_text([l.source_row for l in off])))
    return ideas


def _findings(ideas: list[Idea]) -> tuple[Finding, ...]:
    out = []
    for rule in ("rise_held", "often_discounted"):
        idea = next((i for i in ideas if i.rule == rule), None)
        if idea is not None:
            out.append(Finding("pricing", "Pricing", idea.text, idea.formula, idea.source))
    return tuple(out)


def _fmt(q: Decimal) -> str:
    q = q.quantize(Decimal("0.1"))
    return str(q.normalize()) if q == q.to_integral_value() else str(q)


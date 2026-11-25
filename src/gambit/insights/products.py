"""Product analysis: the sales lines joined to the profit and loss (V1 item 1). Pure: no I/O, no float.

Each product gets its sales, refunds and discounts from the sales file. Its cost is *reported* when every sale line of the product
carries a product cost, otherwise *estimated* from the profit and loss (the cost of goods the P&L states for the months both
files cover, less the reported costs, spread by each product's share of sales), otherwise missing. The two files are also checked
against each other: a difference is shown, never hidden and never "fixed". Nothing is guessed silently: every limit is a warning."""

from __future__ import annotations

import calendar
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, getcontext
from typing import Any

from gambit.insights.chat import period_words
from gambit.insights.patterns import _dec, _Index, currency_context, money_text, report_currency
from gambit.sales_store.store import StoredLine

ZERO = Decimal(0)
MATCH_TOLERANCE = Decimal("0.02")   # the two files may differ by 2% of the P&L figure before it is called a mismatch
FLAT_BAND = Decimal("0.05")         # a month-on-month change inside +-5% is "flat"
MAX_EVIDENCE_ROWS = 8
MIN_SALE_LINES = 3                  # fewer sale lines than this and a product is not judged
LOSS_MARGIN_FACTOR = Decimal("0.5") # reduce: margin under half the margin of all products with a reported cost
REFUND_RATE_FIX = Decimal("0.15")   # fix: this share (or more) of gross sales was refunded
DISCOUNT_RATE_FIX = Decimal("0.20") # fix: this share (or more) of the pre-discount price was given away
MARGIN_GAP_FIX = Decimal("0.10")    # fix: margin this far under the overall margin (10 percentage points)


@dataclass(frozen=True, slots=True)
class ProductRow:
    name: str
    units: Decimal | None
    net_sales: Decimal
    refunds: Decimal
    discounts: Decimal | None
    cost: Decimal | None
    gross_profit: Decimal | None
    margin: Decimal | None            # gross profit / net sales; None when either is missing or sales are not positive
    profit_share: Decimal | None      # this product's share of the gross profit of all products with a profit figure
    basis: str                        # "reported" | "estimated" | "none"
    trend: str | None                 # "up" | "down" | "flat" over the last two complete months, None when it cannot be told
    source_rows: tuple[int, ...]
    rows_total: int
    sale_lines: int = 0
    action: str | None = None         # "grow" | "fix" | "monitor" | "reduce"; None when there is not enough data to say
    reasons: tuple[str, ...] = ()     # the figures behind the label, in the owner's words
    limits: tuple[str, ...] = ()      # what is missing or estimated and so limits the label


@dataclass(frozen=True, slots=True)
class Reconciliation:
    months: tuple[str, ...]           # the P&L periods both files cover
    sales_net: Decimal
    pl_net: Decimal
    net_difference: Decimal           # sales file minus P&L
    sales_cost: Decimal | None
    pl_cost: Decimal | None
    cost_difference: Decimal | None


@dataclass(frozen=True, slots=True)
class ProductAnalysis:
    products: tuple[ProductRow, ...]
    warnings: tuple[str, ...]
    reconciliation: Reconciliation | None
    currency: str

    def money(self, value: Decimal) -> str:
        return money_text(value, self.currency)


def _div(a: Decimal, b: Decimal) -> Decimal:
    return getcontext().divide(a, b)


def _key(item: str) -> str:
    return " ".join(item.split()).casefold()


def _month(day: date) -> tuple[int, int]:
    return day.year, day.month


def _trend(by_month: dict[tuple[int, int], Decimal], months: list[tuple[int, int]]) -> str | None:
    if len(months) < 2:
        return None
    before, last = by_month.get(months[-2], ZERO), by_month.get(months[-1], ZERO)
    if before <= 0:
        return None
    change = _div(last - before, before)
    return "up" if change > FLAT_BAND else "down" if change < -FLAT_BAND else "flat"


def _pct(fraction: Decimal) -> str:
    return f"{(fraction * 100).quantize(Decimal('0.1'))}%"


def _advise(row: ProductRow, overall_margin: Decimal | None, has_discount_figures: bool) -> ProductRow:
    """grow / fix / monitor / reduce for one product, with the figures that decided it. The first rule that applies wins:
    reduce, then fix, then grow, then monitor. Margin rules need a cost read from the file; an estimated cost is the same
    rate for every product, so it can say nothing about which product is better."""
    limits: list[str] = []
    if row.basis == "none":
        limits.append("There is no cost for this product (no product cost in the sales file and no profit and loss to estimate "
                      "from), so its profit and margin are unknown.")
    if row.basis == "stock":
        limits.append("Its cost is today's unit cost from your stock report times the units sold, so it can differ from what past "
                      "sales actually cost.")
    if row.basis == "estimated":
        limits.append("Its cost is an estimate spread from your profit and loss, so its margin was not used to judge it.")
    if row.discounts is None:
        limits.append("The sales file has no discount figures, so discounts were not considered.")
    if row.trend is None:
        limits.append("There are fewer than two complete months of sales, so no trend was used.")
    if row.basis == "none":
        return replace(row, action=None, reasons=("Not enough data to judge this product: its cost is missing.",), limits=tuple(limits))
    if row.sale_lines < MIN_SALE_LINES:
        return replace(row, action="monitor", reasons=(f"Too few sales to judge: {row.sale_lines} sale line(s) so far.",),
                       limits=tuple(limits))

    reasons: list[str] = []
    gross = row.net_sales + row.refunds
    refund_rate = _div(row.refunds, gross) if gross > 0 else ZERO
    gross_list = row.net_sales + row.refunds + (row.discounts or ZERO)
    discount_rate = _div(row.discounts, gross_list) if row.discounts and gross_list > 0 else ZERO
    use_margin = row.basis in ("reported", "stock") and row.margin is not None
    trend_words = {"up": "Sales rose in the last full month compared with the one before.",
                   "down": "Sales fell in the last full month compared with the one before.",
                   "flat": "Sales were about level in the last full month compared with the one before."}

    action = "monitor"
    if use_margin and row.gross_profit is not None and row.gross_profit <= 0:
        action = "reduce"
        reasons.append(f"It loses money: {money_text(row.net_sales)} of sales against {money_text(row.cost)} of cost "
                       f"leaves {money_text(row.gross_profit)}.")
    elif use_margin and overall_margin is not None and row.margin < overall_margin * LOSS_MARGIN_FACTOR and row.trend != "up":
        action = "reduce"
        reasons.append(f"Its margin is {_pct(row.margin)} against {_pct(overall_margin)} across your overall products, "
                       f"under half, and sales are not rising.")
    elif refund_rate >= REFUND_RATE_FIX:
        action = "fix"
        reasons.append(f"{_pct(refund_rate)} of its sales were refunded ({money_text(row.refunds)} of {money_text(gross)}).")
    elif discount_rate >= DISCOUNT_RATE_FIX:
        action = "fix"
        reasons.append(f"{_pct(discount_rate)} of its full price was given away in discounts ({money_text(row.discounts)}).")
    elif use_margin and overall_margin is not None and row.margin <= overall_margin - MARGIN_GAP_FIX:
        action = "fix"
        reasons.append(f"Its margin is {_pct(row.margin)}, well under your overall {_pct(overall_margin)}.")
    elif use_margin and overall_margin is not None and row.margin >= overall_margin and row.trend == "up":
        action = "grow"
        reasons.append(f"Its margin is {_pct(row.margin)}, at or above your overall {_pct(overall_margin)}.")
    if action == "monitor":
        if use_margin and overall_margin is not None:
            reasons.append(f"Its margin is {_pct(row.margin)} against {_pct(overall_margin)} for your overall products: no clear "
                           f"problem and no clear opportunity.")
        else:
            reasons.append("Nothing in its refunds, discounts or sales trend stands out.")
    if row.trend:
        reasons.append(trend_words[row.trend])
    return replace(row, action=action, reasons=tuple(reasons), limits=tuple(limits))


def _complete_months(lines: Sequence[StoredLine]) -> list[tuple[int, int]]:
    """The calendar months in the file, without the last one when the file stops before that month's last day."""
    days = [l.sale_date for l in lines if l.sale_date is not None]
    if not days:
        return []
    months = sorted({_month(d) for d in days})
    last_day = max(days)
    if last_day.day < calendar.monthrange(last_day.year, last_day.month)[1] and len(months) > 1:
        months = months[:-1]
    return months


def _pl_window(report: dict[str, Any] | None, first: date | None, last: date | None):
    """(P&L periods that overlap the sales dates, their net revenue, their cost of goods or None)."""
    if report is None or first is None or last is None or not report.get("metrics"):
        return [], None, None
    idx = _Index(report)
    periods = []
    for p in idx.periods:
        try:
            start, end = date.fromisoformat(str(p["start_date"])), date.fromisoformat(str(p["end_date"]))
        except ValueError:
            continue
        if start <= last and end >= first and idx.ok("net_revenue", p["period_id"]) is not None:
            periods.append((p, start, end, _dec(idx.ok("net_revenue", p["period_id"])),
                            idx.ok("cost_of_goods_sold", p["period_id"])))
    if not periods:
        return [], None, None
    costs = [c for *_, c in periods]
    cost_total = sum((_dec(c) for c in costs), ZERO) if all(c is not None for c in costs) else None
    return periods, sum((net for *_, net, _c in periods), ZERO), cost_total


def build_products(lines: Sequence[StoredLine], report: dict[str, Any] | None, currency: str = "USD",
                   stock_costs: Sequence[dict[str, Any]] | None = None) -> ProductAnalysis:
    with currency_context(report_currency(report) if report is not None and currency == "USD" else currency):
        return _build(lines, report, currency, stock_costs or ())


def _build(lines: Sequence[StoredLine], report: dict[str, Any] | None, currency: str,
           stock_costs: Sequence[dict[str, Any]]) -> ProductAnalysis:
    warnings: list[str] = []
    named = [l for l in lines if l.item and l.item.strip()]
    if not named:
        return ProductAnalysis((), ("This sales file has no product or item column, so there is nothing to break down by product.",),
                               None, currency)
    if len(named) < len(lines):
        warnings.append(f"{len(lines) - len(named)} sales lines have no product name and are left out of the product table.")

    dated = [l.sale_date for l in lines if l.sale_date is not None]
    first, last = (min(dated), max(dated)) if dated else (None, None)
    periods, pl_net, pl_cost = _pl_window(report, first, last)
    if report is not None and not periods:
        warnings.append("Your profit and loss and your sales file cover different time periods (they do not overlap), "
                        "so they were not joined.")

    def in_window(day: date | None) -> bool:
        return day is not None and any(start <= day <= end for _p, start, end, *_ in periods)

    groups: dict[str, list[StoredLine]] = {}
    for l in named:
        groups.setdefault(_key(l.item or ""), []).append(l)
    months = _complete_months(lines)

    prepared = []
    for members in groups.values():
        spelling = Counter(" ".join((m.item or "").split()) for m in members).most_common(1)[0][0]
        sales = [m for m in members if not m.refund]
        net = sum((m.amount for m in members), ZERO)
        refunds = -sum((m.amount for m in members if m.refund), ZERO)
        discounts = [m.discount for m in members if m.discount is not None]
        quantities = [m.quantity for m in sales]
        costs = [m.product_cost for m in sales]
        complete = bool(sales) and all(c is not None for c in costs)
        by_month: dict[tuple[int, int], Decimal] = {}
        for m in members:
            if m.sale_date is not None:
                by_month[_month(m.sale_date)] = by_month.get(_month(m.sale_date), ZERO) + m.amount
        rows = list(dict.fromkeys(m.source_row for m in members))
        prepared.append(dict(
            name=spelling, members=members, net=net, refunds=refunds,
            discounts=sum(discounts, ZERO) if discounts else None,
            units=sum(quantities, ZERO) if quantities and all(q is not None for q in quantities) else None,
            reported=sum((c for c in costs if c is not None), ZERO) if complete else None,
            partial=any(c is not None for c in costs) and not complete,
            sale_lines=len(sales), trend=_trend(by_month, months), rows=tuple(rows[:MAX_EVIDENCE_ROWS]), rows_total=len(rows)))

    # Stock cost: a product with no cost in the sales file takes the unit cost of the stock line with the same SKU or description,
    # times the units sold (a refund adds no units). It needs a quantity on every sale line, or the units are not known.
    index: dict[str, Decimal] = {}
    for entry in stock_costs:
        for name in (entry.get("sku"), entry.get("description")):
            if name and _key(str(name)):
                index.setdefault(_key(str(name)), Decimal(str(entry["cost"])))
    seeking = [p for p in prepared if p["reported"] is None]
    matched = no_quantity = 0
    for p in prepared:
        p["stock"], p["unit_cost"] = None, index.get(_key(p["name"])) if p["reported"] is None else None
        if p["unit_cost"] is not None:
            if p["units"] is None or not p["sale_lines"]:
                no_quantity += 1
            else:
                p["stock"], matched = p["units"] * p["unit_cost"], matched + 1

    # Estimate: what the P&L says the goods cost, less the costs already known, spread over the other products by sales.
    ratio: Decimal | None = None
    unpriced = [p for p in prepared if p["reported"] is None and p["stock"] is None]
    if unpriced and pl_cost is not None:
        window_net = lambda p: sum((m.amount for m in p["members"] if in_window(m.sale_date)), ZERO)
        covered = sum((sum((m.product_cost or ZERO for m in p["members"] if not m.refund and in_window(m.sale_date)), ZERO)
                       for p in prepared if p["reported"] is not None), ZERO) + sum(
            (p["unit_cost"] * sum((m.quantity for m in p["members"] if not m.refund and in_window(m.sale_date)), ZERO)
             for p in prepared if p["stock"] is not None), ZERO)
        base = sum((window_net(p) for p in unpriced), ZERO)
        pool = pl_cost - covered
        if base > 0 and pool >= 0:
            ratio = _div(pool, base)

    rows_out = []
    for p in prepared:
        if p["reported"] is not None:
            cost, basis = p["reported"], "reported"
        elif p["stock"] is not None:
            cost, basis = p["stock"], "stock"
        elif ratio is not None and p["net"] > 0:
            cost, basis = p["net"] * ratio, "estimated"
        else:
            cost, basis = None, "none"
        profit = p["net"] - cost if cost is not None else None
        margin = _div(profit, p["net"]) if profit is not None and p["net"] > 0 else None
        rows_out.append((p, cost, basis, profit, margin))

    total_profit = sum((r[3] for r in rows_out if r[3] is not None), ZERO)
    products = tuple(sorted((
        ProductRow(p["name"], p["units"], p["net"], p["refunds"], p["discounts"], cost, profit, margin,
                   _div(profit, total_profit) if profit is not None and total_profit > 0 else None, basis, p["trend"],
                   p["rows"], p["rows_total"], p["sale_lines"])
        for p, cost, basis, profit, margin in rows_out), key=lambda r: (-r.net_sales, r.name)))
    costed = [r for r in products if r.basis in ("reported", "stock") and r.gross_profit is not None]
    costed_sales = sum((r.net_sales for r in costed), ZERO)
    overall = _div(sum((r.gross_profit for r in costed), ZERO), costed_sales) if costed_sales > 0 else None
    has_discounts = any(r.discounts is not None for r in products)
    products = tuple(_advise(r, overall, has_discounts) for r in products)

    bases = {r.basis for r in products}
    if bases == {"none"}:
        warnings.append("No product costs were found, so profit and margin cannot be shown by product. Add a product cost "
                        "column to the sales file, or upload your profit and loss for the same months to get an estimate.")
    elif "estimated" in bases:
        warnings.append("Some product costs are an estimate: your profit and loss states the total cost of goods, which was "
                        "spread across products by their share of sales. A product that costs more or less than average to buy "
                        "will be off.")
    if stock_costs:
        total_seeking = len(seeking)
        if total_seeking:
            warnings.append(f"{matched} of {total_seeking} products without a cost in the sales file matched a line in your stock "
                            f"report (on SKU or description) and use its unit cost times the units sold.")
        if no_quantity:
            warnings.append(f"{no_quantity} matched product(s) have sale lines without a quantity, so their stock cost could not be "
                            "worked out.")
    if "none" in bases and bases != {"none"}:
        warnings.append("Some products have no cost figure, so their profit and margin are not shown.")
    partial = [p["name"] for p in prepared if p["partial"]]
    if partial:
        warnings.append(f"{len(partial)} product(s) have a cost on only some of their sale lines, so their cost was not used "
                        f"({', '.join(partial[:3])}{'…' if len(partial) > 3 else ''}).")
    if len(months) < 2:
        warnings.append("The sales file covers fewer than two complete months, so no sales trend is shown.")

    reconciliation = None
    if periods and pl_net is not None:
        window = [l for l in lines if in_window(l.sale_date)]
        sales_net = sum((l.amount for l in window), ZERO)
        costs_in = [l.product_cost for l in window if not l.refund and l.product_cost is not None]
        sales_cost = sum(costs_in, ZERO) if costs_in else None
        reconciliation = Reconciliation(
            tuple(period_words(p) for p, *_ in periods), sales_net, pl_net, sales_net - pl_net, sales_cost, pl_cost,
            sales_cost - pl_cost if sales_cost is not None and pl_cost is not None else None)
        label = ", ".join(reconciliation.months[:3]) + ("…" if len(reconciliation.months) > 3 else "")
        if pl_net > 0 and not Decimal("0.25") <= _div(sales_net, pl_net) <= 4:
            warnings.append(f"Your sales file is {'far smaller' if sales_net < pl_net else 'far larger'} than your profit and loss "
                            f"for {label} ({money_text(sales_net)} against {money_text(pl_net)}). These may be different "
                            f"businesses, or the sales file may cover only some of your sales. Check before relying on the "
                            f"comparison.")
        elif abs(reconciliation.net_difference) > abs(pl_net) * MATCH_TOLERANCE:
            warnings.append(f"Your sales file does not match your profit and loss for {label}: sales total "
                            f"{money_text(sales_net)}, the P&L's net revenue is {money_text(pl_net)} (difference "
                            f"{money_text(reconciliation.net_difference)}). Product figures use the sales file.")
        if reconciliation.cost_difference is not None and pl_cost and \
                abs(reconciliation.cost_difference) > abs(pl_cost) * MATCH_TOLERANCE:
            warnings.append(f"The product costs in your sales file do not match the P&L's cost of goods for {label}: "
                            f"{money_text(sales_cost)} against {money_text(pl_cost)}.")
    return ProductAnalysis(products, tuple(warnings), reconciliation, currency)

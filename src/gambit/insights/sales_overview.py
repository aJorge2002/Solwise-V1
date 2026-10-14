"""The sales overview (M6, spec section 6): fixed calculations over one saved upload. Every figure carries its formula
and its source rows (at most 20, with the full count, so a cut-short list is never presented as complete)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, getcontext

from gambit.sales_import.contracts import SalesKind
from gambit.sales_store.store import SavedUpload, StoredLine

MAX_EVIDENCE_ROWS = 20
TOP = 10
ZERO = Decimal("0")


@dataclass(frozen=True, slots=True)
class Figure:
    figure_id: str
    label: str
    value: Decimal | int
    formula: str
    source_rows: tuple[int, ...]
    rows_total: int


@dataclass(frozen=True, slots=True)
class Ranked:
    label: str
    amount: Decimal
    source_rows: tuple[int, ...]
    rows_total: int


@dataclass(frozen=True, slots=True)
class Overview:
    totals: tuple[Figure, ...]
    by_month: tuple[Ranked, ...]
    top_items: tuple[Ranked, ...]
    top_customers: tuple[Ranked, ...]
    repeat_customers: Figure | None
    no_customer_share: Figure | None
    cannot_support: tuple[str, ...]


def _rows(lines: Sequence[StoredLine]) -> tuple[tuple[int, ...], int]:
    rows = list(dict.fromkeys(l.source_row for l in lines))  # a refunded sale is two lines from one row: listed once
    return tuple(rows[:MAX_EVIDENCE_ROWS]), len(rows)


def _figure(figure_id: str, label: str, value: Decimal | int, formula: str, lines: Sequence[StoredLine]) -> Figure:
    shown, total = _rows(lines)
    return Figure(figure_id, label, value, formula, shown, total)


def _customer(l: StoredLine) -> str | None:
    if l.customer_name:
        return l.customer_name
    return f"Customer {l.customer_code:04d}" if l.customer_code is not None else None


def _ranked(groups: dict[str, list[StoredLine]], limit: int | None, by_label: bool = False) -> tuple[Ranked, ...]:
    items = [(label, sum((l.amount for l in group), ZERO), group) for label, group in groups.items()]
    items.sort(key=(lambda t: t[0]) if by_label else (lambda t: (-t[1], t[0])))
    out = []
    for label, amount, group in items[:limit] if limit else items:
        shown, total = _rows(group)
        out.append(Ranked(label, amount, shown, total))
    return tuple(out)


def build_overview(upload: SavedUpload, lines: Sequence[StoredLine]) -> Overview:
    sales = [l for l in lines if not l.refund]
    refunds = [l for l in lines if l.refund]
    discounted = [l for l in lines if l.discount is not None]
    taxed = [l for l in lines if l.tax is not None]
    tipped = [l for l in lines if l.tip is not None]
    totals = [
        _figure("gross_sales", "Sales before refunds", sum((l.amount for l in sales), ZERO),
                "sum of amount on rows that are not refunds", sales),
        _figure("refunds", "Refunds", sum((l.amount for l in refunds), ZERO), "sum of amount on refund rows", refunds),
        _figure("net_sales", "Net sales", sum((l.amount for l in lines), ZERO),
                "sales before refunds + refunds (tax and tips not included)", lines),
    ]
    if discounted:
        totals.append(_figure("discounts", "Discounts (already taken off net sales)",
                              sum((l.discount for l in discounted), ZERO), "sum of discount", discounted))
    if taxed:
        totals.append(_figure("tax", "Sales tax (kept separate)", sum((l.tax for l in taxed), ZERO), "sum of tax", taxed))
    if tipped:
        totals.append(_figure("tips", "Tips (kept separate)", sum((l.tip for l in tipped), ZERO), "sum of tips", tipped))

    months: dict[str, list[StoredLine]] = defaultdict(list)
    for l in lines:
        key = l.sale_date.strftime("%Y-%m") if l.sale_date else (
            f"{l.period_start.isoformat()} to {l.period_end.isoformat()}" if l.period_start and l.period_end else None)
        if key:
            months[key].append(l)
    items: dict[str, list[StoredLine]] = defaultdict(list)
    customers: dict[str, list[StoredLine]] = defaultdict(list)
    for l in lines:
        if l.item:
            items[l.item].append(l)
        if (name := _customer(l)) is not None:
            customers[name].append(l)

    repeat = None
    cannot: list[str] = []
    if upload.kind is SalesKind.DETAIL and customers:
        repeaters = [group for group in customers.values() if len({l.sale_date for l in group if l.sale_date}) > 1]
        repeat = _figure("repeat_customers", "Customers who bought on more than one day", len(repeaters),
                         "count of customers with purchases on 2 or more different dates",
                         [l for group in repeaters for l in group])
    elif upload.kind is SalesKind.SUMMARY:
        cannot.append("This is a summary report (one row per period), so it cannot show retention or monthly demand. "
                      "A detail export (one row per sale) can.")
    elif not customers:
        cannot.append("This file has no customer names or codes, so it cannot show retention.")

    no_customer = [l for l in lines if _customer(l) is None]
    share = None
    net = sum((l.amount for l in lines), ZERO)
    if lines and net:
        # Decimal division through the context (the insights package allows no "/" operator: no float can slip in).
        percent = getcontext().divide(sum((l.amount for l in no_customer), ZERO) * 100, net)
        share = _figure("no_customer_share", "Share of net sales with no customer", percent.quantize(Decimal("0.1")),
                        "net sales on rows with no customer / net sales x 100", no_customer)
    return Overview(tuple(totals), _ranked(months, None, by_label=True), _ranked(items, TOP), _ranked(customers, TOP),
                    repeat, share, tuple(cannot))

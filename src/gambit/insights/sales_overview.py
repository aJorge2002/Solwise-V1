"""The sales overview (M6, spec section 6): fixed calculations over one saved upload. Every figure carries its formula
and its source rows (at most 20, with the full count, so a cut-short list is never presented as complete)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, getcontext

from gambit.insights.sales_basis import SalesBasis, basis_of
from gambit.insights.sales_lines import same_names
from gambit.sales_import.contracts import SalesKind
from gambit.sales_store.store import SavedUpload, StoredLine

MAX_EVIDENCE_ROWS = 20
TOP = 10
ZERO = Decimal("0")


@dataclass(frozen=True, slots=True)
class Figure:
    figure_id: str
    label: str
    value: Decimal | int | None      # None: not provided by the file (shown as "Not provided", never as zero)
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
    basis: SalesBasis = SalesBasis("standard", None)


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


def _shipping_in_amount(sales: Sequence[StoredLine]) -> bool:
    """True when the file's own amounts include the shipping the buyer paid: gross - discount + shipping = amount on every sale
    line that has a gross and some shipping (2026-10-19, owner's e-commerce export). Never row by row; a blank is no proof."""
    checked = [l for l in sales if l.gross_amount is not None and l.shipping]
    return bool(checked) and all(l.gross_amount - (l.discount or ZERO) + l.shipping == l.amount for l in checked)


def build_overview(upload: SavedUpload, lines: Sequence[StoredLine]) -> Overview:
    lines = same_names(lines)
    sales = [l for l in lines if not l.refund]
    refunds = [l for l in lines if l.refund]
    basis = basis_of(upload)
    refunds_provided = bool(refunds) or bool(basis.refunds_provided)
    kind = basis.kind
    net_value = sum((l.amount for l in lines), ZERO)
    totals: list[Figure] = []
    if refunds_provided or kind == "standard":
        totals.append(_figure("gross_sales", "Sales before refunds", sum((l.amount for l in sales), ZERO),
                              "sum of amount on rows that are not refunds", sales))
    if refunds_provided:
        totals.append(_figure("refunds", "Refunds", sum((l.amount for l in refunds), ZERO), "sum of amount on refund rows", refunds))
    else:
        totals.append(Figure("refunds", "Refunds", None, "this file has no refund amounts, refund column or refund rows, so "
                             "refunds are not provided (that is not the same as zero)", (), 0))
    formula = {
        "standard": "sales before refunds + refunds (tax and tips not included)" if refunds_provided
                    else "sum of amount (tax and tips not included); this file has no refund data",
        "unresolved": "sum of the recorded order total on the orders counted; the file does not say what it includes, and "
                      "has no refund data",
        "order_total": "sum of (recorded order total - tax - shipping) on the orders counted"
                       + ("" if refunds_provided else "; this file has no refund data, so any refunds are not taken off"),
        "merchandise": "sum of the amount column (tax and shipping are on top and not subtracted again)"
                       + ("" if refunds_provided else "; this file has no refund data, so any refunds are not taken off"),
    }[kind]
    totals.append(_figure("net_sales", basis.sales_label + ("" if kind == "standard" or refunds_provided or kind == "unresolved"
                                                           else " (before any refunds not reported)"), net_value, formula, lines))
    if kind == "order_total":
        recorded = [l for l in lines if l.order_total is not None]
        totals.append(_figure("recorded_order_total", "Recorded order total (tax and shipping included)",
                              sum((l.order_total for l in recorded), ZERO), "sum of the recorded order total", recorded))
    discounted = [l for l in lines if l.discount is not None]
    if discounted:
        totals.append(_figure("discounts", "Discounts (already taken off net sales)" if kind == "standard" else "Discounts",
                              sum((l.discount for l in discounted), ZERO), "sum of discount", discounted))
    taxed = [l for l in lines if l.tax is not None]
    tax_label, shipping_label = {
        "standard": ("Sales tax (kept separate)", "Shipping charged (kept separate)"),
        "merchandise": ("Sales tax (kept separate)", "Shipping charged (kept separate)"),
        "order_total": ("Tax (inside the order total)", "Shipping (inside the order total)"),
        "unresolved": ("Tax (as listed)", "Shipping (as listed)"),
    }[kind]
    if taxed:
        totals.append(_figure("tax", tax_label, sum((l.tax for l in taxed), ZERO), "sum of tax", taxed))
    shipped = [l for l in lines if l.shipping is not None]
    if shipped:
        if kind == "standard" and _shipping_in_amount(sales):
            shipping_label = "Shipping charged (included in net sales)"
        totals.append(_figure("shipping", shipping_label, sum((l.shipping for l in shipped), ZERO), "sum of shipping", shipped))
    tipped = [l for l in lines if l.tip is not None]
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
        repeaters = [group for group in customers.values() if len({l.sale_date for l in group if l.sale_date and not l.refund}) > 1]
        repeat = _figure("repeat_customers", "Customers who bought on more than one day", len(repeaters),
                         "count of customers with purchases on 2 or more different dates (a refund is not a purchase); customers are matched on the name or "
                         "code in the file, and names are not guaranteed to be unique customers",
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
        share = _figure("no_customer_share", f"Share of {basis.sales_noun} with no customer", percent.quantize(Decimal("0.1")) + 0,
                        f"{basis.sales_noun} on rows with no customer / {basis.sales_noun} x 100", no_customer)
    return Overview(tuple(totals), _ranked(months, None, by_label=True), _ranked(items, TOP), _ranked(customers, TOP),
                    repeat, share, tuple(cannot), basis)

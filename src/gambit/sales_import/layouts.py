"""Known sales export layouts, recognised by exact headings (spec section 4.1). Add a layout from an owner's real
sample by copying its heading row into a new LayoutSpec and a synthetic fixture (plan Task 4, Step 6).

Clover and Xero layouts are not here yet: their column lists could not be confirmed. They are added from the
owner's real samples (spec D8)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType

from gambit.books_import.grid import Grid
from gambit.books_import.values import parse_period
from gambit.sales_import.contracts import Field, SalesKind
from gambit.sales_import.values import read_money

F = Field


@dataclass(frozen=True, slots=True)
class LayoutSpec:
    layout_id: str
    label: str
    kind: SalesKind
    headings: Mapping[str, Field | None]
    required: frozenset[str]
    customer_from_groups: bool = False
    period_from_title: bool = False
    title_words: str | None = None  # must appear in a row above the headings (casefolded): tells a QuickBooks sales
    # report from a QuickBooks profit and loss, whose single "Total" column looks the same


@dataclass(frozen=True, slots=True)
class LayoutMatch:
    layout_id: str
    label: str
    kind: SalesKind
    header_row: int
    columns: Mapping[int, Field]
    customer_from_groups: bool
    period: tuple[date, date] | None
    # 2026-10-15: a role two or more headings name equally (Total and Net Sales); none of them is used until the owner
    # picks one, and only these candidates are offered
    ambiguous: Mapping[Field, tuple[int, ...]] = MappingProxyType({})


def _spec(layout_id, label, kind, headings, required, **flags) -> LayoutSpec:
    return LayoutSpec(layout_id, label, kind, MappingProxyType({k.casefold(): v for k, v in headings.items()}),
                      frozenset(r.casefold() for r in required), **flags)


LAYOUTS: tuple[LayoutSpec, ...] = (
    _spec("shopify_orders", "Shopify orders", SalesKind.DETAIL, {
        "Name": F.ORDER_ID, "Created at": F.SALE_DATE, "Total": F.AMOUNT,
        "Taxes": F.TAX, "Discount Amount": F.DISCOUNT, "Financial Status": F.STATUS,
    }, {"Name", "Financial Status", "Created at", "Currency", "Subtotal", "Shipping", "Taxes", "Total",
        "Lineitem quantity", "Lineitem name", "Lineitem price"}),
    # 2026-10-17: an order history report with Price, Tax and Shipping columns. Which of them Price includes is NOT stated by the
    # file; the reader asks (non-blocking) and until it is answered the amount is the recorded order total, never "net sales".
    _spec("order_history_price_tax_shipping", "Order history (Price, Tax, Shipping)", SalesKind.DETAIL, {
        "Order ID": F.ORDER_ID, "Date": F.SALE_DATE, "Buyer": F.CUSTOMER_NAME, "Price": F.AMOUNT, "Tax": F.TAX,
        "Shipping": F.SHIPPING, "Products": F.ITEM, "Quantity": F.QUANTITY, "Order status": F.STATUS,
    }, {"Order ID", "Date", "Buyer", "Price", "Tax", "Shipping", "Products", "Order status"}),
    _spec("square_item_sales", "Square item sales", SalesKind.DETAIL, {
        "Date": F.SALE_DATE, "Category": F.ITEM_CATEGORY, "Item": F.ITEM, "Qty": F.QUANTITY,
        "Gross Sales": F.GROSS_AMOUNT, "Discounts": F.DISCOUNT, "Net Sales": F.AMOUNT, "Tax": F.TAX,
        "Transaction ID": F.ORDER_ID, "Event Type": F.STATUS, "Location": F.LOCATION, "Customer Name": F.CUSTOMER_NAME,
        "Channel": F.CHANNEL,
    }, {"Date", "Item", "Qty", "Net Sales", "Event Type", "Price Point Name"}),
    _spec("square_transactions", "Square transactions", SalesKind.DETAIL, {
        "Date": F.SALE_DATE, "Gross Sales": F.GROSS_AMOUNT, "Discounts": F.DISCOUNT, "Net Sales": F.AMOUNT,
        "Tax": F.TAX, "Tip": F.TIP, "Transaction ID": F.ORDER_ID, "Event Type": F.STATUS, "Location": F.LOCATION,
        "Customer Name": F.CUSTOMER_NAME, "Channel": F.CHANNEL,
    }, {"Date", "Net Sales", "Total Collected", "Event Type"}),
    _spec("toast_item_details", "Toast item selection details", SalesKind.DETAIL, {
        "Location": F.LOCATION, "Order Id": F.ORDER_ID, "Order Date": F.SALE_DATE, "Dining Option": F.CHANNEL,
        "Menu Item": F.ITEM, "Sales Category": F.ITEM_CATEGORY, "Gross Price": F.GROSS_AMOUNT,
        "Discount": F.DISCOUNT, "Net Price": F.AMOUNT, "Qty": F.QUANTITY, "Tax": F.TAX, "Void?": F.STATUS,
    }, {"Order Id", "Order Date", "Menu Item", "Net Price", "Void?"}),
    _spec("qb_sales_by_customer_detail", "QuickBooks sales by customer (detail)", SalesKind.DETAIL, {
        "Date": F.SALE_DATE, "Num": F.ORDER_ID, "Product/Service": F.ITEM, "Qty": F.QUANTITY,
        "Sales Price": F.UNIT_PRICE, "Amount": F.AMOUNT, "Transaction Type": None, "Memo/Description": None,
        "Balance": None,
    }, {"Date", "Transaction Type", "Num", "Product/Service", "Amount", "Balance"}, customer_from_groups=True,
        title_words="sales by customer"),
    _spec("qb_sales_by_customer_summary", "QuickBooks sales by customer (summary)", SalesKind.SUMMARY, {
        "": F.CUSTOMER_NAME, "Total": F.AMOUNT,
    }, {"", "Total"}, period_from_title=True, title_words="sales by customer"),
    _spec("qb_sales_by_item_summary", "QuickBooks sales by product/service (summary)", SalesKind.SUMMARY, {
        "": F.ITEM, "Quantity": F.QUANTITY, "Amount": F.AMOUNT, "% of Sales": None, "Avg Price": None,
        "COGS": None, "Gross Margin": None, "Gross Margin %": None,
    }, {"", "Quantity", "Amount", "% of Sales"}, period_from_title=True, title_words="sales by product"),
)


def _title_period(grid: Grid, header_index: int) -> tuple[date, date] | None:
    for row in grid.rows[:header_index]:
        for cell in row:
            parsed = parse_period(cell.strip()) if cell.strip() else None
            if parsed is not None and parsed.kind == "exact":
                return parsed.start, parsed.end
    return None


def recognise(grid: Grid) -> LayoutMatch | None:
    for index, row in enumerate(grid.rows[:30]):
        cells = [c.strip().casefold() for c in row]
        present = set(cells)
        for spec in LAYOUTS:
            if not spec.required <= present:
                continue
            if "" in spec.required and cells[0] != "":
                continue
            if len({c for c in cells if c}) != sum(1 for c in cells if c):   # repeated headings: not this layout
                continue
            if spec.title_words and not any(spec.title_words in cell.casefold() for r in grid.rows[:index] for cell in r):
                continue
            columns = {i: spec.headings[c] for i, c in enumerate(cells)
                       if c in spec.headings and spec.headings[c] is not None and (c or i == 0)}
            period = _title_period(grid, index) if spec.period_from_title else None
            return LayoutMatch(spec.layout_id, spec.label, spec.kind, index + 1, MappingProxyType(columns),
                               spec.customer_from_groups, period)
    return _from_plain_headings(grid)


ASK_WHEN_AMBIGUOUS = frozenset({F.SALE_DATE, F.AMOUNT, F.GROSS_AMOUNT, F.DISCOUNT, F.REFUND_AMOUNT, F.QUANTITY,
                                F.UNIT_PRICE, F.STATUS})
_CUSTOMER_IDS = ("customer id", "customer number", "customer no", "client id")

# 2026-10-12: a sales export from any system, recognised from ordinary column headings (the owner still confirms every
# column on the check page). Only exact headings, one field each; a "Discount" written as rates is turned into money
# off per row by the reader (quantity x unit price x rate). Pipeline, bill and lead files have no sale date heading here ("Close Date", "Inv Date",
# "Scan Time" are deliberately absent), so they are never read as sales.
PLAIN_HEADINGS: Mapping[str, Field] = MappingProxyType({
    **dict.fromkeys(("date", "order date", "sale date", "sales date", "transaction date", "invoice date"), F.SALE_DATE),
    # 2026-10-15: a month column names the period of a summary row ("2026-01", "Jan 2026"; read by read_month). Only used
    # when the row has no sale date heading: in a detail export ("Order Date", "Month", ...) Month stays unused.
    **dict.fromkeys(("month", "period", "sales month"), F.PERIOD_START),
    **dict.fromkeys(("order #", "order no", "order no.", "order number", "order id", "invoice #", "invoice number",
                     "receipt no", "receipt number", "transaction id"), F.ORDER_ID),
    **dict.fromkeys(("customer", "customer name", "client", "client name"), F.CUSTOMER_NAME),
    # 2026-10-15: an id identifies the customer as well as a name does (repeat customers); a name wins when both are there
    **dict.fromkeys(_CUSTOMER_IDS, F.CUSTOMER_NAME),
    **dict.fromkeys(("sku", "item", "item name", "product", "product name", "product title", "product/service",
                     "product / service", "product or service", "products and services", "service"), F.ITEM),
    **dict.fromkeys(("category", "product category", "item category", "product type", "revenue account", "revenue category",
                     "sales category", "income account"), F.ITEM_CATEGORY),
    **dict.fromkeys(("qty", "quantity", "units", "units sold", "quantity sold", "net units", "net units sold", "net quantity"),
                    F.QUANTITY),   # "net units" (after refunds): owner's HarborPine export, 2026-10-19; "units ordered" stays unread
    **dict.fromkeys(("unit price", "price each", "sales price", "price per unit", "item price"), F.UNIT_PRICE),
    # "net revenue" is net sales; plain "revenue" is not listed: it could be before or after discounts and refunds
    **dict.fromkeys(("line total", "net amount", "net sales", "net revenue", "net total", "line amount", "amount", "total",
                     "sale amount", "total sales", "sales total", "total amount", "sale total", "sales amount",
                     "net product sales", "net item sales", "net merchandise sales"), F.AMOUNT),
    **dict.fromkeys(("gross amount", "gross sales", "gross revenue", "gross product sales", "gross item sales",
                     "gross merchandise sales"), F.GROSS_AMOUNT),
    **dict.fromkeys(("discount", "discounts", "discount amount", "total discounts", "discount total"), F.DISCOUNT),  # a rate column is read as money off
    # "refund" and "refunded" alone are left out: they are often a yes/no marker, not money
    **dict.fromkeys(("refund amount", "refunded amount", "amount refunded", "refunds", "total refunds", "refund total",
                     "product refunds", "item refunds"), F.REFUND_AMOUNT),
    # tax the buyer paid on top: never revenue, kept apart (2026-10-19)
    **dict.fromkeys(("sales tax", "sales tax collected", "tax collected", "vat collected", "gst collected"), F.TAX),
    **dict.fromkeys(("product cost", "item cost", "line cost", "cogs", "cost of goods", "cost of goods sold", "product costs"),
                    F.PRODUCT_COST),   # what the goods cost the owner; a bare "cost" is left out (it could be a unit cost or a fee)
    # shipping the buyer paid; "shipping cost" is left out (it is usually what the seller paid)
    **dict.fromkeys(("shipping", "shipping amount", "shipping charged", "shipping paid", "shipping revenue", "shipping income",
                     "shipping charges", "delivery charge", "delivery charges", "shipping collected"), F.SHIPPING),
    **dict.fromkeys(("status", "order status", "payment status", "financial status"), F.STATUS),
    **dict.fromkeys(("channel", "sales channel"), F.CHANNEL),
    **dict.fromkeys(("region", "location", "store", "branch"), F.LOCATION),
})


# A currency mark on a heading says what the amounts are written in, not what they are: "Net Sales ($)", "NET SALES (USD)",
# "Net Sales £" and "Net Sales [€]" all name net sales (2026-10-15, owner's e-commerce export). Only a currency sign or code
# is removed; any other bracketed word ("Created (UTC)") stays, so it can never turn into a known heading.
_CURRENCY_MARK = re.compile(r"[(\[]\s*(?:[$£€]|usd|gbp|eur|cad|aud)\s*[)\]]|(?:^|\s)[$£€](?=\s|$)|\s(?:usd|gbp|eur)$")


def _plain_heading(text: str) -> str:
    """Normalise separators and currency marks commonly emitted by exporters, without fuzzy matching. Separators become
    spaces FIRST, so "net_sales_usd" loses its currency code the same way "Net Sales (USD)" does (2026-10-15)."""
    spaced = re.sub(r"[_-]+", " ", text.casefold().strip())
    return " ".join(_CURRENCY_MARK.sub(" ", spaced).split())


plain_heading = _plain_heading

# When two headings name one role, the one that names it more plainly is used and the other is left unused, never a guess
# between equals: a product name over its SKU code, a customer name over a customer id (2026-10-15).
_SECONDARY: Mapping[Field, frozenset[str]] = MappingProxyType({
    F.ITEM: frozenset({"sku"}), F.CUSTOMER_NAME: frozenset(_CUSTOMER_IDS),
})


def prefer_plain(normalised: list[str], fields: list[Field | None]) -> list[Field | None]:
    """``fields`` with a secondary heading (SKU, customer id) unset when exactly one primary heading names the same role."""
    out = list(fields)
    for role, secondary in _SECONDARY.items():
        claim = [i for i, f in enumerate(out) if f is role]
        primary = [i for i in claim if normalised[i] not in secondary]
        if len(claim) > 1 and len(primary) == 1:
            out = [None if i in claim and i != primary[0] else f for i, f in enumerate(out)]
    return out


_PROOF_MIN_ROWS = 3


def _amount_column_proved(grid: Grid, header_index: int, columns: Mapping[int, Field]) -> int | None:
    """Step 14: with quantity and unit price named and no discount, refund or amount column, the one other column whose value
    equals quantity x unit price (to the cent) on EVERY filled row, over at least three rows, is the amount. Two such
    columns, a blank or a disagreeing row, or a competing money column means no proof (the owner chooses)."""
    named = set(columns.values())
    if F.QUANTITY not in named or F.UNIT_PRICE not in named or named & {F.AMOUNT, F.DISCOUNT, F.REFUND_AMOUNT, F.GROSS_AMOUNT}:
        return None
    q_col = next(i for i, f in columns.items() if f is F.QUANTITY)
    p_col = next(i for i, f in columns.items() if f is F.UNIT_PRICE)
    body = [r for r in grid.rows[header_index + 1:] if any(c.strip() for c in r)]
    if len(body) < _PROOF_MIN_ROWS:
        return None
    expected = []
    for row in body:
        q, price = read_money(row[q_col]), read_money(row[p_col])
        if q.kind != "number" or price.kind != "number":
            return None
        expected.append(q.value * price.value)
    proved = []
    for c in range(grid.width):
        if c in columns:
            continue
        values = [read_money(row[c]) if c < len(row) else None for row in body]
        if all(v is not None and v.kind == "number" and abs(v.value - e) <= 0.01 for v, e in zip(values, expected)):
            proved.append(c)
    return proved[0] if len(proved) == 1 else None


_AMBIGUOUS_REFUND = frozenset({"refund", "refunded"})


def _refund_column_is_money(grid: Grid, header_index: int, col: int) -> bool:
    """2026-10-15: plain "refund"/"refunded" is often a yes/no marker, so it names the refund amount only when every filled
    cell below the heading reads as money, at least 3 are filled, and it is not a 0/1 flag column (some value is not 0 or 1)."""
    values = []
    for row in grid.rows[header_index + 1:]:
        cell = row[col].strip() if col < len(row) else ""
        if not cell:
            continue
        money = read_money(cell)
        if money.kind != "number":
            return False
        values.append(money.value)
    return len(values) >= 3 and any(v not in (0, 1) for v in values)


def _from_plain_headings(grid: Grid) -> LayoutMatch | None:
    for index, row in enumerate(grid.rows[:30]):
        columns: dict[int, Field] = {}
        normalised = [_plain_heading(cell) for cell in row]
        # Product Name identifies what was sold more clearly than SKU (and a customer name more than an id). When both are
        # present, retain the name and leave the code unused; alone, it is used. Other duplicate roles are still ambiguous.
        fields = prefer_plain(normalised, [PLAIN_HEADINGS.get(cell) for cell in normalised])
        fields = [F.REFUND_AMOUNT if cell in _AMBIGUOUS_REFUND and _refund_column_is_money(grid, index, i) else f
                  for i, (cell, f) in enumerate(zip(normalised, fields))]
        if F.SALE_DATE in fields:   # a month beside a sale date describes the sale, it is not the period (2026-10-15)
            fields = [None if f is F.PERIOD_START else f for f in fields]
        claims: dict[Field, list[int]] = {}
        for i, f in enumerate(fields):
            if f is not None:
                claims.setdefault(f, []).append(i)
        # Two columns that claim one role: neither is used. A material role (money, date, quantity, status) is asked
        # about with only those columns offered; any other (two category columns) is simply left unused.
        columns = {c[0]: f for f, c in claims.items() if len(c) == 1}
        ambiguous = {f: tuple(c) for f, c in claims.items() if len(c) > 1 and f in ASK_WHEN_AMBIGUOUS}
        found = set(columns.values()) | set(ambiguous)
        if F.SALE_DATE in found and F.AMOUNT in found and found & {F.ITEM, F.CUSTOMER_NAME}:
            return LayoutMatch("generic_headings", "standard sales", SalesKind.DETAIL, index + 1,
                               MappingProxyType(columns), False, None, MappingProxyType(ambiguous))
        if F.SALE_DATE in found and found & {F.ITEM, F.CUSTOMER_NAME} and F.AMOUNT not in found:
            proved = _amount_column_proved(grid, index, columns)
            if proved is not None:
                return LayoutMatch("generic_headings_proved", "standard sales (amount proved by quantity x unit price)",
                                   SalesKind.DETAIL, index + 1, MappingProxyType({**columns, proved: F.AMOUNT}), False, None,
                                   MappingProxyType(ambiguous))
        # 2026-10-15: one row per month. Needs a sales-shaped column beside the amount, so a long-format profit and loss
        # (period, account, amount) is never taken for a sales summary.
        if (F.PERIOD_START in found and F.SALE_DATE not in found and F.AMOUNT in found
                and found & {F.GROSS_AMOUNT, F.DISCOUNT, F.REFUND_AMOUNT, F.ITEM, F.CUSTOMER_NAME, F.QUANTITY, F.UNIT_PRICE}):
            return LayoutMatch("generic_monthly_summary", "monthly sales summary", SalesKind.SUMMARY, index + 1,
                               MappingProxyType(columns), False, None, MappingProxyType(ambiguous))
    return None

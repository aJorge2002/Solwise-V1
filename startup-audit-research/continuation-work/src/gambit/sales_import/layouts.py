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


def _spec(layout_id, label, kind, headings, required, **flags) -> LayoutSpec:
    return LayoutSpec(layout_id, label, kind, MappingProxyType({k.casefold(): v for k, v in headings.items()}),
                      frozenset(r.casefold() for r in required), **flags)


LAYOUTS: tuple[LayoutSpec, ...] = (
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


# 2026-10-12: a sales export from any system, recognised from ordinary column headings (the owner still confirms every
# column on the check page). Only exact headings, one field each; a "Discount" written as rates is turned into money
# off per row by the reader (quantity x unit price x rate). Pipeline, bill and lead files have no sale date heading here ("Close Date", "Inv Date",
# "Scan Time" are deliberately absent), so they are never read as sales.
PLAIN_HEADINGS: Mapping[str, Field] = MappingProxyType({
    **dict.fromkeys(("date", "order date", "sale date", "sales date", "transaction date", "invoice date"), F.SALE_DATE),
    **dict.fromkeys(("order #", "order no", "order no.", "order number", "order id", "invoice #", "invoice number",
                     "receipt no", "receipt number", "transaction id"), F.ORDER_ID),
    **dict.fromkeys(("customer", "customer name", "client", "client name"), F.CUSTOMER_NAME),
    **dict.fromkeys(("sku", "item", "item name", "product", "product name", "product/service"), F.ITEM),
    **dict.fromkeys(("category", "product category", "item category"), F.ITEM_CATEGORY),
    **dict.fromkeys(("qty", "quantity", "units", "units sold"), F.QUANTITY),
    **dict.fromkeys(("unit price", "price each", "sales price"), F.UNIT_PRICE),
    **dict.fromkeys(("line total", "net amount", "net sales", "line amount", "amount", "total", "sale amount"), F.AMOUNT),
    **dict.fromkeys(("gross amount", "gross sales"), F.GROSS_AMOUNT),
    **dict.fromkeys(("discount", "discounts", "discount amount"), F.DISCOUNT),  # a rate column is read as money off
    **dict.fromkeys(("refund amount", "refunded amount", "amount refunded"), F.REFUND_AMOUNT),
    **dict.fromkeys(("status", "order status", "payment status", "financial status"), F.STATUS),
    **dict.fromkeys(("channel", "sales channel"), F.CHANNEL),
    **dict.fromkeys(("region", "location", "store", "branch"), F.LOCATION),
})


def _plain_heading(text: str) -> str:
    """Normalise separators commonly emitted by CSV exporters, without fuzzy matching."""
    return " ".join(re.sub(r"[_-]+", " ", text.casefold()).split())


def _from_plain_headings(grid: Grid) -> LayoutMatch | None:
    for index, row in enumerate(grid.rows[:30]):
        columns: dict[int, Field] = {}
        normalised = [_plain_heading(cell) for cell in row]
        fields = [PLAIN_HEADINGS.get(cell) for cell in normalised]
        # Product Name identifies what was sold more clearly than SKU. When both are present, retain the name and
        # leave SKU unused; with SKU alone, it remains the item. Other duplicate roles are still ambiguous.
        item_columns = [i for i, field in enumerate(fields) if field is F.ITEM]
        named_items = [i for i in item_columns if normalised[i] != "sku"]
        if len(item_columns) > 1 and len(named_items) == 1:
            fields = [None if i in item_columns and i != named_items[0] else field for i, field in enumerate(fields)]
        if len([f for f in fields if f]) != len({f for f in fields if f}):
            continue  # two columns claim one field: not a heading row Solwise can read alone
        columns = {i: f for i, f in enumerate(fields) if f is not None}
        found = set(columns.values())
        if F.SALE_DATE in found and F.AMOUNT in found and found & {F.ITEM, F.CUSTOMER_NAME}:
            return LayoutMatch("generic_headings", "standard sales", SalesKind.DETAIL, index + 1,
                               MappingProxyType(columns), False, None)
    return None

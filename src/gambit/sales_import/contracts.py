"""Contracts for the sales importer (M6). Pure data: no I/O.

A sales file becomes ``SalesLine`` rows in one standard format (spec section 3). The importer never guesses:
whatever it cannot decide becomes a ``Question``; whatever it cannot read becomes a ``Problem``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType


class SalesKind(StrEnum):
    DETAIL = "detail"
    SUMMARY = "summary"


class ImportStatus(StrEnum):
    READY = "ready"
    NEEDS_ANSWERS = "needs_answers"
    REFUSED = "refused"


class Field(StrEnum):
    SALE_DATE = "sale_date"
    PERIOD_START = "period_start"
    PERIOD_END = "period_end"
    AMOUNT = "amount"
    GROSS_AMOUNT = "gross_amount"
    DISCOUNT = "discount"
    TAX = "tax"
    TIP = "tip"
    REFUND = "refund"
    REFUND_AMOUNT = "refund_amount"
    STATUS = "status"
    QUANTITY = "quantity"
    UNIT_PRICE = "unit_price"
    ITEM = "item"
    ITEM_CATEGORY = "item_category"
    CUSTOMER_NAME = "customer_name"
    ORDER_ID = "order_id"
    CHANNEL = "channel"
    LOCATION = "location"
    PRODUCT_COST = "product_cost"
    SHIPPING = "shipping"


MONEY_FIELDS = frozenset({Field.AMOUNT, Field.GROSS_AMOUNT, Field.DISCOUNT, Field.TAX, Field.TIP, Field.UNIT_PRICE,
                          Field.REFUND_AMOUNT, Field.PRODUCT_COST, Field.SHIPPING})
NUMBER_FIELDS = MONEY_FIELDS | {Field.QUANTITY}
DATE_FIELDS = frozenset({Field.SALE_DATE, Field.PERIOD_START, Field.PERIOD_END})
TEXT_FIELDS = frozenset({Field.ITEM, Field.ITEM_CATEGORY, Field.CUSTOMER_NAME, Field.ORDER_ID, Field.CHANNEL,
                         Field.LOCATION, Field.STATUS, Field.REFUND})

FIELD_LABELS: Mapping[Field, str] = MappingProxyType({
    Field.SALE_DATE: "Date of sale", Field.PERIOD_START: "Period start", Field.PERIOD_END: "Period end",
    Field.AMOUNT: "Amount (net sales)", Field.GROSS_AMOUNT: "Gross sales", Field.DISCOUNT: "Discount",
    Field.TAX: "Sales tax", Field.TIP: "Tip", Field.REFUND: "Refund marker (yes/no)", Field.REFUND_AMOUNT: "Refund amount", Field.STATUS: "Status (void, refund)",
    Field.QUANTITY: "Quantity", Field.UNIT_PRICE: "Unit price", Field.ITEM: "Item", Field.ITEM_CATEGORY: "Item category",
    Field.CUSTOMER_NAME: "Customer (name or ID)", Field.ORDER_ID: "Order number", Field.CHANNEL: "Channel",
    Field.LOCATION: "Location", Field.PRODUCT_COST: "Product cost (what the goods cost you)",
    Field.SHIPPING: "Shipping charged to the buyer",
})

DEFAULT_PLACEHOLDERS = frozenset({"walk-in", "walk in", "guest", "cash", "cash customer", "customer", "no name",
                                  "unknown", "n/a", "-"})


@dataclass(frozen=True, slots=True)
class SalesLimits:
    max_bytes: int = 20 * 1024 * 1024
    max_data_rows: int = 200_000
    max_columns: int = 60
    max_field_chars: int = 256
    header_scan_rows: int = 30


@dataclass(frozen=True, slots=True)
class SalesOptions:
    """Everything the owner has decided. ``None`` means "not decided yet" (never a default)."""

    kind: SalesKind | None = None
    header_row: int | None = None                 # 1-based record number; with ``columns`` only
    columns: Mapping[int, Field] | None = None    # 0-based column -> field; None: use the recognised layout
    skip_rows: frozenset[int] = frozenset()       # 1-based record numbers to leave out
    date_order: str | None = None                 # "MDY" | "DMY"
    two_digit_years: bool | None = None
    placeholders: frozenset[str] | None = None    # None: defaults shown, not yet confirmed
    negatives_are_refunds: bool | None = None
    positive_refunds_reduce: bool | None = None   # a refund row written as a positive amount: take it off (True) or leave it out
    refunded_sales: bool | None = None            # True: a positive refund row is a sale later refunded in full (sale + refund)
    refund_amounts: str | None = None             # with a Refund amount column: the amount column is "before" or "after" refunds
    blank_refunds_are_none: bool | None = None    # a blank Refund amount beside an amount: no refund (True) or leave the row out
    period: tuple[date, date] | None = None       # summary files without a stated period
    picks: Mapping[Field, int] | None = None      # role -> column the owner picked where two headings named it equally
    exact_copies: str | None = None               # rows identical to an earlier row: "once" (repeats) or "each" (real sales)
    amount_basis: str | None = None               # what a generic amount column (Price, Amount, Total) holds: "order_total" (tax and
                                                  # shipping inside it) or "merchandise" (the goods only); None: not confirmed
    today: date | None = None                     # injected; dates after it fail the check


@dataclass(frozen=True, slots=True)
class SalesLine:
    source_row: int
    amount: Decimal
    sale_date: date | None = None
    period_start: date | None = None
    period_end: date | None = None
    gross_amount: Decimal | None = None
    discount: Decimal | None = None
    tax: Decimal | None = None
    tip: Decimal | None = None
    refund: bool = False
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    item: str | None = None
    item_category: str | None = None
    customer_name: str | None = None
    order_id: str | None = None
    channel: str | None = None
    location: str | None = None
    product_cost: Decimal | None = None   # what the goods on this line cost the owner (the whole line, not each unit)
    shipping: Decimal | None = None       # shipping the buyer paid, as listed in the file (not classed as revenue or expense)
    order_total: Decimal | None = None    # the recorded total, kept when ``amount`` was reduced to the merchandise amount


@dataclass(frozen=True, slots=True)
class Problem:
    code: str
    message: str
    rows: tuple[int, ...] = ()   # 1-based record numbers; never cell content
    severity: str = "warning"


@dataclass(frozen=True, slots=True)
class Question:
    question_id: str             # "kind" | "date_order" | "two_digit_years" | "placeholders" | "negatives" | "period"
    prompt: str
    options: tuple[tuple[str, str], ...]   # (value, label); empty for "period" (two date inputs)
    blocking: bool = True
    examples: tuple[str, ...] = ()         # values safe to show the OWNER (their own file), never sent anywhere


@dataclass(frozen=True, slots=True)
class Check:
    name: str            # "readable:<field>" | "quantity_x_price" | "no_future_dates" | "summary_has_period"
    passed: bool
    detail: str
    rows: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Counts:
    records: int = 0
    rows_read: int = 0
    rows_left_out: int = 0
    voided: int = 0
    subtotals: int = 0
    blank_amount: int = 0
    unreadable: int = 0
    names_dropped_as_contact: int = 0
    customers: int = 0
    items: int = 0
    orders: int = 0
    net_sales: Decimal = Decimal("0")
    date_from: date | None = None
    date_to: date | None = None


@dataclass(frozen=True, slots=True)
class SalesImportResult:
    status: ImportStatus
    kind: SalesKind | None
    layout: str | None                          # known layout id, or None
    layout_label: str | None
    header_row: int | None
    columns: Mapping[int, Field]
    headings: tuple[str, ...]                   # the header row's cells, for the owner's matching table
    contact_columns: tuple[int, ...]
    lines: tuple[SalesLine, ...]
    problems: tuple[Problem, ...]
    questions: tuple[Question, ...]
    checks: tuple[Check, ...]
    hard_to_read: tuple[str, ...]               # "layout_not_recognised" | "no_date" | "no_amount" | "many_unreadable_rows"
    counts: Counts = field(default_factory=Counts)
    placeholders_found: tuple[str, ...] = ()
    table_rows: tuple[int, ...] = ()
    evidence: Mapping = field(default_factory=dict)

    @property
    def accepted_source_rows(self) -> frozenset[int]:
        if self.layout == "shopify_orders":
            return frozenset(row for order in self.evidence.get("orders", ()) for row in order["source_rows"])
        return frozenset(line.source_row for line in self.lines)

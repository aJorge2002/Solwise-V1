"""Sales file -> standard sales lines (spec sections 2 to 3). Pure and deterministic.

Order of work: read the grid; choose the matching (owner's, else a recognised layout, else none: hard to read);
drop contact columns; read each data row; build questions for anything undecided; run the checks; decide the status.
Messages never quote a cell: they name record numbers only."""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from types import MappingProxyType

from gambit.books_import.contracts import ImportLimits, column_letter
from gambit.books_import.grid import Grid, GridError, read_grid
from gambit.sales_import.contacts import contact_columns, looks_like_contact
from gambit.sales_import.contracts import (
    DEFAULT_PLACEHOLDERS, FIELD_LABELS, Check, Counts, Field, ImportStatus, Problem, Question, SalesImportResult, SalesKind,
    SalesLimits, SalesLine, SalesOptions,
)
from gambit.sales_import.layouts import _plain_heading, recognise as _recognise
from gambit.sales_import.values import read_date, read_money, read_month

GENERIC_AMOUNT_HEADINGS = frozenset({"price", "amount", "total", "order total", "total amount", "order amount", "sale amount",
                                    "sales amount", "sale total", "sales total", "total sales", "item total"})
_VOID = frozenset({"void", "voided", "canceled", "cancelled", "deleted", "true"})
_FAILED_PAYMENT = frozenset({"failed", "declined"})
_REFUND = frozenset({"refund", "refunded", "return", "returned"})
_TRUE = frozenset({"yes", "y", "true", "1", "refund", "refunded"})
_MAX_SHOWN_ROWS = 20
_PICK_PROMPTS = {
    Field.AMOUNT: "More than one column could be the amount of each sale. Which one is the total of each sale after discounts?",
    Field.SALE_DATE: "More than one column could be the date of each sale. Which one is when the sale was made?",
    Field.REFUND_AMOUNT: "More than one column could be the refund amount. Which one is the money given back?",
}


def read_sales_grid(data: bytes, limits: SalesLimits = SalesLimits()) -> Grid:
    width_limit = 128 if limits.max_columns == 60 else limits.max_columns
    grid = read_grid(data, ImportLimits(
        max_bytes=limits.max_bytes, max_rows=limits.max_data_rows + 100, max_columns=width_limit,
        max_field_chars=limits.max_field_chars, max_cells=(limits.max_data_rows + 100) * width_limit,
        header_scan_rows=limits.header_scan_rows,
    ))
    if grid.width > limits.max_columns:
        layout = _recognise(grid)
        if layout is None or layout.layout_id != "shopify_orders":
            raise GridError("TOO_MANY_COLUMNS", f"The file has more than {limits.max_columns} columns.")
    return grid


_CURRENCY_HEADINGS = frozenset({"currency", "currency code", "ccy", "curr"})
_CODE = re.compile(r"^[A-Z]{3}$")


def file_currencies(data: bytes, limits: SalesLimits = SalesLimits()) -> set[str]:
    """The currency codes a "Currency" column states (accuracy milestone 2026-10-13), upper-cased; empty if there is none."""
    try:
        rows = read_sales_grid(data, limits).rows
    except GridError:
        return set()
    for i, row in enumerate(rows[:20]):
        found = [j for j, cell in enumerate(row) if cell.strip().casefold() in _CURRENCY_HEADINGS]
        if found:
            j = found[0]
            return {r[j].strip().upper() for r in rows[i + 1:] if j < len(r) and _CODE.match(r[j].strip().upper())}
    return set()


def _refused(code: str, message: str) -> SalesImportResult:
    return SalesImportResult(ImportStatus.REFUSED, None, None, None, None, MappingProxyType({}), (), (), (),
                             (Problem(code, message),), (), (), ())


def _cell(row: tuple[str, ...], columns: Mapping[Field, int], f: Field) -> str:
    index = columns.get(f)
    return row[index].strip() if index is not None and index < len(row) else ""


_TOTAL_ROW = re.compile(r"(?:grand |sub[ -]?|net |overall |report )?totals?(?: (?:net |gross )?(?:sales|revenue|amount))?\s*:?")


def _is_subtotal(row: tuple[str, ...], columns: Mapping[Field, int], grouped: bool, group: list[Decimal], every: list[Decimal]) -> bool:
    """A total the file printed, never a sale. "Total", "Grand total", "Subtotal" and the like always are. A longer name that starts
    with "total" may be a customer or a product ("Total Wine"), so it is a total only when the report groups its rows under
    headings, or when nothing dates it as a sale and its amount is the sum of the rows above (2026-12-22)."""
    index, first = next(((i, c.strip().casefold()) for i, c in enumerate(row) if c.strip()), (0, ""))
    if _TOTAL_ROW.fullmatch(first):
        return True
    if not first.startswith("total"):
        return False
    if grouped or first.startswith("total for "):
        return True
    dated = columns.get(Field.SALE_DATE)
    if dated is not None:
        return dated == index or not _cell(row, columns, Field.SALE_DATE)
    stated = read_money(_cell(row, columns, Field.AMOUNT))
    return stated.kind != "number" or stated.value in (sum(group, Decimal(0)), sum(every, Decimal(0)))


def _rate_text(text: str, whole_percent: bool = False) -> Decimal | None:
    """'5%' -> 0.05, '0.1' -> 0.1, and with ``whole_percent`` '15' -> 0.15. None when it is not a rate."""
    t = text.strip()
    try:
        value = Decimal(t[:-1].strip()) * Decimal("0.01") if t.endswith("%") else Decimal(t)
    except (InvalidOperation, ValueError):
        return None
    if whole_percent and not t.endswith("%") and Decimal(1) < value <= Decimal(100) and value == value.to_integral_value():
        value = value * Decimal("0.01")
    return value if Decimal(0) <= value <= Decimal(1) else None


def _rate_column(grid: Any, header_row: int | None, columns: Mapping[Field, int]) -> tuple[bool, bool]:
    """(the Discount column is written as rates, whole numbers in it are percentages). Rates: every filled cell is a
    percentage or a number from 0 to 1, at least one not 0. A whole number from 1 to 100 among them counts as a
    percentage only when the rows prove it: at least one row matches quantity x price x (1 - n%) and none matches
    quantity x price - n (2026-10-12: the owner's export mixes 0.1, 10% and 15)."""
    if header_row is None:
        return False, False
    col = columns[Field.DISCOUNT]
    rows = [row for row in grid.rows[header_row:] if col < len(row) and row[col].strip()]
    plain = [row for row in rows if _rate_text(row[col]) is None]
    whole = False
    if not plain and _small_money(rows, columns):
        return False, False
    if plain and {Field.QUANTITY, Field.UNIT_PRICE, Field.AMOUNT} <= set(columns):
        as_pct = as_money = 0
        for row in plain:
            try:
                n = Decimal(row[col].strip())
                q, p, a = (Decimal(row[columns[f]].strip()) for f in (Field.QUANTITY, Field.UNIT_PRICE, Field.AMOUNT))
            except (InvalidOperation, ValueError, IndexError):
                continue
            if abs(q * p * (1 - n * Decimal("0.01")) - a) <= Decimal("0.01"):
                as_pct += 1
            elif abs(q * p - n - a) <= Decimal("0.01"):
                as_money += 1
        whole = as_pct > 0 and as_money == 0
    rates = [_rate_text(row[col], whole) for row in rows]
    return bool(rows) and all(r is not None for r in rates) and any(r for r in rates), whole


def _small_money(rows: list[tuple[str, ...]], columns: Mapping[Field, int]) -> bool:
    """Discounts all from 0 to 1 are money, not rates, when the rows prove it (2026-12-22): $0.50 off a $4.00 coffee that sold for $3.50.
    Every row that can tell must agree, and at least one must."""
    if not {Field.QUANTITY, Field.UNIT_PRICE, Field.AMOUNT} <= set(columns) or any(row[columns[Field.DISCOUNT]].strip().endswith("%") for row in rows):
        return False
    money = 0
    for row in rows:
        cells = [read_money(_cell(row, columns, f)) for f in (Field.DISCOUNT, Field.QUANTITY, Field.UNIT_PRICE, Field.AMOUNT)]
        if any(c.kind != "number" for c in cells) or not cells[0].value:
            continue
        off, quantity, price, amount = (c.value for c in cells)
        as_money = abs(quantity * price - off - amount) <= Decimal("0.01")
        as_rate = abs(quantity * price * (1 - off) - amount) <= Decimal("0.01")
        if as_rate and not as_money:
            return False
        money += as_money and not as_rate
    return money > 0


def _rate_discount(text: str, quantity: Decimal | None, unit_price: Decimal | None,
                   whole_percent: bool = False) -> Decimal | None:
    rate = _rate_text(text, whole_percent) if text.strip() else None
    if rate is None or quantity is None or unit_price is None:
        return None
    return (quantity * unit_price * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _proved_refund_basis(rows: list[tuple[str, ...]], columns: dict[Field, int]) -> tuple[str | None, int]:
    """Return before/after only when the file's own columns prove exactly one interpretation.

    2026-10-19 (owner's sales exports): an amount that includes the shipping the buyer paid ("Net Revenue = gross sales -
    discounts - refunds + shipping") proves nothing without the shipping column, so the proof is tried without it and
    then with it, and a reading is used only when every refunded row agrees with it."""
    basis, count = _refund_basis_proof(rows, columns, with_shipping=False)
    if basis is None and Field.SHIPPING in columns:
        shipped, shipped_count = _refund_basis_proof(rows, columns, with_shipping=True)
        if shipped is not None:
            return shipped, shipped_count
    return basis, count


def _refund_basis_proof(rows: list[tuple[str, ...]], columns: dict[Field, int], *,
                        with_shipping: bool) -> tuple[str | None, int]:
    """One reading of the refund proof (see ``_proved_refund_basis``).

    Gross - discount is the amount before refunds; subtracting the refund gives the amount after. Blank or
    unreadable cells are never treated as zero, and zero-refund rows provide no evidence because both identities hold.

    2026-10-15: the owner's export has no gross column, so when there is none but quantity and unit price are named, gross is
    quantity x unit price on each row (a missing discount column means 0; a blank cell in an existing one is no proof). That
    derived path needs at least 3 refunded rows. A discount written as rates just makes the identities fail: unproved.
    """
    derived = Field.GROSS_AMOUNT not in columns and Field.QUANTITY in columns and Field.UNIT_PRICE in columns
    needed = ((Field.AMOUNT, Field.QUANTITY, Field.UNIT_PRICE) if derived
              else (Field.AMOUNT, Field.GROSS_AMOUNT, Field.DISCOUNT)) + (Field.REFUND_AMOUNT,)
    if derived and Field.DISCOUNT in columns:
        needed += (Field.DISCOUNT,)
    if with_shipping:
        needed += (Field.SHIPPING,)
    if not derived and any(field not in columns for field in needed):
        return None, 0
    if derived and Field.AMOUNT not in columns:
        return None, 0
    evidence: list[tuple[bool, bool]] = []
    for row in rows:
        refund_value = read_money(_cell(row, columns, Field.REFUND_AMOUNT))
        if refund_value.kind != "number" or refund_value.value == 0:
            continue
        values = {field: read_money(_cell(row, columns, field)) for field in needed}
        if any(value.kind != "number" for value in values.values()):
            return None, len(evidence)
        refund = abs(refund_value.value)
        if derived:
            gross = values[Field.QUANTITY].value * values[Field.UNIT_PRICE].value
            discount = values[Field.DISCOUNT].value if Field.DISCOUNT in values else Decimal(0)
            before_amount = gross - discount
        else:
            before_amount = values[Field.GROSS_AMOUNT].value - values[Field.DISCOUNT].value
        if with_shipping:
            before_amount += values[Field.SHIPPING].value
        stated = values[Field.AMOUNT].value
        tolerance = Decimal("0.01")
        proof = (abs(stated - before_amount) <= tolerance,
                 abs(stated - (before_amount - refund)) <= tolerance)
        if proof not in ((True, False), (False, True)):
            return None, len(evidence)
        evidence.append(proof)
    if derived and len(evidence) < 3:
        return None, len(evidence)
    if evidence and all(before and not after for before, after in evidence):
        return "before", len(evidence)
    if evidence and all(after and not before for before, after in evidence):
        return "after", len(evidence)
    return None, len(evidence)


def import_sales(data: bytes, options: SalesOptions, limits: SalesLimits = SalesLimits()) -> SalesImportResult:
    try:
        grid = read_sales_grid(data, limits)
    except GridError as error:
        return _refused(error.code.lower(), error.message)

    recognised = _recognise(grid)
    if (options.columns is None and options.kind is None and recognised is not None
            and recognised.layout_id == "shopify_orders"):
        from gambit.sales_import.shopify import read_orders
        return read_orders(grid, recognised, options, limits)
    layout = None if (options.columns is not None or
                      (recognised is not None and recognised.layout_id == "shopify_orders" and options.kind is not None)) else recognised
    if options.columns is not None:
        header_row, by_column = options.header_row, dict(options.columns)
    elif layout is not None:
        header_row, by_column = layout.header_row, dict(layout.columns)
    else:
        header_row, by_column = None, {}
    headings = grid.rows[header_row - 1] if header_row else ()
    # A role two headings named equally (2026-10-15): the owner's pick is used only if it is one of the candidates offered.
    ambiguous = dict(layout.ambiguous) if layout is not None else {}
    for role, candidates in list(ambiguous.items()):
        picked = (options.picks or {}).get(role)
        if picked in candidates and picked not in by_column:
            by_column[picked] = role
            del ambiguous[role]
    first_data = header_row or 0
    body = [grid.rows[i] for i in range(first_data, len(grid.rows))]
    if not any(any(cell.strip() for cell in row) for row in body):   # headings (or nothing) and no row under them
        return _refused("no_data_rows", "The file has no sales rows under its headings. Export it again with the dates you want "
                                        "and upload it.")
    if len(body) > limits.max_data_rows:
        return _refused("too_many_rows", f"The file has more than {limits.max_data_rows:,} rows.")

    codes = file_currencies(data, limits)
    if len(codes) > 1:  # Solwise never converts: amounts in two currencies cannot be added up
        return _refused("mixed_currency", f"This file has amounts in more than one currency ({', '.join(sorted(codes))}). "
                                          "Solwise never converts between currencies, so it cannot add them up. "
                                          "Export one file per currency and upload each one.")

    contacts = contact_columns(headings, body) if headings else ()
    for index in contacts:
        by_column.pop(index, None)
    columns = {f: i for i, f in by_column.items()}

    # The owner matched a date-of-sale column: by definition one row per sale, so the kind is not asked as well (2026-10-15)
    kind = options.kind or (layout.kind if layout is not None else None) or (
        SalesKind.DETAIL if options.columns is not None and Field.SALE_DATE in options.columns.values() else None)
    period = options.period or (layout.period if layout is not None else None)
    hard: list[str] = []
    if layout is None and options.columns is None:
        hard.append("layout_not_recognised")
    date_field = Field.SALE_DATE if kind is not SalesKind.SUMMARY else None
    if options.columns is not None or layout is not None:
        if kind is SalesKind.DETAIL and Field.SALE_DATE not in columns and Field.SALE_DATE not in ambiguous:
            hard.append("no_date")
        if Field.AMOUNT not in columns and Field.AMOUNT not in ambiguous:
            hard.append("no_amount")

    questions: list[Question] = []
    if kind is None:
        questions.append(Question("kind", "What kind of sales file is this?", (
            ("detail", "One row per sale or item, each with its own date"),
            ("summary", "One row per customer or item for a whole period"))))
    for role, candidates in ambiguous.items():
        questions.append(Question(f"pick_{role.value}", _PICK_PROMPTS.get(role, f"Which column is the {FIELD_LABELS[role].lower()}?"),
                                  tuple((str(i), f"{headings[i].strip()} (column {column_letter(i + 1)})")
                                        for i in candidates)))

    problems: list[Problem] = []
    lines: list[SalesLine] = []
    blank_rows, unreadable_rows, void_rows, failed_payment_rows, subtotal_rows, skipped_rows = [], [], [], [], [], []
    negative_rows, two_digit_rows, needs_order_rows, contact_name_rows = [], [], [], []
    positive_refund_rows: list[int] = []
    bad_quantity_rows: list[int] = []
    # Refund slice (2026-10-14): a Refund amount column says how much of each sale was given back. The sale and the
    # refund then become two lines from the same source row, so each counts exactly once and both keep provenance.
    refund_column = Field.REFUND_AMOUNT in columns
    proved_refund_basis, proved_refund_rows = _proved_refund_basis(body, columns) if refund_column else (None, 0)
    refund_basis = options.refund_amounts or proved_refund_basis
    held_refund_rows, blank_refund_rows, refund_plus_rows, refund_minus_rows = [], [], [], []
    refund_too_big_rows, refund_status_rows, partial_refund_rows = [], [], []
    refunds_by_order: dict[tuple[str, Decimal], list[int]] = {}
    # 2026-10-19 (owner's HarborPine export): "Partially Refunded" is the order's status, repeated on every line of the order;
    # a $0 refund line is only suspicious when no line of that order carries a refund.
    partial_zero_by_order: dict[str, list[int]] = {}
    orders_with_refund: set[str] = set()
    european = False
    # 2026-10-17: a generic amount heading (Price, Amount, Total) beside a Shipping column does not say whether the amount
    # includes tax and shipping. Until the owner says, the amount stays the recorded total and is never called net sales.
    amount_in = headings[columns[Field.AMOUNT]] if Field.AMOUNT in columns and columns[Field.AMOUNT] < len(headings) else ""
    amount_basis_open = Field.SHIPPING in columns and _plain_heading(amount_in) in GENERIC_AMOUNT_HEADINGS
    convert = amount_basis_open and options.amount_basis == "order_total"
    placeholders = options.placeholders if options.placeholders is not None else DEFAULT_PLACEHOLDERS
    placeholders_found: set[str] = set()
    # A Discount column written as rates ("5%", 0.1) rather than money (2026-10-12): each row's discount becomes money,
    # quantity x unit price x rate, rounded to the cent. Decided for the whole column, never row by row.
    discount_rate, whole_percent = _rate_column(grid, header_row, columns) if Field.DISCOUNT in columns else (False, False)
    # "true" means void only in a column headed "Void?" (Toast); elsewhere it is not a status word.
    status_heading = (headings[columns[Field.STATUS]].strip().casefold()
                      if Field.STATUS in columns and columns[Field.STATUS] < len(headings) else "")
    group_customer: str | None = None
    group_amounts: list[Decimal] = []   # the amounts since the last total row, and all of them: what a total row adds up
    all_amounts: list[Decimal] = []
    # 2026-10-15: a summary with a Month column and no period end: each row covers its own whole month.
    month_periods = (kind is SalesKind.SUMMARY and period is None and Field.PERIOD_START in columns
                     and Field.PERIOD_END not in columns
                     and any(read_month(_cell(r, columns, Field.PERIOD_START)) for r in body))
    # Exact copies (2026-10-15): a row identical in every cell to an earlier row may be one sale exported twice. Lines of one
    # order (same order id, another item or amount) are never copies. Held until the owner says, never counted twice silently.
    first_seen: dict[tuple[str, ...], int] = {}
    copy_rows: list[int] = []
    if Field.REFUND in columns and header_row is not None:
        marks = [read_money(row[columns[Field.REFUND]]) for row in grid.rows[header_row:] if columns[Field.REFUND] < len(row)]
        if any(m.kind == "number" and m.value not in (0, 1) for m in marks):
            hard.append("refund_marker_has_amounts")

    for offset, row in enumerate(body):
        number = first_data + offset + 1
        if number in options.skip_rows or not any(c.strip() for c in row):
            continue
        if not columns or Field.AMOUNT not in columns:
            continue  # no amount column matched yet: the rows are not missing an amount, the matching is (hard_to_read)
        if layout is not None and layout.customer_from_groups:
            first = row[0].strip()
            rest_blank = not any(c.strip() for c in row[1:])
            if first and rest_blank and not first.casefold().startswith("total"):
                group_customer = " ".join(first.split())
                continue
        if _is_subtotal(row, columns, layout is not None and layout.customer_from_groups, group_amounts, all_amounts):
            subtotal_rows.append(number)
            group_amounts = []
            continue
        status = _cell(row, columns, Field.STATUS).casefold()
        normal_status = " ".join(re.sub(r"[_-]+", " ", status).split())
        is_partial_refund = normal_status in {"partial refund", "partially refunded"}
        if status in _FAILED_PAYMENT:
            failed_payment_rows.append(number)
            continue
        is_void = status in _VOID - {"true"} or (status_heading == "void?" and status == "true")
        if is_void:
            void_rows.append(number)
            continue
        if is_partial_refund and not refund_column:
            partial_refund_rows.append(number)
            continue
        money = read_money(_cell(row, columns, Field.AMOUNT))
        if money.kind == "european":
            european = True
            continue
        filled = sum(1 for c in row if c.strip())
        if money.kind == "blank":
            (skipped_rows if filled < 2 else blank_rows).append(number)
            continue
        if money.kind != "number":
            (skipped_rows if filled < 2 else unreadable_rows).append(number)
            continue
        group_amounts.append(money.value)
        all_amounts.append(money.value)
        copy_key = tuple(c.strip() for c in row) + ((group_customer or ""),)
        if copy_key in first_seen and options.exact_copies != "each":
            copy_rows.append(number)
            continue
        first_seen.setdefault(copy_key, number)
        sale_date = None
        if date_field is not None and Field.SALE_DATE in columns:
            read = read_date(_cell(row, columns, Field.SALE_DATE), options.date_order, options.two_digit_years)
            if read.kind == "two_digit":
                two_digit_rows.append(number)
                continue
            if read.kind == "needs_order":
                needs_order_rows.append(number)
                continue
            if read.kind != "date":
                unreadable_rows.append(number)
                continue
            sale_date = read.value
        row_period = None
        if month_periods:   # a month in the row is its period; a cell that is not a month is a row we cannot place
            row_period = read_month(_cell(row, columns, Field.PERIOD_START))
            if row_period is None:
                unreadable_rows.append(number)
                continue
        refund_given = None
        if refund_column:
            stated = read_money(_cell(row, columns, Field.REFUND_AMOUNT))
            if stated.kind == "blank":
                if not options.blank_refunds_are_none:  # never read as zero until the owner says so
                    blank_refund_rows.append(number)
                    continue
                refund_given = Decimal("0")
            elif stated.kind != "number":
                unreadable_rows.append(number)
                continue
            else:
                if stated.value > 0:
                    refund_plus_rows.append(number)
                elif stated.value < 0:
                    refund_minus_rows.append(number)
                refund_given = abs(stated.value)
            order_id = _cell(row, columns, Field.ORDER_ID)
            if refund_given and order_id:
                orders_with_refund.add(order_id)
            if is_partial_refund and refund_given == 0 and order_id:
                partial_zero_by_order.setdefault(order_id, []).append(number)
            elif (status in _REFUND or is_partial_refund) and refund_given == 0:
                refund_status_rows.append(number)
            if refund_given and refund_basis is None:
                held_refund_rows.append(number)
                continue
        # With a refund amount read, a "refunded" status describes the sale; it never turns the sale into a refund.
        refund = not refund_column and (status in _REFUND or _cell(row, columns, Field.REFUND).casefold() in _TRUE)
        if money.value < 0 and not refund and not refund_given:
            negative_rows.append(number)
            if options.negatives_are_refunds is None:
                continue
            if not options.negatives_are_refunds:
                continue
            refund = True
        amount = money.value
        sold = None   # (sale amount, refund amount): one row that becomes a sale line and a refund line
        if refund_given:
            if refund_basis == "before":
                sold = (amount, refund_given)
            else:  # "after": the amount already has the refund taken off; the sale before it is amount + refund
                sold = (amount + refund_given, refund_given)
            if refund_given > sold[0]:
                refund_too_big_rows.append(number)
            order = _cell(row, columns, Field.ORDER_ID)
            if order:
                refunds_by_order.setdefault((order, refund_given), []).append(number)
        elif refund and amount > 0 and options.refunded_sales:  # a sale later refunded in full: sold, then given back
            sold = (amount, amount)
        elif refund and amount > 0:  # a refund written as a positive number: its sign is the owner's to say, never guessed
            positive_refund_rows.append(number)
            if not options.positive_refunds_reduce:
                continue
            amount = -amount
        name = _cell(row, columns, Field.CUSTOMER_NAME) or (group_customer or "")
        name = " ".join(name.split()) or None
        if name and looks_like_contact(name):
            contact_name_rows.append(number)
            name = None
        if name and name.casefold() in placeholders:
            placeholders_found.add(name)
            if options.placeholders is not None:
                name = None

        def num(f: Field) -> Decimal | None:
            m = read_money(_cell(row, columns, f))
            return m.value if m.kind == "number" else None

        if Field.QUANTITY in columns and _cell(row, columns, Field.QUANTITY) and num(Field.QUANTITY) is None:
            bad_quantity_rows.append(number)   # written but not a number ("one", "N/A"): ignored, and said so below
        discount = num(Field.DISCOUNT) if not discount_rate else _rate_discount(
            _cell(row, columns, Field.DISCOUNT), num(Field.QUANTITY), num(Field.UNIT_PRICE), whole_percent)

        common = dict(
            source_row=number, sale_date=sale_date,
            period_start=(row_period or period or (None, None))[0] if kind is SalesKind.SUMMARY else None,
            period_end=(row_period or period or (None, None))[1] if kind is SalesKind.SUMMARY else None,
            item=_cell(row, columns, Field.ITEM) or None, item_category=_cell(row, columns, Field.ITEM_CATEGORY) or None,
            customer_name=name, order_id=_cell(row, columns, Field.ORDER_ID) or None,
            channel=_cell(row, columns, Field.CHANNEL) or None, location=_cell(row, columns, Field.LOCATION) or None,
        )
        details = dict(gross_amount=num(Field.GROSS_AMOUNT), discount=discount, tax=num(Field.TAX), tip=num(Field.TIP),
                       quantity=num(Field.QUANTITY), unit_price=num(Field.UNIT_PRICE),
                       product_cost=num(Field.PRODUCT_COST), shipping=num(Field.SHIPPING))
        if convert and not refund:   # the recorded total includes tax and shipping: merchandise = total - tax - shipping
            taken = (details["tax"] or Decimal(0)) + (details["shipping"] or Decimal(0))
            details["order_total"] = sold[0] if sold is not None else amount
            amount = amount - taken
            if sold is not None:
                sold = (sold[0] - taken, sold[1])
        if sold is None:
            lines.append(SalesLine(amount=amount, refund=refund, **common, **details))
        else:  # tax, tips and quantities stay on the sale line, so only the money given back is on the refund line
            lines.append(SalesLine(amount=sold[0], refund=False, **common, **details))
            lines.append(SalesLine(amount=-sold[1], refund=True, **common))

    if european:
        return _refused("european_decimals", "Amounts are written with a decimal comma (1.234,56). Solwise reads "
                        "US-style amounts only. Export the file with US number formatting and upload it again.")
    if two_digit_rows:
        questions.append(Question("two_digit_years", "Dates in this file use two-digit years (for example 3/1/24). "
                                  "Are they years in the 2000s (24 is 2024)?", (("yes", "Yes"), ("no", "No"))))
    if needs_order_rows and options.date_order is None:
        questions.append(Question("date_order", "Dates such as 03/04/2024 can be read two ways. Which comes first?",
                                  (("MDY", "Month first (March 4)"), ("DMY", "Day first (3 April)"))))
    if negative_rows and options.negatives_are_refunds is None:
        one = len(negative_rows) == 1
        questions.append(Question("negatives", f"{len(negative_rows)} {'row has' if one else 'rows have'} a negative amount and no "
                                  f"refund marker. {'What is it' if one else 'What are they'}?", (("yes", "Refunds"), ("no", "Leave them out"))))
    if positive_refund_rows and options.positive_refunds_reduce is None:
        questions.append(Question("positive_refunds", f"{len(positive_refund_rows)} refund rows have a positive amount. "
                                  "What are they?",
                                  (("yes", "Refunds: each is money given back, take it off your sales"),
                                   ("sold_and_refunded", "Sales that were later refunded in full: count the sale and "
                                                         "the refund (together they add nothing)"),
                                   ("no", "Leave them out"))))
    if held_refund_rows:
        questions.append(Question("refund_amounts", f"{len(held_refund_rows)} rows have a refund amount. If the amount "
                                  "and refund columns cover the same parts of each sale (including tax and shipping), "
                                  "is the amount before refunds or after refunds?",
                                  (("before", "Before refunds: Solwise takes each refund off once"),
                                   ("after", "After refunds: the refund is already taken off, so Solwise only shows it "
                                             "separately"))))
    if blank_refund_rows and options.blank_refunds_are_none is None:
        questions.append(Question("blank_refunds", f"{len(blank_refund_rows)} rows have an amount but no refund amount. "
                                  "Does a blank mean no refund?",
                                  (("yes", "Yes, no refund"), ("no", "No, leave those rows out"))))
    if copy_rows and options.exact_copies is None:
        questions.append(Question("exact_copies", f"{len(copy_rows)} row{'s are exact copies' if len(copy_rows) != 1 else ' is an exact copy'} "
                                  "of an earlier row (same date, order, item and amounts in every column). "
                                  + ("What are they?" if len(copy_rows) != 1 else "What is it?"),
                                  (("once", "The same sale exported twice: count it once"),
                                   ("each", "Separate sales that happen to match: count each one")),
                                  examples=tuple(f"row {n}" for n in copy_rows[:5])))
    evidence: dict[str, Any] = {}
    sale_lines = [l for l in lines if not l.refund and l.tax is not None and l.shipping is not None]
    if amount_basis_open:
        recorded = [(l.order_total if l.order_total is not None else l.amount) for l in sale_lines]
        whole = sum(1 for l, total in zip(sale_lines, recorded) if (total - l.tax - l.shipping) % 1 == 0)
        evidence["amount_basis"] = {"asked": True, "whole_dollar_after_removing_tax_and_shipping": whole, "of": len(sale_lines)}
        if options.amount_basis is None and sale_lines:
            questions.append(Question(
                "amount_basis", f"Does the {amount_in.strip()} column include tax and shipping? In {whole} of {len(sale_lines)} orders, "
                f"{amount_in.strip()} minus Tax minus Shipping is a whole-dollar amount, which suggests it does, but the file does not "
                "say. Until you answer, Solwise shows the recorded order total and does not call it net sales.",
                (("order_total", f"Yes, {amount_in.strip()} includes tax and shipping"),
                 ("merchandise", f"No, {amount_in.strip()} is the goods only; tax and shipping are on top")), blocking=False))
    evidence["refunds_provided"] = bool(Field.REFUND_AMOUNT in columns or Field.REFUND in columns or any(l.refund for l in lines))
    if placeholders_found and options.placeholders is None:
        questions.append(Question("placeholders", "These names look like placeholders, not customers. Count them as "
                                  "\"no customer\"?", (("yes", "Yes"), ("no", "No, they are real customers")),
                                  examples=tuple(sorted(placeholders_found))))
    if kind is SalesKind.SUMMARY and period is None and not month_periods:
        questions.append(Question("period", "Which dates does this summary cover?", ()))

    def show(rows: list[int]) -> tuple[int, ...]:
        return tuple(rows[:_MAX_SHOWN_ROWS])

    # Negative rows the owner chose to leave out: counted and listed like every other row left out.
    negatives_left_out = negative_rows if options.negatives_are_refunds is False else []
    if blank_rows:
        problems.append(Problem("blank_amount", f"{len(blank_rows)} rows have no amount and were left out. "
                                "A missing amount is never counted as zero.", show(blank_rows)))
    if unreadable_rows:
        problems.append(Problem("unreadable", f"{len(unreadable_rows)} rows could not be read and were left out.",
                                show(unreadable_rows)))
    if void_rows:
        problems.append(Problem("voided", f"{len(void_rows)} voided rows were left out.", show(void_rows)))
    if failed_payment_rows:
        problems.append(Problem("failed_payment", f"{len(failed_payment_rows)} failed or declined payment rows were left out.",
                                show(failed_payment_rows)))
    if subtotal_rows:
        problems.append(Problem("subtotal", f"{len(subtotal_rows)} total rows were left out.", show(subtotal_rows)))
    if skipped_rows:
        problems.append(Problem("skipped", f"{len(skipped_rows)} rows with almost nothing in them (titles or "
                                "footers) were left out.", show(skipped_rows)))
    if negatives_left_out:
        problems.append(Problem("negatives_left_out", f"{len(negatives_left_out)} rows with a negative amount were "
                                "left out, as you chose.", show(negatives_left_out)))
    if positive_refund_rows and options.positive_refunds_reduce is False:
        problems.append(Problem("positive_refunds_left_out", f"{len(positive_refund_rows)} refund rows with a positive "
                                "amount were left out, as you chose.", show(positive_refund_rows)))
    if blank_refund_rows and options.blank_refunds_are_none is False:
        problems.append(Problem("blank_refund_left_out", f"{len(blank_refund_rows)} rows with no refund amount were "
                                "left out, as you chose.", show(blank_refund_rows)))
    if bad_quantity_rows:
        one = len(bad_quantity_rows) == 1
        problems.append(Problem("unreadable_quantity", f"{len(bad_quantity_rows)} row{'' if one else 's'} {'has' if one else 'have'} a "
                                "quantity that is not a number, so the quantity was ignored on "
                                f"{'that row' if one else 'those rows'}. The sale amount was still counted.",
                                tuple(bad_quantity_rows[:50])))
    rates_left_out = [l.source_row for l in lines if discount_rate and not l.refund and l.discount is None
                      and (_rate_text(_cell(body[l.source_row - first_data - 1], columns, Field.DISCOUNT), whole_percent) or 0) > 0]
    if rates_left_out:   # never silent: average prices then have the discount already taken off (2026-12-22)
        one = len(rates_left_out) == 1
        problems.append(Problem("discount_unclear", f"{len(rates_left_out)} row{' has a discount' if one else 's have discounts'} written as a "
                                "rate (or as an amount under 1, which looks the same), and no quantity and unit price to work out the "
                                "money. Those discounts are not shown, and average prices are after them, not before.", show(rates_left_out)))
    if copy_rows and options.exact_copies == "once":
        problems.append(Problem("exact_copies_left_out", f"{len(copy_rows)} rows that copy an earlier row exactly were "
                                "counted once, as you chose.", show(copy_rows)))
    if contact_name_rows:
        problems.append(Problem("name_was_contact", f"{len(contact_name_rows)} customer names were an email address "
                                "or phone number and were dropped.", show(contact_name_rows)))

    data_rows = len({l.source_row for l in lines}) + len(blank_rows) + len(unreadable_rows) + len(negative_rows if options.negatives_are_refunds is not True else [])         + len(positive_refund_rows if options.positive_refunds_reduce is not True else [])
    if data_rows and len(unreadable_rows) * 20 > data_rows:
        hard.append("many_unreadable_rows")

    checks: list[Check] = []
    today = options.today
    future = [l.source_row for l in lines if today and l.sale_date and l.sale_date > today]
    checks.append(Check("no_future_dates", not future, "Dates after today." if future else "No dates after today.",
                        show(future)))
    mismatched = []
    for l in lines:
        if l.quantity is not None and l.unit_price is not None:
            expected = l.quantity * l.unit_price - (l.discount or Decimal("0"))
            gap = abs(abs(expected) - abs(l.amount))
            # a unit price shown to the cent can be up to half a cent off per unit, plus a cent of rounding on the line
            # (2026-10-12, the owner's order export); a wrongly matched column is off by far more than this
            if gap > abs(l.quantity) * Decimal("0.005") + Decimal("0.01"):
                mismatched.append(l.source_row)
    has_qp = any(l.quantity is not None and l.unit_price is not None for l in lines)
    if has_qp:
        checks.append(Check("quantity_x_price", len(mismatched) * 20 <= len(lines),
                            f"{len(mismatched)} rows where quantity x unit price does not equal the amount.",
                            show(mismatched)))
    if layout is not None and layout.layout_id == "generic_headings_proved" and options.columns is None:
        checks.append(Check("amount_proved", True, "No heading names the amount, but one column equals quantity x unit price on "
                            "every row, so it is read as the amount of each sale."))
    if proved_refund_basis and options.refund_amounts is None:
        checks.append(Check("refund_basis", True,
                            f"The gross (or quantity x unit price), discount, refund and net columns agree on {proved_refund_rows} refunded "
                            f"row(s): the amount is {proved_refund_basis} refunds."))
    if refund_plus_rows and refund_minus_rows:
        checks.append(Check("refund_signs", False, "Refund amounts are written both as positive and as negative "
                            "numbers, so what each sign means is unclear.", show(sorted(refund_plus_rows + refund_minus_rows))))
    if refund_too_big_rows:
        checks.append(Check("refund_within_sale", False, f"{len(refund_too_big_rows)} rows give back more than the "
                            "sale on the same row.", show(refund_too_big_rows)))
    refund_status_rows = sorted(refund_status_rows + [n for order, rows in partial_zero_by_order.items()
                                                      if order not in orders_with_refund for n in rows])
    if refund_status_rows:
        checks.append(Check("refund_status_has_amount", False, f"{len(refund_status_rows)} rows say refunded but have "
                            "a refund amount of 0.", show(refund_status_rows)))
    if partial_refund_rows:
        checks.append(Check("partial_refund_needs_amount", False, f"{len(partial_refund_rows)} rows say partially "
                            "refunded, but no refund amount column was matched.", show(partial_refund_rows)))
    repeated = sorted(n for rows in refunds_by_order.values() if len(rows) > 1 for n in rows)
    if repeated:
        checks.append(Check("refund_once_per_order", False, "The same refund amount is on more than one row of one "
                            "order: it may be one refund repeated, or several.", show(repeated)))
    if kind is SalesKind.SUMMARY:
        checks.append(Check("summary_has_period",
                            period is not None or (month_periods and bool(lines) and all(l.period_start and l.period_end for l in lines)),
                            "A summary needs the dates it covers."))

    dates = [l.sale_date for l in lines if l.sale_date] + [d for l in lines for d in (l.period_start, l.period_end) if d]
    counts = Counts(
        records=len(grid.rows), rows_read=len({l.source_row for l in lines}),  # a refunded sale is two lines, one row
        rows_left_out=(len(blank_rows) + len(unreadable_rows) + len(void_rows) + len(failed_payment_rows) + len(subtotal_rows)
                       + len(skipped_rows) + len(negatives_left_out) + len(copy_rows if options.exact_copies == "once" else [])
                       + len(positive_refund_rows if options.positive_refunds_reduce is False else [])
                       + len(blank_refund_rows if options.blank_refunds_are_none is False else [])),
        voided=len(void_rows), subtotals=len(subtotal_rows), blank_amount=len(blank_rows),
        unreadable=len(unreadable_rows), names_dropped_as_contact=len(contact_name_rows),
        customers=len({l.customer_name for l in lines if l.customer_name}),
        items=len({l.item for l in lines if l.item}),
        net_sales=sum((l.amount for l in lines), Decimal("0")),
        date_from=min(dates) if dates else None, date_to=max(dates) if dates else None,
    )
    blocking = [q for q in questions if q.blocking]
    ready = bool(not hard and not blocking and all(c.passed for c in checks) and lines and kind is not None)
    return SalesImportResult(
        status=ImportStatus.READY if ready else ImportStatus.NEEDS_ANSWERS, kind=kind,
        layout=layout.layout_id if layout is not None else None,
        layout_label=layout.label if layout is not None else None,
        header_row=header_row, columns=MappingProxyType(dict(by_column)), headings=tuple(headings),
        contact_columns=contacts, lines=tuple(lines), problems=tuple(problems), questions=tuple(questions),
        checks=tuple(checks), hard_to_read=tuple(hard), counts=counts,
        placeholders_found=tuple(sorted(placeholders_found)), evidence=evidence,
    )

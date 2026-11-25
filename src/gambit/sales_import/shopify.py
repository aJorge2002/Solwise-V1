"""Read Shopify order snapshots at order grain, with exact refund handling."""

from collections import defaultdict
from decimal import Decimal
from types import MappingProxyType

from gambit.books_import.contracts import cell_ref
from gambit.books_import.values import parse_amount_cell
from gambit.sales_import.contacts import contact_columns
from gambit.sales_import.contracts import Check, Counts, ImportStatus, Problem, SalesImportResult, SalesKind, SalesLine
from gambit.sales_import.values import read_date, read_money


def read_orders(grid, layout, options, limits):
    headings = grid.rows[layout.header_row - 1]
    columns = {heading.strip().casefold(): i for i, heading in enumerate(headings)}
    groups = defaultdict(list)
    problems, checks, lines, evidence = [], [], [], []
    excluded, voided, used_rows = set(), set(), set()
    currencies = set()

    def problem(code, message, members):
        rows = tuple(number for number, _ in members)
        excluded.update(rows)
        problems.append(Problem(code, message, rows))

    for number, row in enumerate(grid.rows[layout.header_row:], layout.header_row + 1):
        if not any(cell.strip() for cell in row):
            continue
        key = row[columns["name"]].strip()
        if not key:
            problem("shopify_missing_order", "A row has no order number; it was withheld rather than attached to a nearby order.", [(number, row)])
        else:
            groups[key].append((number, row))

    for key, members in groups.items():
        if any(number in options.skip_rows for number, _ in members):
            problem("owner_excluded", "The whole order was left out because one of its source rows was excluded.", members)
            continue
        cells = {}
        conflict = False
        for name in ("created at", "financial status", "currency", "subtotal", "shipping", "taxes", "total",
                     "discount amount", "refunded amount", "cancelled at", "refunded taxes", "duties", "tip amount"):
            index = columns.get(name)
            present = [(number, row[index].strip()) for number, row in members if index is not None and row[index].strip()]
            numeric = name in ("subtotal", "shipping", "taxes", "total", "discount amount", "refunded amount",
                               "refunded taxes", "duties", "tip amount")
            values = {read_money(value).value if numeric and read_money(value).kind == "number" else value.casefold()
                      for _, value in present}
            if len(values) > 1:
                conflict = True
            cells[name] = present
        if conflict:
            problem("shopify_order_conflict", "Repeated order fields disagree. Correct the affected order or exclude all of its rows.", members)
            continue

        def text(name):
            return cells[name][0][1] if cells[name] else ""

        status = text("financial status").casefold().replace("_", " ").replace("-", " ")
        if text("cancelled at") or status in ("void", "voided", "cancelled", "canceled"):
            voided.update(number for number, _ in members)
            problem("shopify_excluded", "Canceled and voided orders are excluded from sales.", members)
            continue
        if status not in ("paid", "partially refunded", "refunded"):
            problem("shopify_payment_uncertain", "Unpaid, pending, partially paid or unfamiliar payment status: order withheld from confirmed sales.", members)
            continue
        currency = text("currency").upper()
        if currency not in ("USD", "GBP", "EUR"):
            problem("shopify_currency_unknown", "This order needs a supported, explicit currency (USD, GBP or EUR).", members)
            continue
        parsed = read_date(text("created at"), options.date_order, options.two_digit_years)
        if parsed.value is None or (options.today and parsed.value > options.today):
            problem("shopify_date_unknown", "Order date is missing, ambiguous, unreadable or in the future. Correct the Created at value.", members)
            continue
        amounts = {name: read_money(text(name)).value for name in
                   ("subtotal", "shipping", "taxes", "total", "discount amount", "refunded amount", "refunded taxes")}
        markers = {None, currency, {"USD": "$", "GBP": "£", "EUR": "€"}[currency]}
        if any(parse_amount_cell(value).marker not in markers for name in amounts for _, value in cells[name]):
            problem("shopify_currency_conflict", "A monetary symbol conflicts with the order currency; no currency conversion was performed.", members)
            continue
        if any(text(name) and amounts[name] is None for name in ("discount amount", "refunded amount", "refunded taxes")):
            problem("shopify_amount_unknown", "An optional monetary value is unreadable; the order was withheld.", members)
            continue
        required = ("subtotal", "shipping", "taxes", "total")
        if any(amounts[name] is None or amounts[name] < 0 for name in required):
            problem("shopify_amount_unknown", "Order subtotal, shipping, tax and total must be readable nonnegative amounts.", members)
            continue
        if any(value is not None and (abs(value) > Decimal("1000000000000") or value * 100 != (value * 100).to_integral_value())
               for value in amounts.values()):
            problem("shopify_amount_precision", "Order amounts must be exact cents within the supported monetary range; no rounding was applied.", members)
            continue
        if any(text(name) and (read_money(text(name)).value is None or read_money(text(name)).value != 0)
               for name in ("duties", "tip amount")):
            problem("shopify_extra_charges", "Order has duties or tips requiring a separate accounting treatment; it was withheld.", members)
            continue
        subtotal, shipping, tax, total = (amounts[name] for name in required)
        if subtotal + shipping + tax != total:
            problem("shopify_total_mismatch", "Subtotal + shipping + tax does not match the order total. No discount or charge was guessed.", members)
            continue
        refund = amounts["refunded amount"]
        if refund is None:
            if "refunded amount" not in columns and status == "paid":
                refund = Decimal(0)
            else:
                problem("shopify_refund_unknown", "Refund amount is missing or unreadable; refunded status alone does not establish its value.", members)
                continue
        if refund < 0 or refund > total or (status != "paid" and refund == 0):
            problem("shopify_refund_conflict", "Refund amount conflicts with the order total or refund status; order withheld.", members)
            continue
        refund_tax = amounts["refunded taxes"]
        if refund == 0:
            refund_tax = Decimal(0)
        elif refund == total:
            refund_tax = tax
        elif tax == 0:
            refund_tax = Decimal(0)
        elif refund_tax is None:
            problem("shopify_refund_tax_unknown", "A partial refund includes an unknown tax portion. Add Refunded Taxes from the refund breakdown, or exclude this order; confirmed sales omit it.", members)
            continue
        if refund_tax < 0 or refund_tax > min(tax, refund):
            problem("shopify_refund_conflict", "Refund tax conflicts with the tax or refund amount; order withheld.", members)
            continue
        if status == "refunded" and refund != total:
            problem("shopify_refund_conflict", "Fully refunded status does not match the numeric full refund; order withheld.", members)
            continue
        net = total - tax - refund + refund_tax
        if net < 0:
            problem("shopify_refund_conflict", "Refund allocation would create negative order sales; order withheld.", members)
            continue
        source_row = cells["total"][0][0]
        lines.append(SalesLine(source_row=source_row, sale_date=parsed.value, amount=total - tax,
                               tax=tax, discount=amounts["discount amount"], order_id=key))
        if refund:
            lines.append(SalesLine(source_row=cells["refunded amount"][0][0], sale_date=parsed.value,
                                   amount=-(refund - refund_tax), tax=-refund_tax, order_id=key, refund=True))
        currencies.add(currency)
        used_rows.update(number for number, _ in members)
        evidence.append({"source_rows": [number for number, _ in members], "source_row": source_row,
                         "amount": str(net), "currency": currency, "date": parsed.value.isoformat(),
                         "cells": [{"ref": cell_ref(number, columns[name] + 1), "raw": value,
                                    "normalized": str(read_money(value).value)}
                                   for name in amounts for number, value in cells[name]],
                         "derivation": "Total - Taxes - Refunded Amount + Refunded Taxes"})

    hard = []
    if len(grid.rows) - layout.header_row > limits.max_data_rows:
        hard.append("too_many_rows")
    if len(currencies) > 1:
        hard.append("currency_conflict")
        problems.append(Problem("currency_conflict", "Currencies differ across orders. Split the file by currency before analysing."))
    dates = [line.sale_date for line in lines]
    grouped = {}
    for item in problems:
        grouped.setdefault((item.code, item.message), []).extend(item.rows)
    problems = [Problem(code, message, tuple(sorted(set(rows)))) for (code, message), rows in grouped.items()]
    problems.append(Problem("shopify_scope", "Order sales include shipping and exclude tax. Discounts are already in order totals. Refunds use the original order date; product sales and refund-period cash flow are not established by this export.", severity="info"))
    checks.append(Check("shopify_orders", bool(lines) and not hard, "Order totals counted once; only reconciled orders included."))
    return SalesImportResult(
        status=ImportStatus.READY if lines and not hard else ImportStatus.NEEDS_ANSWERS,
        kind=SalesKind.DETAIL, layout=layout.layout_id, layout_label=layout.label, header_row=layout.header_row,
        columns=layout.columns, headings=headings, contact_columns=contact_columns(headings, grid.rows[layout.header_row:]),
        lines=tuple(lines), problems=tuple(problems), questions=(), checks=tuple(checks), hard_to_read=tuple(hard),
        counts=Counts(records=len(grid.rows), rows_read=len(used_rows), rows_left_out=len(excluded), voided=len(voided),
                      orders=len(evidence), net_sales=sum((line.amount for line in lines), Decimal(0)),
                      date_from=min(dates) if dates else None, date_to=max(dates) if dates else None),
        evidence=MappingProxyType({"certainty": "schema_match", "scope": "orders_including_shipping_excluding_tax",
                                   "orders": evidence, "excluded": [{"code": item.code, "rows": list(item.rows)}
                                                                    for item in problems if item.rows]}),
    )

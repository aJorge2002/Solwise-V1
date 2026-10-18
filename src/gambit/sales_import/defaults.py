"""Zero-input import (2026-10-15): a recorded default for each sales question the file cannot answer. Pure.

Only the questions in proof.DEFAULTABLE are filled. Money questions (negatives, refunds, period) stay open."""
from __future__ import annotations

from dataclasses import replace

from gambit.assumptions import Assumption
from gambit.sales_import.contracts import DEFAULT_PLACEHOLDERS, Field, SalesImportResult, SalesKind, SalesOptions
from gambit.sales_import.proof import DEFAULTABLE
from gambit.sales_import.reader import import_sales

KIND_CHOICES = (("detail", "One row per sale"), ("summary", "One row per period or customer"))
ORDER_CHOICES = (("MDY", "Month first (01/02 = 2 January)"), ("DMY", "Day first (01/02 = 1 February)"))
COPY_CHOICES = (("once", "Count repeated rows once"), ("each", "Count every row"))
BASIS_CHOICES = (("order_total", "It includes tax and shipping"), ("merchandise", "It is the goods only"),
                 ("unresolved", "Not sure yet"))
PLACEHOLDER_CHOICES = (("default", "Leave them out"), ("none", "Count them"))
YEAR_CHOICES = (("20xx", "Read as 20xx"),)


def _open(result: SalesImportResult) -> set[str]:
    return {q.question_id for q in result.questions} & DEFAULTABLE


def _gaps_and_span(result: SalesImportResult) -> tuple[int, int]:
    """(months with no sales, months in the range) between the first and last sale date."""
    months = sorted({(l.sale_date.year, l.sale_date.month) for l in result.lines if l.sale_date})
    if not months:
        return 99, 0
    span = (months[-1][0] - months[0][0]) * 12 + months[-1][1] - months[0][1] + 1
    return span - len(months), span


def _date_order(data: bytes, options: SalesOptions) -> tuple[str, Assumption]:
    """Evidence order (controller ruling 2026-10-15):
    (a) only one order makes every date valid: the reader leaves a row out (counts.unreadable) when a date cannot be that
        order, so the clean try has the fewest left out and the most lines;
    (b) at least 3 dates read the same either way and exactly one order puts every unclear date inside their range;
    (c) one order leaves no empty month and the other does, over 3 or more months;
    (d) otherwise month first, as a doubt the owner is asked to confirm."""
    def make(order: str, why: str, confirm: bool = False) -> tuple[str, Assumption]:
        return order, Assumption("date_order", "Dates are read as", order, why, ORDER_CHOICES, confirm=confirm)

    tries = {o: import_sales(data, replace(options, date_order=o)) for o in ("MDY", "DMY")}
    fewest = min(r.counts.unreadable for r in tries.values())
    most = max(len(r.lines) for r in tries.values())
    clean = [o for o, r in tries.items() if r.counts.unreadable == fewest and len(r.lines) == most]
    if len(clean) == 1:
        return make(clean[0], "only this order makes every date valid")
    by_row = {o: {l.source_row: l.sale_date for l in r.lines if l.sale_date} for o, r in tries.items()}
    shared = by_row["MDY"].keys() & by_row["DMY"].keys()
    fixed = [by_row["MDY"][n] for n in shared if by_row["MDY"][n] == by_row["DMY"][n]]
    unclear = [n for n in shared if by_row["MDY"][n] != by_row["DMY"][n]]
    if len(fixed) >= 3 and unclear:
        low, high = min(fixed), max(fixed)
        fits = [o for o in ("MDY", "DMY") if all(low <= by_row[o][n] <= high for n in unclear)]
        if len(fits) == 1:
            return make(fits[0], f"this order keeps {len(unclear)} unclear date{'s' if len(unclear) != 1 else ''} inside the file's other dates")
    scores = {o: _gaps_and_span(tries[o]) for o in ("MDY", "DMY")}
    zero = [o for o in ("MDY", "DMY") if scores[o][0] == 0 and scores[o][1] >= 3]
    other_gaps = [o for o in ("MDY", "DMY") if scores[o][0] > 0 and scores[o][1] >= 3]
    if len(zero) == 1 and other_gaps:
        return make(zero[0], "this order gives months with no gaps")
    return make("MDY", "the dates read either way", confirm=True)


def apply_defaults(data: bytes, options: SalesOptions, result: SalesImportResult) -> tuple[SalesOptions, tuple[Assumption, ...]]:
    asked, assumed = _open(result), []
    fields = set(result.columns.values())
    if "kind" in asked:
        numbered = Field.ORDER_ID in fields
        dates = [l.sale_date for l in result.lines if l.sale_date]
        repeats = len(set(dates)) < len(dates)
        kind = SalesKind.DETAIL if numbered or repeats or Field.PERIOD_START not in fields else SalesKind.SUMMARY
        options = replace(options, kind=kind)
        if kind is SalesKind.SUMMARY:
            why, doubt = "it has a period column and one row per period", False
        elif numbered:
            why, doubt = "it has order numbers", False
        elif repeats:
            why, doubt = "several sales share a day", False
        else:
            why, doubt = "no order numbers or period column, so each row is read as one sale", True
        assumed.append(Assumption("kind", "Kind of file", kind.value, why, KIND_CHOICES, confirm=doubt))
    if "two_digit_years" in asked:
        options = replace(options, two_digit_years=True)
        assumed.append(Assumption("two_digit_years", "Two-digit years", "20xx", "two-digit years read as 20xx", YEAR_CHOICES))
    if "placeholders" in asked:
        options = replace(options, placeholders=DEFAULT_PLACEHOLDERS)
        assumed.append(Assumption("placeholders", "Placeholder names", "default",
                                  "names like Walk-in or Guest are not counted as customers", PLACEHOLDER_CHOICES))
    if "exact_copies" in asked:
        value = "once" if Field.ORDER_ID in fields else "each"
        options = replace(options, exact_copies=value)
        assumed.append(Assumption("exact_copies", "Repeated rows", value,
                                  "the order number repeats, so it is the same sale" if value == "once"
                                  else "no order number, so each row is a sale", COPY_CHOICES))
    basis = (result.evidence or {}).get("amount_basis")
    if basis and basis.get("asked"):   # never defaulted: it decides what the sales figure means, so only the owner can settle it
        known = options.amount_basis
        whole, total = basis["whole_dollar_after_removing_tax_and_shipping"], basis["of"]
        assumed.append(Assumption(
            "amount_basis", "Does the amount column include tax and shipping?", known or "unresolved",
            "your choice" if known else f"The file does not say. {whole} of {total} orders come to a whole-dollar amount without tax and "
                                         "shipping, which suggests it does.", BASIS_CHOICES, confirm=known is None))
    if "date_order" in asked:   # last: the tries run with every other default already applied
        order, a = _date_order(data, options)
        options = replace(options, date_order=order)
        assumed.append(a)
    return options, tuple(assumed)

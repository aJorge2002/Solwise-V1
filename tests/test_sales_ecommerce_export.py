"""Release blocker (2026-10-15): an ordinary e-commerce order export was not recognised. Owner's live test with a fictional
1,513-row file (`fixtures/sales/ecommerce_order_lines_2026.csv`): headings such as "Net Sales ($)" and "Refunds ($)" carry a
currency mark, so no heading matched the amount or the refund; SKU and Product both looked like the item; the owner was asked
for the kind of file and every column, and the preview said "1513 rows have no amount" when the amount column was simply not
matched. Root causes: `layouts._plain_heading` did not strip currency marks, "Refunds"/"Net Revenue"/"Customer ID" were not
known headings, and the reader counted every row as "no amount" when no amount column was matched at all.

The expected figures below are worked out here with the csv module only (no gambit code), so they are an independent key."""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from test_sales_web import alice, check_of, env, overview_id, post, sales_store, text, upload  # noqa: F401  (fixtures)

from gambit.sales_import import Field, ImportStatus, SalesKind, SalesOptions
from gambit.sales_import.layouts import recognise
from gambit.sales_import.reader import import_sales, read_sales_grid
from gambit.sales_import.suggest_columns import propose

F = Field
TODAY = date(2026, 10, 15)
FILE = Path(__file__).parent / "fixtures" / "sales" / "ecommerce_order_lines_2026.csv"
DATA = FILE.read_bytes()
ROWS = list(csv.DictReader(io.StringIO(DATA.decode("utf-8-sig"))))


def total(heading: str) -> Decimal:
    return sum((Decimal(r[heading]) for r in ROWS), Decimal("0"))


KEY = {
    "rows": len(ROWS),                                         # 1,513
    "gross": total("Gross Sales ($)"),                         # 87,199.00
    "discounts": total("Discounts ($)"),                       # 2,657.60
    "refunds": total("Refunds ($)"),                           # 2,983.45
    "net": total("Net Sales ($)"),                             # 81,557.95
    "units": total("Units"),                                   # 1,851
    "refunded_rows": sum(1 for r in ROWS if Decimal(r["Refunds ($)"]) != 0),
    "customers": len({r["Customer ID"] for r in ROWS}),
    "products": len({r["Product"] for r in ROWS}),
}


def read(data: bytes = DATA, **options):
    return import_sales(data, SalesOptions(today=TODAY, **options))


def column(name: str) -> int:
    return list(ROWS[0]).index(name)


# ---------------------------------------------------------------- the owner's file, read without a question


def test_the_key_is_what_the_file_says():
    assert KEY["rows"] == 1513 and KEY["net"] == Decimal("81557.95") and KEY["gross"] == Decimal("87199.0")
    assert KEY["gross"] - KEY["discounts"] - KEY["refunds"] == KEY["net"]   # the file's own columns agree


def test_the_file_is_recognised_as_a_sales_export_with_no_question():
    result = read()
    assert result.status is ImportStatus.READY, (result.hard_to_read, result.questions, result.checks)
    assert result.kind is SalesKind.DETAIL and not result.questions and not result.hard_to_read
    assert result.layout == "generic_headings"


@pytest.mark.parametrize("heading, role", [
    ("Order Date", F.SALE_DATE), ("Order ID", F.ORDER_ID), ("Units", F.QUANTITY), ("Net Sales ($)", F.AMOUNT),
    ("Refunds ($)", F.REFUND_AMOUNT), ("Gross Sales ($)", F.GROSS_AMOUNT), ("Discounts ($)", F.DISCOUNT),
    ("Unit Price ($)", F.UNIT_PRICE), ("Product", F.ITEM), ("Category", F.ITEM_CATEGORY), ("Channel", F.CHANNEL),
    ("Order Status", F.STATUS), ("Customer ID", F.CUSTOMER_NAME),
])
def test_each_standard_column_is_matched_to_its_role(heading, role):
    assert read().columns[column(heading)] is role


@pytest.mark.parametrize("heading", ["Month", "SKU", "Unit Cost ($)", "Payment Fees ($)", "Fulfillment Costs ($)",
                                     "Marketplace Fees ($)", "Contribution Profit ($)", "Discount Code"])
def test_costs_profit_and_codes_are_never_read_as_sales(heading):
    assert column(heading) not in read().columns


def test_cogs_is_read_as_the_product_cost_and_never_as_sales():
    result = read()
    assert result.columns[column("COGS ($)")] is F.PRODUCT_COST and F.AMOUNT in result.columns.values()
    assert column("COGS ($)") != next(i for i, f in result.columns.items() if f is F.AMOUNT)


def test_product_and_sku_stay_distinct_the_product_names_the_item():
    result = read()
    assert result.columns[column("Product")] is F.ITEM and column("SKU") not in result.columns
    assert {l.item for l in result.lines} == {r["Product"] for r in ROWS}      # never a SKU code


def test_every_row_is_read_and_nothing_is_left_out():
    result = read()
    assert result.counts.rows_read == KEY["rows"] and result.counts.rows_left_out == 0
    assert not result.problems and all(c.passed for c in result.checks)
    assert not any("no amount" in p.message for p in result.problems)


def test_the_figures_reconcile_with_the_file():
    result = read()
    assert result.counts.net_sales == KEY["net"]
    sales = [l for l in result.lines if not l.refund]
    refunds = [l for l in result.lines if l.refund]
    assert len(sales) == KEY["rows"] and len(refunds) == KEY["refunded_rows"] == 56
    assert -sum(l.amount for l in refunds) == KEY["refunds"]
    assert sum(l.amount for l in sales) == KEY["gross"] - KEY["discounts"]       # sales before refunds
    assert sum(l.quantity for l in sales) == KEY["units"]
    assert result.counts.customers == KEY["customers"] and result.counts.items == KEY["products"]
    assert (result.counts.date_from, result.counts.date_to) == (date(2026, 1, 1), date(2026, 9, 30))


def test_the_refund_basis_is_proved_by_the_files_own_columns_and_said():
    result = read()
    check = next(c for c in result.checks if c.name == "refund_basis")
    assert check.passed and "after refunds" in check.detail and "56" in check.detail


def test_the_free_heading_proposal_also_matches_without_ambiguity():
    proposal = propose(read_sales_grid(DATA), 1)
    assert proposal.columns[column("Net Sales ($)")] is F.AMOUNT
    assert proposal.columns[column("Refunds ($)")] is F.REFUND_AMOUNT
    assert proposal.columns[column("Product")] is F.ITEM and column("SKU") not in proposal.columns
    assert not proposal.unresolved


# ---------------------------------------------------------------- an unmatched column is not missing data


def test_an_unmatched_amount_column_is_never_reported_as_every_row_missing_an_amount():
    columns = {column("Order Date"): F.SALE_DATE, column("Order ID"): F.ORDER_ID, column("Units"): F.QUANTITY}
    result = read(columns=columns, header_row=1, kind=SalesKind.DETAIL)
    assert "no_amount" in result.hard_to_read
    assert not any(p.code == "blank_amount" for p in result.problems) and result.counts.blank_amount == 0


def test_a_genuinely_blank_amount_is_reported_with_its_own_row_only():
    lines = DATA.decode("utf-8-sig").splitlines()
    cells = next(csv.reader([lines[5]]))
    cells[column("Net Sales ($)")] = ""
    lines[5] = ",".join(cells)
    result = read(("\n".join(lines) + "\n").encode())
    blank = next(p for p in result.problems if p.code == "blank_amount")
    assert blank.rows == (6,) and blank.message.startswith("1 rows have no amount")
    assert result.counts.rows_read == KEY["rows"] - 1


# ---------------------------------------------------------------- heading variations


SMALL = [("2026-02-01", "A-1", "Mug", "2", "12.00", "24.00", "0", "0", "24.00"),
         ("2026-02-01", "A-1", "Tote", "1", "30.00", "30.00", "3.00", "0", "27.00"),
         ("2026-02-03", "A-2", "Mug", "1", "12.00", "12.00", "0", "12.00", "0"),
         ("2026-02-04", "A-3", "Cap", "1", "18.00", "18.00", "0", "0", "18.00")]
SMALL_NET = Decimal("69.00")


def small(headings=("Date", "Order ID", "Product", "Units", "Unit Price", "Gross Sales", "Discounts", "Refunds",
                    "Net Sales"), rows=SMALL, order=None) -> bytes:
    order = order or list(range(len(headings)))
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow([headings[i] for i in order])
    for r in rows:
        w.writerow([r[i] for i in order])
    return out.getvalue().encode()


@pytest.mark.parametrize("net", ["Net Sales ($)", "net_sales", "Net Revenue", "NET SALES (USD)", "Net Sales £", "net-sales",
                                 "Net Sales [$]", "Net Sales (€)"])
def test_net_sales_written_many_ways_is_the_amount(net):
    data = small(("Order Date", "Order ID", "Product", "Units", "Unit Price ($)", "Gross Sales ($)", "Discounts ($)",
                  "Refunds ($)", net))
    result = read(data)
    assert result.status is ImportStatus.READY and result.columns[8] is F.AMOUNT and result.counts.net_sales == SMALL_NET


@pytest.mark.parametrize("refund", ["Refunds", "Refunds ($)", "refund_amount", "Total Refunds", "Refunded Amount"])
def test_refunds_written_many_ways_are_the_refund_amount(refund):
    data = small(("Date", "Order ID", "Product", "Units", "Unit Price", "Gross Sales", "Discounts", refund, "Net Sales"))
    assert read(data).columns[7] is F.REFUND_AMOUNT


def test_reordered_columns_read_the_same_figures():
    result = read(small(order=[8, 2, 0, 7, 3, 1, 6, 5, 4]))
    assert result.status is ImportStatus.READY and result.counts.net_sales == SMALL_NET


def test_quoted_values_with_thousands_and_currency_signs_are_read():
    rows = [("2026-03-01", "B-1", "Desk", "1", "$1,250.00", "$1,250.00", "0", "0", "$1,250.00"),
            *SMALL[1:]]
    result = read(small(rows=rows))
    assert b'"$1,250.00"' in small(rows=rows) and result.counts.net_sales == SMALL_NET - Decimal("24.00") + Decimal("1250.00")


def test_a_zero_sale_is_a_stated_zero_and_a_blank_is_unknown():
    rows = [*SMALL, ("2026-02-05", "A-4", "Sticker", "1", "0", "0", "0", "0", "0"),
            ("2026-02-06", "A-5", "Pin", "1", "5.00", "5.00", "0", "0", "")]
    result = read(small(rows=rows))
    assert result.counts.rows_read == 5 and result.counts.net_sales == SMALL_NET
    assert next(p for p in result.problems if p.code == "blank_amount").rows == (7,)


def test_a_negative_net_without_a_refund_marker_is_asked_not_guessed():
    rows = [*SMALL, ("2026-02-05", "A-4", "Cap", "1", "18.00", "18.00", "0", "0", "-18.00")]
    result = read(small(headings=("Date", "Order ID", "Product", "Units", "Unit Price", "Gross Sales", "Discounts",
                                  "Refunds", "Net Sales"), rows=rows))
    assert result.status is ImportStatus.NEEDS_ANSWERS and "negatives" in {q.question_id for q in result.questions}


def test_a_short_malformed_row_is_left_out_and_named():
    data = small() + b"2026-02-07,A-9\n"
    result = read(data)
    assert result.counts.net_sales == SMALL_NET
    assert any(6 in p.rows for p in result.problems)


def test_two_currencies_in_one_file_are_still_refused():
    data = b"Date,Product,Net Sales,Currency\n2026-01-01,Mug,10.00,USD\n2026-01-02,Mug,10.00,EUR\n"
    assert read(data).status.value == "refused"


# ---------------------------------------------------------------- order lines, exact copies and double counting


def test_several_lines_of_one_order_are_not_duplicates():
    result = read(small())
    assert result.status is ImportStatus.READY and len([l for l in result.lines if l.order_id == "A-1"]) == 2
    assert "exact_copies" not in {q.question_id for q in result.questions}


def test_an_exact_copy_of_a_row_is_asked_about_and_never_silently_counted_twice():
    data = small(rows=[*SMALL, SMALL[3]])
    result = read(data)
    question = next(q for q in result.questions if q.question_id == "exact_copies")
    assert "1 row" in question.prompt and result.status is ImportStatus.NEEDS_ANSWERS
    assert result.counts.net_sales == SMALL_NET                                 # held back until answered
    once = read(data, exact_copies="once")
    assert once.status is ImportStatus.READY and once.counts.net_sales == SMALL_NET and once.counts.rows_left_out == 1
    assert any(p.code == "exact_copies_left_out" and p.rows == (6,) for p in once.problems)
    each = read(data, exact_copies="each")
    assert each.status is ImportStatus.READY and each.counts.net_sales == SMALL_NET + Decimal("18.00")


# ---------------------------------------------------------------- genuine ambiguity: one targeted question


AMBIGUOUS = small(("Date", "Order ID", "Product", "Units", "Unit Price", "Gross Sales", "Discounts", "Total", "Net Sales"),
                  rows=[r[:7] + (r[8], r[8]) for r in SMALL if r[7] == "0"])   # "Total" and "Net Sales": both could be the amount


def test_two_headings_that_both_name_the_amount_are_not_guessed_and_only_they_are_offered():
    match = recognise(read_sales_grid(AMBIGUOUS))
    assert match is not None and F.AMOUNT not in match.columns.values() and dict(match.ambiguous) == {F.AMOUNT: (7, 8)}
    result = read(AMBIGUOUS)
    question = next(q for q in result.questions if q.question_id == "pick_amount")
    assert "Which one is the total of each sale after discounts?" in question.prompt
    assert question.options == (("7", "Total (column H)"), ("8", "Net Sales (column I)"))
    assert result.status is ImportStatus.NEEDS_ANSWERS and not result.lines and not result.problems
    assert "no_amount" not in result.hard_to_read and "kind" not in {q.question_id for q in result.questions}


def test_the_owners_pick_is_used_and_a_column_that_was_not_offered_is_ignored():
    picked = read(AMBIGUOUS, picks={F.AMOUNT: 8})
    assert picked.status is ImportStatus.READY and picked.columns[8] is F.AMOUNT and 7 not in picked.columns
    assert picked.counts.net_sales == Decimal("69.00")
    not_offered = read(AMBIGUOUS, picks={F.AMOUNT: 2})                     # column C (Product) was never a candidate
    assert not_offered.columns[2] is F.ITEM and "pick_amount" in {q.question_id for q in not_offered.questions}


def test_an_ambiguous_status_is_asked_about_even_when_the_amount_is_proved_by_arithmetic():
    data = (b"Date,Product,Quantity,Unit Price,Booked,Status,Order Status\n"
            b"2026-01-01,Mug,2,12.00,24.00,paid,done\n2026-01-02,Cap,1,18.00,18.00,paid,done\n"
            b"2026-01-03,Tote,1,30.00,30.00,void,done\n")
    match = recognise(read_sales_grid(data))
    assert match is not None and match.columns[4] is F.AMOUNT and dict(match.ambiguous) == {F.STATUS: (5, 6)}
    assert "pick_status" in {q.question_id for q in read(data).questions}


def test_matching_a_date_of_sale_column_by_hand_settles_the_kind_without_asking():
    columns = {column("Order Date"): F.SALE_DATE, column("Net Sales ($)"): F.AMOUNT, column("Product"): F.ITEM}
    result = read(columns=columns, header_row=1)
    assert result.kind is SalesKind.DETAIL and "kind" not in {q.question_id for q in result.questions}
    assert "kind" in {q.question_id for q in read(columns={column("Net Sales ($)"): F.AMOUNT}, header_row=1).questions}


def test_the_proposal_for_an_unrecognised_file_names_both_candidates():
    data = b"Paid,Total,Net Sales ($)\n2026-01-01,10.00,9.00\n"
    amount = next(u for u in propose(read_sales_grid(data), 1).unresolved if u.role is F.AMOUNT)
    assert amount.candidates == ("Total", "Net Sales ($)")


def test_the_check_page_asks_one_question_for_the_ambiguous_amount_and_the_answer_makes_it_ready(env, alice):
    url = check_of(upload(env, alice, AMBIGUOUS))
    page = text(alice.get(url))
    assert "What kind of sales file is this?" not in page and "This file is hard to read" not in page
    fieldset = page.split("Which one is the total of each sale after discounts?", 1)[1].split("</fieldset>", 1)[0]
    assert re.findall(r'name="ans:pick_amount" value="(\d+)"', fieldset) == ["7", "8"]   # only the two candidates
    assert post(env, alice, url + "/answers", {"ans:pick_amount": "2"}).status_code == 400   # not offered: refused
    assert post(env, alice, url + "/answers", {"ans:pick_amount": "8"}).status_code == 302
    page = text(alice.get(url))
    assert not re.search(r'<button[^>]*disabled[^>]*>\s*<span class="btn-label">Looks right, analyse', page)
    sales_id = overview_id(post(env, alice, url + "/analyse"))
    assert sales_store(env).get_upload("id-alice@test.co", sales_id) is not None


# ---------------------------------------------------------------- through the real routes: confirm before saving


def test_the_owners_file_reaches_a_short_review_and_is_saved_only_after_confirming(env, alice):
    url = check_of(upload(env, alice, DATA, name="Solwise_Sales_Transactions_2026.csv"))
    page = text(alice.get(url))
    assert "Your sales file was read" in page and "did not recognise" not in page
    assert "What kind of sales file is this?" not in page and "no amount" not in page
    assert "1513" in page.replace(",", "") and "2026-01-01 to 2026-09-30" in page
    assert "81,557.95" in page
    review = page.split('id="sales-fields"', 1)[1].split("</section>", 1)[0]
    assert "Net Sales ($)" in review and "Refunds ($)" in review and "Product" in review
    assert re.search(r'<details[^>]*id="check-columns-more"', page)                # the full table is folded away
    assert not re.search(r'<button[^>]*disabled[^>]*>\s*<span class="btn-label">Looks right, analyse', page)
    assert sales_store(env).list_uploads("id-alice@test.co") == []                     # nothing saved before the click
    sales_id = overview_id(post(env, alice, url + "/analyse"))
    saved = sales_store(env).get_upload("id-alice@test.co", sales_id)
    assert saved is not None


def test_the_step_list_shows_the_one_question_not_a_whole_matching_step():
    from gambit.web.check_steps import sales_steps
    labels = [s.label for s in sales_steps(read(AMBIGUOUS), False)]
    assert "Match the column with the amount of each sale" not in labels
    assert any(l.startswith("Answer: More than one column could be the amount") for l in labels)

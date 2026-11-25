"""The owner's two test statements (2026-10-12, fictional figures): a clean P&L whose sub-account names say their
category ("Cost of Goods Sold - Products"), and a messy copy (accounting negatives, $ amounts, FY headings, a
duplicated row, a blank cell, a total that disagrees with its lines). Root cause of the six false mismatches: the
importer did not read the category from "Category - Sub-account" names, asked 13 questions with "Revenue (sales)"
offered first, and answering them that way made the engine (correctly) report six mismatches."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from gambit.books.report import analyze_csv
from gambit.books_import import ImportOptions, ImportStatus, import_statement
from gambit.books_import.labels import classify_label

OWNER = Path(__file__).parent / "fixtures" / "books" / "owner"
CLEAN = (OWNER / "clean_pl.csv").read_bytes()
MESSY = (OWNER / "messy_pl.csv").read_bytes()


def metrics(result):
    out = analyze_csv(result.canonical_csv)
    values = {}
    for m in out.metrics:
        if m.status.value == "ok" and m.value is not None and hasattr(m.value, "minor"):
            values[(m.formula_id.split(".")[0], m.period_id[1:5])] = Decimal(m.value.minor) / 100
    return out, values


@pytest.mark.parametrize("label, target", [
    ("Cost of Goods Sold - Products", "cogs"), ("Cost of Goods Sold - Payment Processing", "cogs"),
    ("Operating Expenses - Paid Advertising", "opex"), ("Operating Expenses - Depreciation", "opex"),
    ("Expenses: Rent", "opex"), ("Cost of Sales / Freight", "cogs"), ("Other Income - Interest", "other_income"),
    ("Sales - Returns", "revenue_adjustment"), ("Returns", "revenue_adjustment"), ("Returns and discounts", "revenue_adjustment"),
    ("Sales returns", "revenue_adjustment"), ("Sales Refunds", "revenue_adjustment"),
])
def test_a_category_prefix_names_the_category(label, target):
    info = classify_label(label)
    assert info.kind == "category" and info.target.value == target, (label, info)


def test_sales_refunds_are_a_deduction_without_asking_the_owner_to_classify_them():
    data = (b"account,2026-01,currency\nGross Sales,3156.00,USD\nSales Discounts,51.00,USD\n"
            b"Sales Refunds,111.60,USD\nNet Revenue,2993.40,USD\nCost of Goods Sold,1106.00,USD\n"
            b"Gross Profit,1887.40,USD\nOperating Expenses,3574.80,USD\nOperating Profit,-1687.40,USD\n")
    result = import_statement(data, ImportOptions(currency="USD", unit_scale=1, statement_complete=True))
    assert not any(q.id == "category:sales refunds" for q in result.clarifications)
    refund = next(record for record in result.records if record.account == "Sales Refunds")
    assert (refund.category, refund.amount) == ("revenue_adjustment", "111.60")
    out, values = metrics(result)
    assert values[("net_revenue", "2026")] == Decimal("2993.40")
    assert not [issue for issue in out.issues if issue.error_code == "RECONCILIATION_MISMATCH"]


@pytest.mark.parametrize("label", ["Ads spend", "Software / Apps", "Smith - Johnson Ltd"])
def test_a_dash_without_a_known_category_before_it_stays_unknown(label):
    assert classify_label(label).kind == "unknown", label


def test_the_clean_statement_asks_only_the_units_and_whether_the_years_are_calendar_years():
    r = import_statement(CLEAN, ImportOptions(currency="USD"))
    assert sorted(q.id for q in r.clarifications if q.blocking) == ["periods:calendar", "unit_scale"]  # was 15


def test_the_clean_statement_reconciles_exactly():
    r = import_statement(CLEAN, ImportOptions(currency="USD", unit_scale=1, calendar_periods=True))
    assert r.status is ImportStatus.READY
    out, v = metrics(r)
    assert not [i for i in out.issues if i.error_code == "RECONCILIATION_MISMATCH"]
    expected = {("net_revenue", "2024"): 910000, ("gross_profit", "2024"): 550000, ("operating_profit", "2024"): 150000,
                ("net_revenue", "2025"): 1060000, ("gross_profit", "2025"): 581000, ("operating_profit", "2025"): 41000,
                ("cost_of_goods_sold", "2024"): 360000, ("operating_expenses", "2025"): 540000}
    for key, amount in expected.items():
        assert v[key] == amount, key


def test_the_owners_six_mismatches_are_what_wrong_answers_produce_and_are_still_reported():
    """Real inconsistencies are never suppressed: classing the cost lines as revenue still fails reconciliation."""
    names = ["cost of goods sold products", "cost of goods sold inbound freight", "cost of goods sold packaging",
             "cost of goods sold payment processing"]
    r = import_statement(CLEAN, ImportOptions(currency="USD", unit_scale=1, calendar_periods=True,
                                              category_overrides={n: "revenue" for n in names}))
    out, _ = metrics(r)
    assert any(i.error_code == "RECONCILIATION_MISMATCH" for i in out.issues)


# ---------------------------------------------------------------- FY headings: one question for the whole file

from datetime import date  # noqa: E402

from gambit.books_import import options_with_answers  # noqa: E402
from gambit.books_import.values import parse_period  # noqa: E402


@pytest.mark.parametrize("heading, same_as", [("FY 2024 ($)", "FY 2024"), ("FY25 USD", "FY25"), ("2024 ($)", "2024"),
                                              ("Year 2024 (USD)", "Year 2024"), ("FY 2024 ($000)", "FY 2024")])
def test_currency_and_unit_marks_in_a_period_heading_are_ignored_for_the_period(heading, same_as):
    assert parse_period(heading, None) == parse_period(same_as, None)


def two_fy(headings=("FY 2024", "FY25")):
    return (f"Line item,{headings[0]},{headings[1]}\nSales,100,120\nOperating expenses,10,12\n").encode()


def test_fiscal_year_labels_ask_one_question_for_the_whole_file():
    r = import_statement(two_fy(), ImportOptions(currency="USD", unit_scale=1))
    period_questions = [q for q in r.clarifications if q.kind in ("period", "fiscal_year_end")]
    assert [q.id for q in period_questions] == ["periods:fiscal_year_end"]
    q = period_questions[0]
    assert q.options[0].value == "12" and "December" in q.options[0].label


@pytest.mark.parametrize("answer, first, second", [
    ("12", (date(2024, 1, 1), date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 12, 31))),
    ("6", (date(2023, 7, 1), date(2024, 6, 30)), (date(2024, 7, 1), date(2025, 6, 30))),
    ("March", (date(2023, 4, 1), date(2024, 3, 31)), (date(2024, 4, 1), date(2025, 3, 31))),
])
def test_the_fiscal_year_end_answer_dates_every_fy_column(answer, first, second):
    data = two_fy()
    asked = import_statement(data, ImportOptions(currency="USD", unit_scale=1))
    options = options_with_answers(ImportOptions(currency="USD", unit_scale=1), asked.clarifications,
                                   {"periods:fiscal_year_end": answer})
    r = import_statement(data, options)
    assert r.status is ImportStatus.READY
    assert [(p.start, p.end) for p in r.periods] == [first, second]


def test_a_bad_fiscal_year_end_answer_is_refused():
    asked = import_statement(two_fy(), ImportOptions(currency="USD", unit_scale=1))
    with pytest.raises(ValueError):
        options_with_answers(None, asked.clarifications, {"periods:fiscal_year_end": "Smarch"})


# ---------------------------------------------------------------- evidence from a stated total (no guessing)


def block(*rows, total=("Total Operating Expenses", 400, 540)):
    lines = ["Line item,2024,2025", "Sales,1000,1200", "Operating Expenses - Rent,100,120"]
    lines += [f"{n},{a},{b}" for n, a, b in rows] + [f"{total[0]},{total[1]},{total[2]}"]
    return ("\n".join(lines) + "\n").encode()


def ask(data, **extra):
    return import_statement(data, ImportOptions(currency="USD", unit_scale=1, calendar_periods=True, **extra))


def test_an_unknown_line_inside_a_block_that_adds_up_to_its_total_takes_that_category():
    r = ask(block(("Ads spend", 300, 420)))
    assert not [q for q in r.clarifications if q.kind == "category"]
    assert r.status is ImportStatus.READY
    assert any("Ads spend" in i.message and "operating expenses" in i.message for i in r.issues)


def test_an_unknown_line_is_still_asked_when_the_block_does_not_add_up():
    r = ask(block(("Ads spend", 250, 420)))  # 100 + 250 != 400 in 2024
    assert [q.id for q in r.clarifications if q.kind == "category"] == ["category:ads spend"]


def test_an_unknown_line_is_still_asked_when_its_block_mixes_categories():
    data = ("Line item,2024,2025\nSales,1000,1200\nCost of goods sold,100,120\nAds spend,300,420\n"
            "Total Operating Expenses,400,540\n").encode()
    assert "category:ads spend" in [q.id for q in ask(data).clarifications]


def test_an_owner_answer_always_wins_over_the_evidence():
    r = ask(block(("Ads spend", 300, 420)), category_overrides={"ads spend": "cogs"})
    assert r.status is ImportStatus.READY
    assert str(next(m for m in r.mapping if m.label == "Ads spend").target) in ("cogs", "Category.COGS")


def test_an_exact_duplicate_row_is_counted_once_only_when_the_total_proves_it():
    proved = ask(block(("Ads spend", 300, 420), ("Ads spend", 300, 420)))
    assert proved.status is ImportStatus.READY
    assert any("duplicate" in e.reason for e in proved.excluded)
    not_proved = ask(block(("Ads spend", 150, 210), ("Ads spend", 150, 210)))  # both rows are needed: 100+150+150=400
    assert not any("duplicate" in e.reason for e in not_proved.excluded)


def test_the_messy_statement_reads_with_three_plain_questions_and_reconciles_2024():
    first = import_statement(MESSY, ImportOptions(currency="USD"))
    asked = sorted(q.id for q in first.clarifications if q.blocking)
    assert asked == ["periods:fiscal_year_end", "unit_scale"]
    r = import_statement(MESSY, ImportOptions(currency="USD", unit_scale=1, fiscal_year_end=12))
    assert r.status is ImportStatus.READY
    out, v = metrics(r)
    assert v[("net_revenue", "2024")] == 910000 and v[("operating_expenses", "2024")] == 400000
    assert v[("operating_profit", "2024")] == 150000
    assert not [i for i in out.issues if i.error_code == "RECONCILIATION_MISMATCH" and i.period_id.startswith("P2024")]


def test_an_unknown_line_is_still_asked_when_another_complete_year_contradicts_the_total():
    r = ask(block(("Ads spend", 300, 400)))  # 2024: 100 + 300 = 400 (adds up); 2025: 120 + 400 = 520 != 540
    assert "category:ads spend" in [q.id for q in r.clarifications]


def test_a_lone_unknown_line_that_happens_to_equal_a_total_is_still_asked():
    data = "Line item,2024,2025\nSales,1000,1200\nMystery,400,540\nTotal Operating Expenses,400,540\n".encode()
    assert "category:mystery" in [q.id for q in ask(data).clarifications]  # no recognised line vouches for it


# ---------------------------------------------------------------- monthly table: months in rows, a business-name column

COFFEE = (OWNER / "coffee_monthly_pl.csv").read_bytes()


def test_a_monthly_table_with_a_business_name_column_is_recognised():
    r = import_statement(COFFEE, ImportOptions(currency="USD", unit_scale=1))
    assert r.status is not ImportStatus.REJECTED, [i.message for i in r.issues]
    assert r.layout.value == "periods_by_category"
    assert len(r.periods) == 12
    assert (r.periods[0].start, r.periods[0].end) == (date(2025, 1, 1), date(2025, 1, 31))
    assert (r.periods[-1].start, r.periods[-1].end) == (date(2025, 12, 1), date(2025, 12, 31))
    assert any(c.role == "ignored" and c.header == "Business Name" for c in r.columns)


@pytest.mark.parametrize("label", ["Rent and Occupancy", "Marketing and Advertising", "Software and Subscriptions",
                                   "Insurance", "Utilities", "Office and Supplies", "Professional Services",
                                   "Other Operating Expenses", "Rent", "Advertising", "Office supplies"])
def test_everyday_overhead_names_are_operating_expenses(label):
    info = classify_label(label)
    assert info.kind == "category" and info.target.value == "opex", (label, info)


def coffee(**extra):
    return import_statement(COFFEE, ImportOptions(currency="USD", unit_scale=1, **extra))


def test_the_monthly_table_asks_only_the_units():
    r = import_statement(COFFEE, ImportOptions(currency="USD"))
    assert [q.id for q in r.clarifications if q.blocking] == ["unit_scale"]
    assert coffee().status is ImportStatus.READY


def test_payroll_is_operating_expenses_when_the_file_has_its_own_cost_of_goods_sold():
    r = coffee()
    assert str(next(m for m in r.mapping if m.label == "Payroll Expense").target) in ("opex", "Category.OPEX")
    without_cogs = "Period,Revenue,Payroll Expense\n2025-01,100,40\n".encode()
    asked = import_statement(without_cogs, ImportOptions(currency="USD", unit_scale=1))
    assert "category:payroll expense" in [q.id for q in asked.clarifications]  # could be a direct cost: still asked


def test_a_total_expenses_column_that_includes_cogs_is_a_check_not_operating_expenses():
    out = analyze_csv(coffee().canonical_csv)
    assert not [i for i in out.issues if i.error_code == "RECONCILIATION_MISMATCH"]
    assert not out.blocked

    def year(key):  # the sum of the 12 monthly results
        found = [Decimal(m.value.minor) / 100 for m in out.metrics
                 if m.formula_id.split(".")[0] == key and m.status.value == "ok" and m.comparison_period_id is None]
        assert len(found) == 12, (key, len(found))
        return sum(found)
    assert year("total_revenue") == 639190
    assert year("cost_of_goods_sold") + year("operating_expenses") == 517368
    assert year("net_profit") == 121822  # COGS is subtracted once


def test_a_net_profit_that_equals_revenue_minus_costs_proves_there_are_no_other_items():
    r = coffee()
    assert any(i.code == "ZERO_FROM_NET_PROFIT" for i in r.issues)
    assert not [q for q in r.clarifications if q.kind == "missing_category"]


def test_without_a_stated_net_profit_other_items_are_never_assumed_zero():
    lines = COFFEE.decode().splitlines()
    dropped = "\n".join(",".join(l.split(",")[:-1]) for l in lines).encode()  # no Net Profit column
    r = import_statement(dropped, ImportOptions(currency="USD", unit_scale=1))
    assert any(q.kind == "missing_category" for q in r.clarifications)


def test_a_total_expenses_that_matches_neither_reading_is_still_a_real_mismatch():
    bad = COFFEE.replace(b",36715,6135", b",36000,6135")
    out, _ = metrics(import_statement(bad, ImportOptions(currency="USD", unit_scale=1)))
    assert any(i.error_code == "RECONCILIATION_MISMATCH" for i in out.issues)


@pytest.mark.parametrize("period", ["Jan 2025", "January 2025", "01/2025", "2025-01"])
def test_monthly_period_spellings(period):
    data = f"Business Name,Month,Revenue,Cost of Goods Sold\nCo,{period},100,40\nCo,Feb 2025,110,44\n".encode()
    r = import_statement(data, ImportOptions(currency="USD", unit_scale=1))
    assert r.status is not ImportStatus.REJECTED and r.periods[0].start == date(2025, 1, 1), [i.message for i in r.issues]


def test_a_missing_monthly_value_stays_missing():
    gap = COFFEE.replace(b"2025-03,46875,14063,15100,4200,2100", b"2025-03,46875,14063,15100,4200,")
    out, _ = metrics(import_statement(gap, ImportOptions(currency="USD", unit_scale=1)))
    march = [m for m in out.metrics if m.period_id.startswith("P2025-03") and m.formula_id.startswith("operating_expenses")]
    assert march and march[0].status.value != "ok"  # never a zero


def test_without_cost_of_goods_sold_total_expenses_is_the_operating_expenses_total():
    data = "Period,Revenue,Rent,Utilities,Total Expenses\n2025-01,100,30,10,40\n2025-02,110,30,12,42\n".encode()
    r = import_statement(data, ImportOptions(currency="USD", unit_scale=1))
    assert not any(i.code == "ALL_COSTS_TOTAL" for i in r.issues)
    out, _ = metrics(r)
    assert not any(i.error_code == "RECONCILIATION_MISMATCH" for i in out.issues)


def test_a_net_profit_that_does_not_add_up_proves_nothing_and_the_owner_is_asked():
    off = COFFEE.replace(b",36715,6135", b",36715,6000")  # January's net profit no longer equals revenue - costs
    r = import_statement(off, ImportOptions(currency="USD", unit_scale=1))
    assert not any(i.code == "ZERO_FROM_NET_PROFIT" for i in r.issues)
    assert any(q.kind == "missing_category" for q in r.clarifications)


def test_a_column_that_varies_before_the_month_is_never_silently_dropped():
    data = ("Store,Month,Revenue,Cost of Goods Sold\nNorth,2025-01,100,40\nSouth,2025-02,90,30\n"
            "North,2025-03,110,44\n").encode()  # different months, so only this rule can notice the Store column
    r = import_statement(data, ImportOptions(currency="USD", unit_scale=1))
    assert not (r.layout and r.layout.value == "periods_by_category" and r.status is ImportStatus.READY)


# ---------------------------------------------------------------- UK management accounts (months, YTD, EBITDA, TBC)

UK = (OWNER / "uk_mgmt_accounts.csv").read_bytes()  # the owner's draft management accounts, Jan-Sep 2026


def test_management_accounts_ask_three_questions_instead_of_ten():
    """Units, plus two lines the arithmetic cannot settle: in July the stated EBITDA is 1,335 more than gross profit
    minus the costs above it (exactly July's Misc), so the file disagrees with itself there and nothing is inferred
    from that block. Amazon fees could be a cost of sales, Misc anything: asked, one at a time."""
    r = import_statement(UK, ImportOptions(currency="GBP"))
    assert sorted(q.id for q in r.clarifications if q.blocking) == ["category:amazon fees", "category:misc", "unit_scale"]


def test_a_ytd_column_is_a_total_checked_against_the_months_not_a_period():
    r = import_statement(UK, ImportOptions(currency="GBP", unit_scale=1))
    assert len(r.periods) == 9 and not any("ytd" in p.label.lower() for p in r.periods)


def test_lines_between_two_stated_results_take_their_category_from_the_arithmetic():
    r = import_statement(UK, ImportOptions(currency="GBP", unit_scale=1))
    by = {m.label: str(m.target) for m in r.mapping}
    for name in ("Freight in", "Duty", "Stock write-offs"):
        assert by[name] in ("cogs", "Category.COGS"), (name, by[name])
    for name in ("Rent & rates", "Software / SaaS", "Vehicle"):
        assert by[name] in ("opex", "Category.OPEX"), (name, by[name])
    assert by["Returns & credits"] in ("revenue_adjustment", "Category.REVENUE_ADJUSTMENT")


def test_management_accounts_reconcile_and_september_projects_stay_missing():
    answers = {"amazon fees": "opex", "misc": "opex"}
    out = analyze_csv(import_statement(UK, ImportOptions(currency="GBP", unit_scale=1, category_overrides=answers)).canonical_csv)
    assert not [i for i in out.issues if i.error_code == "RECONCILIATION_MISMATCH"]
    gp = {m.period_id[1:8]: Decimal(m.value.minor) / 100 for m in out.metrics
          if m.formula_id.startswith("gross_profit") and m.status.value == "ok"}
    assert gp["2026-01"] == 88931 and gp["2026-08"] == 101572
    assert "2026-09" not in gp  # Projects revenue was "TBC": September's revenue and gross profit are not available


def test_a_revenue_total_with_returns_taken_off_is_net_revenue_and_a_wrong_one_is_still_reported():
    r = import_statement(UK, ImportOptions(currency="GBP", unit_scale=1,
                                           category_overrides={"amazon fees": "opex", "misc": "opex"}))
    assert any(i.code == "NET_REVENUE_TOTAL" for i in r.issues)
    wrong = UK.replace(b"TOTAL REVENUE,284059", b"TOTAL REVENUE,284000")
    refused = import_statement(wrong, ImportOptions(currency="GBP", unit_scale=1,
                                                    category_overrides={"amazon fees": "opex", "misc": "opex"}))
    assert not refused.ready and any(i.code == "CONFLICTING_TOTAL" for i in refused.issues)  # never hidden


def test_a_revenue_total_before_returns_stays_total_sales():
    data = b"Line,2024\nSales,1000\nReturns,-100\nTotal Revenue,1000\nOperating expenses,400\n"
    r = import_statement(data, ImportOptions(currency="USD", unit_scale=1, calendar_periods=True))
    assert not any(i.code == "NET_REVENUE_TOTAL" for i in r.issues)
    out, _ = metrics(r)
    assert not any(i.error_code == "RECONCILIATION_MISMATCH" for i in out.issues)

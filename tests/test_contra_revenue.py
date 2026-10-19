"""Contra-revenue lines (discounts, refunds, returns, allowances) read by their names, not their signs (2026-10-19).

The Harbor & Pine workbook (synthetic) lists "Promotional discounts" and "Product refunds" as negative amounts under its
REVENUE heading and states net revenue with them already taken off. Solwise used to file them as sales, block every month
with "cannot tell whether this is a credit, a reversal or a sign mistake", and then report that the file had no refunds or
discounts. These tests pin the accounting-aware reading without hardcoding that workbook.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from books_support import build, codes, find, row
from gambit.books.contracts import Category, MetricStatus, ResultStatus
from gambit.books.report import analyze_csv
from gambit.books_import.contracts import ImportOptions, ImportStatus
from gambit.books_import.importer import import_rows, import_statement, options_with_answers
from gambit.books_import.labels import classify_label, header_kind
from gambit.spreadsheet import xlsx

HARBOR = Path(__file__).resolve().parent / "fixtures" / "pl_workbooks" / "HarborPine_Financial_Statements.xlsx"
USD = ImportOptions(currency="USD", unit_scale=1, accounting_basis="accrual")
MONTHS = ["2026-01", "2026-02", "2026-03"]
PID = "P2026-01-01_2026-01-31"


def statement(revenue_rows, *, net=None, tax=("Income tax expense", 0, 0, 0)):
    """A three-month P&L, accounts in rows and months in columns, with a REVENUE heading."""
    rows = [["Account"] + MONTHS, ["REVENUE", "", "", ""]]
    rows += [[label, *map(str, values)] for label, *values in revenue_rows]
    if net is not None:
        rows.append(["NET REVENUE", *map(str, net)])
    rows += [["COST OF GOODS SOLD", "", "", ""], ["Product cost", "300", "300", "300"],
             ["OPERATING EXPENSES", "", "", ""], ["Rent", "100", "100", "100"]]
    if tax is not None:
        rows += [["TAXES", "", "", ""], [tax[0], *map(str, tax[1:])]]
    return rows


def run(rows, options=USD, answers=None):
    result = import_rows(rows, options)
    if answers:
        result = import_rows(rows, options_with_answers(options, result.clarifications, answers))
    return result


def targets(result):
    return {m.key: m.target for m in result.mapping}


# ---------------------------------------------------------------- labels


@pytest.mark.parametrize("label", [
    "Promotional discounts", "4010 – Promotional discounts", "Product refunds", "Customer refunds",
    "Sales returns and allowances", "Returns", "Volume rebates", "Chargebacks", "Coupon discounts",
    "Markdowns", "Sales allowances", "Client credits", "Customer credits",
])
def test_contra_revenue_names_are_recognised_by_their_words(label):
    info = classify_label(label)
    assert (info.kind, info.target) == ("category", Category.REVENUE_ADJUSTMENT)


@pytest.mark.parametrize("label", [
    "Return shipping costs", "Purchase discounts", "Supplier rebates", "Discount income received",
    "Refund processing fees", "Promotional materials", "Credit card fees", "Tax credits", "Line of credit interest",
])
def test_words_that_only_look_like_contra_revenue_are_not_read_as_it(label):
    assert classify_label(label).target is not Category.REVENUE_ADJUSTMENT


@pytest.mark.parametrize("label", ["Entity income tax expense", "7200 – Entity income tax expense",
                                   "Provision for income taxes", "Federal income tax"])
def test_income_tax_names_are_taxes(label):
    assert classify_label(label).target is Category.TAX


@pytest.mark.parametrize("label", ["Sales tax payable", "Income tax payable", "Sales tax collected"])
def test_tax_balances_are_not_income_tax_expense(label):
    assert classify_label(label).target is not Category.TAX


@pytest.mark.parametrize("header", ["12M Total", "12m total", "Total 12M", "6 mo total"])
def test_short_month_total_headers_are_total_columns(header):
    assert header_kind(header) == "total"


@pytest.mark.parametrize("label", ["Other income and expenses", "Other income and expense", "Other income (expense)",
                                   "Other Income/(Expense)", "Income and expenses"])
def test_a_heading_that_names_two_sections_groups_them(label):
    from gambit.books_import.labels import section_heading
    assert section_heading(label) == "container"


@pytest.mark.parametrize("label", ["Other income", "Operating expenses", "Revenue", "Rent and utilities"])
def test_single_section_headings_and_accounts_are_not_containers(label):
    from gambit.books_import.labels import section_heading
    assert section_heading(label) != "container"


def test_lines_under_a_mixed_other_income_and_expenses_heading_keep_their_own_names():
    rows = statement([("Product sales", 1000, 1000, 1000)], tax=None)
    rows += [["Other income and expenses", "", "", ""], ["Other income", "5", "0", "0"],
             ["Interest expense", "20", "20", "20"], ["Income tax expense", "0", "0", "0"]]
    result = run(rows)
    assert not [c.id for c in result.clarifications if c.blocking]
    t = targets(result)
    assert (t["other income"], t["interest expense"], t["income tax expense"]) == ("other_income", "other_expense", "tax")


# ---------------------------------------------------------------- 1, 2: legitimate negative contra lines


def test_negative_promotional_discounts_are_revenue_adjustments_and_not_ambiguous():
    rows = statement([("Gross product sales", 1000, 1100, 1200), ("Promotional discounts", -50, -55, -60)],
                     net=(950, 1045, 1140))
    result = run(rows)
    assert result.status is ImportStatus.READY
    assert targets(result)["promotional discounts"] == "revenue_adjustment"
    analysis = analyze_csv(result.canonical_csv)
    assert "AMBIGUOUS_SIGN" not in codes(analysis)
    assert analysis.result_status is not ResultStatus.BLOCKED
    assert find(analysis, "revenue_adjustments", PID).value.minor == 50_00
    assert find(analysis, "net_revenue", PID).value.minor == 950_00


@pytest.mark.parametrize("sign", [-1, 1])  # both sign conventions for a contra line
def test_refunds_and_returns_in_either_sign_convention_reduce_revenue(sign):
    rows = statement([("Product sales", 1000, 1000, 1000), ("Product refunds", sign * 40, sign * 40, sign * 40),
                      ("Sales returns", sign * 10, sign * 10, sign * 10)], net=(950, 950, 950))
    result = run(rows)
    assert {targets(result)[k] for k in ("product refunds", "sales returns")} == {"revenue_adjustment"}
    analysis = analyze_csv(result.canonical_csv)
    assert not {"AMBIGUOUS_SIGN", "RECONCILIATION_MISMATCH"} & set(codes(analysis))
    assert find(analysis, "revenue_adjustments", PID).value.minor == 50_00
    assert find(analysis, "net_revenue", PID).value.minor == 950_00


def test_present_discounts_and_refunds_are_never_reported_as_absent():
    rows = statement([("Product sales", 1000, 1000, 1000), ("Promotional discounts", -30, -30, -30),
                      ("Product refunds", -20, -20, -20)], net=(950, 950, 950))
    result = run(rows)
    said = " ".join(i.message for i in result.issues) + " ".join(c.question for c in result.clarifications)
    assert "Refunds, returns and discounts: none" not in said
    assert "no refunds, returns and discounts lines" not in said.lower()


# ---------------------------------------------------------------- 3: wrong sign or wrong label


def test_negative_sales_that_the_stated_net_revenue_does_not_support_stay_blocking():
    rows = statement([("Product sales", -1000, 1000, 1000)], net=(1000, 1000, 1000))
    result = run(rows)
    if result.canonical_csv is None:  # the importer's own total check already stopped it
        assert result.status is not ImportStatus.READY
        return
    sign = [i for i in analyze_csv(result.canonical_csv).issues
            if i.error_code in ("AMBIGUOUS_SIGN", "RECONCILIATION_MISMATCH")]
    assert sign and all(i.blocks_calculation for i in sign)


def _engine_rows(*extra):
    return [
        row("Product sales", "Revenue", "1000.00"), *extra,
        row("COGS", "Cost of goods sold", "300.00"), row("Rent", "Operating expenses", "100.00"),
        row("Other income", "Other income", "0"), row("Other expense", "Other expenses", "0"),
        row("Refunds", "Revenue adjustments", "0"), row("Tax", "Taxes", "0"),
    ]


def test_unnamed_negative_revenue_line_proven_by_stated_net_revenue_is_a_review_warning():
    """A negative revenue line whose name says nothing ("Adjustments") but which the file's own net revenue includes
    as a reduction: kept exactly as written, counted, and flagged for review instead of blocking."""
    analysis = analyze_csv(build(_engine_rows(
        row("Adjustments", "Revenue", "-40.00"),
        row("Net revenue", "Net revenue", "960.00", role="stated_subtotal"),
    )))
    assert "AMBIGUOUS_SIGN" not in codes(analysis)
    warning = next(i for i in analysis.issues if i.error_code == "NEGATIVE_REVENUE_RECONCILED")
    assert not warning.blocks_calculation and warning.line_id
    assert find(analysis, "net_revenue", "P2024-01-01_2024-12-31").value.minor == 960_00


def test_unnamed_negative_revenue_line_without_a_stated_net_revenue_stays_blocking():
    analysis = analyze_csv(build(_engine_rows(row("Adjustments", "Revenue", "-40.00"))))
    assert "AMBIGUOUS_SIGN" in codes(analysis)


def test_unnamed_negative_revenue_line_the_stated_net_revenue_contradicts_stays_blocking():
    analysis = analyze_csv(build(_engine_rows(
        row("Adjustments", "Revenue", "-40.00"),
        row("Net revenue", "Net revenue", "1040.00", role="stated_subtotal"),
    )))
    assert "AMBIGUOUS_SIGN" in codes(analysis)


# ---------------------------------------------------------------- 4, 5: zero versus missing


def test_explicit_zero_income_tax_is_zero_not_missing():
    rows = statement([("Product sales", 1000, 1000, 1000)], tax=("Entity income tax expense", 0, 0, 0))
    result = run(rows)
    assert targets(result)["entity income tax expense"] == "tax"
    assert not any(c.id.startswith("category:") for c in result.clarifications)
    tax = find(analyze_csv(result.canonical_csv), "tax_expense", PID)
    assert tax.status is MetricStatus.OK and tax.value.minor == 0


def test_a_missing_account_is_asked_about_and_never_assumed_zero():
    rows = statement([("Product sales", 1000, 1000, 1000)], tax=None)
    result = run(rows, answers={"complete:all": "no"})
    assert any(c.id == "missing:tax" for c in result.clarifications)
    if result.canonical_csv:
        assert find(analyze_csv(result.canonical_csv), "tax_expense", PID).status is MetricStatus.MISSING


# ---------------------------------------------------------------- 6, 7: reconciliation


def test_valid_net_revenue_reconciles():
    rows = statement([("Product sales", 1000, 1000, 1000), ("Promotional discounts", -50, -50, -50),
                      ("Shipping income", 20, 20, 20)], net=(970, 970, 970))
    result = run(rows, answers={"category:shipping income": "revenue"})
    analysis = analyze_csv(result.canonical_csv)
    checks = [m for m in analysis.metrics if m.metric_id.startswith("reconciliation_check")]
    assert checks and all(m.status is MetricStatus.OK and m.value is True for m in checks)


def test_inconsistent_net_revenue_is_a_blocking_mismatch():
    rows = statement([("Product sales", 1000, 1000, 1000), ("Promotional discounts", -50, -50, -50)],
                     net=(950, 999, 950))
    result = run(rows)
    if result.canonical_csv is None:  # the importer's own total check already stopped it
        assert result.status is not ImportStatus.READY
        return
    assert "RECONCILIATION_MISMATCH" in codes(analyze_csv(result.canonical_csv))


# ---------------------------------------------------------------- Harbor & Pine regression


def harbor_result():
    csv = xlsx.sheet_to_csv(HARBOR.read_bytes(), 0)
    first = import_statement(csv, ImportOptions())
    options = options_with_answers(ImportOptions(), first.clarifications, {"unit_scale": "1"})
    return import_statement(csv, options)


def test_harbor_and_pine_reads_with_no_blocking_question_once_units_are_given():
    result = harbor_result()
    assert [c.id for c in result.clarifications if c.blocking] == []
    t = targets(result)
    assert t["promotional discounts"] == t["product refunds"] == "revenue_adjustment"
    assert t["entity income tax expense"] == "tax"
    assert not any(i.code == "ZERO_FROM_NET_PROFIT" and "Refunds" in i.message for i in result.issues)


def test_harbor_and_pine_analyses_every_month_with_every_stated_total_reconciled():
    analysis = analyze_csv(harbor_result().canonical_csv)
    assert "AMBIGUOUS_SIGN" not in codes(analysis)
    assert not analysis.blocked
    assert len(analysis.snapshot.periods) == 12
    checks = [m for m in analysis.metrics if m.metric_id.startswith("reconciliation_check")]
    assert len(checks) >= 12 * 3 and all(m.value is True for m in checks)
    october = "P2025-10-01_2025-10-31"
    assert find(analysis, "revenue_adjustments", october).value.minor == 2618_90 + 1894_50
    assert find(analysis, "net_revenue", october).value.minor == 33597_60
    assert find(analysis, "tax_expense", october).value.minor == 0
    assert find(analysis, "net_profit", october).value.minor == -10330_79


# ---------------------------------------------------------------- through the real routes


def test_harbor_and_pine_workbook_through_the_check_page_has_nothing_to_fix_and_saves(tmp_path):
    from test_financial_upload_web import FinEnv, text
    from test_upload_flow_e2e import analyse, must_fix, settle

    env = FinEnv(tmp_path)
    client = env.signed_in("harbor@test.co")
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (HARBOR.open("rb"), HARBOR.name)}
    response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert response.status_code == 302, text(response)[:400]
    url = response.headers["Location"]
    settle(env, client, url)
    page = text(client.get(url))
    assert must_fix(page) == ""
    assert "cannot tell whether this is a credit" not in page
    assert "Refunds, returns and discounts: none" not in page
    done = analyse(env, client, url)
    assert done.status_code == 302 and "/financials/reports/" in done.headers["Location"]

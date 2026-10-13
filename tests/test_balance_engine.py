"""Balance sheet engine: exact checks and metrics against the owner's key (plan task 4)."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from gambit.balance.engine import compare, evaluate
from gambit.balance.reader import read_statement

FIX = Path(__file__).parent / "fixtures" / "balance_sheet"


def run(name: str):
    statement = read_statement((FIX / name).read_bytes())
    return statement, evaluate(statement)


def run_text(text: str):
    statement = read_statement(text.encode("utf-8"))
    return statement, evaluate(statement)


def by_date(evaluation, iso):
    return next(d for d in evaluation.dates if d.as_at == iso)


def val(date_result, metric):
    return date_result.metrics[metric].value


D = Decimal


def test_xero_matches_the_key_exactly():
    _, ev = run("01_Xero_style_easy.csv")
    d = by_date(ev, "2026-09-30")
    assert dict(d.sections) == {
        "current_asset": D(110000), "non_current_asset": D(60000), "current_liability": D(35000),
        "non_current_liability": D(45000), "equity": D(90000),
    }
    assert (val(d, "total_assets"), val(d, "total_liabilities"), val(d, "equity")) == (D(170000), D(80000), D(90000))
    assert d.balance_check == "balanced" and d.difference == 0 and d.state == "analysed"
    assert val(d, "working_capital") == D(75000)
    assert val(d, "current_ratio") == D("3.142857") and d.metrics["current_ratio"].exact == "110000/35000"
    assert val(d, "quick_ratio") == D("2.142857")  # inventory 35,000 is identified
    assert val(d, "cash_position") == D(42000)
    assert val(d, "debt_to_equity") == D("0.611111")  # loan lines 10,000 + 45,000
    assert val(d, "equity_ratio") == D("0.529412")
    assert not [i for i in ev.issues if i.severity == "blocking"]


def test_quickbooks_two_dates_checked_separately():
    _, ev = run("02_QuickBooks_style_medium.csv")
    sep, dec = by_date(ev, "2026-09-30"), by_date(ev, "2025-12-31")
    assert (val(sep, "current_assets"), val(sep, "total_assets"), val(sep, "total_liabilities"), val(sep, "equity")) == (
        D(173000), D(258000), D(150000), D(108000))
    assert val(sep, "working_capital") == D(93000) and val(sep, "current_ratio") == D("2.1625")
    assert sep.balance_check == "balanced" and sep.difference == 0
    assert (val(dec, "current_assets"), val(dec, "total_assets"), val(dec, "total_liabilities"), val(dec, "equity")) == (
        D(130000), D(205000), D(120000), D(85000))
    assert dec.balance_check == "balanced"
    assert val(sep, "cash_position") == D(62500)  # checking plus processor clearing
    assert not [i for i in ev.issues if i.severity == "blocking"]


def test_sage_september_is_incomplete_and_never_solved_from_the_equation():
    _, ev = run("03_Sage_Excel_style_hard.csv")
    sep = by_date(ev, "2026-09-30")
    assert sep.sections["non_current_asset"] == D(1044000)
    assert sep.sections["current_liability"] == D(239000) and sep.sections["non_current_liability"] == D(576000)
    assert sep.sections["equity"] == D(667000) and val(sep, "total_liabilities") == D(815000)
    assert sep.sections["current_asset"] is None  # Other current assets is unknown, not zero
    for name in ("total_assets", "working_capital", "current_ratio", "quick_ratio", "equity_ratio"):
        assert sep.metrics[name].status == "missing", name
    assert sep.balance_check == "cannot_be_confirmed" and sep.difference is None
    assert sep.state == "partial"
    missing = [i for i in ev.issues if i.code == "MISSING_VALUE" and i.as_at == "2026-09-30"]
    assert len(missing) == 1 and missing[0].row == 18 and "Other current assets" in missing[0].message
    unverified = {i.row for i in ev.issues if i.code == "TOTAL_NOT_VERIFIABLE" and i.as_at == "2026-09-30"}
    assert {19, 30} <= unverified  # the printed 438,000 and 1,482,000 are not trusted
    assert val(sep, "cash_position") == D(125500) and val(sep, "restricted_cash") == D(18000)
    assert val(sep, "debt_to_equity") == D("0.944528")  # 630,000 / 667,000


def test_sage_december_is_complete_and_balanced():
    _, ev = run("03_Sage_Excel_style_hard.csv")
    dec = by_date(ev, "2025-12-31")
    assert (val(dec, "current_assets"), dec.sections["non_current_asset"], val(dec, "total_assets")) == (
        D(379000), D(1030000), D(1409000))
    assert (val(dec, "total_liabilities"), val(dec, "equity")) == (D(867000), D(542000))
    assert dec.balance_check == "balanced" and dec.difference == 0 and dec.state == "analysed"
    assert val(dec, "working_capital") == D(175000) and val(dec, "current_ratio") == D("1.857843")
    assert val(dec, "quick_ratio") == D("1.014706")  # inventory net of its reserve: 180 - 8
    assert not [i for i in ev.issues if i.code in ("TOTAL_MISMATCH", "NOT_BALANCED")]


def test_one_cent_out_of_balance_blocks_the_date_and_is_never_plugged():
    _, ev = run_text(
        "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100.00\n"
        "Non-current Assets\nEquipment,0.00\nLIABILITIES\nCurrent Liabilities\nPayables,0.00\n"
        "Non-current Liabilities\nLoan,0.00\nEQUITY\nCapital,100.01\n")
    d = by_date(ev, "2026-09-30")
    assert d.balance_check == "not_balanced" and d.difference == D("-0.01") and d.state == "blocked"
    assert any(i.code == "NOT_BALANCED" and i.severity == "blocking" for i in ev.issues)
    assert d.sections["equity"] == D("100.01")  # nothing altered to make it reconcile


def test_a_printed_total_that_disagrees_with_its_lines_blocks_and_names_them():
    _, ev = run_text(
        "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\nPrepaid,50\n"
        "Total Current Assets,160\n")
    d = by_date(ev, "2026-09-30")
    mismatch = [i for i in ev.issues if i.code == "TOTAL_MISMATCH"]
    assert len(mismatch) == 1 and mismatch[0].row == 7 and "150" in mismatch[0].message and "160" in mismatch[0].message
    assert d.state == "blocked"
    assert val(d, "current_assets") == D(150)  # the detail is used, never the printed total


def test_a_blank_is_never_treated_as_zero_in_a_section():
    _, ev = run_text(
        "Balance Sheet (USD, whole dollars)\nCode,Account,30 Sep 2026\nASSETS\nCurrent Assets\n1000,Cash,100\n1300,Prepaid,\n")
    d = by_date(ev, "2026-09-30")
    assert d.sections["current_asset"] is None
    assert any(i.code == "MISSING_VALUE" and "Prepaid" in i.message for i in ev.issues)


def test_a_stated_zero_is_a_real_zero_and_a_dash_is_excluded():
    _, ev = run_text(
        "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026,31 Dec 2025\nASSETS\nCurrent Assets\nCash,100,90\nDeposit,0,-\n")
    sep, dec = by_date(ev, "2026-09-30"), by_date(ev, "2025-12-31")
    assert sep.sections["current_asset"] == D(100) and dec.sections["current_asset"] == D(90)


def test_quick_ratio_and_debt_need_identified_lines():
    _, ev = run_text(
        "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\n"
        "LIABILITIES\nCurrent Liabilities\nPayables,40\nNon-current Liabilities\nOther,10\nEQUITY\nCapital,50\n")
    d = by_date(ev, "2026-09-30")
    assert d.metrics["quick_ratio"].status == "missing" and "inventory" in d.metrics["quick_ratio"].reason
    assert d.metrics["debt_to_equity"].status == "missing"
    assert d.metrics["current_ratio"].value == D("2.5")


def test_ratio_needs_a_positive_denominator():
    _, ev = run_text(
        "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\n"
        "LIABILITIES\nCurrent Liabilities\nPayables,0\nNon-current Liabilities\nLoan,0\nEQUITY\nCapital,100\n")
    assert by_date(ev, "2026-09-30").metrics["current_ratio"].status == "invalid"


def test_comparison_only_between_dates_where_both_metrics_exist():
    _, ev = run("02_QuickBooks_style_medium.csv")
    changes = {(c.metric): c for c in compare(ev)}
    assert changes["working_capital"].change == D(93000) - D(75000)
    assert changes["working_capital"].from_date == "2025-12-31" and changes["working_capital"].to_date == "2026-09-30"
    _, sage = run("03_Sage_Excel_style_hard.csv")
    assert "working_capital" not in {c.metric for c in compare(sage)}  # September is unavailable

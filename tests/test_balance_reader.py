"""Balance sheet reader: header signals, rows, structure, memo, sections (plan tasks 1-3)."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from gambit.balance.model import BalanceOptions, BalanceReject
from gambit.balance.reader import read_statement

FIX = Path(__file__).parent / "fixtures" / "balance_sheet"
XERO, QB, SAGE = "01_Xero_style_easy.csv", "02_QuickBooks_style_medium.csv", "03_Sage_Excel_style_hard.csv"


def load(name: str) -> bytes:
    return (FIX / name).read_bytes()


def line(statement, row: int):
    return next(item for item in statement.lines if item.row == row)


def amounts(item):
    return tuple(v.amount for v in item.values)


def kinds(item):
    return tuple(v.kind for v in item.values)


def csv(text: str) -> bytes:
    return text.encode("utf-8")


# ---- task 1: signals ------------------------------------------------------------------------


def test_xero_signals():
    s = read_statement(load(XERO))
    assert (s.currency, s.unit_scale, s.basis) == ("USD", 1, "accrual")
    assert s.dates == ("2026-09-30",)
    assert s.entity.startswith("Harbor Supply LLC")
    assert not s.questions


def test_quickbooks_signals_two_dates_and_report_date_ignored():
    s = read_statement(load(QB))
    assert (s.currency, s.unit_scale, s.basis) == ("USD", 1, "accrual")
    assert s.dates == ("2026-09-30", "2025-12-31")  # "Report generated October 2 2026" is not a date column


def test_sage_signals_thousands_decimal_comma_basis_not_recorded():
    s = read_statement(load(SAGE))
    assert (s.currency, s.unit_scale) == ("EUR", 1000)  # the USD memo in a data row never sets the currency
    assert s.basis == "not recorded"  # never inferred
    assert s.decimal_comma is True
    assert s.dates == ("2026-09-30", "2025-12-31")  # 30/09/2026 is day-first because 30 > 12


def test_unstated_currency_is_asked_and_units_default_to_an_assumption():
    text = csv("Balance Sheet\nAs at 30 September 2026\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\nTotal Current Assets,100\n")
    s = read_statement(text)
    assert {q.id for q in s.questions} == {"currency"}
    assert [a.id for a in s.assumptions] == ["units"] and s.unit_scale == 1
    s = read_statement(text, BalanceOptions(unit_scale=1, currency="USD"))
    assert not s.questions and (s.unit_scale, s.currency) == (1, "USD")


def test_ambiguous_numeric_date_asks_for_the_order():
    text = csv("Balance Sheet (USD, whole dollars)\nAccount,03/04/2026\nASSETS\nCurrent Assets\nCash,100\n")
    assert "date_order" in {q.id for q in read_statement(text).questions}
    s = read_statement(text, BalanceOptions(date_order="DMY"))
    assert s.dates == ("2026-04-03",) and not [q for q in s.questions if q.id == "date_order"]


def test_not_a_balance_sheet_and_empty_files_are_rejected_with_a_reason():
    for data in (b"", b"\n\n", csv("Profit and Loss\nAccount,Jan 2026\nSales,100\n")):
        with pytest.raises(BalanceReject) as err:
            read_statement(data)
        assert err.value.message


def test_header_only_file_is_rejected():
    with pytest.raises(BalanceReject):
        read_statement(csv("Balance Sheet\nAccount,30 Sep 2026\n"))


# ---- task 2: rows ---------------------------------------------------------------------------


def test_xero_rows_structure_totals_and_contra():
    s = read_statement(load(XERO))
    assert line(s, 9).label == "Business Checking" and line(s, 9).role == "detail"
    assert amounts(line(s, 9)) == (Decimal(42000),)
    assert line(s, 13).role == "total" and line(s, 13).total_key == "total_current_assets"
    assert amounts(line(s, 16)) == (Decimal(-20000),)  # contra stays negative
    assert not any(item.row in (7, 8, 14, 20, 21) for item in s.lines)  # section rows carry no amounts


def test_quickbooks_quoted_symbol_whitespace_parentheses_and_dash():
    s = read_statement(load(QB))
    assert amounts(line(s, 10)) == (Decimal("54200.00"), Decimal("45000.00"))  # $ and quotes
    assert amounts(line(s, 11)) == (Decimal("8300.00"), Decimal("5000.00"))  # surrounding spaces
    assert amounts(line(s, 14)) == (Decimal("-2500.00"), Decimal("-2000.00"))  # parentheses
    deposits = line(s, 17)
    assert kinds(deposits) == ("number", "not_applicable")  # 0.00 is a real zero; the dash is not
    assert deposits.values[0].amount == 0
    assert line(s, 12).role == "total"  # nested subtotal, never added to detail
    reasons = {(i.row, i.reason) for i in s.ignored}
    assert (34, "repeated header") in reasons
    assert any(row == 44 for row, _ in reasons) and any(row == 45 for row, _ in reasons)


def test_sage_decimal_comma_thousands_unknown_and_memo():
    s = read_statement(load(SAGE))
    assert amounts(line(s, 23)) == (Decimal(1200000), Decimal(1100000))  # 1.200,0 thousands
    assert amounts(line(s, 14)) == (Decimal(-4400), Decimal(-3000))  # (4,4)
    other = line(s, 18)
    assert kinds(other) == ("unknown", "number") and other.values[1].amount == Decimal(5000)
    ignored = {i.row: i.reason for i in s.ignored}
    assert all(ignored.get(r) == "memo" for r in (58, 59, 60, 61))  # block excluded, never added
    assert ignored[42] == "repeated header"
    assert ignored[41] == "page artifact"


def test_sage_carry_forward_row_is_collapsed_with_both_sources_kept():
    s = read_statement(load(SAGE))
    kept = line(s, 39)
    assert kept.source_rows == (39, 43)
    assert any("carry-forward" in n for n in kept.notes)
    assert not any(item.row == 43 for item in s.lines)
    assert any(i.code == "COLLAPSED_CARRY_FORWARD" for i in s.issues)


def test_identical_amounts_on_different_accounts_are_not_merged():
    text = csv("Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\nPetty cash,100\n")
    s = read_statement(text)
    assert [amounts(i) for i in s.lines] == [(Decimal(100),), (Decimal(100),)]


def test_same_label_with_different_amounts_is_kept_not_collapsed():
    text = csv("Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\nCash,250\n")
    assert len(read_statement(text).lines) == 2


HEAD = "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\n"


def test_hostile_and_unreadable_amounts_never_become_numbers():
    s = read_statement(csv(HEAD + "Cash,=cmd|' /C calc'!A0\nBank,12abc\nPrepaid,@SUM(A1)\nStock,50%\n"))
    assert [v.kind for item in s.lines for v in item.values] == ["invalid"] * 4
    assert [i.code for i in s.issues if i.severity == "blocking"].count("AMOUNT_NOT_READABLE") == 4
    assert all("calc" not in i.message and "12abc" not in i.message for i in s.issues)  # cell text is not echoed


def test_an_over_long_cell_is_refused_not_parsed():
    with pytest.raises(BalanceReject):
        read_statement(csv(HEAD + "Cash," + "9" * 300 + "\n"))


def test_a_cell_with_a_control_character_is_not_a_number_and_nul_bytes_are_refused():
    s = read_statement((HEAD + "Cash,10\x070\n").encode("utf-8"))
    assert s.lines[0].values[0].kind == "invalid"
    with pytest.raises(BalanceReject):
        read_statement((HEAD + "Cash,10\x000\n").encode("utf-8"))



# ---- task 3: sections -----------------------------------------------------------------------


def test_sections_follow_headings_in_all_fixtures():
    x = read_statement(load(XERO))
    assert line(x, 9).section == "current_asset" and line(x, 15).section == "non_current_asset"
    assert line(x, 22).section == "current_liability" and line(x, 27).section == "non_current_liability"
    assert line(x, 31).section == "equity" and line(x, 33).section == "equity"  # Current Year Earnings
    q = read_statement(load(QB))
    assert line(q, 10).section == "current_asset" and line(q, 20).section == "non_current_asset"
    assert line(q, 40).section == "equity" and line(q, 41).section == "equity"  # net income, distributions
    g = read_statement(load(SAGE))
    assert line(g, 12).section == "current_asset" and line(g, 23).section == "non_current_asset"
    assert line(g, 45 + 1).section == "non_current_liability"  # row 46 lease non-current
    assert line(g, 54).section == "equity"


def test_label_with_long_term_and_no_heading_is_classified_and_disclosed():
    q = read_statement(load(QB))
    loan = line(q, 35)
    assert loan.section == "non_current_liability"
    assert any("label" in n for n in loan.notes)
    assert any(i.code == "SECTION_INFERRED" for i in q.issues)


def test_unclassifiable_line_is_asked_and_answered():
    # 2026-10-19: asked only when the file itself splits liabilities into current and non-current (here a Current Liabilities
    # heading), so the line's place matters and cannot be read from the file.
    text = csv("Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCash,10\nLIABILITIES\nShareholder loan,100\n"
               "Current Liabilities\nAccounts payable,5\nTotal Current Liabilities,5\nTotal Liabilities,105\n")
    s = read_statement(text)
    assert "section:6" in {q.id for q in s.questions}
    s = read_statement(text, BalanceOptions(row_sections={6: "non_current_liability"}))
    assert line(s, 6).section == "non_current_liability"
    assert "section:6" not in {q.id for q in s.questions}


def test_a_name_with_no_amount_and_no_code_is_shown_as_a_heading_not_silently_dropped():
    text = csv("Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\nPrepaid,\n")
    s = read_statement(text)
    assert [i.label for i in s.lines] == ["Cash"]
    assert any(i.row == 6 and i.reason == "heading without amounts" for i in s.ignored)


def test_a_heading_written_in_the_code_column_is_a_heading_not_an_account():
    text = csv("Balance Sheet (USD, whole dollars)\nCode,Account,30 Sep 2026\nASSETS\nCurrent Assets\n1000,Cash,100\n")
    s = read_statement(text)
    assert [(i.code, i.label, i.section) for i in s.lines] == [("1000", "Cash", "current_asset")]


def test_a_file_that_never_splits_a_side_counts_the_line_in_that_side_and_withholds_liquidity_instead_of_asking():
    text = csv("Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCash,110\nLIABILITIES\nShareholder loan,100\n"
               "Total Liabilities,100\nEQUITY\nOwner capital,10\n")
    s = read_statement(text)
    assert not s.questions and s.unsplit == ("liability",)
    assert line(s, 6).section == "non_current_liability" and any("does not split liabilities" in n for n in line(s, 6).notes)
    from gambit.balance.api import analyze_balance_sheet
    result = analyze_balance_sheet(text)
    date = result.dates[0]
    # hand: assets 110 = liabilities 100 + equity 10
    assert date.balance_check == "balanced"
    assert date.metrics["total_liabilities"].value == 100
    for name in ("current_liabilities", "non_current_liabilities", "working_capital", "current_ratio", "quick_ratio"):
        assert date.metrics[name].status == "missing" and "does not split" in date.metrics[name].reason


def test_an_equity_name_under_liabilities_is_asked_about_not_counted_as_a_liability():
    # 2026-10-19: the unsplit-side default never moves a line whose own name belongs to another part
    text = csv("Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCash,110\nLIABILITIES\nBank loan,100\n"
               "Retained earnings,10\n")
    s = read_statement(text)
    assert "section:7" in {q.id for q in s.questions}


def test_a_net_line_that_does_not_equal_its_lines_stays_a_line():
    text = csv("Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\nDeposits,20\n"
               "Net receivables,30\nTotal Current Assets,150\n")
    s = read_statement(text)
    assert line(s, 7).role == "detail" and not any(i.code == "NET_SUBTOTAL" for i in s.issues)

"""Declared rounding tolerance for balance sheets (2026-10-19). One printed unit, used only where rounding is declared: figures in whole
thousands or millions, or a file that says its figures are rounded. Whole-dollar and cents statements stay exact. Expected results are
written by hand."""
from decimal import Decimal

from gambit.balance.api import analyze_balance_sheet, to_dict


def sheet(title: str, cash: str, capital: str, units_line: str = "") -> bytes:
    return (f"{title}\n{units_line}\nAccount,31 Dec 2025\nASSETS\nCurrent Assets\nCash,{cash}\nTotal Current Assets,{cash}\n"
            "Non-current Assets\nEquipment,0\nLIABILITIES\nCurrent Liabilities\nPayables,0\nNon-current Liabilities\nLoan,0\n"
            f"EQUITY\nCapital,{capital}\nTotal Equity,{capital}\n").encode()


def check(data: bytes):
    view = to_dict(analyze_balance_sheet(data))
    assert view["status"] == "ready", view
    date = view["dates"][0]
    return view, date


def test_thousands_one_unit_out_is_balanced_within_the_declared_rounding_and_said():
    view, date = check(sheet("Balance Sheet (USD thousands)", "1001", "1000"))
    assert date["balance_check"] == "balanced"
    assert date["difference"] == "1000.00"            # 1 thousand, kept as it is
    assert view["rounding_tolerance"] == "1000.00"
    note = [i for i in view["issues"] if i["code"] == "BALANCED_WITHIN_ROUNDING"]
    assert note and "Nothing was changed" in note[0]["message"]
    assert date["metrics"]["total_assets"]["value"] == "1001000.00"   # the lines, never adjusted


def test_thousands_two_units_out_is_not_balanced():
    _, date = check(sheet("Balance Sheet (USD thousands)", "1002", "1000"))
    assert date["balance_check"] == "not_balanced" and date["state"] == "blocked"


def test_whole_dollars_stay_exact_one_dollar_out_does_not_balance():
    view, date = check(sheet("Balance Sheet (USD, whole dollars)", "1001", "1000"))
    assert date["balance_check"] == "not_balanced" and view["rounding_tolerance"] is None


def test_a_file_that_says_its_figures_are_rounded_gets_one_printed_unit():
    view, date = check(sheet("Balance Sheet (USD)", "1001", "1000", "Figures may not add up due to rounding"))
    assert date["balance_check"] == "balanced" and view["rounding_tolerance"] == "1.00"


def test_cents_are_never_rounded_away_even_with_a_rounding_note():
    view, date = check(sheet("Balance Sheet (USD)", "1000.01", "1000.00", "Figures may not add up due to rounding"))
    assert date["balance_check"] == "not_balanced" and view["rounding_tolerance"] is None
    assert Decimal(date["difference"]) == Decimal("0.01")

"""M6 Task 1: reading money and dates from sales cells. Blank is never zero; nothing is guessed."""
from datetime import date
from decimal import Decimal

import pytest

from gambit.sales_import.values import read_date, read_money


@pytest.mark.parametrize("text, value", [
    ("$1,234.50", "1234.50"), ("1234.5", "1234.5"), ("(120.00)", "-120.00"), ("-120.00", "-120.00"),
    ("0.00", "0.00"), ("USD 15", "15"),
])
def test_money_reads_exact_decimals(text, value):
    money = read_money(text)
    assert money.kind == "number" and money.value == Decimal(value)


@pytest.mark.parametrize("text", ["", "   ", "-", "n/a"])
def test_blank_money_is_blank_never_zero(text):
    money = read_money(text)
    assert money.kind == "blank" and money.value is None


def test_european_decimals_are_named_not_guessed():
    assert read_money("1.234,56").kind == "european"


@pytest.mark.parametrize("text", ["abc", "=SUM(A1)", "12%", "¥15.00"])  # £ and € are read since 2026-10-12
def test_other_money_is_invalid(text):
    assert read_money(text).kind == "invalid"


@pytest.mark.parametrize("text", ["2024-03-01 10:22:13", "2024-03-01T10:22:13Z", "Mar 1, 2024 10:22 AM"])
def test_dates_with_times_read_as_the_date(text):
    read = read_date(text, None, None)
    assert read.kind == "date" and read.value == date(2024, 3, 1)


def test_numeric_dates_need_an_order_unless_only_one_reading():
    assert read_date("03/04/2024", None, None).kind == "needs_order"
    assert read_date("03/04/2024", "MDY", None).value == date(2024, 3, 4)
    assert read_date("03/04/2024", "DMY", None).value == date(2024, 4, 3)
    assert read_date("31/01/2024", None, None).value == date(2024, 1, 31)


def test_two_digit_years_are_asked_then_read_as_2000s():
    assert read_date("3/1/24", "MDY", None).kind == "two_digit"
    assert read_date("3/1/24", "MDY", False).kind == "invalid"
    assert read_date("3/1/24", "MDY", True).value == date(2024, 3, 1)


def test_blank_and_nonsense_dates():
    assert read_date("", None, None).kind == "blank"
    assert read_date("soon", None, None).kind == "invalid"

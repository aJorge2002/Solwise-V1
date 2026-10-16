"""2026-10-16: 27-Feb-26 (a month name and a two-digit year) is a real date, not a row to leave out."""
from datetime import date

import pytest

from gambit.sales_import.values import read_date


@pytest.mark.parametrize("text", ["27-Feb-26", "27 Feb 26", "27/Feb/26", "27-February-26", "27-feb-26"])
def test_a_month_name_with_a_two_digit_year_reads_as_20xx_when_that_is_the_policy(text):
    assert read_date(text, "DMY", True) == read_date("27-Feb-2026", "DMY", True) == read_date("27-Feb-26", "MDY", True)
    assert read_date(text, "DMY", True).value == date(2026, 2, 27)


def test_the_century_is_still_a_question_until_a_policy_is_chosen():
    assert read_date("27-Feb-26", "DMY", None).kind == "two_digit"
    assert read_date("27-Feb-26", "DMY", False).kind == "invalid"


@pytest.mark.parametrize("text", ["31-Feb-26", "27-Foo-26", "32-Jan-26", "0-Jan-26"])
def test_an_impossible_named_date_stays_invalid(text):
    assert read_date(text, "DMY", True).kind == "invalid"

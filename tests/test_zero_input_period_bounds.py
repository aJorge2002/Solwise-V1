"""Period scoring rejects impossible years before constructing calendar dates."""
import pytest
from gambit.books_import.values import parse_period


@pytest.mark.parametrize("value", ["0000-01", "0000/12", "01/0000", "12-0000", "Jan 0000",
    "calendar year 0000", "CY0000", "Q1 0000", "0000 Q4", "H1 0000", "0000 H2", "0000"])
def test_period_zero_year_is_not_read_as_a_calendar_date(value):
    assert parse_period(value) is None


@pytest.mark.parametrize("value", ["2026-01", "01/2026", "Jan 2026", "CY2026", "Q1 2026", "H2 2026"])
def test_valid_period_forms_still_read(value):
    parsed = parse_period(value)
    assert parsed is not None
    assert parsed.start.year == parsed.end.year == 2026

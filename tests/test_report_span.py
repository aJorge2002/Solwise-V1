"""How the report's opening card names the analysed periods, in an owner's words (2026-10-12)."""

from gambit.insights.viewmodel import _span


def periods(*spans):
    return [{"start_date": s, "end_date": e, "label": f"{s} to {e}"} for s, e in spans]


def test_whole_years():
    assert _span(periods(("2024-01-01", "2024-12-31"), ("2025-01-01", "2025-12-31"))) == "2024 and 2025"


def test_twelve_months_of_one_year():
    months = [(f"2025-{m:02d}-01", f"2025-{m:02d}-{d}") for m, d in
              zip(range(1, 13), (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31))]
    assert _span(periods(*months)) == "12 months, January to December 2025"


def test_months_across_years():
    assert _span(periods(("2024-11-01", "2024-11-30"), ("2024-12-01", "2024-12-31"), ("2025-01-01", "2025-01-31"))) \
        == "3 months, November 2024 to January 2025"


def test_one_month():
    assert _span(periods(("2025-03-01", "2025-03-31"))) == "March 2025"

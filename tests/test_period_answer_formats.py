"""Step 6 (2026-10-14): the owner may type a period the way people write it ("1 Jan 2025 to 31 Dec 2025"), not only as
YYYY-MM-DD/YYYY-MM-DD. Only a reading with ONE meaning and an explicit start and end is accepted, using the same parser as
the column headings; a single date, a bare year, a quarter, or numeric dates that read two ways stay refused with an
example. Synthetic fixtures; the Xero-like sheet is the survey's reconstruction, not a genuine export."""
import re
from datetime import date

import pytest
from test_upload_check_web import alice, check_path, env, post, saved_reports, text, upload  # noqa: F401

from gambit.books_import.contracts import parse_period_answer

YEAR = (date(2025, 1, 1), date(2025, 12, 31))

XERO = b"""Profit and Loss
Harbor Design Ltd
For the year ended 31 December 2025

Account,31 Dec 2025,31 Dec 2024
Sales,125000.00,110000.00
Cost of Sales,40000.00,36000.00
Wages and Salaries,45000.00,42000.00
Rent,12000.00,12000.00
Net Profit,28000.00,20000.00
"""


@pytest.mark.parametrize("typed", [
    "2025-01-01/2025-12-31", "2025-01-01 to 2025-12-31", "2025-01-01 - 2025-12-31", "2025-01-01 – 2025-12-31",
    "1 Jan 2025 to 31 Dec 2025", "1 January 2025 - 31 December 2025", "Jan 1, 2025 - Dec 31, 2025",
    "1 Jan 2025 – 31 Dec 2025", "  1 Jan 2025  to  31 Dec 2025  ", "Year ended 31 Dec 2025", "year ended 31 December 2025",
    "Jan - Dec 2025", "01/01/2025 - 31/12/2025", "1/1/2025 to 12/31/2025",
])
def test_ways_of_writing_one_unambiguous_year_are_accepted(typed):
    assert parse_period_answer(typed) == YEAR


def test_ignore_and_pairs_still_work():
    assert parse_period_answer("ignore") == "ignore"
    assert parse_period_answer([date(2025, 1, 1), date(2025, 3, 31)]) == (date(2025, 1, 1), date(2025, 3, 31))
    assert parse_period_answer("2025-02-01 to 2025-02-28") == (date(2025, 2, 1), date(2025, 2, 28))


@pytest.mark.parametrize("typed", [
    "31 Dec 2025",                       # one date: no length
    "2025", "FY2025", "Q1 2025", "H1 2025",   # a year, fiscal year, quarter or half may be calendar or fiscal
    "01/02/2025 to 28/02/2025",          # 01/02 reads two ways
    "31 Dec 2025 to 1 Jan 2025",         # ends before it starts
    "2025-12-31/2025-01-01",             # the numeric form ends before it starts
    "1 Feb 2025 to 31 Feb 2025",         # no such day
    "last year", "", "soon to later", "Jan - Dec",
])
def test_anything_with_more_than_one_meaning_or_no_dates_is_still_refused(typed):
    with pytest.raises(ValueError) as err:
        parse_period_answer(typed)
    assert "1 Jan 2025 to 31 Dec 2025" in str(err.value) or "cannot end before it starts" in str(err.value)


# ---------------------------------------------------------------- through the real routes


def asked(env, alice):
    path = check_path(upload(env, alice, XERO, name="xero.csv", units="1"))
    return path, text(alice.get(path))


def test_the_question_shows_an_example_in_plain_words(env, alice):
    _, page = asked(env, alice)
    assert "for example 1 Jan 2025 to 31 Dec 2025" in page


def test_typed_written_dates_are_applied_and_the_report_is_saved_with_both_years(env, alice):
    path, _ = asked(env, alice)
    answered = post(env, alice, path + "/answers", {"txt:period:31 dec 2025": "1 Jan 2025 to 31 Dec 2025",
                                                    "txt:period:31 dec 2024": "1 January 2024 - 31 December 2024"})
    assert answered.status_code == 302
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302, re.sub(r"<[^>]+>", " ", text(saved))[:400]
    page = " ".join(re.sub(r"<[^>]+>", " ", text(alice.get(saved.headers["Location"]))).split())
    assert "2025" in page and "2024" in page and "2025-01-01" not in page   # 2026-11-17: whole years shown as "2025", never raw ISO


def test_a_single_date_is_refused_with_the_example_and_nothing_changes(env, alice):
    path, _ = asked(env, alice)
    refused = post(env, alice, path + "/answers", {"txt:period:31 dec 2025": "31 Dec 2025"})
    assert refused.status_code == 400 and "1 Jan 2025 to 31 Dec 2025" in text(refused)
    assert saved_reports(env, alice) == []

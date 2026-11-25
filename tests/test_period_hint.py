"""Step 8 (2026-10-14), hint only: when a statement's title states a period length ("For the year ended 31 December 2025") and
its columns are bare dates ("31 Dec 2025", "31 Dec 2024"), the period question shows what the dates WOULD be if each column
has the title's length. Nothing is applied: the question stays required and the owner still answers. No hint when the title
gives no single, month-aligned length, when the column date is not a month end, or when the date reads two ways.
Synthetic fixtures (the survey's Xero-like reconstruction), not genuine exports."""
import pytest
from test_upload_check_web import alice, check_path, env, text, upload  # noqa: F401

from gambit.books_import.importer import ImportOptions, import_statement

BODY = b"Account,{a},{b}\nSales,125000.00,110000.00\nCost of Sales,40000.00,36000.00\nRent,12000.00,12000.00\n"


def sheet(title: bytes, a=b"31 Dec 2025", b=b"31 Dec 2024") -> bytes:
    return b"Profit and Loss\nHarbor Design Ltd\n" + title + b"\n\n" + BODY.replace(b"{a}", a).replace(b"{b}", b)


def questions(data: bytes):
    result = import_statement(data, ImportOptions(unit_scale=1))
    return {q.id: q for q in result.clarifications if q.kind == "period"}, result


def test_a_year_title_over_two_bare_year_end_columns_hints_the_twelve_months_of_each_and_applies_nothing():
    asked, result = questions(sheet(b"For the year ended 31 December 2025"))
    assert set(asked) == {"period:31 dec 2025", "period:31 dec 2024"}
    assert "1 Jan 2025 to 31 Dec 2025" in asked["period:31 dec 2025"].suggestion
    assert "1 Jan 2024 to 31 Dec 2024" in asked["period:31 dec 2024"].suggestion
    assert "year ended 31 December 2025" in asked["period:31 dec 2025"].suggestion.replace("“", "").replace("”", "")
    assert all(q.blocking for q in asked.values()) and result.canonical_csv is None          # still unanswered, nothing read


def test_a_quarter_title_hints_three_months():
    asked, _ = questions(sheet(b"For the quarter ended 31 December 2025", b"31 Dec 2025", b"30 Sep 2025"))
    assert "1 Oct 2025 to 31 Dec 2025" in asked["period:31 dec 2025"].suggestion
    assert "1 Jul 2025 to 30 Sep 2025" in asked["period:30 sep 2025"].suggestion


@pytest.mark.parametrize("title", [
    b"Profit and Loss report",                                            # no period in the title
    b"For the 52 weeks ended 28 December 2025",                           # not a month-aligned length
    b"For the year ended 31 December 2025 and the year ended 30 June 2024",   # two different title periods
    b"For the year ended 31 December 2025" + bytes([10]) + b"Comparative: year ended 30 June 2024",   # two title lines, two periods
])
def test_no_hint_unless_the_title_gives_one_month_aligned_length(title):
    asked, _ = questions(sheet(title))
    assert asked and all(not q.suggestion for q in asked.values())


def test_no_hint_for_a_column_date_that_is_not_a_month_end_or_reads_two_ways():
    asked, _ = questions(sheet(b"For the year ended 31 December 2025", b"15 Dec 2025", b"03/04/2024"))
    assert asked and all(not q.suggestion for q in asked.values())


def test_answering_still_works_and_the_hint_never_decides(env, alice):
    path = check_path(upload(env, alice, sheet(b"For the year ended 31 December 2025"), name="x.csv", units="1"))
    page = " ".join(text(alice.get(path)).split())
    assert "Hint (not applied for you)" in page and "1 Jan 2025 to 31 Dec 2025" in page
    from test_upload_check_web import post, saved_reports
    assert post(env, alice, path + "/analyse").status_code == 400 and saved_reports(env, alice) == []     # the hint is not an answer

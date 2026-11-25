"""The two cleaning fixes (2026-10-14) through the real routes: the check page asks about a repeated row and the owner's
answer reaches the saved report; a cell that is not an amount is set aside, shown under "Worth knowing" and never zero."""
import re

from test_pl_completeness_question import check_with_calendar, stored, words  # noqa: F401
from test_upload_check_web import alice, env, post, text  # noqa: F401

# four named lines, one of them (Wages) listed twice in a row with the same amount; the true profit is 80,000 - 30,000 -
# 25,000 - 10,000 = 15,000, and 40,000 if the repeat is counted
REPEATED = b"Item,2025\nSales,80000\nCost of sales,30000\nWages,25000\nWages,25000\nRent,10000\n"
BAD_CELL = b"Item,2024,2025\nSales,70000,80000\nCost of sales,28000,30000\nRent,10000,oops\n"


def test_the_check_page_asks_about_a_repeated_row_and_blocks_until_it_is_answered(env, alice):
    path = check_with_calendar(env, alice, REPEATED)
    page = text(alice.get(path))
    assert "listed twice in a row" in page and "Wages" in page
    assert 'name="ans:duplicate:5"' in page
    assert post(env, alice, path + "/analyse").status_code != 302          # nothing is saved while it is open


def test_counting_the_repeat_once_saves_the_profit_without_it(env, alice):
    path = check_with_calendar(env, alice, REPEATED)
    post(env, alice, path + "/answers", {"ans:duplicate:5": "once", "ans:complete:all": "yes"})
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302
    assert stored(env, "net_profit") == ["15000.00"]


def test_counting_both_rows_saves_the_profit_with_both(env, alice):
    path = check_with_calendar(env, alice, REPEATED)
    post(env, alice, path + "/answers", {"ans:duplicate:5": "both", "ans:complete:all": "yes"})
    assert post(env, alice, path + "/analyse").status_code == 302
    assert stored(env, "net_profit") == ["-10000.00"]


def test_an_answer_that_is_neither_once_nor_both_is_refused(env, alice):
    path = check_with_calendar(env, alice, REPEATED)
    post(env, alice, path + "/answers", {"ans:duplicate:5": "twice"})
    assert post(env, alice, path + "/analyse").status_code != 302


def test_a_cell_that_is_not_an_amount_is_shown_as_worth_knowing_and_the_rest_is_analysed(env, alice):
    path = check_with_calendar(env, alice, BAD_CELL)
    page = words(alice.get(path))
    assert "Worth knowing" in page and "set aside" in page and "oops" in page
    post(env, alice, path + "/answers", {"ans:complete:all": "yes"})
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302
    profits = stored(env, "net_profit")
    assert sorted(p for p in profits if p) == ["32000.00"] and None in profits    # 2024 is complete; 2025 stays unknown
    assert re.search(r"Not available", words(alice.get(saved.headers["Location"])))

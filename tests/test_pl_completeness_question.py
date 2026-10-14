"""Step 5, as decided by the owner (2026-10-14): a profit and loss with categories the file never mentions (refunds, other
income, other expenses, tax) is NOT refused. Solwise asks one question: "Does this file list all your income and costs?"
Yes: the categories the file does not mention are counted as zero, said plainly on the report as the owner's statement.
No, or no answer: nothing is assumed, the report is saved as a partial one and the unknown figures stay "Not available".
A blank cell that IS in the file is never turned into zero by this answer. Fixtures: the intake survey's reconstructed sheets."""
import re

import pytest
from test_upload_check_web import alice, check_path, env, post, saved_reports, text, upload  # noqa: F401

from gambit.books.report import analyze_csv
from gambit.books_import.importer import ImportOptions, import_statement

SIMPLE = b"Item,2025\nSales,80000\nCost of sales,30000\nWages,25000\nRent,10000\n"
WITH_PROFIT = SIMPLE + b"Profit,15000\n"
TWO_PERIODS = b"Item,2024,2025\nSales,70000,80000\nCost of sales,28000,30000\nRent,10000,10000\n"
PROFIT = {"ans:category:profit": "net_profit"}


def words(response) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", text(response)).split())


def check_with_calendar(env, alice, data, name="pl.csv"):
    path = check_path(upload(env, alice, data, name=name, units="1"))
    post(env, alice, path + "/answers", {"ans:periods:calendar": "yes"})
    return path


def stored(env, name):
    import json
    import sqlite3
    with sqlite3.connect(env.tmp_path / "books.db") as conn:
        reports = [json.loads(r[0]) for r in conn.execute("SELECT report_json FROM reports ORDER BY created_at")]
    return [m["value"] for r in reports for m in r["metrics"] if m["id"].split(".")[0] == name]


def metric(canonical: bytes, name: str):
    return [m.value for m in analyze_csv(canonical).metrics if m.formula_id.split(".")[0] == name]


# ---------------------------------------------------------------- the question


def test_the_question_is_asked_when_the_file_does_not_mention_some_categories(env, alice):
    path = check_with_calendar(env, alice, SIMPLE)
    page = text(alice.get(path))
    assert "list all your income and costs" in page and 'name="ans:complete:all"' in page
    assert "(optional)" in page.split("list all your income and costs", 1)[1][:400]       # never blocks the save


def test_the_question_is_not_asked_when_the_file_already_proves_there_is_nothing_else(env, alice):
    path = check_with_calendar(env, alice, WITH_PROFIT)    # a printed profit that equals revenue minus the listed costs
    post(env, alice, path + "/answers", PROFIT)          # settle the Profit row first: the question comes after the lines are settled
    assert "(required)" not in text(alice.get(path))          # nothing blocking is left, so the completeness question would show now
    assert "list all your income and costs" not in text(alice.get(path))


# ---------------------------------------------------------------- yes: counted as zero, and said so


def test_yes_counts_the_unmentioned_categories_as_zero_and_the_report_says_whose_statement_that_is(env, alice):
    path = check_with_calendar(env, alice, SIMPLE)
    post(env, alice, path + "/answers", {"ans:complete:all": "yes"})
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302
    assert stored(env, "net_revenue") == ["80000.00"] and stored(env, "gross_profit") == ["50000.00"]
    assert stored(env, "operating_profit") == ["15000.00"] and stored(env, "net_profit") == ["15000.00"]
    page = words(alice.get(saved.headers["Location"]))
    assert "none, declared by owner" in page.lower() or "you said this is zero" in page.lower()


def test_yes_covers_every_period_of_the_file(env, alice):
    path = check_with_calendar(env, alice, TWO_PERIODS)
    post(env, alice, path + "/answers", {"ans:complete:all": "yes"})
    assert post(env, alice, path + "/analyse").status_code == 302
    assert sorted(stored(env, "net_profit")) == ["32000.00", "40000.00"]     # 70000-28000-10000 and 80000-30000-10000


# ---------------------------------------------------------------- no, or silence: nothing assumed


def test_no_saves_a_partial_report_and_assumes_nothing(env, alice):
    path = check_with_calendar(env, alice, SIMPLE)
    post(env, alice, path + "/answers", {"ans:complete:all": "no"})
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302
    assert stored(env, "net_revenue") == [None] and stored(env, "net_profit") == [None]
    assert "Not available" in words(alice.get(saved.headers["Location"]))


def test_no_answer_at_all_still_saves_and_assumes_nothing(env, alice):
    path = check_with_calendar(env, alice, SIMPLE)
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302 and stored(env, "net_profit") == [None]


# ---------------------------------------------------------------- yes never fills a blank cell that is in the file


def test_yes_never_turns_a_blank_cell_that_is_in_the_file_into_zero():
    from accuracy_cases import PL_BLANKS
    result = import_statement(PL_BLANKS, ImportOptions(unit_scale=1, statement_complete=True))
    assert metric(result.canonical_csv, "net_profit") == [None]      # Interest received and Income tax are blank, not absent
    assert metric(result.canonical_csv, "gross_profit")[0] is not None


def test_the_option_round_trips_through_from_dict_and_is_off_by_default():
    assert ImportOptions().statement_complete is None
    assert ImportOptions.from_dict({"statement_complete": "yes"}).statement_complete is True
    assert ImportOptions.from_dict({"statement_complete": "no"}).statement_complete is False
    with pytest.raises(ValueError):
        ImportOptions.from_dict({"statement_complete": "maybe"})

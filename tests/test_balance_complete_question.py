"""Step 12 (2026-10-14): a balance sheet that lists no lines (and no printed total) for a whole part, such as non-current
liabilities, leaves that part "not available" and the date "cannot be confirmed" (a missing part is never assumed zero). One
OPTIONAL question now lets the owner say "this lists everything I own and owe": the parts with no lines are then counted as
explicit zeros, shown as declared by the owner, and the date can be confirmed. It never blocks saving, never fills a part that
HAS lines (a blank cell stays unknown), and "no" or silence changes nothing. Fixtures are synthetic."""
import re
from decimal import Decimal

from test_upload_check_web import Clock, FinEnv, check_path, post, text, upload

from gambit.balance import BalanceOptions, analyze_balance_sheet, to_dict
from gambit.balance.reader import read_statement
from gambit.web.held_uploads import HeldUploads

NO_NON_CURRENT = b"""Balance Sheet
Harbor Design Ltd
As at 31 December 2025

Account,31 Dec 2025
Assets
Current Assets
Business Bank Account,"12,500.00"
Accounts Receivable,"8,000.00"
Total Current Assets,"20,500.00"
Fixed Assets
Office Equipment,"4,000.00"
Total Fixed Assets,"4,000.00"
Total Assets,"24,500.00"
Liabilities
Current Liabilities
Accounts Payable,"4,500.00"
Total Current Liabilities,"4,500.00"
Total Liabilities,"4,500.00"
Equity
Retained Earnings,"20,000.00"
Total Equity,"20,000.00"
"""
BASE = dict(unit_scale=1, currency="GBP")
EVERYTHING = NO_NON_CURRENT.replace(b'Total Current Liabilities,"4,500.00"\n', b'Total Current Liabilities,"4,500.00"\nNon-current Liabilities\nLoans,0.00\nTotal Non-current Liabilities,0.00\n')
BLANK_LINE = NO_NON_CURRENT.replace(b'Accounts Payable,"4,500.00"', b'Accounts Payable,')


def view(data: bytes, **extra) -> dict:
    return to_dict(analyze_balance_sheet(data, BalanceOptions(**BASE, **extra)))


def test_the_optional_question_is_asked_and_never_blocks():
    statement = read_statement(NO_NON_CURRENT, BalanceOptions(**BASE))
    assert not statement.questions
    asked = [q for q in statement.optional_questions if q.id == "complete"]
    assert asked and "non-current liabilities" in asked[0].prompt and asked[0].choices == ("yes", "no")
    v = view(NO_NON_CURRENT)
    assert v["status"] == "ready" and v["optional_questions"][0]["id"] == "complete"
    assert v["dates"][0]["balance_check"] == "cannot_be_confirmed" and v["dates"][0]["metrics"]["total_liabilities"]["status"] != "ok"


def test_yes_counts_the_missing_part_as_a_declared_zero_and_the_date_is_confirmed():
    statement = read_statement(NO_NON_CURRENT, BalanceOptions(**BASE, sections_complete=True))
    zero = next(line for line in statement.lines if line.section == "non_current_liability")
    assert "declared by you" in zero.label and zero.values[0].kind == "number" and zero.values[0].amount == Decimal(0)
    assert any(i.code == "SECTIONS_DECLARED_ZERO" and i.severity == "info" for i in statement.issues)
    assert [line.section for line in statement.lines if "declared by you" in line.label] == ["non_current_liability"]   # only the empty part
    assert not statement.optional_questions
    v = view(NO_NON_CURRENT, sections_complete=True)["dates"][0]
    assert v["balance_check"] == "balanced" and v["state"] != "blocked"
    assert Decimal(v["metrics"]["total_liabilities"]["value"]) == Decimal("4500.00")


def test_no_or_silence_assumes_nothing():
    answered = read_statement(NO_NON_CURRENT, BalanceOptions(**BASE, sections_complete=False))
    assert not answered.optional_questions and not any("declared" in line.label for line in answered.lines)
    assert view(NO_NON_CURRENT, sections_complete=False)["dates"][0]["balance_check"] == "cannot_be_confirmed"


def test_a_sheet_that_lists_every_part_is_not_asked():
    assert not read_statement(EVERYTHING, BalanceOptions(**BASE)).optional_questions


def test_a_part_with_only_a_printed_total_is_not_asked_about():
    only_total = NO_NON_CURRENT.replace(b'Total Current Liabilities,"4,500.00"\n', b'Total Current Liabilities,"4,500.00"\nTotal Non-current Liabilities,0.00\n')
    statement = read_statement(only_total, BalanceOptions(**BASE))
    assert not any("non-current liabilities" in q.prompt for q in statement.optional_questions)


def test_yes_never_turns_a_blank_cell_in_a_part_that_has_lines_into_zero():
    two = b"""Balance Sheet
Harbor Design Ltd

Account,31 Dec 2025,31 Dec 2024
Current Assets
Bank,"100.00","80.00"
Total Current Assets,"100.00","80.00"
Total Assets,"100.00","80.00"
Current Liabilities
Payables,"30.00",
Total Current Liabilities,"30.00",
Total Liabilities,"30.00",
Equity
Retained Earnings,"70.00","60.00"
Total Equity,"70.00","60.00"
"""
    dates = {d["as_at"]: d for d in view(two, sections_complete=True)["dates"]}
    assert dates["2024-12-31"]["metrics"]["current_liabilities"]["status"] != "ok"       # the blank stays unknown
    assert dates["2024-12-31"]["balance_check"] == "cannot_be_confirmed"


def test_yes_is_per_date_for_every_date_of_the_sheet():
    two = b"""Balance Sheet
Harbor Design Ltd

Account,31 Dec 2025,31 Dec 2024
Current Assets
Bank,"100.00","80.00"
Total Current Assets,"100.00","80.00"
Total Assets,"100.00","80.00"
Current Liabilities
Payables,"30.00","20.00"
Total Current Liabilities,"30.00","20.00"
Total Liabilities,"30.00","20.00"
Equity
Retained Earnings,"70.00","60.00"
Total Equity,"70.00","60.00"
"""
    statement = read_statement(two, BalanceOptions(**BASE, sections_complete=True))
    zeros = [line for line in statement.lines if "declared by you" in line.label]
    assert zeros and all(len(line.values) == 2 and all(v.amount == Decimal(0) for v in line.values) for line in zeros)


# ---------------------------------------------------------------- through the real routes


def env_and_client(tmp_path):
    env = FinEnv(tmp_path)
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    return env, env.signed_in("alice@test.co")


def words(response) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", text(response)).split())


def test_the_check_page_shows_it_as_optional_and_the_report_can_be_saved_without_answering(tmp_path):
    env, alice = env_and_client(tmp_path)
    path = check_path(upload(env, alice, NO_NON_CURRENT, name="bs.csv", units="1"))
    post(env, alice, path + "/answers", {"ans:currency": "GBP", "ans:units": "1"})
    page = words(alice.get(path))
    assert "list everything you own and owe" in page and "optional" in page.lower()
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302 and "Cannot be confirmed" in words(alice.get(saved.headers["Location"]))


def test_answering_yes_on_the_page_saves_a_confirmed_report_that_says_whose_statement_it_is(tmp_path):
    env, alice = env_and_client(tmp_path)
    path = check_path(upload(env, alice, NO_NON_CURRENT, name="bs.csv", units="1"))
    post(env, alice, path + "/answers", {"ans:currency": "GBP", "ans:units": "1"})
    assert post(env, alice, path + "/answers", {"ans:complete": "yes"}).status_code == 302
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302
    report = words(alice.get(saved.headers["Location"]))
    assert "Balanced" in report and "You said this sheet lists everything" in report
    assert post(env, alice, path + "/answers", {"ans:complete": "maybe"}).status_code in (400, 404)


def test_a_declared_zero_is_never_shown_as_a_row_of_the_owners_file():
    from gambit.web import balance_flow
    date = view(NO_NON_CURRENT, sections_complete=True)["dates"][0]
    shown = balance_flow.metric_rows(date, "GBP")
    assert shown and all("0" not in row["rows"].split(", ") for row in shown)


def test_only_the_parts_with_no_lines_are_declared_even_when_the_sheet_prints_no_totals():
    bare = b"""Balance Sheet
Harbor Design Ltd

Account,31 Dec 2025
Current Assets
Bank,"100.00"
Current Liabilities
Payables,"30.00"
Equity
Retained Earnings,"70.00"
"""
    statement = read_statement(bare, BalanceOptions(**BASE, sections_complete=True))
    assert sorted(line.section for line in statement.lines if "declared by you" in line.label) == ["non_current_asset", "non_current_liability"]

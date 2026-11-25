"""Step 10 (2026-10-14): the question "Which part of the balance sheet does <row> belong to?" gets one more answer, "None of
these: it is a total or subtotal", so a row such as Xero's "Net Assets" (assets minus liabilities, a result, not a line) can be
left out of the sums instead of being forced into a section where it breaks the balance. It is the owner's per-row choice;
nothing is guessed from the label. The row is listed as left out, and a real line marked this way shows as an imbalance.
Fixture: the survey's reconstructed Xero-style sheet, not a genuine export."""
from decimal import Decimal

from gambit.balance import BalanceOptions, analyze_balance_sheet, to_dict
from gambit.balance.model import SECTION_LABELS
from gambit.balance.reader import read_statement

XERO = b"""Balance Sheet
Harbor Design Ltd
As at 31 December 2025

Account,31 Dec 2025
Assets
Current Assets
Business Bank Account,"12,500.00"
Accounts Receivable,"8,000.00"
Total Current Assets,"20,500.00"
Fixed Assets
Office Equipment,"5,000.00"
Less Accumulated Depreciation on Office Equipment,"-1,000.00"
Total Fixed Assets,"4,000.00"
Total Assets,"24,500.00"
Liabilities
Current Liabilities
Accounts Payable,"3,000.00"
VAT,"1,500.00"
Total Current Liabilities,"4,500.00"
Non-current Liabilities
Loans,0.00
Total Non-current Liabilities,0.00
Total Liabilities,"4,500.00"
Net Assets,"20,000.00"
Equity
Current Year Earnings,"15,000.00"
Retained Earnings,"5,000.00"
Total Equity,"20,000.00"
"""
BASE = dict(unit_scale=1, currency="GBP")


def net_assets_row() -> int:
    statement = read_statement(XERO, BalanceOptions(**BASE))
    return next(q.row for q in statement.questions if q.id.startswith("section:"))


def test_the_question_offers_a_total_answer_with_plain_words():
    statement = read_statement(XERO, BalanceOptions(**BASE))
    question = next(q for q in statement.questions if q.id.startswith("section:"))
    assert "Net Assets" in question.prompt and "total" in question.choices
    assert "total" in SECTION_LABELS["total"].lower() and "subtotal" in SECTION_LABELS["total"].lower()


def test_marking_net_assets_as_a_total_leaves_it_out_of_the_sums_and_the_sheet_balances():
    row = net_assets_row()
    options = BalanceOptions(**BASE, row_sections={row: "total"})
    statement = read_statement(XERO, options)
    assert not statement.questions
    assert all(line.row != row for line in statement.lines)
    assert any(item.row == row and "total" in item.reason.lower() for item in statement.ignored)
    view = to_dict(analyze_balance_sheet(XERO, options))
    assert view["status"] == "ready"
    only = view["dates"][0]
    assert only["balance_check"] == "balanced"
    assert Decimal(only["metrics"]["total_assets"]["value"].replace(",", "").lstrip("£$€")) == Decimal("24500.00")


def test_putting_net_assets_in_equity_does_not_balance_so_the_old_trap_is_visible():
    row = net_assets_row()
    view = to_dict(analyze_balance_sheet(XERO, BalanceOptions(**BASE, row_sections={row: "equity"})))
    assert view["dates"][0]["balance_check"] != "balanced"


def test_a_real_line_marked_as_a_total_is_never_hidden_it_unbalances_the_sheet():
    statement = read_statement(XERO, BalanceOptions(**BASE))
    payable = next(line for line in statement.lines if line.label == "Accounts Payable")
    options = BalanceOptions(**BASE, row_sections={net_assets_row(): "total", payable.row: "total"})
    view = to_dict(analyze_balance_sheet(XERO, options))
    assert view["dates"][0]["balance_check"] != "balanced"
    assert any(item.row == payable.row for item in read_statement(XERO, options).ignored)     # and it is listed as left out


def test_an_answer_that_is_not_an_offered_choice_is_still_ignored():
    options = BalanceOptions(**BASE, row_sections={net_assets_row(): "subtotal"})
    assert any(q.id.startswith("section:") for q in read_statement(XERO, options).questions)


# ---------------------------------------------------------------- through the real routes


def test_upload_answer_and_save_with_the_total_option(tmp_path):
    from test_upload_check_web import Clock, FinEnv, check_path, post, text, upload
    from gambit.web.held_uploads import HeldUploads
    env = FinEnv(tmp_path)
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    alice = env.signed_in("alice@test.co")
    path = check_path(upload(env, alice, XERO, name="xero_balance.csv", units="1"))
    page = text(alice.get(path))
    assert "Net Assets" in page and "subtotal" in page.lower()
    row = net_assets_row()
    answered = post(env, alice, path + "/answers", {"ans:currency": "GBP", "ans:units": "1", f"ans:section:{row}": "total"})
    assert answered.status_code == 302
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302 and "/financials/balance/" in saved.headers["Location"]
    report = text(alice.get(saved.headers["Location"]))
    assert "24,500.00" in report and "does not balance" not in report
    assert post(env, alice, path + "/answers", {f"ans:section:{row}": "subtotal"}).status_code in (400, 404)

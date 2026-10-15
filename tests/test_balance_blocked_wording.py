"""Step 11 (2026-10-14): a balance-sheet date that is blocked names the REAL reason. Found in the live test of step 10: a sheet
whose assets equal liabilities plus equity but whose printed "Total Current Assets" disagrees with its lines showed the headline
"Balanced" next to figures saying "this date does not balance". The words now follow the blocker: assets not equal to
liabilities plus equity says "does not balance"; a printed total that does not match its lines says that instead. The numbers and
the blocking itself are unchanged. Fixtures are synthetic."""
import re

from test_upload_check_web import Clock, FinEnv, check_path, post, text, upload

from gambit.balance import BalanceOptions, analyze_balance_sheet, to_dict
from gambit.web import balance_flow
from gambit.web.held_uploads import HeldUploads

# Assets 24,500 = liabilities 4,500 + equity 20,000, but the printed "Total Current Assets" (8,000) is only the receivables:
# the bank line is a separate group in the file, so the printed total disagrees with the lines under it.
TOTAL_MISMATCH = b"""Balance Sheet
Harbor Design Ltd
As at 31 December 2025

Account,31 Dec 2025
Assets
Current Assets
Business Bank Account,"12,500.00"
Accounts Receivable,"8,000.00"
Total Current Assets,"8,000.00"
Fixed Assets
Office Equipment,"4,000.00"
Total Fixed Assets,"4,000.00"
Total Assets,"24,500.00"
Liabilities
Current Liabilities
Accounts Payable,"4,500.00"
Total Current Liabilities,"4,500.00"
Non-current Liabilities
Loans,0.00
Total Non-current Liabilities,0.00
Total Liabilities,"4,500.00"
Equity
Retained Earnings,"20,000.00"
Total Equity,"20,000.00"
"""
NOT_BALANCED = TOTAL_MISMATCH.replace(b'Retained Earnings,"20,000.00"\nTotal Equity,"20,000.00"', b'Retained Earnings,"19,000.00"\nTotal Equity,"19,000.00"') \
    .replace(b'Total Current Assets,"8,000.00"', b'Total Current Assets,"20,500.00"')
OPTIONS = BalanceOptions(unit_scale=1, currency="GBP")


def date_of(data: bytes) -> dict:
    return to_dict(analyze_balance_sheet(data, OPTIONS))["dates"][0]


def test_the_fixtures_are_what_they_say():
    mismatch, off = date_of(TOTAL_MISMATCH), date_of(NOT_BALANCED)
    assert mismatch["state"] == "blocked" and mismatch["balance_check"] == "balanced"
    assert off["state"] == "blocked" and off["balance_check"] == "not_balanced"


def test_a_printed_total_mismatch_is_not_called_a_balance_failure():
    view = balance_flow.date_view(date_of(TOTAL_MISMATCH), "GBP")
    words = " ".join(f"{t['note']} {t['value']}" for t in view["tiles"]) + " " + " ".join(r["reason"] or "" for r in view["metrics"] if "reason" in r)
    assert "does not balance" not in words and "printed total" in words
    assert view["why"] == "total"
    head = balance_flow.headline([view], {})
    assert "does not balance" not in head["text"] and "printed total" in head["text"]


def test_a_genuine_imbalance_still_says_it_does_not_balance():
    view = balance_flow.date_view(date_of(NOT_BALANCED), "GBP")
    words = " ".join(t["note"] for t in view["tiles"])
    assert "does not balance" in words and view["why"] == "balance"
    assert "does not balance" in balance_flow.headline([view], {})["text"]


def test_the_saved_report_and_the_check_page_use_the_real_reason(tmp_path):
    env = FinEnv(tmp_path)
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    alice = env.signed_in("alice@test.co")
    path = check_path(upload(env, alice, TOTAL_MISMATCH, name="bs.csv", units="1"))
    post(env, alice, path + "/answers", {"ans:currency": "GBP", "ans:units": "1"})
    check = " ".join(re.sub(r"<[^>]+>", " ", text(alice.get(path))).split())
    assert "printed total" in check and "works nothing out from a date that does not balance" not in check
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302
    report = " ".join(re.sub(r"<[^>]+>", " ", text(alice.get(saved.headers["Location"]))).split())
    assert "printed total" in report and "this date does not balance" not in report

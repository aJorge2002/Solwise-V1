"""Step 7 (2026-10-14): a balance sheet whose only date is in its title ("As of December 31, 2025") over ONE value column
headed "Total" is read at that date, and the report says the date came from the title. Anything less certain stays refused:
two different title dates, several value columns, a numeric date that reads two ways, no "as of" wording. The fixture is the
intake survey's reconstructed QuickBooks-style sheet, not a genuine export."""
from decimal import Decimal

import pytest

from gambit.balance.model import BalanceReject
from gambit.balance.reader import read_statement

QBO_BS = b"""\"Harbor Design Co\"
\"Balance Sheet\"
\"As of December 31, 2025\"

\"\",\"Total\"
\"ASSETS\",\"\"
\"Current Assets\",\"\"
\"Bank Accounts\",\"\"
\"   Checking\",\"1,201.00\"
\"   Savings\",\"800.00\"
\"Total Bank Accounts\",\"$2,001.00\"
\"Accounts Receivable\",\"\"
\"   Accounts Receivable (A/R)\",\"5,281.52\"
\"Total Accounts Receivable\",\"$5,281.52\"
\"Other Current Assets\",\"\"
\"   Inventory Asset\",\"596.25\"
\"   Undeposited Funds\",\"2,062.52\"
\"Total Other Current Assets\",\"$2,658.77\"
\"Total Current Assets\",\"$9,941.29\"
\"Fixed Assets\",\"\"
\"   Truck\",\"13,495.00\"
\"Total Fixed Assets\",\"$13,495.00\"
\"TOTAL ASSETS\",\"$23,436.29\"
\"LIABILITIES AND EQUITY\",\"\"
\"Liabilities\",\"\"
\"Current Liabilities\",\"\"
\"Accounts Payable\",\"\"
\"   Accounts Payable (A/P)\",\"1,602.67\"
\"Total Accounts Payable\",\"$1,602.67\"
\"Credit Cards\",\"\"
\"   Mastercard\",\"157.72\"
\"Total Credit Cards\",\"$157.72\"
\"Other Current Liabilities\",\"\"
\"   Sales Tax Payable\",\"370.94\"
\"Total Other Current Liabilities\",\"$370.94\"
\"Total Current Liabilities\",\"$2,131.33\"
\"Long-Term Liabilities\",\"\"
\"   Notes Payable\",\"25,000.00\"
\"Total Long-Term Liabilities\",\"$25,000.00\"
\"Total Liabilities\",\"$27,131.33\"
\"Equity\",\"\"
\"   Opening Balance Equity\",\"-9,337.50\"
\"   Net Income\",\"5,642.46\"
\"Total Equity\",\"$-3,695.04\"
\"TOTAL LIABILITIES AND EQUITY\",\"$23,436.29\"
"""


def test_the_one_date_in_the_title_dates_the_one_value_column():
    s = read_statement(QBO_BS, None)
    assert s.dates == ("2025-12-31",)
    assert any(i.code == "DATE_FROM_TITLE" and i.severity == "info" and "As of December 31, 2025" in i.message for i in s.issues)
    assert not any(i.severity == "blocking" for i in s.issues)
    assets = [l for l in s.lines if l.label.strip().casefold() == "truck"]
    assert assets and assets[0].values[0].amount == Decimal("13495.00")


def test_it_works_with_as_at_and_a_numeric_date_that_reads_one_way():
    for title in (b"As at 31 December 2025", b"As of 12/31/2025", b"As of 2025-12-31"):
        s = read_statement(QBO_BS.replace(b"As of December 31, 2025", title), None)
        assert s.dates == ("2025-12-31",), title


@pytest.mark.parametrize("data", [
    QBO_BS.replace(b'"","Total"\n', b'"","Total","Total"\n'),             # two value columns: which one is the date for?
    QBO_BS.replace(b"As of December 31, 2025", b"As of 01/02/2025"),                          # reads as 2 Jan or 1 Feb
    QBO_BS.replace(b"As of December 31, 2025", b"Balance Sheet December 31, 2025"),            # no as-of wording
    QBO_BS.replace(b"As of December 31, 2025", b"As of December 31, 2025 compared with As of December 31, 2024"),
    QBO_BS.replace(b'"Balance Sheet"', b'"As of December 31, 2024"'),                  # two different as-of dates
    QBO_BS.replace(b'"Balance Sheet"', b'"As of December 31, 2025"'),                           # the same line twice: not "exactly one"
    QBO_BS.replace(b'"","Total"', b'"","Budget"'),                                             # a heading that is not a generic total
    QBO_BS.replace(b'"","Total"\n', b'"Notes","Draft"\n"","Total"\n'),                          # another row of cells before the heading
], ids=["two_value_columns", "ambiguous_numeric", "no_as_of_wording", "two_dates_in_one_cell", "two_different_titles",
        "same_line_twice", "non_generic_heading", "other_cells_first"])
def test_anything_less_certain_stays_refused(data):
    with pytest.raises(BalanceReject) as err:
        read_statement(data, None)
    assert err.value.code == "NO_DATES"


def test_a_sheet_with_a_dated_column_is_unchanged_and_ignores_the_title_rule():
    s = read_statement(QBO_BS.replace(b'"","Total"', b'"","Dec 31, 2024"'), None)
    assert s.dates == ("2024-12-31",) and not any(i.code == "DATE_FROM_TITLE" for i in s.issues)


# ---------------------------------------------------------------- through the real routes


def test_upload_check_and_save_the_title_dated_sheet(tmp_path):
    from test_upload_check_web import FinEnv, Clock, check_path, post, text, upload
    from gambit.web.held_uploads import HeldUploads
    env = FinEnv(tmp_path)
    env.clock = Clock()
    env.app.extensions["gambit"].held_uploads = HeldUploads(env.clock)
    alice = env.signed_in("alice@test.co")
    path = check_path(upload(env, alice, QBO_BS, name="balance_sheet.csv", units="1"))
    page = text(alice.get(path))
    assert "cannot be read as a balance sheet" not in page and "taken from the title" in page
    post(env, alice, path + "/answers", {"ans:currency": "USD", "ans:units": "1"})
    saved = post(env, alice, path + "/analyse")
    assert saved.status_code == 302 and "/financials/balance/" in saved.headers["Location"]
    report = text(alice.get(saved.headers["Location"]))
    assert "2025-12-31" in report and "23,436.29" in report

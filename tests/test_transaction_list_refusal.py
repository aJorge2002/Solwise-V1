"""Step 4 (2026-10-14): a list of individual transactions is refused as a profit and loss, before any category question.

The intake survey (docs/accuracy/intake-survey.md) showed that an income/expense log, a PayPal activity download and a bank
statement were read as P&Ls: the owner was asked "Which category is 03/01/2025?" for each date or description. The signal
is structural and generic (headings plus the shape of the rows), never a file name, a vendor name or fixture text. The
fixtures below are the survey's reconstructed files, not genuine exports. Nothing here converts, imports or saves them."""
import io
import re

import pytest
from test_sales_web import alice, check_of, env, post, text, upload  # noqa: F401  (fixtures)
from xlsx_support import make_xlsx

from gambit.web.file_kind import is_transaction_list

EXPENSE_TRACKER = b"""Date,Description,Category,Amount
2025-01-03,Office rent January,Rent,-1200.00
2025-01-05,Client payment INV-101,Sales,3500.00
2025-01-09,Adobe subscription,Software,-54.99
2025-01-15,Client payment INV-102,Sales,2200.00
2025-01-28,Payroll,Wages,-2500.00
"""
PAYPAL = b'''"Date","Time","TimeZone","Name","Type","Status","Currency","Gross","Fee","Net","From Email Address","To Email Address","Transaction ID","Balance"
"03/01/2025","10:12:01","PST","Ana Diaz","Website Payment","Completed","USD","45.00","-1.80","43.20","ana@example.com","shop@example.com","1AB","43.20"
"03/03/2025","15:40:22","PST","Ben Ode","Website Payment","Completed","USD","60.00","-2.23","57.77","ben@example.com","shop@example.com","2CD","100.97"
"03/05/2025","09:00:00","PST","","General Withdrawal","Completed","USD","-100.00","0.00","-100.00","shop@example.com","","3EF","0.97"
'''
BANK = b"""Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #
CREDIT,03/01/2025,STRIPE TRANSFER,239.45,ACH_CREDIT,5239.45,
DEBIT,03/02/2025,LANDLORD LLC RENT,-1200.00,ACH_DEBIT,4039.45,
DEBIT,03/03/2025,ADOBE *CREATIVE CLD,-54.99,DEBIT_CARD,3984.46,
CREDIT,03/05/2025,SQUARE INC,412.10,ACH_CREDIT,4396.56,
"""
LISTS = {"expense_tracker": EXPENSE_TRACKER, "paypal": PAYPAL, "bank": BANK}

# ---- files that must NOT be called transaction lists
MONTH_ROWS = b"Month,Revenue,Expenses,Profit\nJan 2025,8000,6000,2000\nFeb 2025,9000,6500,2500\nMar 2025,10000,7000,3000\n"
DATED_MONTH_ROWS = b"Date,Revenue,Expenses,Profit\n2025-01-31,8000,6000,2000\n2025-02-28,9000,6500,2500\n2025-03-31,10000,7000,3000\n"
CATEGORY_AMOUNT = b"Category,Amount\nSales,80000\nCost of sales,30000\nWages,25000\nRent,10000\n"
TITLED_PL = (b"Profit and Loss\nFor the year ended 31 December 2025\n\nAccount,2025,2024\nSales,125000,110000\n"
             b"Wages,45000,42000\nRent,12000,12000\nNet profit,68000,56000\n")
ONE_DATE_ROW = b"Date,Description,Amount\n2025-12-31,Closing adjustment,-500.00\nSales,,80000\nWages,,-25000\n"
RENAMED = b"When,What,How much\n2025-01-03,Office rent,-1200.00\n2025-01-05,Client payment,3500.00\n2025-01-09,Software,-54.99\n"
NO_DATE_COLUMN = b"Account,Description,Amount\nSales,Shop takings,80000\nWages,Staff,-25000\nRent,Premises,-10000\n"
TWO_ROWS = b"Date,Description,Amount\n2025-01-03,Office rent,-1200.00\n2025-01-05,Client payment,3500.00\n"

SPARSE_DATES = (b"Date,Description,Amount" + bytes([10]) +
                bytes([10]).join([b"2025-01-03,Rent,-1200", b"2025-01-05,Sale,3500", b"2025-01-09,Software,-55",
                                  b",Wages,-2500", b",Insurance,-300", b",Utilities,-180", b",Fuel,-90", b",Stationery,-40"]) + bytes([10]))
TITLED_BANK = b"Account 1234,Statement for 2025-03-01,Page 1" + bytes([10]) + BANK


@pytest.mark.parametrize("name", sorted(LISTS))
def test_the_three_reconstructed_transaction_lists_are_recognised(name):
    assert is_transaction_list(LISTS[name]) is True


@pytest.mark.parametrize("data", [MONTH_ROWS, DATED_MONTH_ROWS, CATEGORY_AMOUNT, TITLED_PL, ONE_DATE_ROW, RENAMED,
                                  NO_DATE_COLUMN, TWO_ROWS, SPARSE_DATES, b"", b"hello\nthis is not a statement\n"],
                         ids=["month_rows", "dated_month_rows", "category_amount", "titled_pl", "one_incidental_date",
                              "renamed_layout", "no_date_column", "two_rows_only", "mostly_undated_rows", "empty", "text"])
def test_summarised_or_uncertain_files_are_never_called_transaction_lists(data):
    assert is_transaction_list(data) is False


def test_a_title_row_with_a_date_above_the_headings_does_not_hide_a_transaction_list():
    assert is_transaction_list(TITLED_BANK) is True


def test_the_signal_needs_every_independent_sign():
    base = EXPENSE_TRACKER
    assert is_transaction_list(base.replace(b"Date,", b"Day,")) is False                  # no date heading
    assert is_transaction_list(base.replace(b"Description", b"Item code")) is False        # no description heading
    assert is_transaction_list(base.replace(b",Amount\n", b",Figure\n")) is False         # no amount heading
    assert is_transaction_list(re.sub(rb"\n2025-01-(0[59]|15|28)", b"\nsoon", base)) is False   # too few dated rows


def test_the_signal_does_not_depend_on_a_file_name_or_the_exact_text():
    shuffled = b"Amount,Narrative,Transaction Date\n10.00,coffee,2024-05-01\n-4.00,milk,2024-05-02\n7.50,tea,2024-05-04\n"
    assert is_transaction_list(shuffled) is True


# ---------------------------------------------------------------- through the real routes


def saved_reports(env) -> int:
    import sqlite3
    path = env.tmp_path / "books.db"
    if not path.exists():
        return 0
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]


@pytest.mark.parametrize("name", sorted(LISTS))
def test_a_transaction_list_is_refused_with_the_useful_message_and_nothing_is_held_or_asked(env, alice, name):
    response = upload(env, alice, LISTS[name], name=f"{name}.csv")
    page = " ".join(re.sub(r"<[^>]+>", " ", text(response)).split())
    assert response.status_code == 422
    assert "list of transactions" in page and "accounts or categories as rows" in page and "periods" in page
    assert "sales export" in page and "one row per sale" in page
    assert "Which category is" not in page
    assert len(env.app.extensions["gambit"].held_uploads) == 0


def test_a_summarised_profit_and_loss_still_reaches_the_check_page(env, alice):
    for data in (MONTH_ROWS, CATEGORY_AMOUNT, DATED_MONTH_ROWS):
        assert check_of(upload(env, alice, data, name="pl.csv")).startswith("/financials/check/")


def test_a_sales_file_that_is_also_a_list_of_transactions_goes_to_the_sales_path_not_the_pl_path(env, alice):
    sales = b"Date,Description,Customer,Payment,Amount\n2025-01-03,Mug,Ana,Card,20.00\n2025-01-04,Tote,Ben,Card,25.00\n2025-01-05,Print,Ana,Card,30.00\n"
    assert is_transaction_list(sales) is True
    url = check_of(upload(env, alice, sales, name="sales.csv"))
    assert "sales file" in text(alice.get(url)) and "Which category is" not in text(alice.get(url))


def test_an_owner_cannot_switch_a_transaction_list_into_a_profit_and_loss(env, alice):
    sales = b"Date,Description,Customer,Payment,Amount\n2025-01-03,Mug,Ana,Card,20.00\n2025-01-04,Tote,Ben,Card,25.00\n2025-01-05,Print,Ana,Card,30.00\n"
    url = check_of(upload(env, alice, sales, name="sales.csv"))
    switched = post(env, alice, url + "/kind", {"kind": "pl"})
    assert switched.status_code == 400 and "list of transactions" in text(switched)
    page = text(alice.get(url))
    assert "Which category is" not in page and "sales file" in page
    post(env, alice, url + "/analyse")                                                # a sales save is allowed
    assert saved_reports(env) == 0                                                    # but no profit and loss exists


def test_answers_cannot_push_a_held_transaction_list_into_a_saved_pl(env, alice):
    sales = b"Date,Description,Customer,Payment,Amount\n2025-01-03,Mug,Ana,Card,20.00\n2025-01-04,Tote,Ben,Card,25.00\n2025-01-05,Print,Ana,Card,30.00\n"
    url = check_of(upload(env, alice, sales, name="sales.csv"))
    upload_id = url.rsplit("/", 1)[1]
    env.app.extensions["gambit"].held_uploads.update_fields("id-alice@test.co", upload_id, kind="pl")   # as if it had slipped through
    for path, data in (("/answers", {"ans:category:office rent": "opex", "ans:periods:calendar": "yes"}), ("/analyse", {})):
        refused = post(env, alice, url + path, data)
        assert refused.status_code == 400 and "list of transactions" in text(refused)
    assert saved_reports(env) == 0


def test_switching_to_a_transaction_sheet_of_a_workbook_is_refused_and_the_old_sheet_is_kept(env, alice):
    book = make_xlsx({"P&L": [["Account", "2025"], ["Sales", 80000], ["Wages", -25000], ["Rent", -10000]],
                      "Bank": [[c for c in BANK.decode().splitlines()[0].split(",")]]
                      + [row.split(",") for row in BANK.decode().splitlines()[1:]]})
    form = {"csrf": env.csrf(alice), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(book), "book.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    url = check_of(alice.post("/financials/upload", data=form, content_type="multipart/form-data"))
    refused = post(env, alice, url + "/sheet", {"sheet": "1"})
    assert refused.status_code == 400 and "list of transactions" in text(refused)
    page = text(alice.get(url))
    assert "ADOBE" not in page and "LANDLORD" not in page and "Wages" in page   # the P&L sheet is still the one held


def test_a_refused_held_file_can_still_be_deleted(env, alice):
    sales = b"Date,Description,Customer,Payment,Amount\n2025-01-03,Mug,Ana,Card,20.00\n2025-01-04,Tote,Ben,Card,25.00\n2025-01-05,Print,Ana,Card,30.00\n"
    url = check_of(upload(env, alice, sales, name="sales.csv"))
    post(env, alice, url + "/kind", {"kind": "pl"})
    assert post(env, alice, url + "/cancel").status_code == 302
    assert len(env.app.extensions["gambit"].held_uploads) == 0

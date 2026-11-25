"""Several statements stacked on one sheet or in one CSV (2026-10-19): each is read on its own, its rows keep the numbers they have in
the owner's file, and a sheet with one statement is read exactly as before. Expected figures are written by hand."""
import io

import pytest
from pdf_layout_support import BALANCE_ROWS, CASHFLOW_ROWS, PL_ROWS
from test_financial_upload_web import FinEnv, text

from gambit.balance.api import analyze_balance_sheet, to_dict
from gambit.classify import classify_table, table_parts
from gambit.documents_store import DocumentStore


def rows_csv(*blocks) -> bytes:
    lines = []
    for block in blocks:
        for row in block:
            cells = [c.strip() for c in row]
            lines.append(",".join(f'"{c}"' if "," in c else c for c in cells))
        lines.append("")
    return ("\n".join(lines) + "\n").encode()


STACKED = rows_csv(PL_ROWS, BALANCE_ROWS, CASHFLOW_ROWS)


def test_a_csv_with_three_statements_is_cut_into_three_parts_that_keep_their_row_numbers():
    parts = table_parts(STACKED)
    assert [p.kind_hint for p in parts] == ["pl", "balance", "cashflow"]
    assert [classify_table(p.data).kind for p in parts] == ["pl", "balance", "cashflow"]
    balance = parts[1]
    # PL_ROWS has 16 rows plus a blank line, so the balance sheet's company name is row 18 of the file and its title row 19
    assert balance.first_row == 18 and balance.title == "Balance Sheet" and balance.last_row == 18 + len(BALANCE_ROWS) - 1
    assert "row 1 here is row 18 of your file" in balance.note()
    view = to_dict(analyze_balance_sheet(balance.data))
    assert view["dates"][0]["metrics"]["total_assets"]["value"] == "165000.00"


def test_one_statement_on_a_sheet_is_not_cut():
    assert table_parts(rows_csv(BALANCE_ROWS)) == []
    # a cash flow's own section headings ("Cash flows from operating activities") never start a new statement
    assert table_parts(rows_csv(CASHFLOW_ROWS)) == []


def test_a_title_with_no_table_under_it_does_not_cut_the_sheet():
    assert table_parts(rows_csv(BALANCE_ROWS, [("Statement of Cash Flows",), ("see next page",)])) == []


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})


def test_a_stacked_csv_saves_each_statement_as_its_own_report(env):
    client = env.signed_in("alice@test.co")
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(STACKED), "statements.csv")}
    response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    assert "/financials/batch/" in response.headers["Location"]
    page = text(client.get(response.headers["Location"]))
    assert "/financials/balance/" in page and "/financials/documents/" in page
    assert [r["kind"] for r in DocumentStore().list_reports("id-alice@test.co")] == ["cashflow"]

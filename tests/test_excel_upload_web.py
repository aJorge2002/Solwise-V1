"""M11: Excel (.xlsx) files through the real routes. A workbook is turned into the same table a CSV gives, so a P&L or a
sales file in Excel reaches the same check page and the same figures as its CSV. Multi-sheet workbooks let the owner
pick the sheet; macro, old-format and broken files are refused and nothing is held."""

from __future__ import annotations

import io
import json
import re
import sqlite3
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text
from test_upload_check_web import Clock
from xlsx_support import csv_rows_to_xlsx, make_xlsx

from gambit.web.held_uploads import HeldUploads

ROOT = Path(__file__).parent / "fixtures"
PL_CSV = (ROOT / "books_import" / "accounting_export_single.csv").read_bytes()
SQUARE_CSV = (ROOT / "sales" / "square_item_sales.csv").read_bytes()
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def env(tmp_path):
    env = FinEnv(tmp_path)
    env.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    return env


@pytest.fixture
def alice(env):
    return env.signed_in("alice@test.co")


def upload(env, client, data, name="book.xlsx"):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(data), name, XLSX_TYPE)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def check_of(response) -> str:
    assert response.status_code == 302, text(response)[:600]
    return response.headers["Location"]


def post(env, client, path, data=None):
    return client.post(path, data={"csrf": env.csrf(client), **(data or {})})


def held(env):
    return env.app.extensions["gambit"].held_uploads


def stored_metric(tmp_path, name):
    with sqlite3.connect(tmp_path / "books.db") as conn:
        reports = [json.loads(r[0]) for r in conn.execute("SELECT report_json FROM reports ORDER BY created_at")]
    return [m["value"] for report in reports for m in report["metrics"] if m["id"].split(".")[0] == name]


def test_a_pl_in_excel_is_the_very_same_statement_as_its_csv(env, alice, tmp_path):
    reports = []
    for data, name in ((PL_CSV, "pl.csv"), (csv_rows_to_xlsx(PL_CSV), "pl.xlsx")):
        url = check_of(upload(env, alice, data, name))
        assert "How are the amounts written?" in text(alice.get(url))
        assert post(env, alice, url + "/answers", {"unit_scale": "1"}).status_code == 302
        reports.append(post(env, alice, url + "/analyse").headers["Location"])
    assert reports[0] == reports[1]  # the Excel file converts to exactly the same statement: the saved report is shown
    assert "already analyzed this exact file" in text(alice.get(reports[1]))
    assert stored_metric(tmp_path, "net_revenue") == ["95000.00"]


def test_a_sales_export_in_excel_is_recognised_and_analysed(env, alice):
    url = check_of(upload(env, alice, csv_rows_to_xlsx(SQUARE_CSV), "items.xlsx"))
    page = text(alice.get(url))
    assert "This looks like a Square item sales export." in page and "items.xlsx" in page
    done = post(env, alice, url + "/analyse")
    assert re.fullmatch(r"/sales/[A-Za-z0-9_-]+", done.headers["Location"])
    assert "$7.75" in text(alice.get(done.headers["Location"]))


def test_excel_dates_are_read_as_dates(env, alice):
    rows = [["Sold On", "Product", "Units", "Each", "Total", "Buyer"],
            [("date", 45296), "Latte", 2, 4.5, 9, "Jane Doe"], [("date", 45297), "Muffin", 1, 3.25, 3.25, "Ann Lee"]]
    url = check_of(upload(env, alice, make_xlsx({"Sales": rows})))
    preview = text(alice.get(url)).split('id="sales-preview-title"', 1)[1].split("</table>", 1)[0]
    assert "2024-01-05" in preview and "2024-01-06" in preview


def test_a_workbook_with_several_sheets_starts_on_the_first_visible_one_and_can_switch(env, alice):
    book = make_xlsx({"Old": [["x", "y"]], "Read me": [["Notes", "Here"], ["Prepared", "by me"]],
                      "Items": [list(r) for r in csv_rows_to_rows(SQUARE_CSV)]}, hidden=("Old",))
    url = check_of(upload(env, alice, book))
    page = text(alice.get(url))
    picker = page.split('id="sheet-picker"', 1)[1].split("</form>", 1)[0]
    # "Old" is hidden and "Read me" holds no data, so the first readable sheet, "Items", is opened
    assert re.search(r'<option value="2"[^>]*selected', picker) and "Old (hidden)" in picker and "Read me" in picker
    assert "This looks like a Square item sales export." in page
    assert post(env, alice, url + "/sheet", {"sheet": "1"}).status_code == 302  # the owner can still pick any sheet
    assert "Square" not in text(alice.get(url)).split("<main", 1)[1].split("</main>", 1)[0]   # the page, not the Add reports panel
    assert post(env, alice, url + "/sheet", {"sheet": "2"}).status_code == 302
    assert "This looks like a Square item sales export." in text(alice.get(url))
    assert post(env, alice, url + "/sheet", {"sheet": "9"}).status_code == 400


def csv_rows_to_rows(data: bytes) -> list[list[str]]:
    import csv

    return [row for row in csv.reader(io.StringIO(data.decode("utf-8")))]


def test_a_workbook_with_no_readable_sheet_is_refused(env, alice):
    response = upload(env, alice, make_xlsx({"Notes": [["Prepared", "by me"]], "More": [["x", "y"]]}))
    assert response.status_code == 422 and len(held(env)) == 0


def test_a_single_sheet_workbook_shows_no_sheet_picker(env, alice):
    page = text(alice.get(check_of(upload(env, alice, csv_rows_to_xlsx(PL_CSV)))))
    assert 'id="sheet-picker"' not in page


@pytest.mark.parametrize("data, name, words", [
    (make_xlsx({"S": [["x"]]}, macro=True), "macros.xlsm", "macros"),
    (make_xlsx({"S": [["x"]]}, macro=True), "renamed.xlsx", "macros"),
    (b"\xd0\xcf\x11\xe0" + b"0" * 200, "old.xls", "Older Excel files (.xls)"),
    (b"PK\x03\x04" + b"0" * 200, "broken.xlsx", "Excel"),
    (b"<ods/>", "sheet.ods", "OpenDocument"),
])
def test_unsafe_or_unreadable_spreadsheets_are_refused_and_nothing_is_held(env, alice, data, name, words):
    response = upload(env, alice, data, name)
    assert response.status_code == 400 and words in text(response)
    assert len(held(env)) == 0


@pytest.mark.parametrize("data_kind", ["pl", "sales"])
def test_the_sheet_action_is_owner_only_and_needs_csrf(env, alice, data_kind):
    book = (make_xlsx({"P&L": csv_rows_to_rows(PL_CSV), "Notes": [["a", "b"]]}) if data_kind == "pl"
            else csv_rows_to_xlsx(SQUARE_CSV))
    url = check_of(upload(env, alice, book))
    bob = env.signed_in("bob@test.co")
    assert post(env, bob, url + "/sheet", {"sheet": "0"}).status_code == 404
    assert alice.post(url + "/sheet", data={"csrf": "x", "sheet": "0"}).status_code == 403


def test_the_upload_card_accepts_excel(env, alice):
    card = text(alice.get("/workspace")).split('action="/financials/upload"', 1)[1].split("</form>", 1)[0]
    assert ".xlsx" in card and "Report files (CSV, Excel or PDF)" in card   # 2026-10-20 Add reports panel

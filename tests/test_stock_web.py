"""A stock report end to end: upload, saved with no question, the report, assumptions that recalculate, privacy, deletion, the second check.
Stock is never added to sales or profit."""
import io
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from stock_support import HEADER, LINES, OLD_LINES_SHEET, STOCK_CSV, TITLE_ROWS
from test_financial_upload_web import FinEnv, text
from test_review_web import ON, Reviewer
from xlsx_support import make_xlsx

from gambit.documents_store import DocumentStore

PRIVATE = ("synth-user", "SECRET-NOTE-1", "SECRET-NOTE-2", "bay blocked", "refurb", "damaged", "adjusted by hand", "earlier count")


def grid():
    return [row.split(",") if '"' not in row else next(__import__("csv").reader([row])) for row in [*TITLE_ROWS, HEADER, *LINES]]


def stock_book(first_sheet_is_junk=False):
    sheets = {"Stock 30-09": grid(), "Sheet2": OLD_LINES_SHEET, "Sheet3": []}
    if first_sheet_is_junk:
        sheets = {"Sheet3": [], "Sheet2": OLD_LINES_SHEET, "Stock 30-09": grid()}
    return make_xlsx(sheets)


def upload(env, client, data, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def post(env, client, path, **fields):
    return client.post(path, data={"csrf": env.csrf(client), **fields})


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})


def saved_report(env, client, data=None, name="stock.xlsx"):
    response = upload(env, client, stock_book() if data is None else data, name)
    assert response.status_code == 302 and "/financials/documents/" in response.headers["Location"], response.headers.get("Location")
    return response.headers["Location"]


def test_the_owners_workbook_saves_straight_to_a_report_with_no_question_and_junk_sheets_are_not_files(env):
    client = env.signed_in("alice@test.co")
    url = saved_report(env, client)
    assert env.app.extensions["gambit"].held_uploads.pending("id-alice@test.co") == []
    page = text(client.get(url))
    for expected in ("Stock report", "Stock value at cost", "USD 177,015.20", "16 of 20 lines", "SW-C3-AP", "At or below reorder point",
                     "Negative stock", "SW-F24-MG", "Counts older than 90 days", "Rows not read as stock lines", "How we read your file"):
        assert expected in page
    assert len(DocumentStore().list_reports("id-alice@test.co")) == 1   # Sheet2 and Sheet3 made no second report


def test_the_stock_sheet_is_found_even_when_a_junk_sheet_comes_first(env):
    client = env.signed_in("alice@test.co")
    url = saved_report(env, client, stock_book(first_sheet_is_junk=True))
    assert "USD 177,015.20" in text(client.get(url))


def test_stock_is_separate_from_sales_and_profit(env):
    client = env.signed_in("alice@test.co")
    url = saved_report(env, client)
    page = text(client.get(url))
    assert "never adds it" in page.replace("\n", " ") or "never added" in page
    assert "/sales/" not in url and "/financials/reports/" not in url


def test_private_text_is_never_shown_or_stored_anywhere(env):
    client = env.signed_in("alice@test.co")
    url = saved_report(env, client)
    page = text(client.get(url))
    assert not [p for p in PRIVATE if p in page]
    for path in Path(os.environ["GAMBIT_DOCUMENTS_DB_PATH"]).parent.glob("*.db"):
        raw = path.read_bytes()
        assert not [p for p in PRIVATE if p.encode() in raw], path.name


def test_the_strip_lists_the_assumptions_and_each_change_recalculates_in_place(env):
    client = env.signed_in("alice@test.co")
    url = saved_report(env, client)
    page = text(client.get(url))
    assert "Repeated lines" in page and "Dates that can be read two ways" in page and "Amounts are in" in page
    doc_id = url.rsplit("/", 1)[1]
    changed = post(env, client, f"/financials/source/stock/{doc_id}/change", assumption="duplicates", value="each")
    assert changed.status_code == 302
    new_url = changed.headers["Location"]
    assert "USD 197,794.00" in text(client.get(new_url)) and client.get(url).status_code in (404, 200)
    older = post(env, client, f"/financials/source/stock/{new_url.rsplit('/', 1)[1]}/change", assumption="date_order", value="DMY")
    page = text(client.get(older.headers["Location"]))
    assert "SW-I6-50" in page or "Counts older than 90 days" in page
    gbp = post(env, client, f"/financials/source/stock/{older.headers['Location'].rsplit('/', 1)[1]}/change", assumption="currency", value="GBP")
    assert "GBP 197,794.00" in text(client.get(gbp.headers["Location"]))


def test_reports_are_private_listed_on_home_and_deleted_with_their_cells(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    url = saved_report(env, alice)
    assert bob.get(url).status_code == 404 and post(env, bob, url + "/delete").status_code == 404
    home = text(alice.get("/workspace"))
    assert url in home and "Stock report" in home
    assert post(env, alice, url + "/delete").status_code == 302 and alice.get(url).status_code == 404
    with closing(sqlite3.connect(env.app.extensions["gambit"].sources_store().path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 0


def test_the_saved_cells_keep_no_title_rows_notes_or_unread_columns(env):
    client = env.signed_in("alice@test.co")
    url = saved_report(env, client)
    source = env.app.extensions["gambit"].sources_store().get("id-alice@test.co", "stock", url.rsplit("/", 1)[1])
    kept = source.data.decode("utf-8")
    assert "SW-C3-AP" in kept and "Qty On Hand" in kept
    assert not [p for p in PRIVATE if p in kept] and "WAREHOUSE STOCK REPORT" not in kept


def test_a_stock_file_the_reader_cannot_use_is_still_refused_in_plain_words(env):
    client = env.signed_in("alice@test.co")
    refused = upload(env, client, b"Bin Loc,Qty On Hand,Reorder Pt\nA1,5,2\n", "s.csv")
    assert refused.status_code in (400, 422) and "stock report" in text(refused).casefold() and "What you can do" in text(refused)


def test_without_automatic_saving_the_check_page_asks_the_two_optional_questions(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "off", "GROQ_API_KEY": ""})
    client = env.signed_in("alice@test.co")
    check = upload(env, client, STOCK_CSV, "stock.csv").headers["Location"]
    page = text(client.get(check))
    assert "Check your stock report file" in page
    assert "two different days" in page and "earlier line exactly" in page
    post(env, client, check + "/answers", **{"ans:duplicates": "each", "ans:date_order": "MDY"})
    done = post(env, client, check + "/analyse")
    assert "USD 197,794.00" in text(client.get(done.headers["Location"]))


def test_the_second_check_sees_skus_and_figures_never_notes_or_title_rows(tmp_path):
    reviewer = Reviewer()
    env = FinEnv(tmp_path, model=reviewer, extra_env=ON)
    client = env.signed_in("alice@test.co")
    check = upload(env, client, STOCK_CSV, "stock.csv").headers["Location"]
    post(env, client, check + "/review", ai_consent="1")
    sent = reviewer.calls[0]
    assert json.loads(sent)["file_kind"] == "stock_report" and "SW-C3-AP" in sent
    assert not [p for p in PRIVATE if p in sent]


def test_the_privacy_page_and_accepted_files_page_describe_stock_reports(env):
    client = env.app.test_client()
    privacy = text(client.get("/privacy")).casefold()
    assert "stock report" in privacy and "notes" in privacy
    files = text(client.get("/files")).casefold()
    assert "stock report" in files and "supplier bills and stock reports" not in files


def test_the_revenue_tab_costs_products_from_the_saved_stock_report(env):
    client = env.signed_in("alice@test.co")
    saved_report(env, client, b"SKU,Description,Qty on hand,Unit cost\nT-1,Tote,40,12.00\n", "stock.csv")
    sales = (b"Date,Product,Quantity,Net Sales\n2024-01-05,Tote,2,80.00\n2024-01-20,Tote,2,80.00\n"
             b"2024-02-03,Tote,2,80.00\n2024-02-18,Tote,2,80.00\n")
    location = upload(env, client, sales, "sales.csv").headers["Location"]
    assert location.startswith("/sales/"), location
    page = text(client.get("/dashboard?tab=revenue"))
    section = page.split("By product")[1]
    assert "(stock cost)" in section and "$96.00" in section and "$224.00" in section   # 8 units x 12.00; 320 - 96
    assert "matched a line in your stock report" in section


def test_the_revenue_tab_says_what_changed_and_what_is_worth_a_look(env):
    client = env.signed_in("alice@test.co")
    rows = ["Date,Product,Quantity,Net Sales"]
    for month, amount in ((1, "40.00"), (2, "70.00")):
        for day in (3, 9, 15, 28):
            rows.append(f"2024-{month:02d}-{day:02d},Tote,1,{amount}")
    for month, amount in ((1, "100.00"), (2, "10.00")):
        for day in (3, 9, 15, 29):
            rows.append(f"2024-{month:02d}-{day:02d},Bottle,1,{amount}")
    assert upload(env, client, ("\n".join(rows) + "\n").encode(), "sales.csv").headers["Location"].startswith("/sales/")
    page = text(client.get("/dashboard?tab=revenue"))
    assert "What changed in February 2024" in page and "January 2024" in page
    assert "Biggest rises:" in page and "Tote" in page and "Biggest falls:" in page and "Bottle" in page

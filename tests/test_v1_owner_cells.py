"""V1 foundation 2A.3: a saved report's evidence names the owner's own cells (B7), not the converted file's rows
("csv:row 104"), the same way the check page does while an upload is held.

The cell comes from the source the importer recorded for each line, read back from books.db through one read-only,
owner-scoped BooksService method (owner-approved 2026-10-12). A ref with no recorded source is labelled plainly;
a cell is never invented. Owner-provided fixtures and synthetic data only; no AI, no network."""

from __future__ import annotations

import io
import re
import sqlite3
from pathlib import Path

import pytest
from insights_support import DECLINING
from test_financial_upload_web import FinEnv, text

from gambit.web.owner_refs import DECLARED, PER_NET_PROFIT, owner_cell, saved_owner_refs

OWNER = Path(__file__).parent / "fixtures" / "books" / "owner"


# ---------------------------------------------------------------- the words for each kind of source


def test_each_kind_of_recorded_source_is_named_for_what_it_is():
    assert owner_cell("csv:row 5", "B7", cells=True) == "cell B7"
    assert owner_cell("csv:row 5", "row 12", cells=True) == "row 12 of your file"
    assert owner_cell("csv:row 5", "declared:cogs:P2024-01-01_2024-12-31", cells=True) == DECLARED
    assert owner_cell("csv:row 5", "netprofit:tax:P2024-01-01_2024-12-31", cells=True) == PER_NET_PROFIT
    assert DECLARED.startswith("not in your file") and PER_NET_PROFIT.startswith("not in your file")
    assert owner_cell("csv:row 5", "INV-0042", cells=False) == "your line id INV-0042"


def test_with_nothing_recorded_the_converted_row_is_labelled_plainly_never_as_a_cell():
    shown = owner_cell("csv:row 104", None, cells=True)
    assert shown == "row 104 of the file Solwise made from yours (no cell recorded)"
    assert "csv:" not in shown and "cell " not in shown.split("(")[0]
    assert owner_cell("csv:row 104", "", cells=True) == shown


def test_a_file_with_its_own_line_ids_never_has_them_shown_as_cells():
    report = {"provenance_summary": {"lines": {"L00002": {"source_ref": "csv:row 2"}, "L00003": {"source_ref": "csv:row 3"}}}}
    refs = saved_owner_refs(report, {"L00002": "A1", "L00003": "SALE-77"})  # "A1" is an id here, not a cell
    assert refs == {"L00002": "your line id A1", "L00003": "your line id SALE-77"}
    cells = saved_owner_refs(report, {"L00002": "B2", "L00003": "declared:cogs:P1"})
    assert cells == {"L00002": "cell B2", "L00003": DECLARED}
    assert saved_owner_refs(report, None)["L00002"].startswith("row 2 of the file Solwise made")


# ---------------------------------------------------------------- the read-only, owner-scoped service method


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def upload(env, client, name, **answers):
    r = client.post("/financials/upload", data={"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
                                                "file": (io.BytesIO((OWNER / name).read_bytes()), name)},
                    content_type="multipart/form-data")
    assert r.status_code == 302, text(r)[:300]
    url = r.headers["Location"]
    for field, value in answers.items():
        done = client.post(url + "/answers", data={"csrf": env.csrf(client), field.replace("__", ":").replace("_SP_", " "): value})
        assert done.status_code == 302, text(done)[-400:]
    done = client.post(url + "/analyse", data={"csrf": env.csrf(client)})
    assert done.status_code == 302 and "/financials/reports/" in done.headers["Location"], text(done)[-600:]
    return done.headers["Location"].rsplit("/", 1)[1]


def service(env):
    from gambit.books_store.service import BooksService
    from gambit.books_store.sqlite_repository import SQLiteBooksRepository

    return BooksService(SQLiteBooksRepository(env.tmp_path / "books.db"))


def owner_of(env, report_id):
    with sqlite3.connect(env.tmp_path / "books.db") as conn:  # read only: who the store says owns the report
        return conn.execute("SELECT owner_id FROM reports WHERE id = ?", (report_id,)).fetchone()[0]


def test_line_sources_answers_only_the_owner_and_others_get_the_missing_answer(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    report_id = upload(env, alice, "clean_pl.csv", unit_scale="1", ans__periods__calendar="yes")
    other = env.report_id(env.upload(bob, DECLINING))
    alice_id, bob_id = owner_of(env, report_id), owner_of(env, other)
    assert alice_id != bob_id
    store = service(env)
    mine = store.line_sources(alice_id, report_id)
    assert mine and "B2" in mine.values() and "C2" in mine.values()  # Gross Sales, 2024 and 2025
    assert set(mine) == set(store.get_report(alice_id, report_id)["provenance_summary"]["lines"])
    missing = store.line_sources(alice_id, "R" + "0" * 31)
    assert missing is None
    assert store.line_sources(bob_id, report_id) is missing  # not yours: the same answer as missing
    assert store.line_sources(alice_id, other) is missing
    assert store.line_sources(bob_id, "not a report id!") is missing
    assert store.get_report(bob_id, report_id) is None  # the same check as get_report


# ---------------------------------------------------------------- on the pages


def evidence_cells(page: str) -> list[str]:
    tables = re.findall(r'<caption class="quiet">Rows in your file</caption>.*?<tbody>(.*?)</tbody>', page, flags=re.S)
    return [c for t in tables for c in re.findall(r'<tr><th scope="row">([^<]*)</th>', t)]


def test_the_clean_statement_report_shows_the_owners_cells_and_no_converted_rows(env):
    alice = env.signed_in("alice@test.co")
    report_id = upload(env, alice, "clean_pl.csv", unit_scale="1", ans__periods__calendar="yes")
    page = text(alice.get(f"/financials/reports/{report_id}"))
    cells = evidence_cells(page)
    assert "cell B2" in cells and "cell C2" in cells  # Gross Sales 2024 and 2025, row 2 of the owner's file
    assert all(re.fullmatch(r"cell [A-Z]+\d+", c) or c.startswith("not in your file") for c in cells), set(cells)
    assert "csv:row" not in page and "csv:" not in page
    areas = "".join(text(alice.get(f"/dashboard?tab={t}")) for t in ("revenue", "marketing", "efficiency", "pricing"))
    assert "Your profit and loss file: cell B" in areas or "Your profit and loss file: cell C" in areas
    assert "csv:row" not in areas and "lines L0" not in areas


def test_an_excel_report_shows_cells_on_the_chosen_sheet(env):
    alice = env.signed_in("alice@test.co")
    report_id = upload(env, alice, "uk_mgmt_accounts.xlsx", unit_scale="1",
                       ans__category__amazon_SP_fees="opex", ans__category__misc="opex")
    page = text(alice.get(f"/financials/reports/{report_id}"))
    cells = evidence_cells(page)
    assert cells and any(re.fullmatch(r"cell [A-Z]+\d+", c) for c in cells)
    assert all(re.fullmatch(r"cell [A-Z]+\d+", c) or c.startswith("not in your file") for c in cells), set(cells)
    assert "csv:row" not in page


def test_a_file_already_in_solwise_format_is_labelled_plainly_without_inventing_cells(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload(alice, DECLINING))
    page = text(alice.get(f"/financials/reports/{report_id}"))
    cells = evidence_cells(page)
    assert cells and all(c.endswith("of the file Solwise made from yours (no cell recorded)") for c in cells), set(cells)
    assert "csv:row" not in page and not any(c.startswith("cell ") for c in cells)

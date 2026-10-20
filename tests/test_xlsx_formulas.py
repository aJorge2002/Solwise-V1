"""Spreadsheet formulas (2026-10-19): Solwise reads the values Excel saved and never evaluates a formula for reading. It now also says
when a formula has no saved result (read as unknown, never zero) and when a simple SUM / plus-minus formula's saved result no longer
matches the saved cells it covers (a workbook saved without recalculating): that file is not saved on its own and nothing is repaired."""
import io

import pytest
from test_financial_upload_web import FinEnv, text
from xlsx_support import make_xlsx

from gambit.spreadsheet import xlsx

# A small P&L: B5 and C5 total the lines above them.
def pl_book(b5=("formula", 1500, "SUM(B2:B4)"), c5=("formula", 1650, "SUM(C2:C4)"), extra=None):
    rows = [["Account", "2025-01", "2025-02"],
            ["Sales", 3000, 3300],
            ["Cost of goods sold", 1000, 1100],
            ["Rent", 500, 550],
            ["Total expenses", b5, c5]]
    return make_xlsx({"P&L": rows}, extra=extra)


def test_a_sum_whose_saved_result_matches_its_cells_is_not_flagged():
    audit = xlsx.formula_audit(pl_book(), 0)
    # hand: 3000 + 1000 + 500 = 4500 is NOT 1500, so build the correct one explicitly
    good = xlsx.formula_audit(pl_book(b5=("formula", 1500, "SUM(B3:B4)"), c5=("formula", 1650, "C3+C4")), 0)
    assert good.formulas == 2 and good.checked == 2 and good.stale == [] and good.uncached == []
    assert [s[0] for s in audit.stale] == ["B5", "C5"]


def test_a_stale_saved_result_is_reported_with_both_figures_and_never_changed():
    audit = xlsx.formula_audit(pl_book(b5=("formula", 1400, "SUM(B3:B4)"), c5=("formula", 1650, "C3+C4")), 0)
    assert audit.stale == [("B5", "SUM(B3:B4)", "1400", "1500")]
    csv_text = xlsx.sheet_to_csv(pl_book(b5=("formula", 1400, "SUM(B3:B4)")), 0).decode()
    assert "Total expenses,1400," in csv_text   # the saved value is what is read; Solwise does not substitute 1500


def test_a_formula_with_no_saved_result_is_unknown_and_listed():
    audit = xlsx.formula_audit(pl_book(b5=("formula", None, "SUM(B3:B4)"), c5=("formula", 1650, "C3+C4")), 0)
    assert audit.uncached == ["B5"]
    assert xlsx.sheet_to_csv(pl_book(b5=("formula", None, "SUM(B3:B4)")), 0).decode().splitlines()[4].startswith("Total expenses,,")


def test_a_formula_over_an_uncached_cell_is_not_checked_rather_than_guessed():
    book = make_xlsx({"S": [["a", 1], ["b", ("formula", None, "A9")], ["t", ("formula", 1, "SUM(B1:B2)")]]})
    audit = xlsx.formula_audit(book, 0)
    assert audit.uncached == ["B2"] and audit.stale == [] and audit.checked == 0


def test_links_to_other_workbooks_are_noticed_and_never_opened():
    book = pl_book(b5=("formula", 1500, "SUM(B3:B4)"), extra={"xl/externalLinks/externalLink1.xml": b"<externalLink/>"})
    assert xlsx.formula_audit(book, 0).external_links is True


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})


def upload(env, client, data, name="pl.xlsx"):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), name)}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def test_a_workbook_with_a_stale_total_stops_on_the_check_page_and_says_why(env):
    client = env.signed_in("alice@test.co")
    book = pl_book(b5=("formula", 1400, "SUM(B3:B4)"), c5=("formula", 1650, "C3+C4"))
    response = upload(env, client, book)
    assert "/financials/check/" in response.headers["Location"]
    page = text(client.get(response.headers["Location"]))
    assert "cell B5 (=SUM(B3:B4)) is saved as 1400, but its cells give 1500" in page
    assert "saved without recalculating" in page


def test_a_formula_with_no_saved_result_is_named_on_the_saved_report(env):
    client = env.signed_in("alice@test.co")
    rows = [["Account", "2025-01", "2025-02"], ["Sales", 3000, 3300], ["Cost of goods sold", 1000, 1100], ["Rent", 500, 550],
            ["Gross profit", ("formula", None, "B2-B3"), ("formula", 2200, "C2-C3")]]
    response = upload(env, client, make_xlsx({"P&L": rows}))
    assert "/financials/reports/" in response.headers["Location"]
    page = text(client.get(response.headers["Location"]))
    assert "1 formula cell (B5) had no saved result in the workbook, so it is read as unknown, not zero" in page

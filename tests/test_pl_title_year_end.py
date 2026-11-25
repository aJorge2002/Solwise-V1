"""A yearly P&L headed "For the years ended 31 December" over FY2024 / FY2025 columns (live-test samples 02 and 07, 2026-10-19):
the title gives the fiscal year end, and the statement's own stated totals settle what a dash means and that bracketed costs are
costs. Nothing is asked when the file proves the answer; a dash no total proves is still asked. Expected figures written by hand."""
import io
import re
from datetime import date

from pdf_layout_support import BALANCE_ROWS, CASHFLOW_ROWS, PL_ROWS, Page, build_pdf, cells_for
from test_financial_upload_web import FinEnv, text
from test_sheet_statements import STACKED

from gambit.books_import.contracts import ImportOptions, ImportStatus
from gambit.books_import.importer import import_rows

PL = [
    ["Harbor Cafe Ltd"], ["Profit and Loss"], ["For the years ended 31 December"],
    ["Account", "FY2024", "FY2025"],
    ["Revenue"],
    ["Food sales", "300,000", "330,000"],
    ["Drink sales", "120,000", "126,000"],
    ["Total revenue", "420,000", "456,000"],
    ["Cost of goods sold", "(168,000)", "(182,400)"],
    ["Gross profit", "252,000", "273,600"],
    ["Operating expenses"],
    ["Wages", "(150,000)", "(160,000)"],
    ["Rent", "(48,000)", "(48,000)"],
    ["Marketing", "(12,000)", "-"],
    ["Total operating expenses", "(210,000)", "(208,000)"],
    ["Net profit", "42,000", "65,600"],
]
USD = ImportOptions(currency="USD", unit_scale=1)


def _amounts(result) -> dict[tuple[str, str], str]:
    by_id = {p.period_id: p.label for p in result.periods}
    return {(by_id[r.period_id], r.account): r.amount for r in result.records if r.line_role == "detail"}


def test_the_title_dates_the_fiscal_years_and_the_totals_settle_the_dash_and_the_signs():
    result = import_rows(PL, USD)
    assert [q.id for q in result.clarifications if q.blocking] == []
    assert result.status is ImportStatus.READY
    assert [(p.label, p.start, p.end, p.source) for p in result.periods] == [
        ("FY2024", date(2024, 1, 1), date(2024, 12, 31), "preamble"),
        ("FY2025", date(2025, 1, 1), date(2025, 12, 31), "preamble")]
    amounts = _amounts(result)
    assert amounts[("FY2025", "Marketing")] == "0"           # 160,000 + 48,000 + 0 = 208,000 stated
    assert amounts[("FY2024", "Marketing")] == "12000"
    assert amounts[("FY2025", "Wages")] == "160000"          # bracketed, made a positive cost
    assert amounts[("FY2025", "Cost of goods sold")] == "182400"
    assert amounts[("FY2024", "Food sales")] == "300000"
    codes = {i.code for i in result.issues}
    assert {"FISCAL_YEAR_END_FROM_TITLE", "DASH_PROVED_ZERO", "SIGNS_REVERSED"} <= codes


def test_a_june_title_ends_the_fiscal_years_in_june():
    rows = [r if r[0] != "For the years ended 31 December" else ["For the years ended 30 June"] for r in PL]
    result = import_rows(rows, USD)
    assert [(p.start, p.end) for p in result.periods] == [(date(2023, 7, 1), date(2024, 6, 30)),
                                                          (date(2024, 7, 1), date(2025, 6, 30))]


def test_a_title_day_that_is_not_the_month_end_still_asks():
    rows = [r if r[0] != "For the years ended 31 December" else ["For the years ended 15 December"] for r in PL]
    assert "periods:fiscal_year_end" in [q.id for q in import_rows(rows, USD).clarifications]


def test_a_dash_the_total_does_not_prove_is_still_asked():
    rows = [r if r[0] != "Total operating expenses" else ["Total operating expenses", "(210,000)", "(209,000)"] for r in PL]
    assert "values:dash" in [q.id for q in import_rows(rows, USD).clarifications]


def _batch(tmp_path, name: str, data: bytes) -> str:
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})
    client = env.signed_in("owner@test.co")
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(data), name)}
    location = client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    assert "/financials/batch/" in location
    return text(client.get(location))


def test_the_stacked_csv_saves_all_three_statements_with_no_question(tmp_path):
    page = _batch(tmp_path, "statements.csv", STACKED)
    assert "/financials/reports/" in page and "/financials/balance/" in page and "/financials/documents/" in page
    assert "/financials/check/" not in page


def test_the_saved_pl_says_how_the_year_end_dash_and_signs_were_read(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})
    client = env.signed_in("owner@test.co")
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO(STACKED), "statements.csv")}
    batch = text(client.get(client.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]))
    report = text(client.get(re.search(r"/financials/reports/[0-9a-f]+", batch)[0]))
    assert "The title says the years end in December" in report
    assert "Marketing (FY2025), under Total operating expenses" in report
    assert "Costs are written as negatives" in report


def test_the_three_statement_pdf_saves_all_three_statements_with_no_question(tmp_path):
    pdf = build_pdf([Page(cells_for(PL_ROWS)), Page(cells_for(BALANCE_ROWS)), Page(cells_for(CASHFLOW_ROWS))])
    page = _batch(tmp_path, "statements.pdf", pdf)
    assert "/financials/reports/" in page and "/financials/balance/" in page and "/financials/documents/" in page
    assert "/financials/check/" not in page

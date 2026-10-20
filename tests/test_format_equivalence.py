"""The same statement as CSV, as an Excel workbook and as a PDF gives the same facts (2026-10-19).

Each statement is written once as rows (pdf_layout_support); the CSV and the workbook are made from those rows, the PDF prints them at
positions. The readers then must produce the same figures, totals, checks and questions whatever the container."""
import csv
import io

import pytest
from pdf_layout_support import AR_COLUMNS, AR_ROWS, BALANCE_ROWS, CASHFLOW_ROWS, PL_ROWS, Page, build_pdf, cells_for
from xlsx_support import make_xlsx

from gambit.balance.api import analyze_balance_sheet, to_dict
from gambit.books_import import ImportOptions, import_statement
from gambit.classify import classify_table
from gambit.crm_import.aging import analyze_aging, read_aging
from gambit.crm_import.cashflow import analyze_cashflow, read_cashflow
from gambit.pdf_import.document import read_document
from gambit.spreadsheet import xlsx


def as_csv(rows) -> bytes:
    width = max(len(r) for r in rows)
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([[c.strip() for c in r] + [""] * (width - len(r)) for r in rows])
    return out.getvalue().encode()


def as_xlsx(rows) -> bytes:
    def cell(text):
        text = text.strip()
        plain = text.replace(",", "")
        if plain.replace(".", "", 1).isdigit():
            return float(plain) if "." in plain else int(plain)
        return text or None
    return xlsx.sheet_to_csv(make_xlsx({"Sheet1": [[cell(c) for c in r] for r in rows]}), 0)


def as_pdf(rows, **kw) -> bytes:
    sections = read_document(build_pdf([Page(cells_for(rows, **kw))])).sections
    assert len(sections) == 1
    return sections[0].data


def non_empty(data: bytes) -> list[list[str]]:
    return [[c for c in row if c.strip()] for row in csv.reader(io.StringIO(data.decode())) if any(c.strip() for c in row)]


def test_the_pdf_table_reproduces_the_printed_rows_cell_for_cell():
    for rows, kw in ((PL_ROWS, {}), (BALANCE_ROWS, {}), (CASHFLOW_ROWS, {}), (AR_ROWS, {"columns": AR_COLUMNS})):
        assert non_empty(as_pdf(rows, **kw)) == non_empty(as_csv(rows)), rows[0]


@pytest.mark.parametrize("make", [as_csv, as_pdf], ids=["csv", "pdf"])
def test_every_container_is_classified_the_same(make):
    assert [classify_table(make(r)).kind for r in (PL_ROWS, BALANCE_ROWS, CASHFLOW_ROWS)] == ["pl", "balance", "cashflow"]
    assert classify_table(make(AR_ROWS) if make is as_csv else as_pdf(AR_ROWS, columns=AR_COLUMNS)).kind == "receivables"


def balance_facts(data):
    view = to_dict(analyze_balance_sheet(data))
    return {d["as_at"]: (d["balance_check"], {k: m["value"] for k, m in d["metrics"].items()}) for d in view["dates"]}


def test_balance_sheet_facts_are_identical_across_csv_xlsx_and_pdf():
    csv_facts = balance_facts(as_csv(BALANCE_ROWS))
    assert csv_facts == balance_facts(as_xlsx(BALANCE_ROWS)) == balance_facts(as_pdf(BALANCE_ROWS))
    # and they are the hand-checked figures
    assert csv_facts["2026-09-30"][0] == "balanced" and csv_facts["2026-09-30"][1]["total_assets"] == "165000.00"
    assert csv_facts["2026-09-30"][1]["working_capital"] == "80000.00"     # 105,000 - 25,000


def cash_facts(data):
    return [(m["period"], m["opening"], m["operating"], m["investing"], m["financing"], m["closing"], m["status"])
            for m in analyze_cashflow(read_cashflow(data))["months"]]


def test_cash_flow_facts_are_identical_across_csv_xlsx_and_pdf():
    facts = cash_facts(as_csv(CASHFLOW_ROWS))
    assert facts == cash_facts(as_xlsx(CASHFLOW_ROWS)) == cash_facts(as_pdf(CASHFLOW_ROWS))
    assert facts[-1] == ("2025", "75000.00", "110000.00", "-40000.00", "-20000.00", "125000.00", "balanced")


def aging_facts(data):
    a = analyze_aging(read_aging(data))
    return a["outstanding"], a["overdue"]["amount"], a["over_90"], a["by_bucket"], a["total_row"]["status"]


def test_aging_facts_are_identical_across_csv_xlsx_and_pdf():
    facts = aging_facts(as_csv(AR_ROWS))
    assert facts == aging_facts(as_xlsx(AR_ROWS)) == aging_facts(as_pdf(AR_ROWS, columns=AR_COLUMNS))
    assert facts[:3] == ("3150.00", "1550.00", "1000.00")


def test_a_profit_and_loss_asks_the_same_questions_whatever_the_container():
    def questions(data):
        return sorted(q.id for q in import_statement(data, ImportOptions(currency="USD", unit_scale=1)).clarifications)
    assert questions(as_csv(PL_ROWS)) == questions(as_xlsx(PL_ROWS)) == questions(as_pdf(PL_ROWS))

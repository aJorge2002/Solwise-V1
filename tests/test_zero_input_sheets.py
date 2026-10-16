"""Zero-input Task 2: a workbook is read from its best data sheet, not its first."""
from datetime import date
from pathlib import Path

from xlsx_support import make_xlsx

from gambit.spreadsheet import xlsx
from gambit.web.financials import read_spreadsheet
from gambit.web.sheet_pick import SheetScore, pick_sheets, score_sheet

TODAY = date(2026, 10, 15)
DASH = [["NORTHSTAR | SALES HEALTH"], [], ["NET SALES", "", "ORDERS"], ["$81,557.95", "", "1,513"]]
MONTHLY = [["SALES | MONTHLY"], [], ["Month", "Orders", "Units", "Net Sales ($)"], ["2026-01", 130, 158, 7094.05],
           ["2026-02", 150, 172, 7983.7]]
DATA = [["Order Date", "Order ID", "Customer ID", "Product", "Units", "Unit Price ($)", "Net Sales ($)"]] + [
    [f"2026-01-{d:02d}", f"NG-{d}", f"C{d}", "Tote", 1, 33, 33] for d in range(1, 21)]
PL = [["Profit and Loss"], ["", "Total"], ["Sales", "1000"], ["Rent", "200"], ["Net profit", "800"]]
REAL = Path(__file__).parent / "fixtures" / "zero_input" / "sales_test_report_2026.xlsx"


def test_the_data_sheet_beats_a_dashboard_and_a_summary_that_come_first():
    raw = make_xlsx({"Dashboard": DASH, "Monthly Trends": MONTHLY, "Sales Data": DATA, "Read Me": [["Notes"], ["x", "y"]]})
    _data, _wb, sheets, index, refusal, _extra = read_spreadsheet("book.xlsx", raw)
    assert refusal is None and sheets[index][0] == "Sales Data"


def test_the_owners_real_workbook_reads_from_sales_data():
    _data, _wb, sheets, index, refusal, _extra = read_spreadsheet("x.xlsx", REAL.read_bytes())
    assert refusal is None and sheets[index][0] == "Sales Data"


def test_a_ready_sheet_outranks_a_longer_sheet_that_needs_answers():
    ready = score_sheet(xlsx.sheet_to_csv(make_xlsx({"D": DATA}), 0), TODAY)
    monthly = score_sheet(xlsx.sheet_to_csv(make_xlsx({"M": MONTHLY * 10}), 0), TODAY)
    assert ready.key > monthly.key


def test_a_workbook_with_only_a_dashboard_scores_nothing():
    score = score_sheet(xlsx.sheet_to_csv(make_xlsx({"Dashboard": DASH}), 0), TODAY)
    assert score.kind is None and score.rows == 0


def test_a_second_sheet_of_another_kind_is_listed():
    best, extra = pick_sheets([(0, score_sheet(xlsx.sheet_to_csv(make_xlsx({"S": DATA}), 0), TODAY)),
                               (1, score_sheet(xlsx.sheet_to_csv(make_xlsx({"P": PL}), 0), TODAY))])
    assert best == 0 and extra == (1,)


def test_a_summary_of_the_same_kind_is_not_read_twice():
    best, extra = pick_sheets([(0, score_sheet(xlsx.sheet_to_csv(make_xlsx({"M": MONTHLY}), 0), TODAY)),
                               (1, score_sheet(xlsx.sheet_to_csv(make_xlsx({"S": DATA}), 0), TODAY))])
    assert best == 1 and extra == ()


PIVOT = [["pivot broke after upgrade - ignore"], [], ["Region", "Sum of Line Total"], ["North", 182340], ["South", 201220],
         ["Scotland", 88410]]


def test_a_junk_pivot_sheet_is_not_offered_as_a_second_file():
    # 2026-10-16: the owner's order workbook has a stale pivot beside the orders; it read as a "profit and loss" that
    # needed answers and turned one upload into a two-file batch.
    best, extra = pick_sheets([(0, score_sheet(xlsx.sheet_to_csv(make_xlsx({"S": DATA}), 0), TODAY)),
                               (1, score_sheet(xlsx.sheet_to_csv(make_xlsx({"Pivot (old)": PIVOT}), 0), TODAY))])
    assert best == 0 and extra == ()


def test_an_extra_sheet_is_offered_only_when_it_reads_with_no_question():
    unready = SheetScore("pl", False, 4)
    best, extra = pick_sheets([(0, SheetScore("sales", True, 20)), (1, unready)])
    assert best == 0 and extra == ()

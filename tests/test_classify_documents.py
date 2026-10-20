"""One content-based classifier for every path (2026-10-19): intake, sheet switching, workbook sheet scoring and PDF sections.

Fixtures are the repository's synthetic files plus small tables written here; expected kinds and figures are written by hand."""
from datetime import date
from decimal import Decimal
from pathlib import Path

from stock_support import STOCK_CSV
from test_aging import AP_SUMMARY, AR_DETAIL, AR_SUMMARY
from test_cashflow_statements import IFRS, INDIRECT
from xlsx_support import make_xlsx

from gambit.balance.api import analyze_balance_sheet, to_dict
from gambit.classify import classify_table, filename_hint
from gambit.crm_import.cashflow import analyze_cashflow, read_cashflow
from gambit.spreadsheet import xlsx
from gambit.web import sheet_pick

FIX = Path(__file__).parent / "fixtures"
HARBOR_PINE = FIX / "pl_workbooks" / "HarborPine_Financial_Statements.xlsx"
BANK = b"Date,Description,Money In,Money Out,Balance\n2026-09-01,Card sales,500,,1500\n2026-09-02,Rent,,1000,500\n2026-09-03,Card sales,700,,1200\n2026-09-04,Supplies,,100,1100\n"


def kind(data, **kw):
    return classify_table(data, **kw).kind


def test_each_document_type_is_recognised_from_its_content():
    assert kind((FIX / "harbor" / "Solwise_01_Clean_Profit_and_Loss.csv").read_bytes()) == "pl"
    assert kind((FIX / "harbor" / "Solwise_02_Messy_Balance_Sheet.csv").read_bytes()) == "balance"
    assert kind((FIX / "harbor" / "Solwise_03_Cash_Flow_With_Errors.csv").read_bytes()) == "cashflow"
    for name in ("01_Xero_style_easy.csv", "02_QuickBooks_style_medium.csv", "03_Sage_Excel_style_hard.csv"):
        assert kind((FIX / "balance_sheet" / name).read_bytes()) == "balance", name
    assert kind(INDIRECT) == "cashflow" and kind(IFRS) == "cashflow"
    assert kind(AR_SUMMARY) == "receivables" and kind(AR_DETAIL) == "receivables" and kind(AP_SUMMARY) == "payables"
    assert kind(STOCK_CSV) == "stock"
    assert kind((Path(__file__).parent.parent / "samples" / "cafe_sales_6_months_synthetic.csv").read_bytes()) == "sales"


def test_a_bank_statement_is_refused_for_the_profit_and_loss_path_not_read_as_one():
    found = classify_table(BANK)
    assert found.kind is None and found.refusal == "transaction_list"


def test_the_file_name_only_breaks_a_tie_when_its_reader_reads_the_table_cleanly():
    # A cash subtotal is content evidence on its own.
    assert kind(b"Line,2025\nReceipts from customers,500\nPayments to suppliers,-420\nNet cash from operating activities,80\n") == "cashflow"
    # No title, no opening or closing cash, no subtotal: the content alone ends at the lenient P&L reader ...
    bare = b"Line,2025\nReceipts from customers,500\nPayments to suppliers,-420\nNet change in cash,80\n"
    assert kind(bare) == "pl"
    # ... and a file name saying cash flow picks the cash flow reader only because that reader reads it cleanly (80 = 500 - 420)
    assert kind(bare, filename="cash flow 2025.csv") == "cashflow"
    assert kind(b"Line,2025\nReceipts from customers,500\nPayments to suppliers,-420\nNet change in cash,99\n", filename="cash flow.csv") == "pl"
    # the name never overrides what the content says
    assert kind(AR_SUMMARY, filename="cash flow.csv") == "receivables"
    assert kind((FIX / "harbor" / "Solwise_01_Clean_Profit_and_Loss.csv").read_bytes(), filename="balance sheet.csv") == "pl"
    assert filename_hint("Aged Debtors.xlsx") == "receivables" and filename_hint("P&L FY25.xlsx") == "pl" and filename_hint("data.csv") is None


def test_a_workbook_with_a_pl_a_balance_sheet_and_a_cash_flow_offers_all_three():
    raw = HARBOR_PINE.read_bytes()
    names = [n for n, _hidden in xlsx.sheet_names(raw)]
    scored = [(i, sheet_pick.score_sheet(xlsx.sheet_to_csv(raw, i), date(2026, 10, 19))) for i in range(len(names))]
    kinds = {names[i]: s.kind for i, s in scored}
    assert kinds == {"P&L": "pl", "Balance Sheet": "balance", "Cash Flow": "cashflow", "Business Profile": None}
    best, extra = sheet_pick.pick_sheets(scored)
    assert sorted([best, *extra]) == [0, 1, 2]     # every statement sheet, the profile sheet left out


def test_the_harbor_pine_balance_sheet_reads_with_no_question_and_balances_at_every_month_end():
    raw = HARBOR_PINE.read_bytes()
    view = to_dict(analyze_balance_sheet(xlsx.sheet_to_csv(raw, 1)))
    assert view["status"] == "ready" and not view["questions"]
    dates = {d["as_at"]: d for d in view["dates"]}
    assert len(dates) == 13 and all(d["balance_check"] == "balanced" for d in dates.values())
    # hand: 30 Sep 2025 assets 190,000 + 6,500 + 53,520 + 3,200 + 26,500 = 279,720; liabilities 16,000 + 1,800 + 6,000 + 45,000 = 68,800
    opening = dates["2025-09-30"]
    assert opening["metrics"]["total_assets"]["value"] == "279720.00"
    assert opening["metrics"]["total_liabilities"]["value"] == "68800.00"
    # liabilities are never split into current and non-current in this file, so liquidity is withheld rather than guessed
    assert opening["metrics"]["current_ratio"]["status"] == "missing"
    assert opening["metrics"]["cash_position"]["value"] == "190000.00"
    assert any("end of that month" in i["message"] for i in view["issues"])


def test_the_harbor_pine_cash_flow_reconciles_every_month_with_its_subtotals_checked_not_added():
    raw = HARBOR_PINE.read_bytes()
    analysis = analyze_cashflow(read_cashflow(xlsx.sheet_to_csv(raw, 2)))
    months = {m["period"]: m for m in analysis["months"]}
    assert len(months) == 12 and all(m["status"] == "balanced" for m in months.values())
    jan = months["2026-01"]
    # hand: 173,150.05 - 20,905.67 - 2,250.00 - 650.00 = 149,344.38 (the stated ending cash)
    assert Decimal(jan["opening"]) == Decimal("173150.05") and Decimal(jan["operating"]) == Decimal("-20905.67")
    assert Decimal(jan["investing"]) == Decimal("-2250.00") and Decimal(jan["financing"]) == Decimal("-650.00")
    assert Decimal(jan["closing"]) == Decimal("149344.38")
    assert all(s["status"] == "agrees" for s in jan["subtotals"])


def test_a_hand_built_mixed_workbook_routes_each_sheet_by_its_content_not_its_position():
    rows = lambda data: [line.split(",") for line in data.decode().strip().splitlines()]
    book = make_xlsx({"Notes": [["Read me first"], ["This workbook has three reports"]],
                      "Aging": [[c.strip('"') for c in r] for r in rows(AP_SUMMARY)],
                      "CF": rows(INDIRECT)})
    names = [n for n, _ in xlsx.sheet_names(book)]
    scored = [(i, sheet_pick.score_sheet(xlsx.sheet_to_csv(book, i), date(2026, 10, 19))) for i in range(len(names))]
    assert {names[i]: s.kind for i, s in scored} == {"Notes": None, "Aging": "payables", "CF": "cashflow"}
    best, extra = sheet_pick.pick_sheets(scored)
    assert sorted([best, *extra]) == [1, 2]

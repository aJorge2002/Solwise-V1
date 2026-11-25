"""Receivables and payables aging reports (2026-10-19). Every expected figure was worked out by hand from the fixture text.

Rules under test: an aging report is never read as sales; subtotal and total rows are checked, never added; a balance is only called
past due with evidence (a due date and the report date, a days-past-due column, or a report that ages by due date with a Current
bucket); credits are shown apart; a repeated invoice is counted once; nothing is guessed."""
from decimal import Decimal

from gambit.crm_import.aging import AgingOptions, aging_kind, analyze_aging, read_aging
from gambit.crm_import.detect import crm_kind

AR_SUMMARY = b"""Harbor Goods Ltd
A/R Aging Summary
As of September 30, 2026
,Current,1 - 30,31 - 60,61 - 90,91 and over,Total
Acme Corp,"1,200.00",300.00,,,,"1,500.00"
Beta LLC,,,250.00,,,250.00
Gamma Inc,400.00,,,,"1,000.00","1,400.00"
Delta Co,(50.00),,,,,(50.00)
TOTAL,"1,550.00",300.00,250.00,0.00,"1,000.00","3,100.00"
"""

AR_DETAIL = b"""A/R Aging Detail
As of September 30, 2026
Date,Transaction Type,Num,Customer,Due Date,Past Due,Amount,Open Balance
Current,,,,,,,
2026-09-10,Invoice,1005,Beta LLC,2026-10-10,0,300.00,300.00
Total for Current,,,,,,300.00,300.00
1 - 30 days past due,,,,,,,
2026-08-01,Invoice,1003,Gamma Inc,2026-08-31,30,900.00,400.00
Total for 1 - 30 days past due,,,,,,900.00,400.00
31 - 60 days past due,,,,,,,
2026-07-15,Invoice,1001,Acme Corp,2026-08-14,47,500.00,500.00
Total for 31 - 60 days past due,,,,,,500.00,500.00
TOTAL,,,,,,"1,700.00","1,200.00"
"""

AP_SUMMARY = b"""Aged Payables Summary
As at 30/09/2026
Vendor,Current,1-30,31-60,61-90,90+,Total
Paper Co,800,200,0,0,0,1000
Acme Supplies,0,0,0,0,600,600
Total,800,200,0,0,600,1600
"""


def analysed(data, options=AgingOptions()):
    result = read_aging(data, options)
    assert result.status == "ready", result.reject
    return result, analyze_aging(result)


def test_aging_reports_are_recognised_from_their_content_and_never_as_sales():
    assert aging_kind(AR_SUMMARY) == "receivables"
    assert aging_kind(AR_DETAIL) == "receivables"
    assert aging_kind(AP_SUMMARY) == "payables"
    assert crm_kind(AR_DETAIL) == "receivables" and crm_kind(AP_SUMMARY) == "payables"


def test_summary_totals_come_from_customer_rows_and_the_total_row_is_checked_not_added():
    result, a = analysed(AR_SUMMARY)
    # hand: 1,500 + 250 + 1,400 = 3,150 owed; Delta's (50) is a credit
    assert a["outstanding"] == "3150.00"
    assert a["credits"] == "-50.00"
    assert a["net_balance"] == "3100.00"
    total_check = a["total_row"]
    assert total_check["status"] == "agrees"
    assert a["as_of"] == "2026-09-30"
    assert not [f for f in a["flags"] if f["code"] in ("row_total_mismatch", "total_row_mismatch")]


def test_past_due_is_only_claimed_from_a_report_that_ages_by_due_date():
    _, a = analysed(AR_SUMMARY)
    # A Current bucket says the report ages by due date: past due = 300 + 250 + 1,000 = 1,550
    assert a["overdue"]["basis"] == "report_buckets"
    assert a["overdue"]["amount"] == "1550.00"
    assert a["over_90"] == "1000.00"


def test_buckets_without_a_current_column_are_not_called_past_due():
    data = AR_SUMMARY.replace(b",Current,1 - 30,31 - 60,61 - 90,91 and over,Total", b",0 - 30,31 - 60,61 - 90,91 - 120,121 and over,Total")
    _, a = analysed(data)
    assert a["overdue"]["basis"] is None and a["overdue"]["amount"] is None
    assert any("does not say" in f["finding"] for f in a["findings"])


def test_concentration_names_the_largest_balance_and_its_share():
    _, a = analysed(AR_SUMMARY)
    top = a["concentration"][0]
    # Acme 1,500 of 3,150 owed = 47.6%
    assert top["party"] == "Acme Corp" and top["amount"] == "1500.00"
    assert Decimal(top["share"]).quantize(Decimal("0.001")) == Decimal("0.476")


def test_detail_report_subtotals_are_checked_and_never_added_and_days_come_from_due_dates():
    result, a = analysed(AR_DETAIL)
    assert len(result.items) == 3
    # open balances 300 + 400 + 500 = 1,200
    assert a["outstanding"] == "1200.00"
    assert all(s["status"] == "agrees" for s in a["subtotals"]) and len(a["subtotals"]) == 3
    assert a["total_row"]["status"] == "agrees"
    # due-date evidence with the report date: Gamma 30 days, Acme 47 days, Beta not due
    assert a["overdue"]["basis"] == "due_dates"
    assert a["overdue"]["amount"] == "900.00"
    days = {i["party"]: i["days_past_due"] for i in a["largest_overdue"]}
    assert days == {"Acme Corp": 47, "Gamma Inc": 30}


def test_a_detail_total_that_disagrees_is_flagged():
    data = AR_DETAIL.replace(b'TOTAL,,,,,,"1,700.00","1,200.00"', b'TOTAL,,,,,,"1,700.00","1,250.00"')
    _, a = analysed(data)
    assert a["total_row"]["status"] == "differs"
    flag = [f for f in a["flags"] if f["code"] == "total_row_mismatch"]
    assert flag and "1,250" in flag[0]["text"] and "1,200" in flag[0]["text"]


def test_due_dates_without_a_report_date_do_not_make_anything_past_due():
    data = b"""Open invoices
Customer,Invoice,Invoice Date,Due Date,Open Balance
Acme Corp,1001,2026-07-15,2026-08-14,500.00
Gamma Inc,1003,2026-08-01,2026-08-31,400.00
"""
    assert aging_kind(data, filename="receivables.csv") == "receivables"
    _, a = analysed(data, AgingOptions(direction="receivables"))
    assert a["as_of"] is None
    assert a["outstanding"] == "900.00"
    assert a["overdue"]["amount"] is None
    assert any("report date" in f["finding"] for f in a["findings"])


def test_payables_report_due_amounts_as_owed_by_the_business():
    _, a = analysed(AP_SUMMARY)
    assert a["direction"] == "payables"
    assert a["outstanding"] == "1600.00"
    assert a["overdue"]["amount"] == "800.00"   # 200 + 600, by the report's own buckets
    assert a["as_of"] == "2026-09-30"
    assert any("you owe" in f["finding"].lower() for f in a["findings"])


def test_a_row_whose_buckets_do_not_add_up_to_its_total_is_flagged_and_left_out():
    data = AP_SUMMARY.replace(b"Paper Co,800,200,0,0,0,1000", b"Paper Co,800,200,0,0,0,1100")
    _, a = analysed(data)
    flags = [f for f in a["flags"] if f["code"] == "row_total_mismatch"]
    assert flags and flags[0]["rows"] == [4]
    assert a["outstanding"] == "600.00"   # only Acme Supplies can be trusted
    assert a["total_row"]["status"] == "unverifiable"


def test_an_identical_repeated_invoice_is_counted_once_and_a_conflicting_one_is_left_out():
    dup = AR_DETAIL.replace(b"Total for Current,,,,,,300.00,300.00", b"2026-09-10,Invoice,1005,Beta LLC,2026-10-10,0,300.00,300.00\nTotal for Current,,,,,,300.00,300.00")
    _, a = analysed(dup)
    assert a["outstanding"] == "1200.00"
    assert [f for f in a["flags"] if f["code"] == "duplicate_item"]
    clash = AR_DETAIL.replace(b"Total for Current,,,,,,300.00,300.00", b"2026-09-10,Invoice,1005,Beta LLC,2026-10-10,0,300.00,350.00\nTotal for Current,,,,,,300.00,300.00")
    _, b = analysed(clash)
    assert b["outstanding"] == "900.00"   # invoice 1005 is unknown: 400 + 500
    assert [f for f in b["flags"] if f["code"] == "conflicting_item"]


def test_an_aging_table_that_does_not_say_whose_money_it_is_asks():
    data = b"""Aging
Name,Current,1-30,31-60,Total
North,100,50,0,150
South,0,0,75,75
"""
    assert aging_kind(data) == "aging"
    result = read_aging(data)
    assert result.status == "needs_direction"
    chosen = read_aging(data, AgingOptions(direction="receivables"))
    assert chosen.status == "ready"
    assert analyze_aging(chosen)["outstanding"] == "225.00"


def test_the_filename_is_supporting_evidence_only():
    data = b"""Aging
Name,Current,1-30,31-60,Total
North,100,50,0,150
"""
    assert aging_kind(data, filename="Aged Debtors Sept.csv") == "receivables"
    assert aging_kind(data, filename="AP aging.xlsx") == "payables"
    # a filename never turns a non-aging table into one
    assert aging_kind(b"Date,Product,Amount\n2026-01-01,Tea,4\n", filename="AR aging.csv") is None


def test_an_amount_paid_and_open_balance_that_disagree_are_flagged():
    data = b"""Aged Receivables Detail
As at 2026-09-30
Customer,Invoice,Invoice Date,Due Date,Amount,Paid,Balance
Acme,INV-1,2026-08-01,2026-08-31,1000,400,600
Beta,INV-2,2026-09-01,2026-10-01,500,0,450
"""
    _, a = analysed(data)
    assert [f for f in a["flags"] if f["code"] == "balance_mismatch" and f["rows"] == [5]]
    # INV-2 cannot be trusted; INV-1: 600 owed, 30 days past due
    assert a["outstanding"] == "600.00"
    assert a["overdue"]["amount"] == "600.00"

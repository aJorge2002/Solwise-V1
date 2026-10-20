"""Standard cash flow statements (2026-10-19 hardening): sections, subtotals, yearly columns, net change and FX.

Every expected figure below was written by hand from the fixture text, not computed by the code under test."""
from decimal import Decimal

from gambit.crm_import.cashflow import analyze_cashflow, cashflow_kind, read_cashflow
from gambit.crm_import.detect import crm_kind

# A US GAAP style indirect statement: blank first heading cell, newest year first, parentheses for outflows,
# section headings with no figures, a subtotal per section, net change, opening and closing cash.
INDIRECT = b"""Statement of Cash Flows
For the years ended 31 December
,2025,2024
Cash flows from operating activities,,
Net income,100000,80000
Depreciation,20000,18000
Increase in accounts receivable,(10000),(5000)
Net cash provided by operating activities,110000,93000
Cash flows from investing activities,,
Purchase of equipment,(40000),(30000)
Net cash used in investing activities,(40000),(30000)
Cash flows from financing activities,,
Repayment of loan,(20000),(10000)
Net cash used in financing activities,(20000),(10000)
Net increase in cash,50000,53000
Cash at beginning of year,75000,22000
Cash at end of year,125000,75000
"""

# A monthly statement with NO section headings: the subtotal closes the lines above it. Before the fix the subtotal was added
# on top of its own lines (operating 500 + "other" 500) and both months were reported as 500 apart.
MONTHLY_SUBTOTAL = b"""Cash Flow
Line,2026-01,2026-02
Opening cash,1000,1500
Cash from customers,2000,2000
Payments to suppliers,-1500,-1500
Net cash from operating activities,500,500
Closing cash,1500,2000
"""

# IFRS style: "Cash generated from operations" is a subtotal inside operating, followed by interest and tax paid and the
# section's own subtotal; an exchange-rate line sits between financing and the net change.
IFRS = b"""Consolidated statement of cash flows
Line,FY2025
Operating activities,
Receipts from customers,500000
Payments to suppliers and employees,(420000)
Cash generated from operations,80000
Interest paid,(5000)
Income taxes paid,(15000)
Net cash from operating activities,60000
Investing activities,
Purchase of property and equipment,(25000)
Net cash used in investing activities,(25000)
Financing activities,
Dividends paid,(10000)
Net cash used in financing activities,(10000)
Effect of exchange rate changes on cash,(1000)
Net increase in cash and cash equivalents,24000
Cash and cash equivalents at beginning of year,30000
Cash and cash equivalents at end of year,54000
"""


def by_period(data):
    analysis = analyze_cashflow(read_cashflow(data))
    return {m["period"]: m for m in analysis["months"]}, analysis


def test_a_standard_yearly_statement_is_recognised_as_a_cash_flow_not_a_profit_and_loss():
    assert cashflow_kind(INDIRECT) == "cashflow"
    assert crm_kind(INDIRECT) == "cashflow"
    assert read_cashflow(INDIRECT).status == "ready"


def test_subtotals_are_checked_against_their_lines_and_never_added_on_top():
    by, analysis = by_period(INDIRECT)
    y25, y24 = by["2025"], by["2024"]
    # hand-written: 100,000 + 20,000 - 10,000 = 110,000 operating; -40,000 investing; -20,000 financing
    assert Decimal(y25["operating"]) == Decimal("110000")
    assert Decimal(y25["investing"]) == Decimal("-40000")
    assert Decimal(y25["financing"]) == Decimal("-20000")
    assert y25["other"] is None
    # 75,000 + 110,000 - 40,000 - 20,000 = 125,000 stated closing
    assert y25["status"] == "balanced" and Decimal(y25["difference"]) == 0
    # 2024: 22,000 + 93,000 - 30,000 - 10,000 = 75,000
    assert Decimal(y24["operating"]) == Decimal("93000") and y24["status"] == "balanced"
    assert not [f for f in analysis["flags"] if f["code"] in ("does_not_add_up", "subtotal_mismatch", "net_mismatch")]


def test_a_subtotal_with_no_section_headings_closes_the_lines_above_it():
    by, analysis = by_period(MONTHLY_SUBTOTAL)
    jan = by["2026-01"]
    assert Decimal(jan["operating"]) == Decimal("500") and jan["other"] is None
    assert jan["status"] == "balanced" and by["2026-02"]["status"] == "balanced"
    assert not [f for f in analysis["flags"] if f["code"] == "does_not_add_up"]


def test_yearly_columns_are_ordered_oldest_first_and_chained():
    by, analysis = by_period(INDIRECT)
    assert [m["period"] for m in analysis["months"]] == ["2024", "2025"]
    assert analysis["opening_cash"] == "22000.00" and analysis["closing_cash"] == "125000.00"
    assert not [f for f in analysis["flags"] if f["code"] == "chain_break"]


def test_a_stated_net_change_is_reconciled_with_the_sections_and_with_opening_and_closing():
    by, _ = by_period(INDIRECT)
    assert by["2025"]["net_stated"] == "50000.00" and by["2025"]["net_check"] == "agrees"


def test_a_subtotal_that_disagrees_with_its_lines_is_flagged_and_the_section_is_not_trusted():
    broken = INDIRECT.replace(b"Net cash provided by operating activities,110000", b"Net cash provided by operating activities,111000")
    by, analysis = by_period(broken)
    flags = [f for f in analysis["flags"] if f["code"] == "subtotal_mismatch"]
    assert flags and flags[0]["period"] == "2025"
    assert "111,000" in flags[0]["text"] and "110,000" in flags[0]["text"]
    assert by["2025"]["status"] == "difference"


def test_ifrs_nested_subtotals_and_an_exchange_rate_line_reconcile():
    by, analysis = by_period(IFRS)
    fy = by["FY2025"]
    # 500,000 - 420,000 - 5,000 - 15,000 = 60,000; FX -1,000 is its own movement
    assert Decimal(fy["operating"]) == Decimal("60000")
    assert Decimal(fy["fx"]) == Decimal("-1000")
    # 30,000 + 60,000 - 25,000 - 10,000 - 1,000 = 54,000
    assert fy["status"] == "balanced"
    assert fy["net_check"] == "agrees"
    assert not [f for f in analysis["flags"] if f["code"] in ("subtotal_mismatch", "does_not_add_up", "net_mismatch")]


def test_a_statement_with_no_opening_or_closing_cash_still_checks_its_subtotals_and_net_change_but_says_the_cash_was_not_checked():
    no_cash = b"\n".join(line for line in INDIRECT.split(b"\n") if not line.startswith(b"Cash at "))
    assert cashflow_kind(no_cash) == "cashflow"
    by, analysis = by_period(no_cash)
    assert by["2025"]["status"] == "partial_check" and by["2025"]["net_check"] == "agrees"
    assert any("not in the file" in f["finding"] or "not in your file" in f["finding"] for f in analysis["findings"])


def test_budget_and_ytd_columns_are_not_read_as_periods():
    data = b"""Cash Flow
Line,2026-01,2026-02,Budget 2026-02,YTD
Opening cash,1000,1500,1500,1000
Cash from customers,500,500,900,1000
Closing cash,1500,2000,2400,2000
"""
    by, analysis = by_period(data)
    assert sorted(by) == ["2026-01", "2026-02"]
    assert by["2026-02"]["status"] == "balanced"
    assert any("Budget 2026-02" in n for n in analysis["notes"]) and any("YTD" in n for n in analysis["notes"])


def test_a_blank_detail_line_makes_the_section_unknown_even_when_the_subtotal_is_printed():
    data = INDIRECT.replace(b"Depreciation,20000,18000", b"Depreciation,,18000")
    by, analysis = by_period(data)
    assert by["2025"]["operating"] is None and by["2025"]["status"] == "incomplete"
    assert [f for f in analysis["flags"] if f["code"] == "amount_unknown" and f["period"] == "2025"]

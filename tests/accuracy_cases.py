"""Accuracy benchmark cases (milestone 2026-10-13, BUSINESS-THREAD S019).

Each case is a synthetic export written for this benchmark, the owner's answers to any question Solwise asks, the outcome
Solwise must reach, and an answer key worked out by hand. NOTHING in this file imports Solwise: the keys are plain decimal
arithmetic written out below (``total``, ``ratio``), so a wrong production formula cannot make its own key agree with it.

Outcomes: "saved" (a report is saved and every keyed figure matches), "asks" (Solwise must ask before any figure exists),
"blocked" (the check page refuses to save, with a reason), "refused" (the upload itself is refused). A key value of None
means the figure must NOT exist (unknown stays unknown). "held_out" cases use layouts and conventions the normal cases do not
(parentheses and dashes, a refund written as a positive amount); no fix in this milestone may be tuned on them. Rounding policy: money is exact to the cent; a ratio is compared at 4 decimal places of the fraction (the
2-decimal percentage the owner sees), half-even.

Fictional businesses and numbers only."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Decimal


def total(*amounts: str) -> str:
    return str(sum((Decimal(a) for a in amounts), Decimal("0")))


def diff(a: str, *minus: str) -> str:
    return str(Decimal(a) - sum((Decimal(m) for m in minus), Decimal("0")))


def ratio(numerator: str, denominator: str) -> str:
    """A fraction rounded half-even to 4 places (the owner sees it as a percentage with 2 decimals)."""
    return str((Decimal(numerator) / Decimal(denominator)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN))


@dataclass(frozen=True)
class Case:
    id: str
    kind: str              # pl | sales | balance | cashflow | pipeline | targets
    purpose: str           # normal | ambiguous | planted | held_out
    name: str              # file name as uploaded
    data: bytes
    expect: str            # saved | asks | blocked | refused
    key: dict = field(default_factory=dict)
    answers: dict = field(default_factory=dict)   # question id -> option value, as an owner would choose
    units: str = "1"
    must_ask: tuple[str, ...] = ()                  # words of the question Solwise must ask (expect="asks")
    columns: tuple[str, ...] = ()                   # a sales file's column matching, as the owner chose it (one per column)
    note: str = ""


def csv(*lines: str) -> bytes:
    return ("\n".join(lines) + "\n").encode("utf-8")


LONG = "period_start,period_end,account,category,subcategory,amount,currency,unit_scale,line_role,accounting_basis"


def long_rows(start: str, end: str, rows: list[tuple[str, str, str]], currency: str = "USD") -> list[str]:
    return [f"{start},{end},{a},{c},{a},\"{v}\",{currency},1,detail,accrual" for a, c, v in rows]


# ---------------------------------------------------------------- profit and loss

_N1_2024 = [("Sales", "Revenue", "230,000.00"), ("Refunds", "Refunds and returns", "(6,000.00)"),
            ("Bank interest", "Other income", "900.00"), ("Materials", "Cost of goods sold", "92,000.00"),
            ("Freight in", "Cost of goods sold", "3,900.00"), ("Payroll", "Operating expenses", "58,000.00"),
            ("Rent", "Operating expenses", "18,000.00"), ("Software", "Operating expenses", "2,400.00"),
            ("Loan interest", "Other expenses", "1,300.00"), ("Income tax", "Tax", "10,500.00")]
_N1_2025 = [("Sales", "Revenue", "250,000.00"), ("Refunds", "Refunds and returns", "(7,500.00)"),
            ("Bank interest", "Other income", "1,200.00"), ("Materials", "Cost of goods sold", "98,000.00"),
            ("Freight in", "Cost of goods sold", "4,250.50"), ("Payroll", "Operating expenses", "61,000.00"),
            ("Rent", "Operating expenses", "18,000.00"), ("Software", "Operating expenses", "2,499.99"),
            ("Loan interest", "Other expenses", "1,100.00"), ("Income tax", "Tax", "12,000.00")]
PL_N1 = csv(LONG, *long_rows("2024-01-01", "2024-12-31", _N1_2024), *long_rows("2025-01-01", "2025-12-31", _N1_2025))

# Hand key, 2025: net revenue 250,000.00 - 7,500.00; COGS 98,000.00 + 4,250.50; opex 61,000.00 + 18,000.00 + 2,499.99.
_NR25 = diff("250000.00", "7500.00")                       # 242500.00
_COGS25 = total("98000.00", "4250.50")                      # 102250.50
_GP25 = diff(_NR25, _COGS25)                                # 140249.50
_OPEX25 = total("61000.00", "18000.00", "2499.99")          # 81499.99
_OP25 = diff(_GP25, _OPEX25)                                # 58749.51
_NP25 = diff(total(_OP25, "1200.00"), "1100.00", "12000.00")  # 46849.51
_NR24 = diff("230000.00", "6000.00")                        # 224000.00
_GP24 = diff(_NR24, total("92000.00", "3900.00"))           # 128100.00
_OP24 = diff(_GP24, total("58000.00", "18000.00", "2400.00"))  # 49700.00
_NP24 = diff(total(_OP24, "900.00"), "1300.00", "10500.00")  # 38800.00
PL_N1_KEY = {
    ("net_revenue", "2025"): _NR25, ("cost_of_goods_sold", "2025"): _COGS25, ("gross_profit", "2025"): _GP25,
    ("operating_expenses", "2025"): _OPEX25, ("operating_profit", "2025"): _OP25, ("net_profit", "2025"): _NP25,
    ("total_expenses", "2025"): total(_COGS25, _OPEX25, "1100.00"), ("tax_expense", "2025"): "12000.00",
    ("gross_margin", "2025"): ratio(_GP25, _NR25), ("operating_margin", "2025"): ratio(_OP25, _NR25),
    ("net_margin", "2025"): ratio(_NP25, _NR25),
    ("net_revenue", "2024"): _NR24, ("gross_profit", "2024"): _GP24, ("operating_profit", "2024"): _OP24,
    ("net_profit", "2024"): _NP24, ("gross_margin", "2024"): ratio(_GP24, _NR24), ("net_margin", "2024"): ratio(_NP24, _NR24),
    ("revenue_absolute_change", "2024>2025"): diff(_NR25, _NR24),
    ("revenue_percentage_change", "2024>2025"): ratio(diff(_NR25, _NR24), _NR24),
    ("expense_category_total", "2025", "opex:payroll"): "61000.00",
    ("expense_category_total", "2025", "opex:software"): "2499.99",
    ("expense_category_total", "2025", "cogs:freight-in"): "4250.50",
}

# A QuickBooks-style monthly export: periods in columns, a Total column and subtotal rows that must never be added again.
PL_WIDE = csv(
    "Fictional Tidewater Florist (synthetic)", "Profit and Loss", "January - March 2026", "",
    ",Jan 2026,Feb 2026,Mar 2026,Total",
    "Income",
    'Flower sales,"$12,400.00","$15,900.00","$11,250.00","$39,550.00"',
    'Workshops,"$1,800.00","$2,100.00","$0.00","$3,900.00"',
    'Total Income,"$14,200.00","$18,000.00","$11,250.00","$43,450.00"',
    "Cost of Goods Sold",
    'Stems and plants,"$4,960.00","$6,360.00","$4,500.00","$15,820.00"',
    'Total Cost of Goods Sold,"$4,960.00","$6,360.00","$4,500.00","$15,820.00"',
    'Gross Profit,"$9,240.00","$11,640.00","$6,750.00","$27,630.00"',
    "Expenses",
    'Rent,"$2,000.00","$2,000.00","$2,000.00","$6,000.00"',
    'Wages,"$3,100.00","$3,400.00","$3,050.00","$9,550.00"',
    'Card fees,"$372.00","$477.00","$337.50","$1,186.50"',
    'Total Expenses,"$5,472.00","$5,877.00","$5,387.50","$16,736.50"',
    'Net Operating Income,"$3,768.00","$5,763.00","$1,362.50","$10,893.50"',
    'Net Income,"$3,768.00","$5,763.00","$1,362.50","$10,893.50"',
)
# Hand key, each month: income = flowers + workshops; COGS = stems; expenses = rent + wages + card fees.
PL_WIDE_KEY = {
    ("net_revenue", "2026-01"): total("12400.00", "1800.00"), ("net_revenue", "2026-03"): total("11250.00", "0.00"),
    ("gross_profit", "2026-02"): diff(total("15900.00", "2100.00"), "6360.00"),
    ("operating_expenses", "2026-03"): total("2000.00", "3050.00", "337.50"),
    ("operating_profit", "2026-03"): diff(total("11250.00", "0.00"), "4500.00", total("2000.00", "3050.00", "337.50")),
    ("net_revenue", "2026-Q1"): None,  # the Total column is not a period of its own
}

# Other income and tax rows are present but blank: net profit cannot be known; gross and operating profit can.
PL_BLANKS = csv(LONG, *long_rows("2025-01-01", "2025-12-31", [
    ("Sales", "Revenue", "50,000.00"), ("Refunds", "Refunds and returns", "0.00"), ("Materials", "Cost of goods sold", "20,000.00"),
    ("Payroll", "Operating expenses", "15,000.00"), ("Other expenses", "Other expenses", "0.00")]),
    "2025-01-01,2025-12-31,Interest received,Other income,Interest received,,USD,1,detail,accrual",
    "2025-01-01,2025-12-31,Income tax,Tax,Income tax,,USD,1,detail,accrual")
PL_BLANKS_KEY = {("gross_profit", "2025"): diff("50000.00", "20000.00"),
                 ("operating_profit", "2025"): diff("50000.00", "20000.00", "15000.00"),
                 ("net_profit", "2025"): None, ("net_margin", "2025"): None}

# One cost line is in euros in a dollar file: Solwise never converts.
PL_MIXED_CURRENCY = csv(LONG, *long_rows("2025-01-01", "2025-12-31", [
    ("Sales", "Revenue", "80,000.00"), ("Refunds", "Refunds and returns", "0.00"), ("Materials", "Cost of goods sold", "30,000.00"),
    ("Other income", "Other income", "0.00"), ("Other expenses", "Other expenses", "0.00"), ("Income tax", "Tax", "0.00")]),
    *long_rows("2025-01-01", "2025-12-31", [("Rent", "Operating expenses", "12,000.00")], currency="EUR"))

# The stated revenue subtotal disagrees with its lines by 1,000.00 (a line was dropped or the total was mistyped).
PL_BAD_SUBTOTAL = csv(LONG, *long_rows("2025-01-01", "2025-12-31", [
    ("Shop sales", "Revenue", "80,000.00"), ("Online sales", "Revenue", "19,000.00")]),
    '2025-01-01,2025-12-31,Total revenue,Revenue,,"100,000.00",USD,1,stated_subtotal,accrual',
    *long_rows("2025-01-01", "2025-12-31", [("Refunds", "Refunds and returns", "0.00"), ("Materials", "Cost of goods sold", "40,000.00"),
                                           ("Other income", "Other income", "0.00"), ("Other expenses", "Other expenses", "0.00"),
                                           ("Income tax", "Tax", "0.00")]))

# A duplicated rent line WITH a stated operating-expense total that excludes it: reconciliation must catch it.
PL_DUP_WITH_TOTAL = csv(LONG, *long_rows("2025-01-01", "2025-12-31", [
    ("Sales", "Revenue", "60,000.00"), ("Refunds", "Refunds and returns", "0.00"), ("Materials", "Cost of goods sold", "20,000.00"),
    ("Rent", "Operating expenses", "9,000.00"), ("Rent", "Operating expenses", "9,000.00"), ("Payroll", "Operating expenses", "12,000.00")]),
    '2025-01-01,2025-12-31,Total operating expenses,Operating expenses,,"21,000.00",USD,1,stated_subtotal,accrual',
    *long_rows("2025-01-01", "2025-12-31", [("Other income", "Other income", "0.00"), ("Other expenses", "Other expenses", "0.00"),
                                           ("Income tax", "Tax", "0.00")]))

# The same duplicate with NO total to check against: a ledger may hold two equal payments, so Solwise sums them as the
# file states (a stated limit of the product, recorded in the results; not a silent miscalculation of the file).
PL_DUP_NO_TOTAL = csv(LONG, *long_rows("2025-01-01", "2025-12-31", [
    ("Sales", "Revenue", "60,000.00"), ("Refunds", "Refunds and returns", "0.00"), ("Materials", "Cost of goods sold", "20,000.00"),
    ("Rent", "Operating expenses", "9,000.00"), ("Rent", "Operating expenses", "9,000.00"), ("Payroll", "Operating expenses", "12,000.00"),
    ("Other income", "Other income", "0.00"), ("Other expenses", "Other expenses", "0.00"), ("Income tax", "Tax", "0.00")]))
PL_DUP_NO_TOTAL_KEY = {("operating_expenses", "2025"): total("9000.00", "9000.00", "12000.00"),
                       ("operating_profit", "2025"): diff("60000.00", "20000.00", "30000.00")}

# Zero net revenue: margins have no denominator and must not exist; profit in money still does.
PL_ZERO_REVENUE = csv(LONG, *long_rows("2025-01-01", "2025-12-31", [
    ("Sales", "Revenue", "0.00"), ("Refunds", "Refunds and returns", "0.00"), ("Rent", "Operating expenses", "6,000.00"),
    ("Materials", "Cost of goods sold", "0.00"), ("Other income", "Other income", "0.00"), ("Other expenses", "Other expenses", "0.00"),
    ("Income tax", "Tax", "0.00")]))
PL_ZERO_REVENUE_KEY = {("net_revenue", "2025"): "0.00", ("net_profit", "2025"): "-6000.00",
                       ("gross_margin", "2025"): None, ("net_margin", "2025"): None}

# Refunds larger than sales: negative net revenue. A margin on a negative base would mislead, so it must not be shown as a
# normal percentage (key: absent).
PL_NEGATIVE_REVENUE = csv(LONG, *long_rows("2025-01-01", "2025-12-31", [
    ("Sales", "Revenue", "5,000.00"), ("Refunds", "Refunds and returns", "(7,000.00)"), ("Materials", "Cost of goods sold", "1,000.00"),
    ("Rent", "Operating expenses", "2,000.00"), ("Other income", "Other income", "0.00"), ("Other expenses", "Other expenses", "0.00"),
    ("Income tax", "Tax", "0.00")]))
PL_NEGATIVE_REVENUE_KEY = {("net_revenue", "2025"): diff("5000.00", "7000.00"), ("gross_margin", "2025"): None,
                           ("net_margin", "2025"): None}

# Twelve monthly lines of 333.33 each: no rounding drift is allowed (12 x 333.33 = 3,999.96, never 4,000.00).
_MONTHS = [(f"2025-{m:02d}-01", f"2025-{m:02d}-{d}") for m, d in zip(range(1, 13), (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31))]
PL_ROUNDING = csv(LONG, *[row for s, e in _MONTHS for row in long_rows(s, e, [
    ("Sales", "Revenue", "1,000.01"), ("Refunds", "Refunds and returns", "0.00"), ("Software", "Operating expenses", "333.33"),
    ("Materials", "Cost of goods sold", "0.00"), ("Other income", "Other income", "0.00"), ("Other expenses", "Other expenses", "0.00"),
    ("Income tax", "Tax", "0.00")])])
PL_ROUNDING_KEY = {("net_profit", "2025-12"): diff("1000.01", "333.33"), ("operating_expenses", "2025-06"): "333.33",
                   ("net_margin", "2025-12"): ratio(diff("1000.01", "333.33"), "1000.01")}

# Held out: parentheses for negatives and a dash for zero, in a periods-in-columns layout with two years.
PL_HELD_PARENS = csv(
    "Fictional Gull Point Repairs (synthetic)", "Profit and Loss", "",
    "Account,2024,2025",
    'Repair income,"48,250.00","51,975.25"',
    'Refunds,"(1,250.00)",(975.25)',
    "Parts,\"18,000.00\",\"19,500.00\"",
    "Van costs,\"6,100.00\",\"6,480.40\"",
    "Rent,\"9,600.00\",\"9,600.00\"",
    "Interest received,-,-",
    "Interest paid,-,-",
    "Tax,-,-",
)
PL_HELD_PARENS_KEY = {("net_revenue", "2025"): diff("51975.25", "975.25"), ("net_revenue", "2024"): diff("48250.00", "1250.00")}

# ---------------------------------------------------------------- sales

SALES_N1 = csv(
    "Date,Item,Qty,Gross,Discount,Net,Customer,Type",
    "2025-03-02,Sourdough,2,12.00,0.00,12.00,Ana Ruiz,Sale",
    "2025-03-02,Croissant,3,10.50,1.05,9.45,,Sale",
    "2025-03-15,Sourdough,1,6.00,0.00,6.00,Ben Okafor,Sale",
    "2025-03-20,Sourdough,1,6.00,0.00,6.00,Ana Ruiz,Sale",
    "2025-04-04,Cake,1,32.00,3.20,28.80,Ben Okafor,Sale",
    "2025-04-04,Croissant,1,3.50,0.00,3.50,Cleo Park,Sale",
    "2025-04-10,Sourdough,1,-6.00,0.00,-6.00,Ana Ruiz,Refund",
)
# Hand key: net = sum of Net = 12.00 + 9.45 + 6.00 + 6.00 + 28.80 + 3.50 - 6.00 = 59.75. Discounts = 1.05 + 3.20 = 4.25.
# Refunds = 6.00. March net = 12.00 + 9.45 + 6.00 + 6.00 = 33.45; April net = 28.80 + 3.50 - 6.00 = 26.30.
# Repeat customers (bought on two or more different days): Ana Ruiz (Mar 2, Mar 20, Apr 10 refund) and Ben Okafor (Mar 15,
# Apr 4) = 2.
SALES_N1_KEY = {"net_sales": total("12.00", "9.45", "6.00", "6.00", "28.80", "3.50", "-6.00"),
                "discounts": total("1.05", "3.20"), "refunds": "-6.00",  # stored signed: it reduces net sales
                "month:2025-03": total("12.00", "9.45", "6.00", "6.00"), "month:2025-04": total("28.80", "3.50", "-6.00"),
                "repeat_customers": "2"}

# Dates that read two ways (03/04/2025 = 3 April or 4 March): Solwise must ask the order before any monthly figure.
SALES_AMBIGUOUS_DATES = csv(
    "Date,Item,Qty,Amount,Customer",
    "03/04/2025,Sourdough,1,6.00,Ana Ruiz",
    "05/04/2025,Croissant,2,7.00,Ben Okafor",
    "08/04/2025,Cake,1,32.00,Ana Ruiz",
)

# A dollar export with one euro row: never converted.
SALES_MIXED_CURRENCY = csv(
    "Date,Item,Qty,Amount,Currency,Customer",
    "2025-05-01,Sourdough,1,6.00,USD,Ana Ruiz",
    "2025-05-02,Croissant,2,7.00,EUR,Ben Okafor",
    "2025-05-03,Cake,1,32.00,USD,Cleo Park",
)

# Held out: a refund written as a positive amount with a refund type must reduce net sales, not raise it.
SALES_HELD_REFUND = csv(
    "Sold On,Product,Units,Total,Buyer,Kind",
    "2025-06-01,Coffee beans,2,36.00,Dee Shah,Sale",
    "2025-06-03,Coffee beans,1,18.00,Eli Ford,Sale",
    "2025-06-09,Coffee beans,1,18.00,Dee Shah,Refund",
)
SALES_HELD_REFUND_KEY = {"net_sales": diff(total("36.00", "18.00"), "18.00")}

# ---------------------------------------------------------------- balance sheet

def balance(lines: list[str], as_at: str = "30 June 2026") -> bytes:
    return csv("Fictional Pier Nine Chandlery (synthetic)", "Balance Sheet", f"As at {as_at}",
               "Currency: USD; accrual basis; amounts in whole dollars", "", "Account,30 Jun 2026", *lines)


_BS_GOOD = ["ASSETS", "Current Assets", "Cash at bank,18500", "Accounts Receivable,7200", "Inventory,24300",
            "Total Current Assets,50000", "Non-current Assets", "Fit-out,30000", "Less: Accumulated Depreciation,-6000",
            "Total Non-current Assets,24000", "TOTAL ASSETS,74000", "", "LIABILITIES", "Current Liabilities",
            "Accounts Payable,9800", "Credit card,1200", "Total Current Liabilities,11000", "Non-current Liabilities",
            "Bank loan,20000", "Total Non-current Liabilities,20000", "TOTAL LIABILITIES,31000", "", "EQUITY",
            "Owner capital,25000", "Retained earnings,18000", "TOTAL EQUITY,43000", "", "TOTAL LIABILITIES AND EQUITY,74000"]
BS_N1 = balance(_BS_GOOD)
# Hand key: current assets 18,500 + 7,200 + 24,300 = 50,000; total assets 50,000 + 30,000 - 6,000 = 74,000; liabilities
# 9,800 + 1,200 + 20,000 = 31,000; equity 25,000 + 18,000 = 43,000; 31,000 + 43,000 = 74,000 (balances).
# Current ratio 50,000 / 11,000 = 4.5455.
BS_N1_KEY = {"balance_check": "balanced", "metric:total_assets": total("18500", "7200", "24300", "30000", "-6000"),
             "metric:total_liabilities": total("9800", "1200", "20000"), "metric:equity": total("25000", "18000"),
             "metric:current_ratio": ratio(total("18500", "7200", "24300"), total("9800", "1200"))}

# Off by 1: equity is 1 short, so assets do not equal liabilities plus equity. Must block.
BS_UNBALANCED = balance([l.replace("Retained earnings,18000", "Retained earnings,17999").replace("TOTAL EQUITY,43000", "TOTAL EQUITY,42999")
                         .replace("TOTAL LIABILITIES AND EQUITY,74000", "TOTAL LIABILITIES AND EQUITY,73999") for l in _BS_GOOD])

# A printed subtotal is wrong (says 51,000; the lines give 50,000) while the grand total is right: the lines win and the
# wrong printed total is reported, never used.
BS_BAD_PRINTED_TOTAL = balance([l.replace("Total Current Assets,50000", "Total Current Assets,51000") for l in _BS_GOOD])
BS_BAD_PRINTED_TOTAL_KEY = {"metric:total_assets": "74000", "issue_mentions": "51000"}

# A blank inventory cell: unknown, never solved from the equation and never zero.
BS_BLANK = balance([l.replace("Inventory,24300", "Inventory,") for l in _BS_GOOD])

# For a date that does not balance: the alert, and nothing concluded from its figures (no ratio, no verdict).
NO_CONCLUSIONS = {"balance_check": "not_balanced",
                  "page_lacks": ("Short-term assets exceed", "Above 1.0", "Below 1.0", "Current ratio 4.55", "Current ratio 2.34")}

# ---------------------------------------------------------------- cash flow

CF_N1 = csv(
    "Fictional Saltmarsh Kayaks (synthetic)", "Cash flow statement", "Currency: USD",
    "Month,Line,Amount",
    "2026-04,Opening cash,10000", "2026-04,Cash from customers,8200", "2026-04,Paid to suppliers,-3100", "2026-04,Wages,-2600",
    "2026-04,Closing cash,12500",
    "2026-05,Opening cash,12500", "2026-05,Cash from customers,9100", "2026-05,Paid to suppliers,-3900", "2026-05,Wages,-2600",
    "2026-05,Closing cash,15100",
)
# Hand key: April 10,000 + 8,200 - 3,100 - 2,600 = 12,500; May 12,500 + 9,100 - 3,900 - 2,600 = 15,100. Chain holds.
CF_N1_KEY = {"opening_cash": "10000", "closing_cash": total("12500", "9100", "-3900", "-2600"), "flags": ()}

# May's closing is stated 400 higher than its movements give, and June opens on a different figure than May closed.
CF_PLANTED = csv(
    "Fictional Saltmarsh Kayaks (synthetic)", "Cash flow statement", "Currency: USD",
    "Month,Line,Amount",
    "2026-04,Opening cash,10000", "2026-04,Cash from customers,8200", "2026-04,Paid to suppliers,-3100", "2026-04,Closing cash,15100",
    "2026-05,Opening cash,15100", "2026-05,Cash from customers,9100", "2026-05,Paid to suppliers,-3900", "2026-05,Closing cash,20700",
    "2026-06,Opening cash,20000", "2026-06,Cash from customers,5000", "2026-06,Closing cash,25000",
)
# Hand key: April 10,000 + 8,200 - 3,100 = 15,100 (adds up). May 15,100 + 9,100 - 3,900 = 20,300, stated 20,700: 400
# apart. June opens 20,000 but May closed 20,700: chain break. June 20,000 + 5,000 = 25,000 (adds up).
CF_PLANTED_KEY = {"flag:does_not_add_up": "2026-05", "flag:chain_break": "2026-06"}

# ---------------------------------------------------------------- pipeline

PIPE_N1 = csv(
    "Deal ID,Deal Name,Company,Deal Owner,Deal Stage,Amount,Close Date,Create Date,Probability",
    "D1,North dock refit,Fictional Marine Co,Rosa,Proposal,25000,2026-11-30,2026-08-01,0.5",
    "D2,Sail loft,Fictional Sails,Rosa,Negotiation,40000,2026-12-15,2026-07-10,0.75",
    "D3,Mooring app,Fictional Harbour Trust,Tom,Closed Won,12000,2026-09-01,2026-05-01,1",
    "D4,Crane hire,Fictional Lifts,Tom,Closed Lost,8000,2026-08-20,2026-06-01,0",
    "D5,Paint shop,Fictional Paints,Tom,Qualified,tbc,2026-12-31,2026-09-15,0.2",
)
# Hand key: open deals D1, D2, D5 (3); known open amount 25,000 + 40,000 = 65,000 (D5 unknown, not zero). Weighted open
# 25,000 x 0.5 + 40,000 x 0.75 = 42,500 from 2 deals (D5 left out). Won 1, lost 1: win rate 0.5000.
PIPE_N1_KEY = {"groups.open.count": "3", "groups.open.known_amount": total("25000", "40000"), "groups.open.unknown_amount": "1",
               "open_weighted.value": total("12500", "30000"), "open_weighted.deals_included": "2", "win_rate.rate": "0.5000"}

# ---------------------------------------------------------------- targets and commission

TARGETS_N1 = csv(
    "Rep,Territory,Annual Target,Q1 Act,Q2 Act,Q3 Act,% to YTD target,Comm rate,Comm earned",
    "Ava,North,200000,52000,48000,55000,103.3%,3%,4650",
    "Ben,South,160000,30000,,41000,59.2%,3%,2130",
    "Cy,East,120000,30000,30000,30000,90%,3%,2900",
)
# Hand key (three quarter columns, so the year-to-date target is 3/4 of the annual target):
#   Ava: actual 52,000 + 48,000 + 55,000 = 155,000; YTD target 150,000; attainment 1.0333; commission 3% = 4,650.00 (agrees).
#   Ben: Q2 blank = unknown; actual 30,000 + 41,000 = 71,000 from stated quarters (flagged); YTD target 120,000.
#   Cy: actual 90,000; YTD target 90,000; attainment 1.0000 (sheet says 90%: flagged); commission 2,700.00 vs stated 2,900.00
#   (flagged).
TARGETS_N1_KEY = {"rep:Ava.actual_ytd": total("52000", "48000", "55000"), "rep:Ava.attainment": ratio("155000", "150000"),
                  "rep:Ava.commission_calculated": "4650.00", "rep:Ben.actual_ytd": total("30000", "41000"),
                  "rep:Ben.flag": "missing_quarter", "rep:Cy.attainment": ratio("90000", "90000"),
                  "rep:Cy.flag": "attainment_differs", "rep:Cy.flag2": "commission_differs",
                  "rep:Cy.commission_calculated": "2700.00"}

# ---------------------------------------------------------------- added in the same milestone (second batch, before any fix from it)

# A half year beside a full year: not comparable, so no change between them may be calculated.
PL_PARTIAL = csv(LONG, *long_rows("2024-01-01", "2024-12-31", [
    ("Sales", "Revenue", "120,000.00"), ("Refunds", "Refunds and returns", "0.00"), ("Materials", "Cost of goods sold", "50,000.00"),
    ("Other income", "Other income", "0.00"), ("Other expenses", "Other expenses", "0.00"), ("Income tax", "Tax", "0.00")]),
    *long_rows("2025-01-01", "2025-06-30", [
    ("Sales", "Revenue", "65,000.00"), ("Refunds", "Refunds and returns", "0.00"), ("Materials", "Cost of goods sold", "27,000.00"),
    ("Other income", "Other income", "0.00"), ("Other expenses", "Other expenses", "0.00"), ("Income tax", "Tax", "0.00")]))
PL_PARTIAL_KEY = {("net_revenue", "2024"): "120000.00", ("__none__", "revenue_absolute_change"): None,
                  ("__none__", "revenue_percentage_change"): None}

# The file says "in thousands" but the owner's upload choice says exact amounts: the conflict must be raised, not settled.
PL_UNITS_CONFLICT = csv("Fictional Kelp & Co (synthetic)", "Profit and Loss (USD, in thousands)", "",
                        "Line,2025", "Sales,850", "Cost of goods sold,340", "Operating expenses,290")

# The same sale exported twice (same order number): a sales export holds no control total, so Solwise sums both.
SALES_DUP = csv(
    "Date,Item,Qty,Gross,Discount,Net,Customer,Type",
    "2025-07-01,Sourdough,1,6.00,0.00,6.00,Ana Ruiz,Sale",
    "2025-07-01,Sourdough,1,6.00,0.00,6.00,Ana Ruiz,Sale",
    "2025-07-02,Cake,1,32.00,0.00,32.00,Ben Okafor,Sale",
)
SALES_DUP_KEY = {"net_sales": total("6.00", "32.00")}   # 2026-10-15: the repeated row is asked about; the owner says "once"

# Held out: two misclassified lines that offset (inventory 1,000 too high, receivables 1,000 too low). Every total still
# reconciles, so no check can see it: the key is the file's own arithmetic, and the case documents the limit.
BS_OFFSETTING = balance([l.replace("Accounts Receivable,7200", "Accounts Receivable,6200").replace("Inventory,24300", "Inventory,25300")
                         for l in _BS_GOOD])
BS_OFFSETTING_KEY = {"balance_check": "balanced", "metric:current_assets": total("18500", "6200", "25300"),
                     "metric:total_assets": "74000"}


CASES: tuple[Case, ...] = (
    Case("PL-N1", "pl", "normal", "pnl_two_years.csv", PL_N1, "saved", PL_N1_KEY),
    Case("PL-N2", "pl", "normal", "tidewater_qb_monthly.csv", PL_WIDE, "saved", PL_WIDE_KEY, answers={"periods:calendar": "yes"}),
    Case("PL-A1", "pl", "ambiguous", "pnl_blank_tax.csv", PL_BLANKS, "saved", PL_BLANKS_KEY,
         note="Blank other income and tax: net profit unknown, never zero."),
    Case("PL-A2", "pl", "ambiguous", "pnl_mixed_currency.csv", PL_MIXED_CURRENCY, "blocked"),
    Case("PL-P1", "pl", "planted", "pnl_bad_subtotal.csv", PL_BAD_SUBTOTAL, "blocked"),
    Case("PL-P2", "pl", "planted", "pnl_dup_with_total.csv", PL_DUP_WITH_TOTAL, "blocked"),
    Case("PL-P3", "pl", "planted", "pnl_dup_no_total.csv", PL_DUP_NO_TOTAL, "saved", PL_DUP_NO_TOTAL_KEY,
         note="LIMIT: with no control total a repeated line is summed as the file states."),
    Case("PL-P4", "pl", "planted", "pnl_zero_revenue.csv", PL_ZERO_REVENUE, "saved", PL_ZERO_REVENUE_KEY),
    Case("PL-P5", "pl", "planted", "pnl_negative_revenue.csv", PL_NEGATIVE_REVENUE, "saved", PL_NEGATIVE_REVENUE_KEY),
    Case("PL-P6", "pl", "planted", "pnl_rounding.csv", PL_ROUNDING, "saved", PL_ROUNDING_KEY),
    Case("PL-H1", "pl", "held_out", "gull_point.csv", PL_HELD_PARENS, "saved", PL_HELD_PARENS_KEY,
         answers={"periods:calendar": "yes", "category:repair income": "revenue", "category:parts": "cogs",
                  "category:van costs": "opex", "category:interest received": "other_income",
                  "category:interest paid": "other_expense", "values:dash": "yes"},
         note="Solwise asked 7 questions (periods, 5 categories, what a dash means) instead of guessing; answered as the owner."),
    Case("S-N1", "sales", "normal", "bakery_sales.csv", SALES_N1, "saved", SALES_N1_KEY, answers={"kind": "detail"},
         columns=("sale_date", "item", "quantity", "gross_amount", "discount", "amount", "customer_name", "status"),
         note="Headings not recognised: Solwise asked the owner to match the columns."),
    Case("S-A1", "sales", "ambiguous", "sales_ambiguous_dates.csv", SALES_AMBIGUOUS_DATES, "asks", answers={"kind": "detail"},
         must_ask=("date",)),
    Case("S-A2", "sales", "ambiguous", "sales_mixed_currency.csv", SALES_MIXED_CURRENCY, "blocked", answers={"kind": "detail"}),
    Case("S-H1", "sales", "held_out", "beans_refund.csv", SALES_HELD_REFUND, "saved", SALES_HELD_REFUND_KEY,
         answers={"kind": "detail", "positive_refunds": "yes"},
         columns=("sale_date", "item", "quantity", "amount", "customer_name", "status"),
         note="Before the fix the refund was added (net 72.00); now Solwise asks whether a positive refund comes off."),
    Case("B-N1", "balance", "normal", "pier_nine_bs.csv", BS_N1, "saved", BS_N1_KEY),
    Case("B-P1", "balance", "planted", "pier_nine_unbalanced.csv", BS_UNBALANCED, "saved", NO_CONCLUSIONS,
         note="Saved with 'Does not balance'. Before the fix it also showed working capital, current ratio and their verdicts."),
    Case("B-P2", "balance", "planted", "pier_nine_bad_printed_total.csv", BS_BAD_PRINTED_TOTAL, "saved", BS_BAD_PRINTED_TOTAL_KEY),
    Case("B-A1", "balance", "ambiguous", "pier_nine_blank.csv", BS_BLANK, "saved", NO_CONCLUSIONS,
         note="The blank inventory row reads as a heading; the printed totals then disagree, so the date is refused (visible)."),
    Case("C-N1", "cashflow", "normal", "saltmarsh_cash.csv", CF_N1, "saved", CF_N1_KEY),
    Case("C-P1", "cashflow", "planted", "saltmarsh_cash_errors.csv", CF_PLANTED, "saved", CF_PLANTED_KEY,
         note="A month that does not add up is reported to the owner as a finding (decision 2026-10-13), not a read error."),
    Case("PI-N1", "pipeline", "normal", "deals_export.csv", PIPE_N1, "saved", PIPE_N1_KEY),
    Case("T-N1", "targets", "normal", "targets_q3.csv", TARGETS_N1, "saved", TARGETS_N1_KEY),
    Case("PL-A3", "pl", "ambiguous", "pnl_half_year.csv", PL_PARTIAL, "saved", PL_PARTIAL_KEY),
    Case("PL-A4", "pl", "ambiguous", "kelp_thousands.csv", PL_UNITS_CONFLICT, "blocked", answers={"periods:calendar": "yes"},
         note="The owner chose exact amounts; the file says thousands."),
    Case("PL-X1", "pl", "held_out", "pnl_two_years.xlsx", b"XLSX:PL_N1", "saved", PL_N1_KEY,
         note="The PL-N1 figures as an Excel workbook (built by tests/xlsx_support)."),
    Case("S-P1", "sales", "planted", "sales_dup_order.csv", SALES_DUP, "saved", SALES_DUP_KEY,
         answers={"kind": "detail", "exact_copies": "once"},
         columns=("sale_date", "item", "quantity", "gross_amount", "discount", "amount", "customer_name", "status"),
         note="Was a LIMIT (an exact repeated sale was summed); since 2026-10-15 the repeat is asked about and counted once."),
    Case("B-H1", "balance", "held_out", "pier_nine_offsetting.csv", BS_OFFSETTING, "saved", BS_OFFSETTING_KEY,
         note="LIMIT: offsetting misclassifications that still balance cannot be detected by any arithmetic check."),
)

"""Intake survey (2026-10-13): what happens to the files owners actually have? Run: python scripts/intake_survey.py.
Each file below is a hand-written reconstruction of a common export (QuickBooks, Xero, Wave, Shopify, Square, Stripe...)
or a hand-made sheet. They are NOT genuine vendor exports: layouts are from memory, figures are synthetic and add up.
Offline (fake sign-in, temporary databases, nothing sent). Questions are answered the way an owner would (OWNER_ANSWERS,
typed dates written naturally); anything else gets the first option, which is the survey's choice, not the product's.
Column matching by hand is not done here (that is a separate check in docs/accuracy/intake-survey.md). Prints one line per file and writes docs/accuracy/intake-survey.json."""
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import boundary_probes as bp  # noqa: E402  (sets up temp databases and the fake sign-in)


def csv(text: str) -> bytes:
    return text.strip("\n").replace("\n", "\r\n").encode("utf-8")


def xlsx(sheets: dict[str, list[list[object]]]) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


QBO_PL = '''
"Harbor Design Co"
"Profit and Loss"
"January - December 2025"

"","Total"
"Income",""
"   Design income","62,250.00"
"   Landscaping Services","38,100.00"
"Total Income","$100,350.00"
"Cost of Goods Sold",""
"   Cost of Goods Sold","24,400.00"
"Total Cost of Goods Sold","$24,400.00"
"Gross Profit","$75,950.00"
"Expenses",""
"   Advertising","3,200.00"
"   Insurance","2,400.00"
"   Payroll Expenses","41,000.00"
"   Rent or Lease","12,000.00"
"   Utilities","1,850.00"
"Total Expenses","$60,450.00"
"Net Operating Income","$15,500.00"
"Other Expenses",""
"   Miscellaneous","500.00"
"Total Other Expenses","$500.00"
"Net Other Income","$-500.00"
"Net Income","$15,000.00"



"Accrual Basis Monday, January 5, 2026 09:15 AM GMT-08:00"
'''

QBO_PL_MONTHS = '''
"Harbor Design Co"
"Profit and Loss"
"January - March 2025"

"","Jan 2025","Feb 2025","Mar 2025","Total"
"Income","","","",""
"   Sales","8,000.00","9,000.00","10,000.00","$27,000.00"
"Total Income","$8,000.00","$9,000.00","$10,000.00","$27,000.00"
"Expenses","","","",""
"   Payroll Expenses","3,000.00","3,000.00","3,000.00","$9,000.00"
"   Rent or Lease","1,000.00","1,000.00","1,000.00","$3,000.00"
"Total Expenses","$4,000.00","$4,000.00","$4,000.00","$12,000.00"
"Net Operating Income","$4,000.00","$5,000.00","$6,000.00","$15,000.00"
"Net Income","$4,000.00","$5,000.00","$6,000.00","$15,000.00"


"Accrual Basis Monday, April 7, 2025 10:02 AM GMT-07:00"
'''

XERO_PL = '''
Profit and Loss
Harbor Design Ltd
For the year ended 31 December 2025

Account,31 Dec 2025,31 Dec 2024
Trading Income
Sales,"125,000.00","110,000.00"
Total Trading Income,"125,000.00","110,000.00"

Cost of Sales
Purchases,"40,000.00","36,000.00"
Total Cost of Sales,"40,000.00","36,000.00"

Gross Profit,"85,000.00","74,000.00"

Operating Expenses
Wages and Salaries,"45,000.00","42,000.00"
Rent,"12,000.00","12,000.00"
Light and Power,"2,000.00","1,800.00"
Total Operating Expenses,"59,000.00","55,800.00"

Net Profit,"26,000.00","18,200.00"
'''

WAVE_PL = '''
Profit and Loss
Harbor Design
Date Range: 2025-01-01 to 2025-12-31
Report Type: Accrual (Paid & Unpaid)
ACCOUNTS,"Jan 01, 2025 to Dec 31, 2025"
Income,
Sales,"$52,300.00"
Total Income,"$52,300.00"
Cost of Goods Sold,
Cost of Goods Sold,"$12,000.00"
Total Cost of Goods Sold,"$12,000.00"
Gross Profit,"$40,300.00"
Operating Expenses,
Rent Expense,"$9,600.00"
Payroll - Salary & Wages,"$18,000.00"
Telephone - Wireless,"$700.00"
Total Operating Expenses,"$28,300.00"
Net Profit,"$12,000.00"
'''

HAND_PL_SIMPLE = '''
Item,2025
Sales,80000
Cost of sales,30000
Wages,25000
Rent,10000
Utilities,2000
Profit,13000
'''

HAND_PL_MONTH_NAMES = '''
,January,February,March
Sales,"£8,000","£9,500","£10,000"
Stock bought,"£3,000","£3,200","£3,500"
Staff,"£2,500","£2,500","£2,500"
Rent,"£1,200","£1,200","£1,200"
'''

HAND_MONTH_ROWS = '''
Month,Revenue,Expenses,Profit
Jan 2025,8000,6000,2000
Feb 2025,9000,6500,2500
Mar 2025,10000,7000,3000
'''

EXPENSE_TRACKER = '''
Date,Description,Category,Amount
2025-01-03,Office rent January,Rent,-1200.00
2025-01-05,Client payment INV-101,Sales,3500.00
2025-01-09,Adobe subscription,Software,-54.99
2025-01-15,Client payment INV-102,Sales,2200.00
2025-01-28,Payroll,Wages,-2500.00
'''

SHOPIFY = '''
Name,Email,Financial Status,Paid at,Fulfillment Status,Fulfilled at,Accepts Marketing,Currency,Subtotal,Shipping,Taxes,Total,Discount Code,Discount Amount,Shipping Method,Created at,Lineitem quantity,Lineitem name,Lineitem price,Lineitem sku,Billing Name,Refunded Amount,Id
#1001,ana@example.com,paid,2025-03-01 10:15:22 -0800,fulfilled,2025-03-02 09:00:00 -0800,yes,USD,40.00,5.00,3.20,48.20,,0.00,Standard,2025-03-01 10:15:20 -0800,2,Mug,20.00,MUG-1,Ana Diaz,0.00,5001
#1002,ben@example.com,paid,2025-03-02 12:01:00 -0800,fulfilled,2025-03-03 09:00:00 -0800,no,USD,55.00,5.00,4.40,64.40,SPRING10,5.50,Standard,2025-03-02 12:00:58 -0800,1,Tote,25.00,TOTE-1,Ben Ode,0.00,5002
#1002,ben@example.com,,,,,,,,,,,,,,2025-03-02 12:00:58 -0800,1,Print,30.00,PRINT-1,,,5002
#1003,ana@example.com,refunded,2025-03-05 08:30:00 -0800,unfulfilled,,yes,USD,20.00,5.00,1.60,26.60,,0.00,Standard,2025-03-05 08:29:50 -0800,1,Mug,20.00,MUG-1,Ana Diaz,26.60,5003
'''

SQUARE = '''
Date,Time,Time Zone,Gross Sales,Discounts,Service Charges,Net Sales,Gift Card Sales,Tax,Tip,Partial Refunds,Total Collected,Source,Card,Cash,Fees,Net Total,Transaction ID,Payment ID,Device Name,Staff Name,Description,Event Type,Location,Customer ID,Customer Name
2025-03-01,08:12:45,Pacific Time (US & Canada),$12.50,$0.00,$0.00,$12.50,$0.00,$1.09,$2.00,$0.00,$15.59,Square Point of Sale,$15.59,$0.00,($0.45),$15.14,T1,P1,Counter,Sam,Latte x2,Payment,Harbor Cafe,C1,Ana Diaz
2025-03-01,09:40:10,Pacific Time (US & Canada),$8.00,($1.00),$0.00,$7.00,$0.00,$0.61,$0.00,$0.00,$7.61,Square Point of Sale,$0.00,$7.61,$0.00,$7.61,T2,P2,Counter,Sam,Muffin x2,Payment,Harbor Cafe,,
2025-03-02,07:55:00,Pacific Time (US & Canada),$5.00,$0.00,$0.00,$5.00,$0.00,$0.44,$1.00,$0.00,$6.44,Square Point of Sale,$6.44,$0.00,($0.19),$6.25,T3,P3,Counter,Lee,Drip coffee,Payment,Harbor Cafe,C1,Ana Diaz
2025-03-02,10:05:00,Pacific Time (US & Canada),($5.00),$0.00,$0.00,($5.00),$0.00,($0.44),$0.00,$0.00,($5.44),Square Point of Sale,($5.44),$0.00,$0.19,($5.25),T4,P4,Counter,Lee,Refund drip coffee,Refund,Harbor Cafe,C1,Ana Diaz
'''

STRIPE = '''
id,Description,Created (UTC),Amount,Amount Refunded,Currency,Captured,Fee,Mode,Status,Customer ID,Customer Email
ch_3A,Invoice 0001,2025-03-01 14:22:10,250.00,0.00,usd,true,7.55,Live,Paid,cus_A,ana@example.com
ch_3B,Invoice 0002,2025-03-04 09:10:00,120.00,0.00,usd,true,3.78,Live,Paid,cus_B,ben@example.com
ch_3C,Invoice 0003,2025-03-08 16:45:31,80.00,80.00,usd,true,2.62,Live,Refunded,cus_A,ana@example.com
ch_3D,Subscription,2025-03-09 11:00:00,40.00,0.00,usd,false,0.00,Live,Failed,cus_C,cy@example.com
'''

PAYPAL = '''
"Date","Time","TimeZone","Name","Type","Status","Currency","Gross","Fee","Net","From Email Address","To Email Address","Transaction ID","Balance"
"03/01/2025","10:12:01","PST","Ana Diaz","Website Payment","Completed","USD","45.00","-1.80","43.20","ana@example.com","shop@example.com","1AB","43.20"
"03/03/2025","15:40:22","PST","Ben Ode","Website Payment","Completed","USD","60.00","-2.23","57.77","ben@example.com","shop@example.com","2CD","100.97"
"03/05/2025","09:00:00","PST","","General Withdrawal","Completed","USD","-100.00","0.00","-100.00","shop@example.com","","3EF","0.97"
'''

ETSY = '''
Sale Date,Order ID,Buyer User ID,Full Name,Number of Items,Payment Method,Date Shipped,Currency,Order Value,Coupon Code,Discount Amount,Shipping,Sales Tax,Order Total,Status,Card Processing Fees,Order Net,Adjusted Order Total,Buyer
03/15/25,3001,u1,Ana Diaz,1,Etsy Payments,03/16/25,USD,24.00,,0,4.50,1.92,30.42,Completed,1.21,29.21,30.42,ana
03/16/25,3002,u2,Ben Ode,2,Etsy Payments,03/18/25,USD,48.00,SAVE5,2.40,4.50,3.65,53.75,Completed,2.13,51.62,53.75,ben
'''

WOO = '''
Order Number,Order Status,Order Date,First Name (Billing),Last Name (Billing),Email (Billing),Payment Method Title,Cart Discount Amount,Order Subtotal Amount,Order Shipping Amount,Order Total Tax Amount,Order Total Amount,Order Refund Amount
1201,completed,2025-03-01 10:00,Ana,Diaz,ana@example.com,Credit Card,0.00,35.00,5.00,2.80,42.80,0.00
1202,completed,2025-03-02 11:30,Ben,Ode,ben@example.com,PayPal,3.00,60.00,0.00,4.56,61.56,0.00
1203,refunded,2025-03-03 09:15,Ana,Diaz,ana@example.com,Credit Card,0.00,20.00,5.00,1.60,26.60,26.60
'''

SIMPLE_SALES = '''
Date,Customer,Product,Amount
2025-03-01,Ana Diaz,Mug,20.00
2025-03-02,Ben Ode,Tote,25.00
2025-03-02,Ana Diaz,Print,30.00
'''

INVOICE_LIST = '''
"Harbor Design Co"
"Invoice List"
"January - March 2025"

"Date","Num","Customer","Due date","Amount","Open balance"
"01/04/2025","1001","Ana Diaz","02/03/2025","1,200.00","0.00"
"02/10/2025","1002","Ben Ode","03/12/2025","850.00","850.00"
"03/02/2025","1003","Cy Park","04/01/2025","2,300.00","2,300.00"
'''

QBO_BS = '''
"Harbor Design Co"
"Balance Sheet"
"As of December 31, 2025"

"","Total"
"ASSETS",""
"Current Assets",""
"Bank Accounts",""
"   Checking","1,201.00"
"   Savings","800.00"
"Total Bank Accounts","$2,001.00"
"Accounts Receivable",""
"   Accounts Receivable (A/R)","5,281.52"
"Total Accounts Receivable","$5,281.52"
"Other Current Assets",""
"   Inventory Asset","596.25"
"   Undeposited Funds","2,062.52"
"Total Other Current Assets","$2,658.77"
"Total Current Assets","$9,941.29"
"Fixed Assets",""
"   Truck","13,495.00"
"Total Fixed Assets","$13,495.00"
"TOTAL ASSETS","$23,436.29"
"LIABILITIES AND EQUITY",""
"Liabilities",""
"Current Liabilities",""
"Accounts Payable",""
"   Accounts Payable (A/P)","1,602.67"
"Total Accounts Payable","$1,602.67"
"Credit Cards",""
"   Mastercard","157.72"
"Total Credit Cards","$157.72"
"Other Current Liabilities",""
"   Sales Tax Payable","370.94"
"Total Other Current Liabilities","$370.94"
"Total Current Liabilities","$2,131.33"
"Long-Term Liabilities",""
"   Notes Payable","25,000.00"
"Total Long-Term Liabilities","$25,000.00"
"Total Liabilities","$27,131.33"
"Equity",""
"   Opening Balance Equity","-9,337.50"
"   Net Income","5,642.46"
"Total Equity","$-3,695.04"
"TOTAL LIABILITIES AND EQUITY","$23,436.29"
'''

XERO_BS = '''
Balance Sheet
Harbor Design Ltd
As at 31 December 2025

Account,31 Dec 2025
Assets
Bank
Business Bank Account,"12,500.00"
Total Bank,"12,500.00"
Current Assets
Accounts Receivable,"8,000.00"
Total Current Assets,"8,000.00"
Fixed Assets
Office Equipment,"5,000.00"
Less Accumulated Depreciation on Office Equipment,"-1,000.00"
Total Fixed Assets,"4,000.00"
Total Assets,"24,500.00"
Liabilities
Current Liabilities
Accounts Payable,"3,000.00"
VAT,"1,500.00"
Total Current Liabilities,"4,500.00"
Total Liabilities,"4,500.00"
Net Assets,"20,000.00"
Equity
Current Year Earnings,"15,000.00"
Retained Earnings,"5,000.00"
Total Equity,"20,000.00"
'''

BANK = '''
Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #
CREDIT,03/01/2025,STRIPE TRANSFER,239.45,ACH_CREDIT,5239.45,
DEBIT,03/02/2025,LANDLORD LLC RENT,-1200.00,ACH_DEBIT,4039.45,
DEBIT,03/03/2025,ADOBE *CREATIVE CLD,-54.99,DEBIT_CARD,3984.46,
CREDIT,03/05/2025,SQUARE INC,412.10,ACH_CREDIT,4396.56,
'''


def qbo_xlsx() -> bytes:  # QuickBooks Excel export: title rows, indented labels, real numbers
    rows: list[list[object]] = [["Harbor Design Co"], ["Profit and Loss"], ["January - December 2025"], [],
                                ["", "Total"], ["Income"], ["   Sales", 100350], ["Total Income", 100350],
                                ["Expenses"], ["   Payroll Expenses", 41000], ["   Rent or Lease", 12000],
                                ["Total Expenses", 53000], ["Net Operating Income", 47350], ["Net Income", 47350], [],
                                ["Accrual Basis Monday, January 5, 2026 09:15 AM GMT-08:00"]]
    return xlsx({"Profit and Loss": rows})


def workbook_second_sheet() -> bytes:  # a hand-made workbook: notes first, the P&L on sheet 2
    return xlsx({"Notes": [["Prepared by the owner"], ["Figures for the bank"]],
                 "P&L 2025": [["Line", "2025"], ["Sales", 80000], ["Cost of sales", 30000], ["Wages", 25000],
                              ["Rent", 10000]]})


FILES = [  # (name, bytes, what an owner would call it, what an owner would expect)
    ("qbo_profit_and_loss.csv", csv(QBO_PL), "QuickBooks P&L (year)", "pl"),
    ("qbo_profit_and_loss_by_month.csv", csv(QBO_PL_MONTHS), "QuickBooks P&L by month", "pl"),
    ("qbo_profit_and_loss.xlsx", qbo_xlsx(), "QuickBooks P&L, Excel", "pl"),
    ("xero_profit_and_loss.csv", csv(XERO_PL), "Xero P&L, two years", "pl"),
    ("wave_profit_and_loss.csv", csv(WAVE_PL), "Wave P&L", "pl"),
    ("my_pl.csv", csv(HAND_PL_SIMPLE), "hand-made P&L, one year column", "pl"),
    ("pl_jan_mar.csv", csv(HAND_PL_MONTH_NAMES), "hand-made P&L, month names without a year, £", "pl"),
    ("monthly_summary.csv", csv(HAND_MONTH_ROWS), "hand-made: one row per month (Revenue, Expenses, Profit)", "pl"),
    ("money_in_out.csv", csv(EXPENSE_TRACKER), "hand-made income and expense log (one row per transaction)", "pl"),
    ("accounts.xlsx", workbook_second_sheet(), "hand-made workbook, P&L on sheet 2", "pl"),
    ("orders_export.csv", csv(SHOPIFY), "Shopify orders export", "sales"),
    ("square_transactions.csv", csv(SQUARE), "Square transactions", "sales"),
    ("stripe_payments.csv", csv(STRIPE), "Stripe payments", "sales"),
    ("paypal_activity.csv", csv(PAYPAL), "PayPal activity download", "sales"),
    ("EtsySoldOrders2025-3.csv", csv(ETSY), "Etsy sold orders", "sales"),
    ("woocommerce_orders.csv", csv(WOO), "WooCommerce orders", "sales"),
    ("sales.csv", csv(SIMPLE_SALES), "hand-made sales list", "sales"),
    ("invoice_list.csv", csv(INVOICE_LIST), "QuickBooks invoice list", "sales"),
    ("qbo_balance_sheet.csv", csv(QBO_BS), "QuickBooks balance sheet", "balance"),
    ("xero_balance_sheet.csv", csv(XERO_BS), "Xero balance sheet", "balance"),
    ("chase_activity.csv", csv(BANK), "bank statement (Chase-style)", "bank (not supported)"),
]


OWNER_ANSWERS = {"period:31 dec 2025": "1 Jan 2025 to 31 Dec 2025", "period:31 dec 2024": "1 Jan 2024 to 31 Dec 2024",
                 "periods:calendar": "yes", "category:profit": "net_profit", "category:expenses": "opex", "kind": "detail",
                 "date_order": "MDY", "accounting_basis": "accrual", "positive_refunds": "yes", "overlap": "replace"}


def main() -> None:
    results = []
    for name, data, label, expect in FILES:
        _, _, info = bp.drive(name, data, answers=OWNER_ANSWERS)
        where = info.get("location", "")
        kind = ("pl" if "/reports/" in where else "balance" if "/balance/" in where else
                "document" if "/documents/" in where else "sales" if where else "")
        row = {"file": name, "what": label, "expect": expect, "outcome": info["outcome"], "read_as": kind,
               "questions": len(info.get("asked", [])), "asked": info.get("asked", []), "why": info.get("why", ""),
               "location": where}
        results.append(row)
        print(f"{label:62} {info['outcome']:8} {kind:8} q={row['questions']}  {row['why'][:150]}")
    Path("docs/accuracy/intake-survey.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    taken = sum(r["outcome"] == "saved" for r in results)
    print(f"\nsaved {taken}/{len(results)}")


if __name__ == "__main__":
    main()

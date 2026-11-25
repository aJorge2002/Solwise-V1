"""The owner's five HarborPine workbooks (synthetic, 2026-10-19) save with no input and every key figure equals the workbook's own
printed figure. Expected values are copied by hand from the sheets' printed rows (the P&L's lines, the sales file's "Monthly Summary"
sheet, the stock and balance sheets' total rows, the cash flow's ending cash), never computed by the code under test."""
import io
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv, text

from gambit.balance_store import BalanceStore
from gambit.documents_store import DocumentStore

FILES = Path(__file__).parent / "fixtures" / "harborpine_owner"
OWNER = "id-owner@test.co"


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on", "GROQ_API_KEY": ""})


def upload(env, name):
    client = env.signed_in("owner@test.co")
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (io.BytesIO((FILES / name).read_bytes()), name)}
    response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
    return client, response.headers.get("Location", "")


def test_the_profit_and_loss_saves_with_no_question_and_matches_every_printed_month(env, tmp_path):
    _client, location = upload(env, "01_HarborPine_Profit_Loss.xlsx")
    assert "/financials/reports/" in location, location
    with sqlite3.connect(tmp_path / "books.db") as conn:
        report = json.loads(conn.execute("SELECT report_json FROM reports").fetchone()[0])
    assert report["result_status"] == "complete"     # the Jan-Jun column is their total, not a seventh period
    got = {(m["formula_id"].split(".")[0], m["period_id"][1:8]): Decimal(m["value"]) for m in report["metrics"]
           if m["status"] == "ok" and m["comparison_period_id"] is None and m["subject"] is None and m["period_id"]
           and m["formula_id"].split(".")[0] in ("net_revenue", "gross_profit", "operating_profit", "net_profit")}
    printed = {"net_revenue": ("5718.5", "6894.15", "7715.4", "7550.4", "8596.4", "10289.05"),
               "gross_profit": ("3208.5", "3810.15", "4338.4", "4296.4", "4827.4", "5749.05"),
               "operating_profit": ("-1659.54", "-1147.28", "-890.7", "-1063.21", "-757.85", "-35.68"),
               "net_profit": ("-1744.54", "-1232.28", "-975.7", "-1148.21", "-842.85", "-120.68")}
    for metric, values in printed.items():
        for month, value in zip(("2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"), values):
            assert got[(metric, month)] == Decimal(value), (metric, month)
    checks = [m for m in report["metrics"] if m["formula_id"].startswith("reconciliation_check")]
    assert checks and all(m["value"] in (True, "true") for m in checks)


def test_the_sales_export_saves_with_no_question_and_matches_its_own_monthly_summary(env):
    client, location = upload(env, "02_HarborPine_Sales_Export.xlsx")
    assert "/sales/" in location, location
    page = text(client.get(location))
    # the workbook's "Monthly Summary" sheet: net product sales by month and in total; refunds, discounts, tax and shipping
    for expected in ("$45,832.60", "-$1,330.15", "$1,627.25", "$3,507.51", "$931.30",
                     "$5,607.30", "$6,789.90", "$7,555.55", "$7,376.65", "$8,415.70", "$10,087.50",
                     "the workbook&#39;s own &#34;Monthly Summary&#34; sheet in all 6 months"):
        assert expected in page, expected


def test_the_stock_report_saves_with_no_question_and_matches_its_total_row(env):
    _client, location = upload(env, "03_HarborPine_Stock_Report.xlsx")
    assert "/financials/documents/" in location, location
    saved = [d for d in DocumentStore().list_reports(OWNER)]
    assert [d["kind"] for d in saved] == ["stock"]      # the movements sheet is not read as sales or as a second stock report
    a = DocumentStore().get(OWNER, saved[0]["doc_id"])["report"]["analysis"]
    assert a["value"]["total"] == "23416.00" and a["units_on_hand"] == "985"
    assert a["total_row"]["stated"] == "985" and a["total_row"]["stated_value"] == "23416.00"
    assert sorted(r["sku"] for r in a["below_reorder"]) == ["HPO-CHRG-05", "HPO-LAMP-04"]     # the sheet's own BELOW REORDER rows
    assert {(v["sku"], v["difference"]) for v in a["count_variances"]} == {("HPO-MUG-01", "-3"), ("HPO-CHRG-05", "2")}
    assert sorted(r["sku"] for r in a["not_counted"]) == ["HPO-ORG-06", "HPO-TOTE-02"]
    assert a["report_date"] == "2026-06-30" and a["counts"]["stale"] == []    # counted on the report date, not stale


def test_the_balance_sheets_save_with_no_question_and_balance_at_every_month_end(env):
    _client, location = upload(env, "04_HarborPine_Balance_Sheets.xlsx")
    assert "/financials/balance/" in location, location
    view = BalanceStore().get(OWNER, location.rstrip("/").split("/")[-1])["report"]
    dates = {d["as_at"]: d for d in view["dates"]}
    assert len(dates) == 7 and all(d["balance_check"] == "balanced" for d in dates.values())
    printed = {"2025-12-31": ("64445.00", "15250.00", "49195.00"), "2026-06-30": ("58604.26", "12173.52", "46430.74")}
    for as_at, (assets, liabilities, equity) in printed.items():
        m = dates[as_at]["metrics"]
        assert (m["total_assets"]["value"], m["total_liabilities"]["value"], m["equity"]["value"]) == (assets, liabilities, equity)
    # "NET PROPERTY AND EQUIPMENT" is the subtotal of its two lines and the "BALANCE CHECK" row is not an account
    assert not [i for i in view["issues"] if i["code"] == "TOTAL_MISMATCH"]
    assert any("check row" in i["reason"] for i in view["ignored"])


def test_the_cash_flow_saves_with_no_question_and_every_month_ends_on_the_balance_sheet_cash(env):
    _client, location = upload(env, "05_HarborPine_Cash_Flow.xlsx")
    assert "/financials/documents/" in location, location
    saved = DocumentStore().list_reports(OWNER)
    a = DocumentStore().get(OWNER, saved[0]["doc_id"])["report"]["analysis"]
    months = {m["period"]: m for m in a["months"]}
    assert len(months) == 6 and all(m["status"] == "balanced" for m in months.values())
    # each month's ending cash, as printed on the cash flow (and on the balance sheet's cash line)
    ending = ("24913.72", "22476.27", "17817.48", "20114.06", "17382.71", "16668.03")
    assert [months[p]["closing"] for p in sorted(months)] == list(ending)

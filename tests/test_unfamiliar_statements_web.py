"""Unfamiliar but readable profit-and-loss statements, through the same upload route the Overview page uses (2026-10-18).

A real owner upload (an Excel P&L whose month headings are date cells, beside a "6-month total" column) was refused
with "The file's layout was not recognised" and a request to reformat. These tests drive POST /financials/upload with
automatic saving on (the production default) and the AI faked. Fictional figures only; the October 2025 workbook is the
synthetic ``fin_intel_support.pnl_workbook`` (the original Solwise_PnL_Test.xlsx was not on this PC)."""

from __future__ import annotations

import io
import json
import re
import sqlite3
import zipfile
from decimal import Decimal

import pytest
from fin_intel_support import csv_of, pnl_rows, pnl_workbook
from insights_support import FakeInsightModel
from test_financial_upload_web import FinEnv, text
from test_upload_check_web import Clock
from xlsx_support import make_xlsx

from gambit.web.held_uploads import HeldUploads

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
OCTOBER = "P2025-10-01_2025-10-31"
APRIL, SEPTEMBER = "P2026-04-01_2026-04-30", "P2026-09-01_2026-09-30"


@pytest.fixture
def env(tmp_path):
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    env.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    return env


def upload(env, client, data, name):
    form = {"csrf": env.csrf(client), "return_to": "dashboard", "business_label": "",
            "file": (io.BytesIO(data), name, XLSX if name.endswith(".xlsx") else "text/csv")}
    return client.post("/financials/upload", data=form, content_type="multipart/form-data")


def reports(tmp_path) -> list[dict]:
    with sqlite3.connect(tmp_path / "books.db") as conn:
        return [json.loads(r[0]) for r in conn.execute("SELECT report_json FROM reports")]


def metrics(tmp_path) -> dict[str, str | None]:
    saved = reports(tmp_path)
    assert len(saved) == 1, f"{len(saved)} reports saved"
    return {m["id"]: m["value"] for m in saved[0]["metrics"]}


def saved_location(env, client, response) -> str:
    """The report the upload ended on: saved on its own, or after the check page's analyse button."""
    assert response.status_code == 302, text(response)[:2000]
    location = response.headers["Location"]
    if "/check/" in location:
        done = client.post(location + "/analyse", data={"csrf": env.csrf(client)})
        assert done.status_code == 302, text(done)[-3000:]
        location = done.headers["Location"]
    assert "/financials/reports/" in location, location
    return location


# --------------------------------------------------------------------------- the owner's workbook, rebuilt

OWNER_ROWS = [
    [None], ["Coastal Goods Co. — Profit and Loss"], ["Synthetic e-commerce business for Solwise testing"],
    ["Apr–Sep 2026. Accrual basis. USD, whole dollars."],
    ["Returns/discounts are negative. Expenses are positive. Sales tax excluded."], [None],
    ["Account", *[f"ISO:2026-{m:02d}-01T00:00:00.000Z" for m in range(4, 10)], "6-month total"],
    ["Revenue"],
    ["4000 Online product sales", 48000, 52000, 57000, 61000, 66000, 72000, 356000],
    ["4010 Wholesale sales", 8000, 8500, 9000, 9500, 10000, 10000, 55000],
    ["4020 Shipping income", 1800, 1950, 2100, 2250, 2400, 2600, 13100],
    ["4090 Returns and refunds", -1700, -1900, -2300, -2900, -3900, -5600, -18300],
    ["4095 Discounts and promotions", -2400, -2700, -3200, -3800, -4900, -6500, -23500],
    ["Net revenue", 53700, 57850, 62600, 66050, 69600, 72500, 382300], [None],
    ["Cost of goods sold"],
    ["5000 Product cost", 22200, 24200, 26600, 29200, 32500, 37000, 171700],
    ["5010 Inbound freight and duties", 1400, 1500, 1700, 2000, 2500, 3200, 12300],
    ["5020 Packaging materials", 700, 760, 850, 980, 1100, 1300, 5690],
    ["Total cost of goods sold", 24300, 26460, 29150, 32180, 36100, 41500, 189690], [None],
    ["Gross profit", 29400, 31390, 33450, 33870, 33500, 31000, 192610],
    ["Gross margin", 0.547486033519553, 0.542610198789974, 0.534345047923323, 0.512793338380015, 0.48132183908046,
     0.427586206896552, 0.503818990321737], [None],
    ["Operating expenses"],
    ["6000 Advertising and marketing", 6500, 7400, 8900, 11000, 14500, 19000, 67300],
    ["6010 Fulfillment and outbound shipping", 4200, 4600, 5100, 5700, 6500, 7600, 33700],
    ["6020 Merchant processing fees", 1620, 1760, 1920, 2070, 2240, 2420, 12030],
    ["6030 Payroll and employer taxes", 9000, 9000, 9500, 9500, 10000, 10000, 57000],
    ["6040 Rent and utilities", 1800, 1800, 1800, 1800, 1800, 1800, 10800],
    ["6050 Software subscriptions", 450, 450, 490, 490, 590, 790, 3260],
    ["6060 Insurance", 220, 220, 220, 220, 220, 220, 1320],
    ["6070 Professional fees", 350, 350, 350, 1500, 350, 350, 3250],
    ["6080 Depreciation", 300, 300, 300, 300, 300, 300, 1800],
    ["Total operating expenses", 24440, 25880, 28580, 32580, 36500, 42480, 190460], [None],
    ["Operating profit", 4960, 5510, 4870, 1290, -3000, -11480, 2150],
    ["Operating margin", 0.092364990689013, 0.0952463267070009, 0.0777955271565495, 0.0195306585919758,
     -0.0431034482758621, -0.158344827586207, 0.00562385561077688], [None],
    ["7000 Interest income", 40, 45, 50, 45, 40, 30, 250],
    ["7100 Interest expense", 180, 180, 190, 200, 220, 260, 1230],
    ["Profit before income tax", 4820, 5375, 4730, 1135, -3180, -11710, 1170],
    ["8000 Income tax expense", 1500, 1600, 1700, 1300, 500, 0, 6600],
    ["Net profit / (loss)", 3320, 3775, 3030, -165, -3680, -11710, -5430],
    ["Net profit margin", 0.0618249534450652, 0.0652549697493518, 0.0484025559105431, -0.00249810749432248,
     -0.0528735632183908, -0.16151724137931, -0.0142035051007063],
]


def iso_date_cells(book: bytes) -> bytes:
    """Rewrite inline "ISO:<value>" cells as ISO 8601 date cells (t="d"), the way some Excel writers store dates."""
    source = zipfile.ZipFile(io.BytesIO(book))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename.startswith("xl/worksheets/"):
                data = re.sub(rb'<c r="([A-Z]+\d+)" t="inlineStr"><is><t>ISO:([^<]+)</t></is></c>',
                              rb'<c r="\1" t="d"><v>\2</v></c>', data)
            z.writestr(item, data)
    return out.getvalue()


def owner_workbook() -> bytes:
    return iso_date_cells(make_xlsx({"Profit and Loss": OWNER_ROWS}, inline=True))


def test_the_owners_workbook_with_date_cell_headings_is_read_not_refused(env, tmp_path):
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, owner_workbook(), "Solwise_Test_Profit_and_Loss_Apr-Sep_2026.xlsx")
    assert "layout was not recognised" not in text(response)
    location = saved_location(env, alice, response)
    m = metrics(tmp_path)
    assert Decimal(m[f"net_revenue.v1:{APRIL}"]) == Decimal("53700")
    assert Decimal(m[f"gross_profit.v1:{APRIL}"]) == Decimal("29400")
    assert Decimal(m[f"operating_profit.v1:{APRIL}"]) == Decimal("4960")
    assert Decimal(m[f"net_profit.v1:{APRIL}"]) == Decimal("3320")
    assert Decimal(m[f"net_profit.v1:{SEPTEMBER}"]) == Decimal("-11710")
    assert len([k for k in m if k.startswith("net_revenue.v1:")]) == 6   # the 6-month total is not a seventh period
    page = text(alice.get(location))
    assert "calendar month of its date" in page   # the reading of the date headings is stated, not silent


def test_the_same_statement_as_csv_with_month_end_dates_is_read_as_months(env, tmp_path):
    rows = [[None if v is None else v for v in row] for row in OWNER_ROWS]
    ends = ["2026-04-30", "2026-05-31", "2026-06-30", "2026-07-31", "2026-08-31", "2026-09-30"]
    rows[6] = ["Account", *ends, "6-month total"]
    alice = env.signed_in("alice@test.co")
    saved_location(env, alice, upload(env, alice, csv_of(rows), "pnl.csv"))
    assert Decimal(metrics(tmp_path)[f"net_profit.v1:{SEPTEMBER}"]) == Decimal("-11710")


def test_dates_that_skip_a_month_are_asked_about_never_guessed(env, tmp_path):
    rows = [list(row) for row in OWNER_ROWS]
    rows[6] = ["Account", "2026-04-01", "2026-05-01", "2026-07-01", "2026-08-01", "2026-09-01", "2026-10-01",
               "6-month total"]
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, csv_of(rows), "pnl.csv")
    assert response.status_code == 302 and "/check/" in response.headers["Location"]   # held and asked, not refused
    assert reports(tmp_path) == []
    page = text(alice.get(response.headers["Location"]))
    assert "2026-04-01" in page and "calendar month of its date" not in page


# --------------------------------------------------------------------------- October 2025 (subtotal double count)

def test_october_2025_is_read_once_each_from_the_formatted_workbook(env, tmp_path):
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, pnl_workbook(), "Solwise_PnL_Test.xlsx")
    page = text(alice.get(response.headers["Location"]))
    assert "22,691.95" not in page and "contradicts itself" not in page
    saved_location(env, alice, response)
    m = metrics(tmp_path)
    assert Decimal(m[f"net_revenue.v1:{OCTOBER}"]) == Decimal("11724.75")       # total revenue on the statement
    assert Decimal(m[f"total_revenue.v1:{OCTOBER}"]) == Decimal("12759.55")     # 12,002.00 + 757.55, once each
    assert Decimal(m[f"revenue_adjustments.v1:{OCTOBER}"]) == Decimal("1034.80")   # 594.25 + 440.55
    assert len([k for k in m if k.startswith("net_revenue.v1:")]) == 12          # "Total 2025" is not a period


def test_the_october_figures_reconcile_line_by_line(env, tmp_path):
    """Gross 12,002.00; discounts -594.25; refunds -440.55; net product sales 10,967.20 (a checked subtotal, not added);
    shipping 757.55; total revenue 11,724.75."""
    rows = pnl_rows()
    october = {row[0]: row[10] for row in rows if row and len(row) > 10}
    assert october["Gross product sales"] == Decimal("12002.00")
    assert october["Discounts"] == Decimal("-594.25") and october["Refunds"] == Decimal("-440.55")
    assert october["Shipping revenue"] == Decimal("757.55")
    assert october["Net product sales"].cached == Decimal("10967.20")
    assert october["Total revenue"].cached == Decimal("11724.75")
    alice = env.signed_in("alice@test.co")
    saved_location(env, alice, upload(env, alice, pnl_workbook(), "Solwise_PnL_Test.xlsx"))
    m = metrics(tmp_path)
    assert Decimal(m[f"total_revenue.v1:{OCTOBER}"]) + Decimal(m[f"revenue_adjustments.v1:{OCTOBER}"]) * -1 \
        == Decimal("11724.75")


def test_the_october_statement_as_a_flat_csv_without_formulas(env, tmp_path):
    alice = env.signed_in("alice@test.co")
    saved_location(env, alice, upload(env, alice, csv_of(pnl_rows(formulas=False, kpis=False)), "pnl.csv"))
    assert Decimal(metrics(tmp_path)[f"net_revenue.v1:{OCTOBER}"]) == Decimal("11724.75")


def test_formula_subtotals_without_cached_values_are_never_read_as_zero(env, tmp_path):
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, pnl_workbook(cached=False, total_column=False, kpis=False), "pnl.xlsx")
    if response.status_code == 302 and "/financials/reports/" in response.headers["Location"]:
        m = metrics(tmp_path)   # a formula with no saved result is unknown: revenue is left out, or read once
        assert m[f"net_revenue.v1:{OCTOBER}"] in (None, "11724.75")
    else:
        assert reports(tmp_path) == [] and "22,691.95" not in text(response)


def test_a_subtotal_that_is_a_cent_out_is_not_silently_treated_as_one(env, tmp_path):
    rows = pnl_rows(formulas=False, kpis=False, total_column=False,
                    tweak={("Net product sales", 9): Decimal("10967.21")})
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, csv_of(rows), "pnl.csv")
    saved = reports(tmp_path)
    if saved:   # whatever was saved, October's revenue is not reported as verified
        m = {x["id"]: x["value"] for x in saved[0]["metrics"]}
        assert m.get(f"net_revenue.v1:{OCTOBER}") in (None, "11724.75")
    else:
        page = text(alice.get(response.headers["Location"])) if response.status_code == 302 else text(response)
        assert "contradict" in page.lower() or "does not match" in page.lower() or "add up" in page.lower()


def test_key_metrics_rows_are_left_out_not_asked_about(env, tmp_path):
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, pnl_workbook(), "pnl.xlsx")
    saved_location(env, alice, response)
    assert all("visitors" not in (m.get("label") or "").lower() for m in reports(tmp_path)[0]["metrics"])


# --------------------------------------------------------------------------- other shapes and headings

def test_a_single_period_where_one_line_equals_two_others_stays_a_line(env, tmp_path):
    data = (b"Line,Year ended 31 Dec 2025\nRevenue\nSales,10000\nOperating expenses\nRent,1000\nUtilities,200\n"
            b"Insurance,1200\nTotal operating expenses,2400\n")
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, data, "pnl.csv")
    location = saved_location(env, alice, response)
    m = metrics(tmp_path)
    assert Decimal(m["operating_expenses.v1:P2025-01-01_2025-12-31"]) == Decimal("2400")
    assert alice.get(location).status_code == 200


def test_quarterly_and_annual_headings_reach_a_report_or_a_question_never_a_refusal(env, tmp_path):
    for i, header in enumerate(("Q1 2025,Q2 2025", "FY 2024,FY 2025", "Year ended 31 Dec 2024,Year ended 31 Dec 2025")):
        alice = env.signed_in(f"q{i}@test.co")
        data = (f"Line,{header}\nRevenue\nSales,1000,1100\nCost of goods sold\nMaterials,400,420\n"
                "Operating expenses\nRent,100,100\n").encode()
        response = upload(env, alice, data, "pnl.csv")
        assert response.status_code == 302, (header, text(response)[:500])


def test_an_unknown_label_under_a_section_is_read_by_its_section(env, tmp_path):
    data = (b"Line,Jan 2025,Feb 2025\nRevenue\nSales,1000,1100\nOperating expenses\nZorbluffing,40,50\n"
            b"Total operating expenses,40,50\n")
    alice = env.signed_in("alice@test.co")
    saved_location(env, alice, upload(env, alice, data, "pnl.csv"))
    assert Decimal(metrics(tmp_path)["operating_expenses.v1:P2025-01-01_2025-01-31"]) == Decimal("40")


def test_a_multi_sheet_workbook_reads_its_profit_and_loss_sheet(env, tmp_path):
    book = make_xlsx({"Notes": [["Prepared for the owner"], ["No figures here"]],
                      "P&L": [["Line", "Jan 2025", "Feb 2025"], ["Revenue"], ["Sales", 1000, 1100],
                              ["Operating expenses"], ["Rent", 100, 100]]})
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, book, "books.xlsx")
    assert response.status_code == 302, text(response)[:800]


def test_a_shopify_style_order_export_is_read_as_sales_not_refused(env, tmp_path):
    data = (b"Name,Created at,Financial Status,Subtotal,Shipping,Taxes,Total,Currency\n"
            b"#1001,2025-10-01 10:00:00 -0700,paid,100.00,5.00,8.00,113.00,USD\n"
            b"#1002,2025-10-02 11:00:00 -0700,paid,50.00,5.00,4.00,59.00,USD\n")
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, data, "orders_export.csv")
    assert response.status_code == 302 and "could not be analyzed" not in text(response)


# --------------------------------------------------------------------------- blocked, plainly

def test_a_file_with_nothing_to_verify_is_blocked_with_a_status_not_a_reformat_request(env, tmp_path):
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, b"Line,Year one,Year two\nRevenue,100,120\nRent,10,12\n", "pnl.csv")
    page = text(response)
    assert response.status_code == 422 and reports(tmp_path) == []
    assert "Blocked" in page and "Reason: Unfamiliar layout" in page and "What Solwise found" in page
    assert "Rows 2 to 3 hold numbers" in page and "do not say which months they cover" in page
    assert "Nothing was guessed" in page and "Nothing was saved" in page
    assert "Fix the problems below and upload again" not in page
    folded = page.split("Technical details", 1)[1]
    assert "UNRECOGNIZED_LAYOUT" in folded   # the code and the format rules stay folded away


def test_malformed_files_are_blocked_as_unreadable(env, tmp_path):
    alice = env.signed_in("alice@test.co")
    for data in (b"", b"\x00\x01\x02garbage", b"hello\nworld\n"):
        response = upload(env, alice, data, "pnl.csv")
        assert response.status_code in (400, 422) and reports(tmp_path) == []
        assert "Traceback" not in text(response)


# --------------------------------------------------------------------------- the AI second check

def test_when_the_ai_is_down_the_verified_report_is_still_saved(tmp_path):
    env = FinEnv(tmp_path, model=FakeInsightModel(error=RuntimeError("provider down")),
                 extra_env={"GAMBIT_AUTO_SAVE": "on"})
    env.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    alice = env.signed_in("alice@test.co")
    saved_location(env, alice, upload(env, alice, pnl_workbook(), "pnl.xlsx"))
    assert Decimal(metrics(tmp_path)[f"net_revenue.v1:{OCTOBER}"]) == Decimal("11724.75")


def test_malformed_ai_output_never_changes_a_figure(tmp_path):
    env = FinEnv(tmp_path, model=FakeInsightModel("not json at all {"), extra_env={"GAMBIT_AUTO_SAVE": "on"})
    env.app.extensions["gambit"].held_uploads = HeldUploads(Clock())
    alice = env.signed_in("alice@test.co")
    response = upload(env, alice, pnl_workbook(), "pnl.xlsx")
    location = saved_location(env, alice, response)
    assert Decimal(metrics(tmp_path)[f"net_revenue.v1:{OCTOBER}"]) == Decimal("11724.75")
    assert "Checked by Python and by AI; no concerns" not in text(alice.get(location))


# --------------------------------------------------------------------------- partial, scoping and delete

def test_a_statement_without_tax_or_other_lines_is_partial_with_net_profit_excluded(env, tmp_path):
    alice = env.signed_in("alice@test.co")
    saved_location(env, alice, upload(env, alice, pnl_workbook(kpis=False, total_column=False), "pnl.xlsx"))
    m = metrics(tmp_path)
    assert m[f"net_revenue.v1:{OCTOBER}"] is not None
    assert m.get(f"net_profit.v1:{OCTOBER}") is None   # a missing figure is never zero: net profit is left out


def test_another_owner_cannot_see_or_delete_the_report_and_the_owner_can_delete_it(env, tmp_path):
    alice = env.signed_in("alice@test.co")
    location = saved_location(env, alice, upload(env, alice, owner_workbook(), "pnl.xlsx")).split("?")[0]
    bob = env.signed_in("bob@test.co")
    assert bob.get(location).status_code == 404
    refused = bob.post(location + "/delete", data={"csrf": env.csrf(bob), "scope": "all"})
    assert refused.status_code == 404 and len(reports(tmp_path)) == 1
    deleted = alice.post(location + "/delete", data={"csrf": env.csrf(alice), "scope": "all"})
    assert deleted.status_code in (302, 303) and reports(tmp_path) == []

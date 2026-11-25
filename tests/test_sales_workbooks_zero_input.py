"""Five synthetic sales exports (owner's sales test run, 2026-10-19) save with no input, and every saved figure equals the
file's own rows and the matching profit and loss workbook.

Each export has Gross Sales, Discounts, Refunds (positive deductions), Shipping Revenue and Net Revenue per sale, with
notes beside the table. Coastline's net includes the shipping the buyer paid (gross - discounts - refunds + shipping); the
others have no shipping. Expected values are summed here from the cells with Decimal, never by Solwise's code.
"""

from __future__ import annotations

import csv
import io
import os
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv

from gambit.insights.sales_overview import build_overview
from gambit.sales_store.store import SalesStore
from gambit.spreadsheet import xlsx

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SALES = FIXTURES / "sales_workbooks"
PL = FIXTURES / "pl_workbooks"
WORKBOOKS = sorted(p.name for p in SALES.glob("*.xlsx"))
COLUMNS = ("Gross Sales", "Discounts", "Refunds", "Shipping Revenue", "Net Revenue")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _sheet(path: Path) -> list[list[str]]:
    return list(csv.reader(io.StringIO(xlsx.sheet_to_csv(path.read_bytes(), 0).decode("utf-8"))))


def file_sums(name: str) -> dict[str, dict[str, Decimal]]:
    """{month or 'all': {column: sum}} from the export's own cells; 'items' counts distinct products."""
    rows = _sheet(SALES / name)
    head = rows[0]
    at = {c: head.index(c) for c in (*COLUMNS, "Sale Date", "Product / Service")}
    sums: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    items = set()
    for row in rows[1:]:
        if not row or not row[at["Sale Date"]].strip():
            continue
        for column in COLUMNS:
            sums[row[at["Sale Date"]][:7]][column] += Decimal(row[at[column]])
            sums["all"][column] += Decimal(row[at[column]])
        items.add(row[at["Product / Service"]])
    sums["all"]["items"] = Decimal(len(items))
    return sums


def pl_net_revenue(name: str) -> dict[str, Decimal]:
    """The matching P&L workbook's printed net revenue per month."""
    rows = _sheet(next(PL.glob(name.split("_Sales")[0] + "_PL.xlsx")))
    head = next(r for r in rows if r and r[0].lower().startswith("account"))
    net = next(r for r in rows if r and r[0].strip().lower() == "net revenue")
    out = {}
    for column, label in enumerate(head):
        if m := re.fullmatch(r"(\w{3})-(\d\d)", label.strip()):
            out[f"20{m[2]}-{MONTHS.index(m[1].lower()) + 1:02d}"] = Decimal(net[column])
    return out


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    """Each export uploaded once with auto-save on: {name: (location, overview, lines)}. A module fixture runs before
    conftest's per-test isolation, so it points every store at its own folder itself (never the real app-data folder)."""
    results = {}
    with pytest.MonkeyPatch.context() as mp:
        private = tmp_path_factory.mktemp("private-dbs")
        for env_name, file_name in (("AI", "ai_usage"), ("BOOKS", "books"), ("SALES", "sales"), ("SESSIONS", "sessions"),
                                    ("CHAT", "chat"), ("BALANCE", "balance"), ("DOCUMENTS", "documents"),
                                    ("SOURCES", "sources")):
            mp.setenv(f"GAMBIT_{env_name}_DB_PATH", str(private / f"{file_name}.db"))
        for name in WORKBOOKS:
            env = FinEnv(tmp_path_factory.mktemp(name.split("_")[0]), extra_env={"GAMBIT_AUTO_SAVE": "on"})
            owner = f"{name.split('_')[0]}@test.co"
            client = env.signed_in(owner)
            with (SALES / name).open("rb") as handle:
                response = client.post("/financials/upload", data={
                    "csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (handle, name)},
                    content_type="multipart/form-data")
            location = response.headers.get("Location", "")
            store = SalesStore(os.environ["GAMBIT_SALES_DB_PATH"])
            uploads = store.list_uploads(f"id-{owner}")
            lines = store.lines(f"id-{owner}", uploads[0].upload_id) if uploads else []
            results[name] = (location, build_overview(uploads[0], lines) if uploads else None, lines)
    return results


def totals(overview):
    return {figure.figure_id: figure for figure in overview.totals}


@pytest.mark.parametrize("name", WORKBOOKS)
def test_each_export_saves_with_no_question(saved, name):
    location, overview, _ = saved[name]
    assert location.startswith("/sales/"), f"stopped on the check page: {location}"
    assert overview is not None


@pytest.mark.parametrize("name", WORKBOOKS)
def test_saved_totals_equal_the_exports_own_cells(saved, name):
    _, overview, lines = saved[name]
    want = file_sums(name)["all"]
    t = totals(overview)
    assert t["net_sales"].value == want["Net Revenue"]
    assert abs(t["refunds"].value) == want["Refunds"]
    assert t["discounts"].value == want["Discounts"]
    assert t["shipping"].value == want["Shipping Revenue"]
    assert len({line.item for line in lines if line.item}) == want["items"]


@pytest.mark.parametrize("name", WORKBOOKS)
def test_monthly_net_sales_equal_the_export_and_the_matching_profit_and_loss(saved, name):
    _, overview, _ = saved[name]
    months = {row.label: row.amount for row in overview.by_month}
    sums = file_sums(name)
    assert {m: sums[m]["Net Revenue"] for m in sums if m != "all"} == months
    assert pl_net_revenue(name) == months


@pytest.mark.parametrize("name", WORKBOOKS)
def test_the_shipping_label_says_whether_net_sales_includes_it(saved, name):
    _, overview, _ = saved[name]
    label = totals(overview)["shipping"].label
    if file_sums(name)["all"]["Shipping Revenue"]:
        assert label == "Shipping charged (included in net sales)"
    else:
        assert label == "Shipping charged (kept separate)"

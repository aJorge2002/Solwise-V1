"""Six synthetic P&L workbooks (owner's final P&L test run, 2026-10-19) go from upload to a saved report with no input,
and every figure Solwise saves equals the line the workbook itself prints, month by month.

Expected values are read here from the workbook's own printed rows with plain Decimal arithmetic, never from Solwise's
calculation code. The files differ on purpose: account codes or none, refunds/discounts/credits/allowances as negative
revenue lines, an "Other income and expenses" heading, a "6-month total" or "12M Total" column, notes beside the table.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest
from test_financial_upload_web import FinEnv

from gambit.spreadsheet import xlsx

FILES = Path(__file__).resolve().parent / "fixtures" / "pl_workbooks"
WORKBOOKS = sorted(p.name for p in FILES.glob("*.xlsx"))
PRINTED = {"net revenue": "net_revenue", "total cost of goods sold": "cost_of_goods_sold", "total cogs": "cost_of_goods_sold",
           "gross profit": "gross_profit", "total operating expenses": "operating_expenses",
           "operating income": "operating_profit", "operating profit loss": "operating_profit",
           "net profit loss": "net_profit", "income tax expense": "tax_expense", "entity income tax expense": "tax_expense",
           "other income": "other_income", "interest expense": "other_expenses"}


def _key(label: str) -> str:
    label = re.sub(r"^\s*\d+\s*\W*\s*", "", label).lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", label).strip()


def printed_figures(path: Path) -> dict[str, list[Decimal]]:
    """The workbook's own figures per month: its printed results, and its revenue lines split by sign."""
    rows = list(csv.reader(io.StringIO(xlsx.sheet_to_csv(path.read_bytes(), 0).decode("utf-8"))))
    head = next(i for i, r in enumerate(rows) if r and r[0].lower().startswith("account"))
    months = [c for c, text in enumerate(rows[head]) if re.fullmatch(r"\w{3}-\d\d|\d{4}-\d\d", text.strip())]
    out: dict[str, list[Decimal]] = {"total_revenue": [Decimal(0)] * len(months),
                                     "revenue_adjustments": [Decimal(0)] * len(months)}
    section = None
    for r in rows[head + 1:]:
        if not r or not r[0].strip():
            continue
        key = _key(r[0])
        values = [Decimal(r[c]) if r[c].strip() else None for c in months]
        if all(v is None for v in values):
            section = key
            continue
        if key in PRINTED:
            out[PRINTED[key]] = values
        if section == "revenue" and key != "net revenue":
            for i, v in enumerate(values):
                out["revenue_adjustments" if v < 0 else "total_revenue"][i] += abs(v)
    return out


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    """Each workbook uploaded once with auto-save on (the live setting): {name: (location, report or None)}.

    A module fixture runs before conftest's per-test isolation, so it points every store at its own folder itself; without
    this the sales, sources and session stores would use the real app-data folder."""
    results = {}
    with pytest.MonkeyPatch.context() as mp:
        private = tmp_path_factory.mktemp("private-dbs")
        for env_name, file_name in (("AI", "ai_usage"), ("BOOKS", "books"), ("SALES", "sales"), ("SESSIONS", "sessions"),
                                    ("CHAT", "chat"), ("BALANCE", "balance"), ("DOCUMENTS", "documents"),
                                    ("SOURCES", "sources")):
            mp.setenv(f"GAMBIT_{env_name}_DB_PATH", str(private / f"{file_name}.db"))
        _upload_all(tmp_path_factory, results)
        results["_private"] = private
    return results


def _upload_all(tmp_path_factory, results):
    for name in WORKBOOKS:
        tmp = tmp_path_factory.mktemp(name.split("_")[0])
        env = FinEnv(tmp, extra_env={"GAMBIT_AUTO_SAVE": "on"})
        client = env.signed_in("owner@test.co")
        with (FILES / name).open("rb") as handle:
            response = client.post("/financials/upload", data={
                "csrf": env.csrf(client), "return_to": "dashboard", "business_label": "", "file": (handle, name)},
                content_type="multipart/form-data")
        location = response.headers.get("Location", "")
        report = None
        if "/financials/batch/" in location:
            # 2026-10-19: a workbook that also holds a balance sheet and a cash flow saves each as its own report (a batch). The
            # P&L is still the one report in books.db; the others are checked in test_the_statements_beside_the_pl_are_saved_too.
            with sqlite3.connect(tmp / "books.db") as conn:
                ids = [row[0] for row in conn.execute("SELECT id FROM reports")]
            if len(ids) == 1:
                location = f"/financials/reports/{ids[0]}"
            results[name + ":batch"] = tmp
        if "/financials/reports/" in location:
            report_id = location.rsplit("/", 1)[-1].split("?", 1)[0]
            with sqlite3.connect(tmp / "books.db") as conn:
                report = json.loads(conn.execute("SELECT report_json FROM reports WHERE id = ?", (report_id,)).fetchone()[0])
        results[name] = (location, report)


@pytest.mark.parametrize("name", WORKBOOKS)
def test_each_workbook_saves_with_no_question_and_no_blocking_issue(saved, name):
    location, report = saved[name]
    assert "/financials/reports/" in location, f"stopped on the check page: {location}"
    assert report["result_status"] == "complete"
    assert not [i for i in report["validation_summary"]["issues"] if i["severity"] == "error"]


@pytest.mark.parametrize("name", WORKBOOKS)
def test_every_saved_figure_equals_the_workbooks_printed_line(saved, name):
    _, report = saved[name]
    periods = sorted({m["period_id"] for m in report["metrics"] if m["period_id"]})
    got = {(m["formula_id"].split(".")[0], m["period_id"]): m for m in report["metrics"]
           if m["comparison_period_id"] is None and m["subject"] is None and m["period_id"]}
    wrong = []
    for metric, values in printed_figures(FILES / name).items():
        assert len(values) == len(periods)
        for period_id, want in zip(periods, values):
            m = got[(metric, period_id)]
            have = Decimal(m["value"]) if m["status"] == "ok" else None
            if have != want:
                wrong.append((metric, period_id, str(want), m["value"], m["status"]))
    assert wrong == []


@pytest.mark.parametrize("name", WORKBOOKS)
def test_every_stated_total_reconciles(saved, name):
    _, report = saved[name]
    checks = [m for m in report["metrics"] if m["formula_id"].startswith("reconciliation_check")]
    assert checks and all(m["status"] == "ok" and m["value"] in (True, "true") for m in checks)


def test_the_statements_beside_the_pl_are_saved_too(saved):
    """HarborPine holds a P&L, a balance sheet and a cash flow (2026-10-19): all three are saved, each as its own kind."""
    assert "HarborPine_Financial_Statements.xlsx:batch" in saved
    private = saved["_private"]
    with sqlite3.connect(private / "balance.db") as conn:
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        rows = sum(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables)
    assert rows == 1
    with sqlite3.connect(private / "documents.db") as conn:
        kinds = [row[0] for row in conn.execute("SELECT kind FROM documents")]
    assert kinds == ["cashflow"]

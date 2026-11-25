"""Balance sheet public API, findings and report dict (plan task 5)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from gambit.balance import BalanceOptions, analyze_balance_sheet, to_dict

FIX = Path(__file__).parent / "fixtures" / "balance_sheet"
PACKAGE = Path(__file__).parent.parent / "src" / "gambit" / "balance"
CAUSAL = re.compile(r"\b(because|caused|due to|as a result of|leading to)\b", re.IGNORECASE)


def fixture(name: str, options: BalanceOptions | None = None):
    return analyze_balance_sheet((FIX / name).read_bytes(), options)


def text(body: str):
    return analyze_balance_sheet(body.encode("utf-8"))


def date(result, iso):
    return next(d for d in result.dates if d.as_at == iso)


def test_clean_fixtures_are_ready_with_no_findings_of_concern():
    xero = fixture("01_Xero_style_easy.csv")
    assert xero.status == "ready" and len(xero.dates) == 1 and not xero.questions
    assert xero.dates[0].findings == ()


def test_sage_september_reports_what_is_unavailable_and_what_to_supply():
    sage = fixture("03_Sage_Excel_style_hard.csv")
    sep = date(sage, "2026-09-30")
    assert sage.status == "ready" and sep.state == "partial"
    unavailable = [f for f in sep.findings if "cannot be calculated" in f.finding]
    assert len(unavailable) == 1
    assert "Other current assets" in unavailable[0].next_action and "2026-09-30" in unavailable[0].next_action
    assert date(sage, "2025-12-31").state == "analysed"


def test_missing_units_returns_questions_not_figures():
    result = text("Balance Sheet\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\n")
    assert result.status == "needs_clarification" and {q.id for q in result.questions} == {"currency"}
    assert [a.id for a in result.assumptions] == ["units"]   # 2026-10-15: units default to whole units, recorded not asked
    assert result.dates == ()
    answered = analyze_balance_sheet(
        b"Balance Sheet\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\n", BalanceOptions(unit_scale=1, currency="USD"))
    assert answered.status == "ready"


def test_rejected_files_carry_a_plain_reason_and_no_figures():
    for data in (b"", b"Profit and Loss\nAccount,Jan 2026\nSales,100\n"):
        result = analyze_balance_sheet(data)
        assert result.status == "rejected" and result.reject_reason and result.dates == ()


def test_negative_working_capital_is_a_finding_with_figures_and_no_causal_claim():
    result = text(
        "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\n"
        "LIABILITIES\nCurrent Liabilities\nPayables,150\n")
    findings = date(result, "2026-09-30").findings
    wc = [f for f in findings if "current liabilities exceed current assets" in f.finding.lower()]
    assert len(wc) == 1
    assert "100" in wc[0].evidence and "150" in wc[0].evidence
    assert wc[0].next_action and wc[0].uncertainty and wc[0].impact
    assert not any(CAUSAL.search(" ".join((f.finding, f.impact, f.next_action, f.uncertainty))) for f in findings)


def test_a_falling_current_ratio_between_dates_is_a_finding_on_the_later_date():
    result = text(
        "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026,31 Dec 2025\nASSETS\nCurrent Assets\nCash,60,100\n"
        "LIABILITIES\nCurrent Liabilities\nPayables,50,50\n")
    findings = date(result, "2026-09-30").findings
    assert any("current ratio fell" in f.finding.lower() for f in findings)
    assert not any("current ratio fell" in f.finding.lower() for f in date(result, "2025-12-31").findings)


def test_negative_equity_is_a_finding():
    result = text(
        "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\n"
        "LIABILITIES\nCurrent Liabilities\nPayables,150\nEQUITY\nCapital,-50\n")
    assert any("equity is negative" in f.finding.lower() for f in date(result, "2026-09-30").findings)


def test_an_unbalanced_sheet_gets_a_blocking_finding_and_no_adjusted_figures():
    result = text(
        "Balance Sheet (USD, whole dollars)\nAccount,30 Sep 2026\nASSETS\nCurrent Assets\nCash,100\n"
        "Non-current Assets\nEquipment,0\nLIABILITIES\nCurrent Liabilities\nPayables,0\nNon-current Liabilities\nLoan,0\n"
        "EQUITY\nCapital,90\n")
    d = date(result, "2026-09-30")
    assert d.state == "blocked" and any("does not balance" in f.finding.lower() for f in d.findings)


def test_report_dict_is_plain_json_with_money_as_text_and_no_floats():
    data = to_dict(fixture("02_QuickBooks_style_medium.csv"))
    json.dumps(data)  # only str, int, bool, None, list, dict

    def walk(node):
        assert not isinstance(node, float)
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    sep = next(d for d in data["dates"] if d["as_at"] == "2026-09-30")
    assert sep["sections"]["current_asset"] == "173000.00" and sep["metrics"]["current_ratio"]["value"] == "2.162500"
    assert sep["metrics"]["current_ratio"]["exact"] == "173000/80000"
    assert data["schema_version"] == "gambit.balance.report.v1"
    assert any(c["metric"] == "working_capital" and c["change"] == "18000.00" for c in data["changes"])


def test_package_has_no_floats_and_no_web_storage_or_network_imports():
    forbidden = re.compile(r"\bfloat\b|gambit\.web|books_store|sales_store|urllib|socket|requests|http\.client|import os\b|subprocess")
    for path in PACKAGE.glob("*.py"):
        code = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
        assert not forbidden.search(code), f"{path.name}: {forbidden.search(code).group(0)}"

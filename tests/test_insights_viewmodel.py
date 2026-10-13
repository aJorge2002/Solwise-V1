"""The dashboard view model: KPIs, chart geometry, ranked findings and evidence, built only from a verified
report. No float arithmetic, and a missing value is shown as unavailable, never as zero."""

from __future__ import annotations

import ast
from pathlib import Path

from insights_support import DECLINING, LOSS, NO_COGS, report_for

from gambit.books.demo import SAMPLE_CSV
from gambit.insights import viewmodel
from gambit.insights.patterns import notable_patterns
from gambit.insights.viewmodel import PLOT_TOP, build_dashboard


def dash(data, interpretation=None):
    report = report_for(data)
    return build_dashboard(report, notable_patterns(report), interpretation)


def test_the_kpi_cards_show_the_latest_period_and_the_engines_own_change():
    d = dash(SAMPLE_CSV.read_bytes())
    cards = {c["label"]: c for c in d["kpis"]}
    assert d["latest_period"] == "2024-01-01 to 2024-12-31"
    assert cards["Net revenue"]["display"] == "$109,500.00" and cards["Net revenue"]["change"] == "+15.26% vs 2023-01-01 to 2023-12-31"
    assert cards["Total expenses (before tax)"]["display"] == "$75,500.00"
    assert cards["Operating profit"]["display"] == "$34,000.00" and cards["Net profit"]["display"] == "$27,500.00"
    assert cards["Net margin"]["display"] == "25.11%" and cards["Gross margin"]["display"] == "62.10%"
    assert all(c["available"] for c in cards.values())


def test_an_unavailable_metric_is_labelled_unavailable_with_its_reason_never_zero():
    d = dash(NO_COGS)
    gross = next(c for c in d["kpis"] if c["label"] == "Gross profit") if any(c["label"] == "Gross profit" for c in d["kpis"]) else None
    cards = {c["label"]: c for c in d["kpis"]}
    margin = cards["Gross margin"]
    assert margin["available"] is False and margin["display"] == "Not available"
    assert "$0.00" not in margin["display"] and margin["reason"]
    assert gross is None or gross["available"] is False


def test_the_period_chart_uses_integer_geometry_and_a_loss_hangs_below_the_axis():
    d = dash(LOSS)
    chart = d["period_chart"]
    bars = [b for group in chart["groups"] for b in group["bars"]]
    assert bars and all(isinstance(v, int) for b in bars for v in (b["x"], b["y"], b["width"], b["height"]))
    loss = next(b for b in bars if b["series"] == "Net profit" and b["period"] == "2024-01-01 to 2024-12-31")
    gain = next(b for b in bars if b["series"] == "Net profit" and b["period"] == "2023-01-01 to 2023-12-31")
    assert loss["display"] == "-$10,000.00" and loss["negative"] is True and loss["y"] >= chart["baseline"]
    assert gain["negative"] is False and gain["y"] + gain["height"] == chart["baseline"]
    tallest = max(b["height"] for b in bars)
    assert tallest <= chart["plot_height"]
    # every bar stays inside the plot, however the gains and losses mix
    assert all(PLOT_TOP <= b["y"] and b["y"] + b["height"] <= PLOT_TOP + chart["plot_height"] for b in bars)
    revenue = next(b for b in bars if b["series"] == "Net revenue" and b["period"] == "2023-01-01 to 2023-12-31")
    expenses = next(b for b in bars if b["series"] == "Total expenses" and b["period"] == "2023-01-01 to 2023-12-31")
    assert revenue["height"] > expenses["height"] > 0


def test_every_chart_has_a_table_alternative_with_the_same_figures():
    d = dash(DECLINING)
    table = d["period_chart"]["table"]
    assert table["header"] == ["Period", "Net revenue", "Total expenses", "Net profit"]
    assert table["rows"][0] == ["2023-01-01 to 2023-12-31", "$100,000.00", "$70,000.00", "$30,000.00"]
    assert table["rows"][1] == ["2024-01-01 to 2024-12-31", "$90,000.00", "$85,000.00", "$5,000.00"]


def test_the_expense_chart_lists_groups_largest_first_with_share_and_proportional_bars():
    d = dash(DECLINING)
    groups = d["expense_chart"]["groups"]
    assert [g["label"] for g in groups] == ["Materials (cogs)", "Payroll (opex)", "Marketing (opex)"]
    assert groups[0]["display"] == "$45,000.00" and groups[0]["share"] == "52.94%" and groups[0]["percent_width"] == 100
    assert groups[1]["percent_width"] == 66 and groups[2]["percent_width"] == 22  # 30,000/45,000 and 10,000/45,000
    assert d["expense_chart"]["period"] == "2024-01-01 to 2024-12-31"


def test_findings_are_ranked_patterns_first_then_hypotheses_then_calculations_then_facts():
    d = dash(DECLINING)
    kinds = [f["kind"] for f in d["findings"]]
    assert kinds[0] == "pattern" and "pattern" in kinds
    order = ["pattern", "HYPOTHESIS", "CALCULATION", "VERIFIED_FACT"]
    assert kinds == sorted(kinds, key=order.index)
    assert d["findings"][0]["severity"] == "high"


def test_each_finding_exposes_its_calculations_and_source_rows():
    d = dash(DECLINING)
    finding = next(f for f in d["findings"] if f["kind"] == "pattern" and "Net revenue fell" in f["text"])
    assert finding["calculations"] and all(c["value"] and c["period"] for c in finding["calculations"])
    assert finding["evidence"] and all(e["source_ref"].startswith("csv:row ") for e in finding["evidence"])
    assert {"account", "category", "amount"} <= set(finding["evidence"][0])
    assert any(c["formula"] for c in finding["calculations"])


def test_missing_information_and_validation_notes_are_surfaced_as_warnings():
    d = dash(NO_COGS)
    assert d["warnings"] and any("cost of goods sold" in w["text"].lower() for w in d["warnings"])
    assert d["status"] == "partial"


def test_a_complete_report_with_no_gaps_has_no_warnings_but_keeps_its_limits():
    d = dash(SAMPLE_CSV.read_bytes())
    assert d["warnings"] == [] and d["status"] == "complete"
    assert any("unaudited" in text for text in d["limitations"])


def test_the_view_model_does_no_float_arithmetic():
    tree = ast.parse(Path(viewmodel.__file__).read_text(encoding="utf-8"))
    floats = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, float)]
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "float"]
    divs = [n for n in ast.walk(tree) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)]
    assert floats == [] and calls == [] and divs == []

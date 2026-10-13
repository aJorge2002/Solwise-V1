"""Phase 3 financial engine: findings, evidence traceability and the versioned JSON report."""

from __future__ import annotations

import copy
import json
import re
from dataclasses import replace

import pytest

from books_support import FIXTURES, build, load, pnl_rows, round_ratio, row
from gambit.books.contracts import FindingClass, FindingStatus, REPORT_SCHEMA_VERSION
from gambit.books.csv_reader import Limits
from gambit.books.findings import build_findings
from gambit.books.metrics import BASE_KEYS
from gambit.books.report import (
    analyze_csv,
    analyze_to_report,
    build_report,
    find_reference_problems,
    to_json,
)

FIXED = "2025-01-01T00:00:00+00:00"
FIXTURE_NAMES = [
    "valid_period_a.csv", "valid_period_b.csv", "valid_two_periods.csv", "missing_values.csv",
    "explicit_zeros.csv", "repeated_lines.csv", "incorrect_totals.csv", "unsupported_currency.csv",
    "mismatched_periods.csv", "ambiguous_categories.csv", "malformed.csv",
]
TOP_LEVEL_KEYS = [
    "schema_version", "business_label", "generated_at", "result_status", "snapshot",
    "reporting_periods", "validation_summary", "metrics", "findings", "missing_information",
    "provenance_summary", "explanation", "limitations",
]


def report_for(name: str, **kwargs):
    analysis = analyze_csv(load(name))
    return analysis, build_report(analysis, business_label="Test Co", generated_at=FIXED, **kwargs)


def walk(value):
    yield value
    if isinstance(value, dict):
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def issue_codes(report) -> list[str]:
    return [i["error_code"] for i in report["validation_summary"]["issues"]]


# ---------------------------------------------------------------- schema and serialisation


def test_report_has_the_documented_top_level_shape():
    _, report = report_for("valid_two_periods.csv")
    assert list(report) == TOP_LEVEL_KEYS
    assert report["schema_version"] == REPORT_SCHEMA_VERSION == "gambit.books.report.v1"
    assert report["generated_at"] == FIXED and report["business_label"] == "Test Co"
    assert set(report["metrics"][0]) == {
        "id", "formula_id", "label", "period_id", "comparison_period_id", "subject", "value_kind",
        "value", "value_exact", "unit", "status", "evidence_refs", "reason", "missing",
    }
    assert set(report["findings"][0]) == {
        "id", "classification", "status", "text", "metric_ids", "evidence_refs", "limitations",
    }


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_no_binary_float_reaches_any_report_and_amounts_are_exact_strings(name):
    _, report = report_for(name)
    assert not [v for v in walk(report) if isinstance(v, float)]
    for metric in report["metrics"]:
        if metric["status"] == "ok" and metric["value_kind"] == "money":
            assert re.fullmatch(r"-?\d+\.\d{2}", metric["value"]), metric
        if metric["status"] == "ok" and metric["value_kind"] == "ratio":
            assert re.fullmatch(r"-?\d+\.\d{6}", metric["value"]), metric
            # full precision is kept; the 6-place value is its half-even rounding
            numerator, denominator = metric["value_exact"].split("/")
            assert re.fullmatch(r"-?\d+", numerator) and re.fullmatch(r"[1-9]\d*", denominator)
            assert round_ratio(int(numerator), int(denominator)) == metric["value"]
        else:
            assert metric["value_exact"] is None, metric
        if metric["status"] != "ok" and metric["value_kind"] != "flag":
            assert metric["value"] is None  # no number is shown when it was not established
        if metric["status"] == "failed":
            assert metric["value"] is False  # a failed check is an explicit "no", never a value


def test_report_json_is_reproducible_and_matches_the_stored_golden_report():
    analysis = analyze_csv(load("valid_two_periods.csv"))
    first = to_json(build_report(analysis, business_label="Sample Co (synthetic data)", generated_at=FIXED))
    again = analyze_csv(load("valid_two_periods.csv"))
    second = to_json(build_report(again, business_label="Sample Co (synthetic data)", generated_at=FIXED))
    assert first == second and again.metrics == analysis.metrics
    golden = (FIXTURES / "expected_two_period_report.json").read_bytes()
    assert b"\r" not in golden
    assert json.loads(first) == json.loads(golden)
    assert first.encode("utf-8") == golden  # byte-for-byte, so the artifact is stable across platforms


def test_json_round_trips_losslessly():
    _, report = report_for("valid_two_periods.csv")
    assert json.loads(to_json(report)) == report


def test_analyze_to_report_is_the_same_pipeline():
    data = load("valid_period_a.csv")
    assert analyze_to_report(data, business_label="X", generated_at=FIXED) == build_report(
        analyze_csv(data), business_label="X", generated_at=FIXED)


def test_business_label_is_cleaned_and_bounded():
    analysis = analyze_csv(load("valid_period_a.csv"))
    assert build_report(analysis, business_label="  Acme \n\x07Co\u202e  ")["business_label"] == "Acme Co"
    assert build_report(analysis, business_label="")["business_label"] == "Unnamed business"
    assert len(build_report(analysis, business_label="x" * 500)["business_label"]) == 80


# ---------------------------------------------------------------- evidence and provenance


@pytest.mark.parametrize("name", FIXTURE_NAMES)
def test_every_report_has_only_real_evidence_references(name):
    _, report = report_for(name)
    assert find_reference_problems(report) == []


def test_every_computed_value_names_its_formula_snapshot_period_and_source_rows():
    _, report = report_for("valid_two_periods.csv")
    lines = report["provenance_summary"]["lines"]
    formulas = report["provenance_summary"]["formulas"]
    assert report["snapshot"]["snapshot_id"].startswith("snap_")
    net_profit = next(m for m in report["metrics"] if m["formula_id"] == "net_profit.v1" and m["period_id"].endswith("2023-12-31"))
    assert net_profit["formula_id"] in formulas and formulas[net_profit["formula_id"]]["expression"]
    revenue = next(m for m in report["metrics"] if m["id"].startswith("total_revenue.v1:P2023"))
    assert revenue["evidence_refs"] == ["line:L00002", "line:L00003"]
    assert lines["L00002"] == {
        "source_ref": "csv:row 2", "period_id": "P2023-01-01_2023-12-31", "account": "Product sales",
        "subcategory": "Product sales", "original_category": "Revenue", "category": "revenue",
        "suggested_categories": [], "mapping_status": "mapped", "line_role": "detail",
        "value_state": "present", "validation_status": "valid", "amount": "80000.00", "currency": "USD",
    }
    assert report["provenance_summary"]["source"]["owner_confirmation"] == "not_confirmed"


def test_tampered_reports_are_caught():
    _, report = report_for("valid_two_periods.csv")

    missing_line = copy.deepcopy(report)
    del missing_line["provenance_summary"]["lines"]["L00002"]
    assert any("L00002" in p for p in find_reference_problems(missing_line))

    invented = copy.deepcopy(report)
    invented["metrics"][0]["evidence_refs"].append("line:L99999")
    assert any("L99999" in p for p in find_reference_problems(invented))

    untraced = copy.deepcopy(report)
    untraced["metrics"][0]["evidence_refs"] = []
    assert any("traces to no source line" in p for p in find_reference_problems(untraced))

    weakened = copy.deepcopy(report)
    verified = next(f for f in weakened["findings"] if f["status"] == "verified" and f["metric_ids"])
    target = next(m for m in weakened["metrics"] if m["id"] == verified["metric_ids"][0])
    target["status"] = "missing"
    assert any("is verified but" in p for p in find_reference_problems(weakened))

    dangling = copy.deepcopy(report)
    dangling["findings"][0]["metric_ids"].append("net_profit.v1:P1999")
    assert any("unknown metric" in p for p in find_reference_problems(dangling))

    no_evidence = copy.deepcopy(report)
    no_evidence["findings"][0]["evidence_refs"] = []
    assert any("cites no evidence" in p for p in find_reference_problems(no_evidence))


def test_a_finding_whose_inputs_cannot_be_traced_is_not_marked_verified():
    analysis = analyze_csv(load("valid_period_a.csv"))
    stripped = [
        replace(m, inputs=()) if m.formula_id.rsplit(".", 1)[0] in BASE_KEYS else m
        for m in analysis.metrics
    ]
    findings = build_findings(analysis.snapshot, stripped, analysis.blocked)
    calculations = [f for f in findings if f.classification is FindingClass.CALCULATION]
    assert calculations and all(f.status is FindingStatus.INCOMPLETE for f in calculations)
    intact = build_findings(analysis.snapshot, list(analysis.metrics), analysis.blocked)
    assert all(f.status is FindingStatus.VERIFIED for f in intact if f.classification is FindingClass.CALCULATION)


# ---------------------------------------------------------------- findings


def test_valid_report_has_facts_calculations_and_a_labelled_hypothesis():
    _, report = report_for("valid_two_periods.csv")
    by_class: dict[str, list[dict]] = {}
    for finding in report["findings"]:
        by_class.setdefault(finding["classification"], []).append(finding)
    assert {"VERIFIED_FACT", "CALCULATION", "HYPOTHESIS"} <= set(by_class)
    assert "MISSING_INFORMATION" not in by_class
    for finding in by_class["VERIFIED_FACT"] + by_class["CALCULATION"]:
        assert finding["status"] == "verified" and finding["evidence_refs"]
    (hypothesis,) = by_class["HYPOTHESIS"]
    assert hypothesis["status"] == "unverified" and "not an established cause" in hypothesis["text"]
    assert "Materials and supplies (cogs)" in hypothesis["text"]  # the largest increase: +$5,000.00
    assert any("not a verified cause" in sentence for sentence in report["explanation"])


def test_revenue_and_profit_are_reported_separately():
    _, report = report_for("valid_period_a.csv")
    texts = [f["text"] for f in report["findings"]]
    assert any("Revenue is not profit" in t for t in texts)
    assert any("net profit" in t.lower() and "$24,000.00" in t for t in texts)
    assert any("net revenue was $95,000.00" in t for t in texts)
    assert not any("net profit" in t.lower() and "$100,000.00" in t for t in texts)


def test_every_finding_discloses_that_it_is_unaudited():
    for name in FIXTURE_NAMES:
        _, report = report_for(name)
        for finding in report["findings"]:
            assert any("not been audited" in lim or "No financial values were read" in lim
                       for lim in finding["limitations"]), (name, finding["id"])
    assert any("unaudited" in lim for lim in report_for("valid_period_a.csv")[1]["limitations"])


def test_missing_information_is_explicit():
    analysis, report = report_for("missing_values.csv")
    assert report["result_status"] == "partial"
    entries = {e["requirement"]: e for e in report["missing_information"]}
    assert {"cost_of_goods_sold", "other_expenses"} <= set(entries)
    assert "Gross profit" in entries["cost_of_goods_sold"]["affects"]
    assert "Net profit" in entries["other_expenses"]["affects"]
    findings = report["findings"]
    gap = [f for f in findings if f["classification"] == "MISSING_INFORMATION"]
    assert gap and all(f["status"] == "incomplete" for f in gap)
    assert not any("net profit" in f["text"].lower() and f["classification"] == "CALCULATION" for f in findings)
    assert not any(f["classification"] == "CALCULATION" and "gross profit" in f["text"].lower() for f in findings)
    assert {"BLANK_AMOUNT", "RECONCILIATION_SKIPPED"} <= set(issue_codes(report))
    assert report["validation_summary"]["blocks_calculation"] is False


def test_explicit_zeros_report_is_complete():
    _, report = report_for("explicit_zeros.csv")
    assert report["result_status"] == "complete" and report["missing_information"] == []
    assert issue_codes(report) == ["NO_STATED_TOTALS"]


def test_repeated_lines_report_is_complete_with_no_duplicate_issue():
    _, report = report_for("repeated_lines.csv")
    assert report["result_status"] == "complete"
    assert not [c for c in issue_codes(report) if c.startswith("DUPLICATE")]


def test_incorrect_totals_report_is_blocked_with_no_numbers():
    _, report = report_for("incorrect_totals.csv")
    assert report["result_status"] == "blocked" and report["snapshot"]["validation_state"] == "blocked"
    assert issue_codes(report).count("RECONCILIATION_MISMATCH") == 2
    assert report["reporting_periods"][0]["status"] == "blocked"
    assert all(f["classification"] == "MISSING_INFORMATION" for f in report["findings"])
    assert not [m for m in report["metrics"] if m["status"] == "ok" and m["value_kind"] != "flag"]
    assert "No results could be calculated" in " ".join(report["explanation"])


def test_unsupported_currency_report_is_blocked():
    _, report = report_for("unsupported_currency.csv")
    assert report["result_status"] == "blocked"
    assert issue_codes(report).count("UNSUPPORTED_CURRENCY") == 7
    assert report["snapshot"]["currency"] is None


def test_mismatched_periods_report_is_partial_and_explains_the_refusal():
    _, report = report_for("mismatched_periods.csv")
    assert report["result_status"] == "partial"
    assert [p["status"] for p in report["reporting_periods"]] == ["analyzed", "analyzed"]
    assert "UNSUPPORTED_COMPARISON" in issue_codes(report)
    refusals = [f for f in report["findings"] if "cannot be compared" in f["text"]]
    assert refusals and refusals[0]["classification"] == "MISSING_INFORMATION"
    assert sum(1 for f in report["findings"] if "net profit" in f["text"].lower()
               and f["classification"] == "CALCULATION") == 2


def test_ambiguous_categories_are_listed_with_their_candidates():
    _, report = report_for("ambiguous_categories.csv")
    assert report["result_status"] == "blocked"
    codes_found = issue_codes(report)
    assert codes_found.count("AMBIGUOUS_CATEGORY") == 2 and codes_found.count("UNMAPPED_CATEGORY") == 1
    lines = report["provenance_summary"]["lines"]
    payroll = lines["L00005"]
    assert payroll["mapping_status"] == "suggested" and payroll["category"] is None
    assert payroll["original_category"] == "Payroll"
    assert payroll["suggested_categories"] == ["opex", "cogs"]
    assert lines["L00007"]["mapping_status"] == "unmapped"


def test_malformed_file_reports_a_structural_error_without_echoing_content():
    _, report = report_for("malformed.csv")
    assert report["result_status"] == "blocked" and report["snapshot"] is None
    assert issue_codes(report) == ["MALFORMED_CSV"]
    assert report["provenance_summary"]["lines"] == {} and report["metrics"] == []
    assert "Product sales" not in to_json(report)
    assert report["findings"][0]["classification"] == "MISSING_INFORMATION"


def test_row_content_never_leaks_into_structural_errors():
    canary = "ZZ-CANARY-ZZ"
    data = build([row("A", "Revenue", "1.00")[:-3] + [canary]])
    report = analyze_to_report(data, generated_at=FIXED)
    assert issue_codes(report) == ["MALFORMED_ROW"]
    assert canary not in to_json(report)


def test_oversized_input_is_refused_before_parsing():
    report = analyze_to_report(load("valid_period_a.csv"), generated_at=FIXED, limits=Limits(max_bytes=100))
    assert issue_codes(report) == ["INPUT_TOO_LARGE"] and report["result_status"] == "blocked"


def test_unknown_accounting_basis_is_disclosed_as_missing_information():
    rows = pnl_rows(revenue=10_000_00, adjustments=0, cogs=0, opex=0, other_income=0,
                    other_expense=0, tax=0, basis="")
    report = analyze_to_report(build(rows), generated_at=FIXED)
    assert report["reporting_periods"][0]["accounting_basis"] == "unknown"
    assert any(e["requirement"] == "accounting_basis" for e in report["missing_information"])
    assert any("accounting basis" in f["text"] and f["classification"] == "MISSING_INFORMATION"
               for f in report["findings"])
    assert any("accounting basis" in lim for f in report["findings"] for lim in f["limitations"])


def test_header_only_and_empty_files_are_blocked_reports():
    assert analyze_to_report(b"", generated_at=FIXED)["result_status"] == "blocked"
    assert analyze_to_report(build([]), generated_at=FIXED)["result_status"] == "blocked"
    all_bad_dates = build([row("Sales", "Revenue", "1.00", start="nope", end="nope")])
    report = analyze_to_report(all_bad_dates, generated_at=FIXED)
    assert report["result_status"] == "blocked" and report["findings"][0]["classification"] == "MISSING_INFORMATION"

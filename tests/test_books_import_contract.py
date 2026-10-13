"""M4.1 importer: the integration contract with gambit.books and books_store.

These tests pin what Claude's Flask integration relies on: canonical CSV the engine reads exactly,
engine line ids that join back to the uploaded cells, byte-for-byte passthrough of existing files,
JSON-safe results, deterministic output, and the answer round trip.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from gambit.books.contracts import Category, MappingStatus, StatedMeasure
from gambit.books.csv_reader import read_csv
from gambit.books.mapping import map_category
from gambit.books.report import analyze_csv, build_report
from gambit.books_import import ImportOptions, ImportStatus, import_statement, options_with_answers
from gambit.books_import.contracts import CANONICAL_CATEGORY_TEXT, CANONICAL_HEADER, OVERRIDE_VALUES
from gambit.books_store.service import BooksService
from gambit.books_store.sqlite_repository import SQLiteBooksRepository

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "books_import"
ENGINE_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "books"
FIXED = "2025-01-01T00:00:00+00:00"
OWNER = "00000000-0000-4000-8000-00000000000a"
ZEROS = frozenset({"revenue_adjustment", "cogs", "other_income", "other_expense", "tax"})
READY_CASES = {
    "accounting_export_single.csv": ImportOptions(currency="USD", unit_scale=1),
    "accounts_by_period.csv": ImportOptions(unit_scale=1),
    "periods_by_category.csv": ImportOptions(currency="USD", unit_scale=1),
    "long_variant.csv": ImportOptions(unit_scale=1),
    "missing_categories.csv": ImportOptions(currency="USD", unit_scale=1, declared_zero_categories=ZEROS),
    "repeated_rows.csv": ImportOptions(currency="USD", unit_scale=1, declared_zero_categories=ZEROS - {"cogs"}),
    "costs_negative.csv": ImportOptions(currency="USD", unit_scale=1, costs_are_negative=True,
                                        declared_zero_categories={"revenue_adjustment", "other_income", "other_expense"}),
}


def ready(name: str):
    result = import_statement((FIXTURES / name).read_bytes(), READY_CASES[name])
    assert result.status is ImportStatus.READY, (name, result.issues, result.clarifications)
    return result


def walk(value):
    yield value
    if isinstance(value, dict):
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from walk(item)


def test_every_canonical_category_text_maps_back_to_the_same_engine_category():
    for target, text in CANONICAL_CATEGORY_TEXT.items():
        mapping = map_category(text)
        assert mapping.status is MappingStatus.MAPPED and mapping.category == target, text
    assert set(CANONICAL_CATEGORY_TEXT) == set(Category) | set(StatedMeasure)
    assert set(OVERRIDE_VALUES) == {str(t) for t in CANONICAL_CATEGORY_TEXT} | {"ignore"}


@pytest.mark.parametrize("name", sorted(READY_CASES))
def test_canonical_output_is_engine_input_with_the_documented_header(name):
    result = ready(name)
    table = read_csv(result.canonical_csv)
    assert table.headers == CANONICAL_HEADER and table.unrecognized_headers == ()
    assert len(table.rows) == len(result.records)
    assert b"\r" not in result.canonical_csv


@pytest.mark.parametrize("name", sorted(READY_CASES))
def test_engine_line_ids_join_back_to_the_uploaded_cells(name):
    result = ready(name)
    report = build_report(analyze_csv(result.canonical_csv), generated_at=FIXED)
    lines = report["provenance_summary"]["lines"]
    lineage = result.lineage()
    assert set(lines) == set(lineage)
    for line_id, line in lines.items():
        record = lineage[line_id]
        assert line["source_ref"] == f"csv:row {record.canonical_row}"
        assert line["account"] == record.account
        assert line["amount"] == (Money_text(record.amount) if record.amount else None)
        if record.source is not None:
            assert record.source.ref and record.source.row >= 1


def Money_text(amount: str) -> str:  # the engine writes amounts with exactly two decimals for USD
    from decimal import Decimal

    return format(Decimal(amount).quantize(Decimal("0.01")), "f")


@pytest.mark.parametrize("name", sorted(READY_CASES))
def test_no_value_is_invented(name):
    result = ready(name)
    for record in result.records:
        if record.mapping_basis == "declared_zero":
            assert record.source is None and record.amount == "0" and "declared by owner" in record.account
            continue
        assert record.source is not None  # every other number comes from a cell of the upload
        if record.value_state == "blank":
            assert record.amount == ""
        else:
            assert record.source.text.strip() != ""


def test_passthrough_gives_the_same_engine_report_as_the_original_upload():
    for path in sorted(ENGINE_FIXTURES.glob("*.csv")):
        data = path.read_bytes()
        result = import_statement(data)
        if not result.passthrough:
            continue
        assert result.canonical_csv is data or result.canonical_csv == data
        original = build_report(analyze_csv(data), generated_at=FIXED)
        imported = build_report(analyze_csv(result.canonical_csv), generated_at=FIXED)
        assert imported == original, path.name


def test_results_are_json_safe_and_deterministic():
    for name in READY_CASES:
        first = ready(name)
        second = ready(name)
        assert first.canonical_csv == second.canonical_csv
        assert first.to_dict() == second.to_dict()
        payload = json.dumps(first.to_dict())
        assert not [v for v in walk(json.loads(payload)) if isinstance(v, float)]


def test_rejected_and_unanswered_results_never_carry_engine_input():
    for name in ("conflicting_subtotal.csv", "ambiguous_labels.csv", "costs_negative.csv"):
        result = import_statement((FIXTURES / name).read_bytes(), ImportOptions(currency="USD", unit_scale=1))
        assert not result.ready and result.canonical_csv is None and result.records == ()


def test_answers_round_trip_through_options_with_answers():
    data = (FIXTURES / "ambiguous_labels.csv").read_bytes()
    first = import_statement(data)
    answers = {"periods:fiscal_year_end": "December", "category:payroll": "opex", "category:sundry": "ignore",
               "currency": "usd", "unit_scale": "1", "accounting_basis": "cash"}
    options = options_with_answers(None, first.clarifications, answers)
    assert options.currency == "USD" and options.unit_scale == 1 and options.accounting_basis == "cash"
    assert options.fiscal_year_end == 12  # one answer for every FY column (owner, 2026-10-12)
    second = import_statement(data, options)
    assert second.status is ImportStatus.READY
    zero = options_with_answers(options, second.clarifications, {q.id: "zero" for q in second.clarifications
                                                                 if q.kind == "missing_category"})
    third = import_statement(data, zero)
    assert not any(q.kind == "missing_category" for q in third.clarifications)
    analysis = analyze_csv(third.canonical_csv)
    # 60,000 - 0 - 0 = 60,000; - 12,000 payroll = 48,000; - 3,000 tax = 45,000 (Sundry left out)
    net = next(m for m in analysis.metrics if m.formula_id == "net_profit.v1")
    assert net.value.minor == 45_000_00


@pytest.mark.parametrize("answer", [{"category:payroll": "salary"}, {"periods:fiscal_year_end": "13"},
                                    {"unit_scale": "ten"}, {"periods:fiscal_year_end": "Smarch"}])
def test_bad_answers_are_refused(answer):
    first = import_statement((FIXTURES / "ambiguous_labels.csv").read_bytes())
    with pytest.raises(ValueError):
        options_with_answers(None, first.clarifications, answer)


@pytest.mark.parametrize("kwargs", [{"currency": "usd"}, {"unit_scale": 10}, {"unit_scale": True},
                                    {"accounting_basis": "modified"}, {"date_order": "YMD"},
                                    {"category_overrides": {"x": "profit"}}, {"row_roles": {0: "detail"}},
                                    {"period_overrides": {"x": (date(2024, 2, 1), date(2024, 1, 1))}},
                                    {"declared_zero_categories": {"net_profit"}}, {"calendar_periods": "yes"}])
def test_invalid_options_are_refused(kwargs):
    with pytest.raises(ValueError):
        ImportOptions(**kwargs)


def test_options_from_form_data():
    options = ImportOptions.from_dict({
        "currency": "USD", "unit_scale": "1000", "calendar_periods": "yes", "dash_is_zero": "no",
        "category_overrides": {"Payroll": "opex"}, "period_overrides": {"FY2024": "2024-01-01/2024-12-31"},
        "row_roles": {"7": "subtotal"}, "declared_zero_categories": ["tax"],
    })
    assert options.unit_scale == 1000 and options.calendar_periods is True and options.dash_is_zero is False
    assert options.category_overrides == {"payroll": "opex"} and options.row_roles == {7: "subtotal"}
    with pytest.raises(ValueError):
        ImportOptions.from_dict({"currency": "USD", "surprise": True})


def test_imported_statements_store_and_reload_through_books_store(tmp_path):
    service = BooksService(SQLiteBooksRepository(tmp_path / "books.db", clock=lambda: FIXED), clock=lambda: FIXED)
    workspace = service.create_workspace(OWNER, "Sample Co").workspace_id
    for name in sorted(READY_CASES):
        result = ready(name)
        outcome = service.analyze_and_save(OWNER, workspace, result.canonical_csv, business_label="Sample Co")
        assert outcome.saved and outcome.result_status in ("complete", "partial"), name
        stored = service.get_report(OWNER, outcome.report_id)
        assert stored == build_report(analyze_csv(result.canonical_csv), business_label="Sample Co", generated_at=FIXED)
        again = service.analyze_and_save(OWNER, workspace, ready(name).canonical_csv)
        assert again.duplicate and again.report_id == outcome.report_id  # same upload, same canonical bytes

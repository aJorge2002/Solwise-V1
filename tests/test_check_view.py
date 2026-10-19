"""M5.2 T4: the "Check your data" view, as a pure function of a held upload and the importer's result.

Every code the importer can produce is put into plain words (a test fails if a new one has none), the units example is
a real cell, the preview is bounded, lines are grouped, problems are split by how much they matter, and the reasons
"Looks right, analyse" is unavailable are listed."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pytest

from gambit.books_import import ImportOptions, import_statement
from gambit.books_import.contracts import Layout
from gambit.books_import.grid import read_grid
from gambit.books_import.labels import LONG_HEADER_ALIASES
from gambit.web import check_view as cv
from gambit.web.held_uploads import HeldUploads

ROOT = Path(__file__).resolve().parents[1]
IMPORTER = ROOT / "src" / "gambit" / "books_import"
FIXTURES = Path(__file__).parent / "fixtures" / "books_import"
EXPORT = (FIXTURES / "accounting_export_single.csv").read_bytes()
NOON = datetime(2026, 10, 11, 12, 0)


def view(data: bytes, *, units=None, answers=None, changes=None, engine_issues=()):
    store = HeldUploads(lambda: 1000.0)
    held = store.hold(owner_id="o", business_id=None, business_label="Sample", filename="pl.csv", data=data)
    held = store.update("o", held.upload_id, unit_scale=units, answers=answers or {}, category_changes=changes or {})
    result = import_statement(data, ImportOptions(currency="USD", unit_scale=units, category_overrides=changes or {}))
    return cv.build_check_view(held=held, result=result, grid=read_grid(data), remaining_seconds=600, now_wall=NOON,
                               engine_issues=engine_issues)


# ---------------------------------------------------------------- every code has plain words (spec 6.4)


def importer_source() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(IMPORTER.glob("*.py")))


def test_every_layout_has_a_phrase():
    assert {str(layout) for layout in Layout} <= set(cv.LAYOUT_WORDS)


def test_every_mapping_basis_the_importer_can_write_has_a_phrase():
    source = importer_source()
    found = set(re.findall(r'\bbasis\s*=\s*"([a-z_]+)"', source))
    found |= set(re.findall(r'_stated_line\([^)]*,\s*"([a-z_]+)"\)', source))
    found |= set(re.findall(r'line\.basis\s*=\s*[^\n]*"([a-z_]+)"', source))
    found |= set(re.findall(r'\bbasis\s*=\s*[^\n=]*?,\s*"([a-z_]+)"\s*$', source, re.M))  # target, basis = x, "section"
    assert {"label", "section", "override", "stated_total"} <= found  # the scan itself works
    missing = sorted(found - set(cv.BASIS_WORDS))
    assert missing == [], f"basis values with no plain words: {missing}"


def test_every_column_role_the_importer_can_write_has_a_phrase():
    source = importer_source()
    found = set(re.findall(r'DetectedColumn\([^)]*?,\s*"([a-z_]+)"', source))
    found |= {"category", "measure", "total"}  # wide_layouts.py maps column kinds onto these
    found |= set(LONG_HEADER_ALIASES)  # a one-row-per-line layout uses the field a heading stands for as its role
    missing = sorted(found - set(cv.ROLE_WORDS))
    assert missing == [], f"column roles with no plain words: {missing}"


def test_no_raw_code_reaches_the_preview_even_for_an_unknown_role():
    v = view(EXPORT)
    for column in v["preview"]["columns"]:
        assert not re.fullmatch(r"[a-z]+_[a-z_]+", column["role"]), column


# ---------------------------------------------------------------- the units example


def test_the_units_example_is_a_real_cell_with_its_value_under_each_choice():
    example = view(EXPORT)["units"]["example"]
    assert example["ref"] == "B7" and example["text"] == "80,000.00"
    assert example["dollars"] == {1: "$80,000.00", 1000: "$80,000,000.00", 1000000: "$80,000,000,000.00"}


def test_a_cell_that_is_not_a_number_is_shown_without_dollar_values():
    data = b",FY2024\nSales,abc\nIncome tax,0.00\n"
    example = view(data)["units"]["example"]
    assert example is None or example["dollars"] is None


# ---------------------------------------------------------------- the preview is bounded


def test_the_preview_shows_twelve_rows_and_cuts_long_cells():
    long_label = "L" * 60
    data = (",FY2024\n" + "".join(f"Line {i},1.00\n" for i in range(20)) + f"{long_label},1.00\n").encode()
    v = view(data)
    rows = v["preview"]["rows"]
    assert len(rows) == cv.PREVIEW_ROWS == 12 and [r["number"] for r in rows] == list(range(1, 13))
    v2 = view((",FY2024\n" + f"{long_label},1.00\n").encode())
    cell = v2["preview"]["rows"][1]["cells"][0]
    assert len(cell) == cv.PREVIEW_CELL_CHARS and cell.endswith("…")


# ---------------------------------------------------------------- lines, problems and blockers


def test_lines_are_grouped_by_category_with_left_out_lines_and_their_reasons():
    lines = view(EXPORT, units=1)["lines"]
    groups = {g["category"]: [i["label"] for i in g["items"]] for g in lines["groups"]}
    assert "4000 Sales" in groups["revenue"] and "6300 Advertising" in groups["opex"]
    assert any(item["label"] == "Total Payroll Expenses" and item["reason"] for item in lines["left_out"])
    assert [c["value"] for c in lines["choices"]][-1] == "ignore"


def test_a_change_the_owner_made_says_you_chose():
    lines = view(EXPORT, units=1, changes={"advertising": "other_expense"})["lines"]
    item = next(i for g in lines["groups"] for i in g["items"] if i["label"] == "6300 Advertising")
    assert item["basis"] == "you chose" and item["target"] == "other_expense"


def test_without_units_analyse_is_blocked_with_the_reason():
    v = view(EXPORT)
    assert v["can_analyse"] is False and cv.MSG_UNITS in v["blockers"]


def test_with_units_and_nothing_open_analyse_is_available():
    v = view(EXPORT, units=1)
    assert v["can_analyse"] is True and v["blockers"] == []


def test_engine_problems_are_must_fix_and_block_analyse():
    v = view(EXPORT, units=1, engine_issues=[{"explanation": "The stated total does not match.", "source_ref": "B9"}])
    assert {"message": "The stated total does not match.", "ref": "B9"}.items() <= v["problems"]["must_fix"][0].items()
    assert cv.MSG_MUST_FIX in v["blockers"] and v["can_analyse"] is False


def test_units_that_differ_from_the_files_own_declaration_block_analyse():
    data = EXPORT.replace(b"Profit and Loss", b"Profit and Loss (in thousands)", 1)
    v = view(data, units=1)
    assert v["can_analyse"] is False
    assert any("Your file says the amounts are in thousands" in b or b == cv.MSG_MUST_FIX for b in v["blockers"])


def test_the_held_until_time_is_the_wall_clock_plus_what_remains():
    assert view(EXPORT)["summary"]["held_until"] == "12:10"


@pytest.mark.parametrize("name", ["accounting_export_single.csv", "ambiguous_labels.csv", "long_variant.csv",
                                  "periods_by_category.csv", "costs_negative.csv"])
def test_every_fixture_builds_a_view_with_only_plain_words(name):
    data = (FIXTURES / name).read_bytes()
    v = view(data, units=1)
    assert v["summary"]["layout"] in set(cv.LAYOUT_WORDS.values()) | {"not recognised"}
    for group in v["lines"]["groups"]:
        for item in group["items"]:
            assert item["basis"] in set(cv.BASIS_WORDS.values()), item


def test_the_same_problem_in_every_month_is_one_entry_with_its_cells_and_periods():
    same = "A negative amount in the 'revenue' category."
    issues = [{"explanation": same, "source_ref": f"{col}8", "period_id": f"P2025-{m:02d}-01_2025-{m:02d}-28"}
              for m, col in zip(range(1, 13), "BCDEFGHIJKLM")]
    issues.append({"explanation": "The stated total does not match.", "source_ref": "B9", "period_id": None})
    v = view(EXPORT, units=1, engine_issues=issues)
    groups = v["problems"]["must_fix"]
    assert len(groups) == 2
    repeated = groups[0]
    assert repeated["message"] == same and repeated["count"] == 12
    assert repeated["where"] == [f"{col}8" for col in "BCDEFGHIJKLM"]
    assert len(repeated["periods"]) == 12
    assert v["problem_summary"].startswith("2 to fix")

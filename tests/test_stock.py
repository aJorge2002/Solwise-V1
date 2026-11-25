"""A stock report is read offline and only as stated: blank or "TBC" is unknown (never zero), nothing is merged or dropped without being said,
the Notes column and the title rows are never read, and every figure Solwise adds up is shown with the lines it left out."""
import json
from datetime import date
from decimal import Decimal

import pytest
from crm_support import PIPELINE_CSV, TARGETS_CSV
from stock_support import (LINES, STOCK_CSV, STOCK_LINE_COUNT, VALUE_COUNTING_THE_REPEAT_ONCE, VALUE_COUNTING_THE_REPEAT_TWICE)

from gambit.crm_import.detect import crm_kind
from gambit.crm_import.stock import StockOptions, analyze_stock, read_stock, stock_kind

TODAY = date(2026, 10, 16)


def run(data=STOCK_CSV, **options):
    result = read_stock(data, StockOptions(**options))
    return result, analyze_stock(result, TODAY)


def small(*lines, header="SKU,Description,Qty On Hand,Qty Allocated,Unit Cost,Reorder Pt,Last Count"):
    return ("\n".join([header, *lines]) + "\n").encode("utf-8")


# ---------------------------------------------------------------- recognising and reading the table

def test_a_stock_report_is_recognised_by_its_headings_and_nothing_else_is():
    assert stock_kind(STOCK_CSV) == "stock" and crm_kind(STOCK_CSV) == "stock"
    assert stock_kind(PIPELINE_CSV) is None and stock_kind(TARGETS_CSV) is None
    assert stock_kind(b"SKU,Name,Price\nA,Thing,5\n") is None                 # a price list has no quantity on hand


def test_title_rows_are_skipped_and_every_stock_line_is_read():
    result, a = run()
    assert result.status == "ready" and len(result.lines) == STOCK_LINE_COUNT
    assert result.header_row == 5 and a["lines_read"] == STOCK_LINE_COUNT


def test_a_section_row_and_the_sheets_own_total_row_are_not_stock_lines_and_are_listed():
    _, a = run()
    skipped = {s["row"]: s["why"] for s in a["skipped_rows"]}
    assert 14 in skipped and 29 in skipped and 13 not in skipped          # a blank row is nothing; the section row is named
    assert "total" in skipped[29].casefold() and "no figures" in skipped[14].casefold()


def test_the_title_rows_and_the_notes_column_are_never_read_or_kept():
    result, a = run()
    saved = json.dumps(a) + repr(result)
    for private in ("synth-user", "SECRET-NOTE-1", "SECRET-NOTE-2", "bay blocked", "refurb", "damaged"):
        assert private not in saved
    assert "Notes" in result.unread and "Notes" in a["unread"]


def test_quantity_written_with_a_count_word_is_read_and_said():
    result, a = run()
    line = next(l for l in result.lines if l.row == 8)
    assert line.on_hand.value == Decimal(16)
    assert any("16 units" in n and "16" in n for n in a["notes"])


def test_blank_and_tbc_are_unknown_never_zero():
    result, a = run()
    by_row = {l.row: l for l in result.lines}
    assert by_row[21].on_hand.kind == "unknown" and by_row[16].cost.kind == "unknown" and by_row[22].reorder.kind == "unknown"
    assert a["unknown"] == {"quantity": 1, "cost": 1, "reorder": 4}


# ---------------------------------------------------------------- stock value

def test_stock_value_counts_only_stated_non_negative_quantities_with_a_stated_cost():
    _, a = run()
    assert a["value"]["total"] == VALUE_COUNTING_THE_REPEAT_ONCE
    left = {(x["row"], x["reason"]) for x in a["value"]["left_out"]}
    assert {(12, "negative"), (16, "no_cost"), (21, "no_quantity"), (10, "repeat")} <= left
    assert a["value"]["lines_counted"] + len(a["value"]["left_out"]) == STOCK_LINE_COUNT


def test_a_blank_quantity_is_not_worth_zero_and_is_not_below_reorder():
    _, a = run()
    assert 21 not in {x["row"] for x in a["below_reorder"]}


def test_an_identical_repeated_line_is_counted_once_by_default_and_both_when_the_owner_says():
    _, once = run()
    _, twice = run(duplicates="each")
    assert once["value"]["total"] == VALUE_COUNTING_THE_REPEAT_ONCE and twice["value"]["total"] == VALUE_COUNTING_THE_REPEAT_TWICE
    assert once["repeats"]["identical"] == [{"sku": "SW-D1-OUT", "rows": [9, 10], "counted": 1}]
    assert twice["repeats"]["identical"][0]["counted"] == 2
    assert Decimal(twice["value"]["total"]) - Decimal(once["value"]["total"]) == Decimal("287") * Decimal("72.4")


def test_a_sku_on_two_lines_with_different_numbers_is_flagged_and_never_merged_or_dropped():
    result, a = run()
    group = a["repeats"]["same_sku"]
    assert [g["rows"] for g in group] == [[6, 17]] and group[0]["sku"] == "SW-A1-2PK"   # matched ignoring case and a trailing space
    assert {l.row for l in result.lines} >= {6, 17}
    counted = [x for x in a["value"]["left_out"] if x["row"] in (6, 17)]
    assert counted == []                                                   # both lines are stated, so both count


def test_a_negative_quantity_is_listed_with_its_value_but_not_counted():
    _, a = run()
    assert a["negative"] == [{"row": 12, "sku": "SW-F24-MG", "description": "Foxtrot 24-port switch", "on_hand": "-14", "value_at_cost": "-1652.00"}]


# ---------------------------------------------------------------- reorder point and allocation

def test_at_or_below_reorder_includes_equal_and_skips_unknowns_negatives_and_sku_on_two_lines():
    _, a = run()
    assert [x["sku"] for x in a["below_reorder"]] == ["SW-C3-AP"] and a["below_reorder"][0]["gap"] == "24"
    _, edge = run(small("A,Thing,25,0,1,25,", "B,Other,26,0,1,25,", "C,Gone,,0,1,25,"))
    assert [x["sku"] for x in edge["below_reorder"]] == ["A"]


def test_allocated_more_than_on_hand_shows_the_shortfall():
    _, a = run(small("A,Thing,10,12,1,5,", "B,Other,10,10,1,5,", "C,Blank,,50,1,5,", "D,Neg,-1,5,1,5,"))
    assert a["over_allocated"] == [{"row": 2, "sku": "A", "description": "Thing", "on_hand": "10", "allocated": "12", "short": "2"}]


# ---------------------------------------------------------------- last count dates

def test_counts_older_than_90_days_are_stale_and_the_day_is_stated():
    _, a = run()
    c = a["counts"]
    assert c["as_of"] == "2026-10-16" and c["stale_after_days"] == 90
    assert sorted(x["row"] for x in c["stale"]) == [6, 17, 20, 22, 23, 27]
    assert 19 not in {x["row"] for x in c["stale"]}                        # 89 days is not older than 90


def test_a_bare_year_is_read_as_some_time_in_that_year_and_n_a_is_no_count_date():
    _, a = run()
    year = next(x for x in a["counts"]["stale"] if x["row"] == 27)
    assert year["last_count"] == "2024" and year["days"] is None
    assert [x["row"] for x in a["counts"]["no_date"]] == [26]


def test_dates_that_read_two_ways_stay_unknown_until_the_owner_picks_an_order():
    _, a = run()
    assert sorted(x["row"] for x in a["counts"]["two_way"]) == [12, 15, 18]
    _, dmy = run(date_order="DMY")
    stale_dmy = {x["row"] for x in dmy["counts"]["stale"]}
    assert dmy["counts"]["two_way"] == [] and {15, 18} <= stale_dmy and 12 not in stale_dmy      # 9 Feb and 9 Jun are old; 6 Dec is still ahead
    _, mdy = run(date_order="MDY")
    stale_mdy = {x["row"] for x in mdy["counts"]["stale"]}
    assert mdy["counts"]["two_way"] == [] and 12 in stale_mdy and not {15, 18} & stale_mdy      # 12 Jun is old; 2 and 6 Sep are not


# ---------------------------------------------------------------- the sheet's own total

def test_a_total_row_that_is_an_error_is_said_and_solwise_adds_the_lines_itself():
    _, a = run()
    assert a["total_row"]["row"] == 29 and a["total_row"]["stated"] is None and a["total_row"]["error"] == "#VALUE!"
    assert any(f["code"] == "total_is_error" for f in a["flags"])


def test_a_numeric_total_that_differs_from_the_lines_is_flagged():
    wrong = small("A,Thing,10,0,1,5,", "B,Other,20,0,1,5,", ",TOTAL,35,,,,")
    _, a = run(wrong)
    assert a["total_row"]["stated"] == "35" and a["total_row"]["computed"] == "30" and a["total_row"]["difference"] == "5"
    assert any(f["code"] == "total_differs" for f in a["flags"])
    _, ok = run(small("A,Thing,10,0,1,5,", "B,Other,20,0,1,5,", ",TOTAL,30,,,,"))
    assert not [f for f in ok["flags"] if f["code"].startswith("total_")] and ok["total_row"]["difference"] == "0"


# ---------------------------------------------------------------- refusals and findings

def test_a_table_with_no_stock_lines_is_refused_in_plain_words():
    result, _ = run(small())
    assert result.status == "rejected" and "stock" in result.reject.casefold()


def test_findings_say_what_to_check_and_never_a_cause():
    _, a = run()
    text = " ".join(" ".join(f.values()) for f in a["findings"]).casefold()
    assert a["findings"] and all(set(f) == {"finding", "evidence", "impact", "next_action", "uncertainty"} for f in a["findings"])
    for cause in ("shrinkage", "theft", "dead stock", "should reorder"):
        assert cause not in text


def test_the_analysis_is_plain_json():
    _, a = run()
    assert json.loads(json.dumps(a)) == a


def test_exactly_90_days_is_not_stale_and_91_is():
    _, a = run(small("A,Thing,1,0,1,,2026-07-18", "B,Other,1,0,1,,2026-07-17"))
    assert [x["sku"] for x in a["counts"]["stale"]] == ["B"] and a["counts"]["stale"][0]["days"] == 91

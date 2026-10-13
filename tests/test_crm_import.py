"""CRM pipeline and targets readers: stated figures only, unknown is never zero, nothing guessed, staff notes never read."""
import json
from datetime import date
from decimal import Decimal

import pytest
from crm_support import ACCELERATORS, PIPELINE_CSV, TARGETS_CSV
from xlsx_support import make_xlsx

from gambit.crm_import.detect import crm_kind
from gambit.crm_import.pipeline import PipelineOptions, analyze_pipeline, read_pipeline, stage_group
from gambit.crm_import.targets import analyze_targets, read_targets, read_tiers
from gambit.crm_import.values import read_amount, read_day, read_probability
from gambit.spreadsheet import xlsx

TODAY = date(2026, 10, 13)


# ---------------------------------------------------------------- how a cell is read

@pytest.mark.parametrize("text, kind, value", [
    ("25k", "number", "25000"), ("1.5m", "number", "1500000"), ("$1,250.50", "number", "1250.50"), ("0", "number", "0"),
    ("tbc", "unknown", None), ("", "unknown", None), ("N/A", "unknown", None), ("?", "unknown", None), ("twelve", "invalid", None),
])
def test_amounts_are_read_as_stated_and_unclear_ones_are_unknown_never_zero(text, kind, value):
    amount = read_amount(text)
    assert amount.kind == kind and (amount.value == Decimal(value) if value is not None else amount.value is None)


@pytest.mark.parametrize("text, kind, value", [("50%", "ratio", "0.5"), ("0.5", "ratio", "0.5"), ("100", "ratio", "1"), ("75", "ratio", "0.75"),
                                              ("1", "invalid", None), ("tbc", "unknown", None), ("150%", "invalid", None), ("-5%", "invalid", None)])
def test_probabilities_never_guess_what_a_bare_one_means(text, kind, value):
    p = read_probability(text)
    assert p.kind == kind and (p.value == Decimal(value) if value else p.value is None)


def test_a_date_that_reads_one_way_is_read_and_one_that_reads_two_ways_is_ambiguous_until_the_owner_chooses():
    assert read_day("30/06/2026").value == date(2026, 6, 30)          # only day-first is possible
    assert read_day("12/23/2026").value == date(2026, 12, 23)         # only month-first is possible
    assert read_day("12-Jul-26").value == date(2026, 7, 12) and read_day("02 May 2026").value == date(2026, 5, 2)
    ambiguous = read_day("03/07/2026")
    assert ambiguous.kind == "ambiguous" and ambiguous.value is None and ambiguous.both == (date(2026, 7, 3), date(2026, 3, 7))
    assert read_day("03/07/2026", "DMY").value == date(2026, 7, 3) and read_day("03/07/2026", "MDY").value == date(2026, 3, 7)
    assert read_day("not a date").kind == "invalid" and read_day("").kind == "unknown"


@pytest.mark.parametrize("stage, group", [("Closed Won", "won"), ("Won", "won"), ("lost - price", "lost"), ("Closed Lost", "lost"), ("On Hold", "hold"),
                                          ("qualification", "open"), ("Proposal Sent", "open"), ("Negotiation", "open"), ("Mystery stage", "other")])
def test_stages_are_grouped_and_an_unknown_stage_is_not_counted_as_open(stage, group):
    assert stage_group(stage) == group


# ---------------------------------------------------------------- the pipeline

def test_the_pipeline_is_read_with_every_interpretation_disclosed():
    r = read_pipeline(PIPELINE_CSV)
    assert r.status == "ready" and len(r.deals) == 11
    assert r.columns["stage"] == "Deal Stage" and "Contact Email" in r.unread and "Next Step" in r.unread    # contact details are never read
    text = " ".join(r.notes)
    assert "\"P. Nair\" was read as Priya Nair" in text and "\"Tom\" was read as Tom Ashby" in text and "25k" in text
    assert "S. Smith" not in text and any(d.owner == "S. Smith" for d in r.deals)   # two Smiths start with S: NOT merged
    assert {d.owner for d in r.deals if d.owner.startswith(("Priya", "priya", "P."))} == {"Priya Nair"}
    assert r.ambiguous_dates == 1                                                  # 03/07/2026 is left unknown


def test_the_owner_choosing_an_order_resolves_only_the_ambiguous_dates():
    r = read_pipeline(PIPELINE_CSV, PipelineOptions(date_order="DMY"))
    deal = next(d for d in r.deals if d.deal_id == "1004")
    assert r.ambiguous_dates == 0 and deal.close.value == date(2026, 7, 3)
    assert next(d for d in r.deals if d.deal_id == "1001").close.value == date(2026, 6, 30)   # an unambiguous date is unchanged


def test_unknown_amounts_stay_unknown_and_zero_stays_zero_in_every_total():
    a = analyze_pipeline(read_pipeline(PIPELINE_CSV), TODAY)
    g = a["groups"]
    assert g["won"]["count"] == 3 and g["won"]["known_amount"] == "35000.00" and g["won"]["zero_amount"] == 1     # 25k + 0 + 10000
    assert g["open"]["unknown_amount"] == 2 and g["open"]["known_amount"] == "33000.00"                            # blank + tbc left out, 20000 + 5k
    assert g["lost"]["count"] == 2 and g["hold"]["count"] == 1 and g["other"]["count"] == 0
    assert sum(x["count"] for x in g.values()) == a["deal_count"] == 11


def test_the_weighted_figure_uses_only_deals_that_state_both_amount_and_probability_and_is_labelled_an_expectation():
    a = analyze_pipeline(read_pipeline(PIPELINE_CSV), TODAY)
    assert a["open_weighted"]["deals_included"] == 2 and a["open_weighted"]["value"] == "15500.00"      # 20000 x 75% + 5000 x 10%; the 8000 deal has no probability
    assert a["open_weighted"]["deals_excluded"] == 3
    finding = next(f for f in a["findings"] if "weighted" in f["finding"])
    assert "expectation, not sales" in finding["finding"]
    assert a["win_rate"] == {"won": 3, "lost": 2, "rate": "0.6000"}


def test_data_quality_findings_cite_their_rows_and_use_the_injected_date():
    a = analyze_pipeline(read_pipeline(PIPELINE_CSV, PipelineOptions(date_order="DMY")), TODAY)
    quality = {q["code"]: q for q in a["quality"]}
    assert quality["amount_unknown"]["count"] == 2 and quality["id_reused"]["count"] == 2 and quality["copy_of"]["count"] == 1
    assert quality["won_without_amount"]["count"] == 1 and quality["lost_with_probability"]["count"] == 2
    assert quality["open_past_close"]["count"] >= 1 and all(isinstance(r, int) for q in a["quality"] for r in q["rows"])
    assert analyze_pipeline(read_pipeline(PIPELINE_CSV), date(2020, 1, 1))["quality"][0]["code"] == "amount_unknown"
    assert "open_past_close" not in {q["code"] for q in analyze_pipeline(read_pipeline(PIPELINE_CSV), date(2020, 1, 1))["quality"]}


def test_a_table_that_is_not_a_pipeline_is_refused_in_words():
    assert read_pipeline(b"a,b,c\n1,2,3\n").status == "rejected"
    assert read_pipeline(b"Deal Name,Amount\nx,1\n").status == "rejected"          # no stage column


# ---------------------------------------------------------------- the targets sheet

def targets():
    return read_targets(TARGETS_CSV, accelerators=b"Tier,% attainment,Rate\nBase,0-100%,3%\nAcc 1,100-120%,4.5%\nAcc 2,>120,6% (pending board approval)\n")


def test_notes_and_start_dates_are_never_read_so_hr_text_cannot_reach_a_report_or_the_ai():
    r = targets()
    a = analyze_targets(r)
    dump = json.dumps(a) + repr(r)
    assert "SECRET-HR-NOTE" not in dump and "on PIP" not in dump and "HR to confirm" not in dump and "10 October 2023" not in dump
    assert any("Notes and Start date" in n for n in r.notes)


def test_every_figure_the_sheet_states_is_recalculated_and_differences_are_flagged():
    a = analyze_targets(targets())
    alex, blair, casey = a["reps"]
    assert alex["actual_ytd"] == "600000.00" and alex["attainment"] == "1.0000" and alex["commission_calculated"] == "21000.00"
    assert [f["code"] for f in alex["flags"]] == ["override_not_in_commission", "rate_vs_tier"]     # 3.5% at 100%: the table says 4.5%
    assert blair["attainment"] == "1.0222" and "attainment_differs" in {f["code"] for f in blair["flags"]}   # the sheet says 76.7%
    assert "commission_differs" in {f["code"] for f in blair["flags"]}                             # 13,000 stated, 3% x 460,000 = 13,800
    codes = {f["code"] for f in casey["flags"]}
    assert {"missing_quarter", "commission_not_stated"} <= codes and casey["commission_stated"] is None


def test_the_team_total_row_is_checked_against_the_reps():
    team = analyze_targets(targets())["team"]
    assert team["calculated"]["target"] == "1950000.00" and team["mismatches"] == []
    short = TARGETS_CSV.replace(b"Team total,,,1950000", b"Team total,,,1400000")
    t2 = analyze_targets(read_targets(short))["team"]
    assert t2["mismatches"][0] == {"field": "target", "stated": "1400000.00", "calculated": "1950000.00", "difference": "550000.00"}


def test_a_rate_marked_pending_approval_is_read_but_never_applied():
    tiers = targets().tiers
    assert [(t.name, t.pending) for t in tiers] == [("Base", False), ("Acc 1", False), ("Acc 2", True)]
    a = analyze_targets(read_targets(TARGETS_CSV.replace(b"0.035,21000.00", b"0.06,21000.00"), accelerators=b"Tier,% attainment,Rate\nBase,0-100%,3%\nAcc 2,>120,6% (pending board approval)\n"))
    assert "rate_vs_tier" in {f["code"] for f in a["reps"][0]["flags"]}                              # 6% differs from base 3%; pending tier not used


def test_a_sheet_without_quarterly_actuals_or_reps_is_refused():
    assert read_targets(b"Rep,Annual Target\nA,100\n").status == "rejected"
    assert read_targets(b"x,y\n1,2\n").status == "rejected"


def test_the_accelerator_sheet_of_a_workbook_is_found_without_being_told():
    book = make_xlsx({"Targets": [r.split(",") for r in ["Rep,Territory,Annual Target,Q1 Act,Q2 Act", "Alex,N,1000,300,300"]], "Accelerators": ACCELERATORS})
    assert len(read_tiers(xlsx.sheet_to_csv(book, 1))) == 3
    assert not read_tiers(xlsx.sheet_to_csv(book, 0))


# ---------------------------------------------------------------- telling the document types apart

def test_the_two_types_are_recognised_by_their_headings_and_nothing_else_is():
    from pathlib import Path
    assert crm_kind(PIPELINE_CSV) == "pipeline" and crm_kind(TARGETS_CSV) == "targets"
    fixtures = Path(__file__).parent / "fixtures"
    for path in [*fixtures.glob("sales/*.csv"), *fixtures.glob("balance_sheet/*.csv"), *fixtures.glob("books/owner/*.csv")]:
        assert crm_kind(path.read_bytes()) is None, path.name
    assert crm_kind(b"") is None and crm_kind(b"hello\nworld\n") is None

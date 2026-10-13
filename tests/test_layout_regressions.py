"""2026-10-13 layout bugs seen in the owner's screenshots: bold words in an alert's list broke onto their own lines, and a
very large amount ran out of its KPI tile."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static"


def test_only_the_alert_title_is_a_block_so_bold_words_in_its_list_stay_inline():
    css = (STATIC / "gambit.css").read_text(encoding="utf-8")
    assert ".alert strong {" not in css
    assert ".alert > div > strong:first-child" in css


def test_a_very_large_amount_wraps_inside_its_kpi_tile():
    css = (STATIC / "financials.css").read_text(encoding="utf-8")
    assert ".fin-kpis .kpi-value { overflow-wrap: anywhere; }" in css


def test_a_scrolling_table_box_contains_its_screen_reader_only_text():
    css = (STATIC / "guided.css").read_text(encoding="utf-8")
    assert ".fin-table.check-scroll, .delta-table td { position: relative; }" in css

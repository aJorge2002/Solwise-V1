"""Regression (found in the 375 px browser pass, 2026-10-13): the "Figures used" table inside a chat answer inherited
``overflow-wrap: anywhere`` from ``.fin-chat-item``, so every cell shrank to one letter wide ("J u l y"). The table
must keep its natural width and scroll sideways inside its own region instead."""
from __future__ import annotations

import re
from pathlib import Path

import gambit.web as web

CSS = (Path(web.__file__).parent / "static" / "financials.css").read_text(encoding="utf-8")


def rule(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert match, f"no CSS rule for {selector}"
    return match.group(1)


def test_figures_table_does_not_break_words_and_keeps_a_readable_width():
    body = rule(".fin-chat-figures table")
    assert "overflow-wrap: normal" in body and "word-break: normal" in body
    assert re.search(r"min-width:\s*\d+(\.\d+)?rem", body)


def test_figures_region_scrolls_sideways_instead_of_squeezing():
    assert "overflow-x: auto" in rule(".fin-chat-figures .fin-table")


def test_period_and_value_cells_do_not_wrap():
    assert "white-space: nowrap" in rule(".fin-chat-figures td:nth-child(2)")
    assert "white-space: nowrap" in rule(".fin-chat-figures td.num")

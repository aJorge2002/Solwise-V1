"""Sol's suggestion chips: guide chips are answered free and instantly, data chips go to the AI."""

from __future__ import annotations

import pytest

from gambit.insights.help_content import entries, find
from gambit.insights.sol_chips import GUIDE_TEXTS, chips_for

TABS = (None, "overview", "revenue", "marketing", "customers", "efficiency", "busy", "pricing")


def test_every_guide_chip_has_a_guide_answer():
    assert GUIDE_TEXTS
    for text in GUIDE_TEXTS:
        assert find(text, limit=1), text


def test_every_guide_question_finds_its_own_entry_first():
    for entry in entries():
        assert find(entry["q"], limit=1)[0]["id"] == entry["id"], entry["q"]


@pytest.mark.parametrize("tab", TABS)
@pytest.mark.parametrize("page", ["dashboard", "report", "upload", "help", "other"])
def test_signed_in_chips_are_few_known_and_never_empty(page, tab):
    for has_report, has_sales in ((False, False), (True, False), (True, True)):
        chips = chips_for(page, signed_in=True, has_report=has_report, has_sales=has_sales, tab=tab)
        assert 1 <= len(chips) <= 4 and len({c["text"] for c in chips}) == len(chips)
        assert all(c["kind"] in ("guide", "ai") and c["text"].endswith("?") for c in chips)
        assert not any(c["kind"] == "guide" and c["text"] not in GUIDE_TEXTS for c in chips)


def test_signed_out_visitors_get_guide_chips_only():
    chips = chips_for("other", signed_in=False, has_report=False, has_sales=False)
    assert chips and all(c["kind"] == "guide" for c in chips)


def test_an_owner_with_no_files_is_pointed_at_uploading():
    texts = [c["text"] for c in chips_for("other", signed_in=True, has_report=False, has_sales=False)]
    assert "How do I upload a file?" in texts


def test_the_revenue_tab_offers_a_revenue_question():
    texts = [c["text"] for c in chips_for("dashboard", signed_in=True, has_report=True, has_sales=True, tab="revenue")]
    assert "Why did my revenue change?" in texts

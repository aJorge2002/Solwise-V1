"""Design principles pass (2026-11-26): fixes from the audit of the key pages against the course decks (affordance,
consistency, hierarchy, feedback). See docs/design/2026-11-26-deck-principles.md."""

from __future__ import annotations

import re

from test_agency_web import text
from test_ui_css import _rule_with, parse_rules, CSS_PATH
from test_ui_home import menv, world  # noqa: F401  (fixtures)
import ui_support as ui


def _rules(selector: str, media_has: str = "") -> dict[str, str]:
    from test_ui_css import declarations
    merged: dict[str, str] = {}
    for selector_list, body, media in parse_rules(CSS_PATH.read_text(encoding="utf-8")):
        if selector in [s.strip() for s in selector_list.split(",")] and media_has in media:
            merged.update(declarations(body))
    assert merged, f"no rule for {selector} ({media_has})"
    return merged


def test_every_disclosure_on_a_lead_card_shows_it_opens():
    """Affordance: Call opener, Text, Edit and Write it again looked like headings with nothing under them."""
    for kind in (".ui-lead-msg", ".ui-lead-more", ".ui-lead-fold"):
        closed = _rule_with(f"{kind} > summary::after")
        assert closed["content"] == '""' and "rotate(45deg)" in closed["transform"], kind
        assert "rotate(-135deg)" in _rule_with(f"{kind}[open] > summary::after")["transform"], kind


def test_plain_links_have_one_colour_in_the_frame():
    """Consistency: plain links were green (the old accent) next to blue ones."""
    frame = _rule_with(".ui-agency")
    assert frame["--accent"] == "var(--ui-brand)" and frame["--accent-soft"] == "var(--ui-soft)"   # gambit.css: a { color: var(--accent) }


def test_a_button_that_cannot_be_used_looks_it():
    """Feedback: Save 0 accepted looked the same as a live primary button."""
    off = _rule_with(".ui-button:disabled")
    assert off["cursor"] == "not-allowed" and float(off["opacity"]) <= 0.6


def test_form_buttons_fit_their_words_on_wide_screens_and_fields_fill_the_form():
    """Hierarchy: Find, Go and Show stretched across the card, the biggest thing on the page."""
    assert _rules(".ui-fields > .ui-button", "min-width: 640px")["justify-self"] == "start"
    wide = _rule_with(".ui-fields .ui-more > .ui-field")
    assert wide["width"] == "100%" and wide["box-sizing"] == "border-box"
    assert _rule_with(".ui-fields .ui-more > .ui-label")["display"] == "block"


def test_client_row_keeps_its_shortcuts_on_one_line():
    """Proximity: Money fell to its own line under the client."""
    row = _rules(".ui-row.ui-client-row", "min-width: 640px")
    assert row["grid-template-columns"] == "minmax(0, 1fr) auto auto"


def test_phone_app_card_headings_are_card_size():
    heading = _rule_with(".ui-app .ui-card h2")
    assert heading["font-size"] == "20px" and heading["margin"] == "0 0 var(--ui-space-2)"


def test_today_find_is_not_the_loudest_button(menv, world):
    owner, agency, actor, c, rt = world
    html = text(owner.get("/agency"))
    find = re.search(r'<section[^>]*aria-labelledby="today-find".*?</section>', html, re.S).group(0)
    assert "ui-button--primary" not in find and "ui-button--soft" in find


def test_leads_start_button_says_what_it_does(menv, world):
    owner, agency, actor, c, rt = world
    html = text(owner.get("/work/outreach"))
    assert "<span>Find buyers</span>" in html and "<span>Go</span>" not in html   # 2026-12-13 (Leads first run)


def test_report_puts_results_before_the_date_picker(menv, world):
    """Hierarchy: the date form sat above the numbers; it now folds under Pick other dates after them."""
    owner, agency, actor, c, rt = world
    html = text(owner.get(f"/agency/c/{c}/report?period=month"))
    assert 'name="start"' in html and 'name="end"' in html   # same query fields
    assert html.index('class="ui-stats"') < html.index("Pick other dates") < html.index('name="start"')
    assert re.search(r'<details class="ui-more ui-noprint"><summary>Pick other dates</summary>', html)


def test_report_wins_use_the_singular_for_one(menv, world):
    from datetime import datetime, timedelta, timezone
    owner, agency, actor, c, rt = world
    ann = rt.crm.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", phone="+15595550101")
    ui.appointment(rt.crm, agency, c, ann, (datetime.now(timezone.utc) + timedelta(hours=2)).replace(microsecond=0).isoformat())
    html = text(owner.get(f"/agency/c/{c}/report?period=month"))
    assert "1 job booked online" in html and "1 jobs" not in html


def test_every_win_has_a_singular_and_the_email_text_uses_it():
    from gambit.results import report
    assert all(len(w) == 3 and w[1] != w[2] for w in report.WINS)
    ones = report.wins({k: 1 for k, _many, _one in report.WINS})
    assert [w for _v, w in ones] == [one for _k, _many, one in report.WINS]
    assert [w for _v, w in report.wins({k: 2 for k, _m, _o in report.WINS})] == [m for _k, m, _o in report.WINS]

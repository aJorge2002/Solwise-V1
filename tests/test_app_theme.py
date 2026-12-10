"""The signed-in app wears the home page's theme (owner, 2026-12-09: "I want the home page and CRM to be the same exact
theme. Sleek and professional"): both frames lock dark and load theme.css before ui.css; the client's branded phone app
keeps its own look."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_agency_web import AgencyEnv

WEB = Path(__file__).parents[1] / "src" / "gambit" / "web"
THEME = (WEB / "static" / "theme.css").read_text(encoding="utf-8")
HOME = (WEB / "static" / "flagship.css").read_text(encoding="utf-8")
LOCK = '<html lang="en" data-theme="dark" data-theme-lock>'


@pytest.fixture
def owner(tmp_path):
    env = AgencyEnv(tmp_path)
    env.svc.create_agency("Solwise Agency", "owner@agency.com")
    return env.signed_in("owner@agency.com")


def sheets(html: str) -> list[str]:
    head = html.split("</head>")[0]
    return [h.split("?")[0].rsplit("/", 1)[-1] for h in re.findall(r'<link rel="stylesheet" href="([^"]+)"', head)]


@pytest.mark.parametrize("path", ["/agency", "/workspace", "/help", "/account"])
def test_signed_in_frames_lock_dark_and_load_the_theme_before_ui_css(owner, path):
    html = owner.get(path, follow_redirects=True).get_data(as_text=True)
    assert LOCK in html
    names = sheets(html)
    assert "theme.css" in names and names[-1] == "ui.css" and names.index("theme.css") < names.index("ui.css")


def test_the_frame_templates_are_the_only_ones_locked():
    for name in ("base.html", "agency/_layout.html"):
        assert LOCK in (WEB / "templates" / name).read_text(encoding="utf-8")
    phone = (WEB / "templates" / "app" / "_layout.html").read_text(encoding="utf-8")
    assert "data-theme-lock" not in phone and "theme.css" not in phone   # the client's brand stays the client's


def test_theme_uses_the_home_page_palette():
    for colour in ("#080E19", "#131D30", "#18243B", "#F5F7FC", "#A9B5CC", "#8592AB", "#94B2FF", "#ADC4FF", "#5FD4A0", "#F2C46D"):
        assert colour in HOME and colour in THEME, colour


def _contrast(a: str, b: str) -> float:
    def lum(h: str) -> float:
        r, g, bl = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
        f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4  # noqa: E731
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(bl)
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_theme_text_pairs_pass_contrast():
    for fg, bg in [("#E9EEF7", "#080E19"), ("#A9B5CC", "#131D30"), ("#8592AB", "#080E19"), ("#080E19", "#94B2FF"),
                   ("#080E19", "#ADC4FF"), ("#94B2FF", "#131D30"), ("#5FD4A0", "#131D30"), ("#F2C46D", "#131D30"),
                   ("#FF8F8F", "#131D30")]:
        assert _contrast(fg, bg) >= 4.5, (fg, bg)


def _blocks(css: str) -> list[tuple[str, str]]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css)]


def test_white_on_the_light_blue_is_turned_to_dark_ink():
    for sel in (".wk-day.is-today .wk-day-num", ".pb-stage-num", ".sol-send", ".stepper li.is-done::before"):
        assert any(sel in s and re.search(r"(^|;)\s*color:\s*#080E19", b) for s, b in _blocks(THEME)), sel


def test_field_and_button_edges_keep_three_to_one():
    field = next(b for s, b in _blocks(THEME) if "textarea" in s and "border-color" in b)
    edge = re.search(r"border-color:\s*(#[0-9A-Fa-f]{6})", field).group(1)
    button = next(b for s, b in _blocks(THEME) if s.endswith(".ui-button") and "border-color" in b)
    outline = re.search(r"border-color:\s*(#[0-9A-Fa-f]{6})", button).group(1)
    for colour in (edge, outline):
        assert _contrast(colour, "#131D30") >= 3 and _contrast(colour, "#080E19") >= 3, colour


def test_printing_turns_the_dark_frame_to_dark_ink_on_white():
    printed = THEME.split("@media print", 1)[1]
    assert 'html:root[data-theme="dark"]' in printed and "--ui-ink: #0B1220" in printed and "--ui-card: #FFFFFF" in printed
    assert "color-scheme: light" in printed


def test_theme_motion_has_a_reduced_motion_exit():
    assert "prefers-reduced-motion: reduce" in THEME


# ---------------------------------------------------------------- hierarchy (owner brief 2026-12-09: attention first)

def test_today_opens_with_a_one_line_summary(owner):
    html = owner.get("/agency").get_data(as_text=True)
    main = html.split('<main id="main"', 1)[1]
    assert '<p class="ui-lede">' in main and main.index('class="ui-lede"') < main.index('class="ui-card"')


def test_customer_record_shows_conversation_and_notes_before_the_edit_form():
    src = (WEB / "templates" / "agency" / "contact.html").read_text(encoding="utf-8")
    assert src.index('aria-labelledby="conv"') < src.index('aria-labelledby="notes-h"') < src.index('aria-labelledby="det"')
    # review: the Archived state stays at the top, in the facts row, not down with the edit form
    assert src.index("Archived</span>") < src.index('aria-labelledby="conv"') and src.count("Archived</span>") == 1


def test_the_inbox_is_named_inbox_and_reply_buttons_still_say_answer():
    from gambit.web import ui_nav
    src = (WEB / "ui_nav.py").read_text(encoding="utf-8")
    assert '"answer", "Inbox"' in src and '("answer", "Answer"' not in src
    assert '"Answer" if show ==' in (WEB / "templates" / "agency" / "answer.html").read_text(encoding="utf-8")
    assert ui_nav is not None

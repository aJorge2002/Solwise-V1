"""The shared app shell: sidebar navigation, theme switch, mobile drawer hooks and static assets."""

from __future__ import annotations

import re

import pytest

from test_web_app import Env, block_network


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)



def test_hidden_pages_mark_no_sidebar_item(env):
    _, html = env.page("/companies")
    assert re.findall(r'<a class="ui-side-link"[^>]*aria-current="page"', html) == []


def test_shell_is_the_agency_frame_with_no_flash_script(env):
    _, html = env.page("/workspace")  # the workspace shell; "/" is the public landing page
    # 2026-11-27 one shell: the agency frame's top bar and sidebar; no collapse, drawer or theme buttons (the theme follows
    # the device or a saved choice, as on the agency pages); phones get the bottom tabs
    assert 'class="ui-topbar ui-frame"' in html and 'class="ui-side ui-frame"' in html and 'class="ui-tabbar"' in html
    for gone in ("data-theme-choice", "data-sidebar-toggle", "data-nav-open"):
        assert gone not in html, gone
    assert "gambit.js" in html and "gambit.css" in html
    # The saved preference is applied in <head>, before the stylesheet paints the page.
    head = html.split("</head>")[0]
    assert head.index("gambit.theme") < head.index("gambit.css")
    assert 'solwise<span aria-hidden="true">.</span>' in html



@pytest.mark.parametrize("asset, marker", [("gambit.css", b"--brand-green: #20a36b"), ("gambit.js", b"gambit.theme")])
def test_static_assets_are_served(env, asset, marker):
    response = env.client.get(f"/static/{asset}")
    assert response.status_code == 200 and marker in response.data
    response.close()


def test_dark_tokens_are_defined_for_both_device_preference_and_explicit_choice(env):
    response = env.client.get("/static/gambit.css")
    css = response.get_data(as_text=True)
    response.close()
    assert '@media (prefers-color-scheme: dark)' in css
    assert ':root:not([data-theme="light"])' in css and ':root[data-theme="dark"]' in css

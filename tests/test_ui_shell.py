"""The shared app shell: sidebar navigation, theme switch, mobile drawer hooks and static assets."""

from __future__ import annotations

import re

import pytest

from test_web_app import Env, block_network


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


@pytest.mark.parametrize("path, label", [
    ("/workspace", "Dashboard"), ("/explore", "Find your business"),
])  # M5.2: /businesses is no longer in the sidebar  # /about is a public page since Phase 2B (no sidebar); see test_public_shell
def test_sidebar_marks_exactly_the_current_page(env, path, label):
    status, html = env.page(path)
    assert status == 200
    current = re.findall(r'<a [^>]*aria-current="page"[^>]*>.*?<span class="nav-label">(.*?)</span>', html)
    assert current == [label]


def test_hidden_pages_mark_no_sidebar_item(env):
    _, html = env.page("/companies")
    assert re.findall(r'<a [^>]*aria-current="page"[^>]*>.*?<span class="nav-label">(.*?)</span>', html) == []


def test_shell_has_theme_switch_drawer_controls_and_no_flash_script(env):
    _, html = env.page("/workspace")  # the workspace shell; "/" is the public landing page
    for choice in ("system", "light", "dark"):
        assert f'data-theme-choice="{choice}"' in html
    assert 'data-sidebar-toggle' in html and 'aria-controls="sidebar"' in html
    assert 'data-nav-open' in html and 'aria-label="Open menu"' in html
    assert "gambit.js" in html and "gambit.css" in html
    # The saved preference is applied in <head>, before the stylesheet paints the page.
    head = html.split("</head>")[0]
    assert head.index("gambit.theme") < head.index("gambit.css")
    assert '<span class="dot">.</span>' in html


def test_demo_mode_links_are_preserved_in_the_shell(env):
    _, html = env.page("/explore?mode=demo")
    assert 'href="/workspace?mode=demo"' in html and 'href="/explore?mode=demo"' in html
    assert "Sample data." in html  # the fictional-data label (renamed from "Demo mode."; ?mode=demo is unchanged)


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

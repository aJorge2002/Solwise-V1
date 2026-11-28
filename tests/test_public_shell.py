"""Phase 2B slice 1: the public page shell, shared head and tokens, self-hosted Inter, the
"Sample data" label for fictional data, and the workspace overview that replaces the old home.

Server-side tests through the real Flask app (no network: ``block_network``)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from test_web_app import Env, block_network

STATIC = Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static"
TEMPLATES = STATIC.parent / "templates"


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


def head(html):
    return html.split("</head>", 1)[0]


# ---------------------------------------------------------------- the public home



def test_home_no_longer_offers_a_company_search_that_has_no_data_behind_it(env):
    _, html = env.page("/")
    assert 'action="/companies"' not in html and "Find a company to analyze" not in html
    assert "No live financial data source" not in html and "Supported companies" not in html



# ---------------------------------------------------------------- one head, one type system


@pytest.mark.parametrize("path", ["/", "/explore", "/businesses", "/workspace"])
def test_every_layout_shares_the_theme_script_and_the_self_hosted_font(env, path):
    _, html = env.page(path)
    top = head(html)
    assert top.index("gambit.theme") < top.index("gambit.css")  # no theme flash
    assert '<link rel="preload" href="/static/fonts/inter-latin.woff2" as="font" type="font/woff2" crossorigin>' in top
    assert "fonts.googleapis.com" not in html and "fonts.gstatic.com" not in html



def test_inter_is_self_hosted_small_and_shipped_with_its_license(env):
    font = env.client.get("/static/fonts/inter-latin.woff2")
    assert font.status_code == 200 and font.data[:4] == b"wOF2" and len(font.data) < 60_000
    license_text = env.client.get("/static/fonts/Inter-LICENSE.txt").get_data(as_text=True)
    assert "SIL Open Font License" in license_text and "The Inter Project Authors" in license_text
    css = (STATIC / "gambit.css").read_text(encoding="utf-8")
    face = re.search(r"@font-face\s*\{[^}]*font-family:\s*\"Inter\"[^}]*\}", css).group(0)
    assert "url(\"fonts/inter-latin.woff2\")" in face and "font-display: swap" in face
    assert re.search(r"--font:\s*\"Inter\",\s*\"Inter Fallback\"", css)


def test_no_template_loads_fonts_or_scripts_from_another_site():
    for template in TEMPLATES.glob("*.html"):
        text = template.read_text(encoding="utf-8")
        assert not re.search(r'<(script|link)[^>]+(src|href)="https?://', text), template.name


# ---------------------------------------------------------------- tokens


def test_tokens_define_radius_motion_and_the_four_evidence_tiers_in_every_theme():
    css = (STATIC / "gambit.css").read_text(encoding="utf-8")
    blocks = [css.split(":root {", 2)[2].split("}", 1)[0],
              css.split(':root:not([data-theme="light"]) {', 1)[1].split("}", 1)[0],
              css.split(':root[data-theme="dark"] {', 1)[1].split("}", 1)[0]]
    for block in blocks:
        for tier in ("reported", "calculated", "interpretation", "open"):
            assert f"--tier-{tier}:" in block and f"--tier-{tier}-soft:" in block, tier
    for token in ("--r-sm:", "--r-md:", "--r-lg:", "--r-pill:", "--dur-fast:", "--dur:", "--dur-slow:"):
        assert token in css, token
    assert "@media (prefers-reduced-motion: reduce)" in css


# ---------------------------------------------------------------- "Sample data" replaces the "Demo" label



# ---------------------------------------------------------------- the workspace overview



def test_the_workspace_keeps_a_link_back_to_the_public_home(env):
    status, html = env.page("/workspace")
    assert status == 200 and 'href="/"' in html


# ---------------------------------------------------------------- Phase 2B slice A: public pages never show the sidebar

PUBLIC_PAGES = ["/", "/start", "/start?role=owner", "/start?role=owner&goal=understand", "/for/owners", "/for/analysts",
                "/demo/apple", "/demo/apple?step=3&guess=show", "/demo/apple/summary", "/demo/apple/dashboard",
                "/about", "/owner", "/owner/not-found?name=Harbor&location=San+Luis+Obispo", "/no-such-page"]


@pytest.mark.parametrize("path", PUBLIC_PAGES)
def test_public_pages_use_the_top_navigation_and_never_the_workspace_sidebar(env, path):
    response = env.client.get(path)
    html = response.get_data(as_text=True)
    assert response.status_code in (200, 404), path
    assert 'class="ui-side ui-frame"' not in html and "data-sidebar-toggle" not in html and "mode-switch" not in html, path
    assert "pub" in re.search(r"<body class=\"([^\"]*)\"", html).group(1).split(), path


@pytest.mark.parametrize("path", ["/owner?mode=demo", "/owner/not-found?name=Harbor&location=San+Luis+Obispo&mode=demo"])
def test_sample_data_is_still_labelled_on_public_owner_pages(env, path):
    _, html = env.page(path)
    assert "Sample data." in html and 'class="ui-side ui-frame"' not in html




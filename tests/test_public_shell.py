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


def test_home_is_a_public_landing_page_without_the_workspace_sidebar(env):
    status, html = env.page("/")
    assert status == 200
    assert 'id="sidebar"' not in html and 'class="pub-nav"' in html
    assert '<main id="main"' in html and 'class="skip" href="#main"' in html and "<footer" in html
    assert "<h1" in html and html.count("<h1") == 1


def test_home_no_longer_offers_a_company_search_that_has_no_data_behind_it(env):
    _, html = env.page("/")
    assert 'action="/companies"' not in html and "Find a company to analyze" not in html
    assert "No live financial data source" not in html and "Supported companies" not in html


def test_the_public_nav_only_links_to_pages_that_exist(env):
    _, html = env.page("/")
    nav = html.split('class="pub-nav"', 1)[1].split("</header>", 1)[0]
    links = [h for h in re.findall(r'href="([^"#]+)', nav) if h.startswith("/") and not h.startswith("/static/")]
    assert links, "the public nav has internal links"
    for link in links:
        assert env.client.get(link).status_code in (200, 302), link


# ---------------------------------------------------------------- one head, one type system


@pytest.mark.parametrize("path", ["/", "/explore", "/businesses", "/workspace"])
def test_every_layout_shares_the_theme_script_and_the_self_hosted_font(env, path):
    _, html = env.page(path)
    top = head(html)
    assert top.index("gambit.theme") < top.index("gambit.css")  # no theme flash
    assert '<link rel="preload" href="/static/fonts/inter-latin.woff2" as="font" type="font/woff2" crossorigin>' in top
    assert "fonts.googleapis.com" not in html and "fonts.gstatic.com" not in html


def test_only_public_pages_load_the_public_stylesheet(env):
    assert "public.css" in head(env.page("/")[1])
    assert "public.css" not in head(env.page("/explore")[1])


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


def test_fictional_data_is_labelled_sample_data_and_mode_demo_still_works(env):
    status, html = env.page("/explore?mode=demo")
    assert status == 200
    assert "mode-switch" not in html and "Sample data." in html and "Demo mode." not in html
    assert 'href="/explore?mode=demo"' in html  # sidebar links keep the mode


# ---------------------------------------------------------------- the workspace overview


def test_the_workspace_overview_is_the_sidebar_home(env):
    status, html = env.page("/workspace")
    assert status == 200
    current = re.findall(r'<a [^>]*aria-current="page"[^>]*>.*?<span class="nav-label">(.*?)</span>', html)
    assert current == ["Home"]  # the overview is Home: next step, files, six areas
    assert 'href="/explore"' in html and 'href="/businesses"' not in html  # "Your businesses" is unlinked (still works by address)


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
    assert 'id="sidebar"' not in html and "data-sidebar-toggle" not in html and "mode-switch" not in html, path
    assert "pub" in re.search(r"<body class=\"([^\"]*)\"", html).group(1).split(), path


@pytest.mark.parametrize("path", ["/owner?mode=demo", "/owner/not-found?name=Harbor&location=San+Luis+Obispo&mode=demo"])
def test_sample_data_is_still_labelled_on_public_owner_pages(env, path):
    _, html = env.page(path)
    assert "Sample data." in html and 'id="sidebar"' not in html


@pytest.mark.parametrize("path", ["/workspace", "/explore", "/businesses", "/companies"])
def test_the_workspace_keeps_its_sidebar(env, path):
    _, html = env.page(path)
    assert 'id="sidebar"' in html and "pub-nav" not in html


def test_sign_in_pages_are_public_pages_and_the_signed_in_app_keeps_its_sidebar(tmp_path):
    from test_deep_research_web import Env as AuthEnv  # accounts on, with a fake Supabase
    env = AuthEnv(tmp_path)
    visitor = env.app.test_client()
    for path in ("/login", "/signup", "/check-email"):
        html = visitor.get(path).get_data(as_text=True)
        assert 'id="sidebar"' not in html and 'class="pub-nav"' in html, path
    home = visitor.get("/").get_data(as_text=True)
    nav = home.split('class="pub-nav"', 1)[1].split("</header>", 1)[0]
    assert ">Sign in<" in nav and "Open workspace" not in nav  # signed out: the way in is signing in
    member = env.signed_in("member@test.co")
    for path in ("/account", "/deep-research"):
        html = member.get(path).get_data(as_text=True)
        assert 'id="sidebar"' in html, path
    nav = member.get("/").get_data(as_text=True).split('class="pub-nav"', 1)[1].split("</header>", 1)[0]
    assert ">Workspace<" in nav and ">Sign in<" not in nav


def test_unauthenticated_visitors_still_cannot_reach_private_pages(tmp_path):
    from test_deep_research_web import Env as AuthEnv
    env = AuthEnv(tmp_path)
    visitor = env.app.test_client()
    for path in ("/account", "/deep-research"):
        response = visitor.get(path)
        assert response.status_code == 302 and "/login" in response.headers["Location"], path

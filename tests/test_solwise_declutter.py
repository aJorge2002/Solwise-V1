"""Solwise declutter and rebrand: the visible name, the one flow, and nothing linking to hidden pages.

Server-side tests through the real Flask app (no network: ``block_network``)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from test_web_app import Env, block_network

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "gambit"
TEMPLATES = SRC / "web" / "templates"
STATIC = SRC / "web" / "static"

# "Gambit", a ">gambit<" or "gambit<span" wordmark, or "gambit." used as a word (not gambit.css / gambit.theme).
TEMPLATE_BRAND = re.compile(r"Gambit|>gambit<|gambit(?=<span)|gambit\.(?![A-Za-z_])")


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


def main_of(html):
    return html.split('<main id="main"', 1)[1].split("</main>", 1)[0]


# ---------------------------------------------------------------- R1 brand


def test_no_template_shows_the_old_name():
    offenders = []
    for template in sorted(TEMPLATES.glob("*.html")):
        for number, line in enumerate(template.read_text(encoding="utf-8").splitlines(), 1):
            if TEMPLATE_BRAND.search(line):
                offenders.append(f"{template.name}:{number}: {line.strip()[:90]}")
    assert offenders == []


@pytest.mark.parametrize("path", ["/", "/about"])
def test_the_public_logo_says_solwise(env, path):
    _, html = env.page(path)
    assert 'solwise<span class="dot">.</span>' in html
    assert 'aria-label="Solwise home"' in html


def test_the_workspace_logo_and_collapsed_mark_say_solwise(env):
    _, html = env.page("/workspace")
    assert '<span class="brand-word">solwise</span>' in html
    assert '<span class="brand-mark" aria-hidden="true">s</span>' in html
    assert 'aria-label="Solwise workspace overview"' in html


def test_asset_and_storage_names_are_unchanged(env):
    _, html = env.page("/workspace")
    head = html.split("</head>", 1)[0]
    assert "gambit.css" in head and "gambit.js" in head and "gambit.theme" in head


PY_BRAND = re.compile(r"\bGambit\b|\bgambit\.(?![A-Za-z_])")
# Strings that keep the old name on purpose: never shown on a page. Add an entry only with a reason.
ALLOWED_PY = {
    ("db/connection.py", "Gambit"),  # the existing data folder %LOCALAPPDATA%\Gambit; renaming would orphan data
}


def _docstring_nodes(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                ids.add(id(first.value))
    return ids


def branded_strings():
    found = []
    files = sorted(SRC.rglob("*.py")) + [ROOT / "run.py"]
    for path in files:
        rel = path.relative_to(SRC).as_posix() if path.is_relative_to(SRC) else path.name
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs
                    and PY_BRAND.search(node.value) and (rel, node.value) not in ALLOWED_PY):
                found.append(f"{rel}:{node.lineno}: {node.value[:90]!r}")
    return found


def test_no_user_facing_python_string_still_says_gambit():
    assert branded_strings() == []


from test_deep_research_web import Env as AuthEnv  # accounts on, fake Supabase

HIDDEN_PREFIXES = ("/start", "/for/", "/analyst", "/demo/", "/companies", "/deep-research", "/owner")


def hidden_links(html):
    links = re.findall(r'href="(/[^"#?]*)', html)
    return [h for h in links if h.startswith(HIDDEN_PREFIXES)]


def nav_of(html):
    return html.split('class="pub-nav"', 1)[1].split("</header>", 1)[0]


def footer_of(html):
    return html.split('class="pub-footer"', 1)[1].split("</footer>", 1)[0]


# ---------------------------------------------------------------- R2 declutter: public layout


def test_the_public_nav_offers_how_it_works_and_upload_only(env):
    nav = nav_of(env.page("/")[1])
    assert "Apple example" not in nav
    cta = re.search(r'<a class="btn btn-small pub-cta" href="([^"]+)">([^<]+)<', nav)
    assert cta.group(1) == "/workspace" and cta.group(2) == "Upload your statement"  # M5.2: upload is the way in
    assert 'href="/#how"' in nav


def test_the_public_footer_drops_promo_links_and_states_privacy(env):
    footer = footer_of(env.page("/")[1])
    for gone in ("Apple example", "For business owners", "For analysts", "Ask simply"):
        assert gone not in footer, gone
    assert "Business listings are public. Your uploaded figures stay private to your account." in footer
    assert 'href="/about"' in footer


@pytest.mark.parametrize("path", ["/", "/about", "/no-such-page"])
def test_kept_public_pages_never_link_to_hidden_pages(env, path):
    html = env.client.get(path).get_data(as_text=True)
    assert hidden_links(html) == [], path


def test_sign_in_pages_never_link_to_hidden_pages(tmp_path):
    visitor = AuthEnv(tmp_path).app.test_client()
    for path in ("/login", "/signup", "/check-email"):
        html = visitor.get(path).get_data(as_text=True)
        assert hidden_links(html) == [], path
        assert "Apple" not in html, path


@pytest.mark.parametrize("path, status", [
    ("/start", 200), ("/for/owners", 200), ("/for/analysts", 200), ("/demo/apple", 200),
    ("/demo/apple/summary", 200), ("/demo/apple/dashboard", 200), ("/companies", 200), ("/owner", 200),
    ("/analyst", 302),
])
def test_hidden_pages_still_work_by_address(env, path, status):
    assert env.client.get(path).status_code == status, path


def test_a_signed_out_visitor_who_clicks_find_your_business_signs_in_then_returns(tmp_path):
    visitor = AuthEnv(tmp_path).app.test_client()
    response = visitor.get("/explore")
    assert response.status_code == 302
    location = response.headers["Location"]
    assert "/login" in location and "next=/explore" in location.replace("%2F", "/")


# ---------------------------------------------------------------- R3 home page

HEADLINE = "Upload your books. See what they actually show."  # 2026-10-18 landing revamp


def test_the_home_page_says_what_it_does_in_one_sentence(env):
    body = main_of(env.page("/")[1])
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S).group(1)
    assert re.sub(r"<[^>]+>", "", h1).strip() in (HEADLINE, HEADLINE.replace("&#39;", "'"))
    assert "Every finding points to the row it came from. Nothing is guessed." in body


def test_the_home_page_has_exactly_one_primary_action(env):
    body = main_of(env.page("/")[1])
    buttons = re.findall(r'<a class="btn btn-hero[^"]*" href="([^"]+)">([^<]+)<', body)
    assert buttons == [("/workspace", "Upload your statement")]  # M5.2


def test_how_it_works_is_the_three_step_flow(env):
    body = main_of(env.page("/")[1])
    how = body.split('id="how"', 1)[1].split("</section>", 1)[0]
    steps = re.findall(r"<h3>(.*?)</h3>", how)
    assert steps == ["Upload your profit and loss", "Check how it was read", "Review the results"]  # M5.2 (5.5)
    assert "Also reads sales exports, stock reports, balance sheets and cash flow statements." in how   # 2026-10-18: says what it reads today


def test_the_example_finding_shows_number_formula_source_and_what_is_not_proven(env):
    body = main_of(env.page("/")[1])
    card = body.split('class="example-card"', 1)[1].split("</figure>", 1)[0]
    for text in ("Net revenue fell 12.5%", "$120,000.00", "$105,000.00", "= −12.5%", "Rows 2 to 9",
                 "Not proven", "Sample figures, not a real business."):
        assert text in card, text


def test_the_home_page_has_no_apple_roles_or_slogan(env):
    # Photos came back on 2026-10-11 (owner: "old look, new words"); test_photography.py covers them.
    html = env.page("/")[1]
    for gone in ("Apple", "an analyst", "I run a business", "Ask simply", "data-resume-slot", "apple.css"):
        assert gone not in html, gone


def test_every_class_the_home_page_lays_out_with_is_in_a_stylesheet_it_loads(env):
    # Regression: M5.1 dropped apple.css from the home page, and the steps lost their styles ("1. 1").
    html = env.page("/")[1]
    sheets = re.findall(r'<link rel="stylesheet" href="/static/([^"?]+)', html)
    css = "".join((STATIC / name).read_text(encoding="utf-8") for name in sheets)
    for cls in ("hero-grid", "hero-photo", "preview-card", "preview-top", "pv-foot", "ln-frame", "ln-stage",
                "how-grid", "how-steps", "how-n", "example-card", "pub-split", "tier-card", "ln-reads-list"):
        assert f'class="{cls}' in html or f' {cls}"' in html or f" {cls} " in html, cls
        assert re.search(rf"\.{cls}\b[^{{]*\{{", css), cls


def test_the_labels_section_shows_the_four_labels(env):
    body = main_of(env.page("/")[1])
    honest = body.split('aria-labelledby="honest-title"', 1)[1].split("</section>", 1)[0]
    for label in ("Reported", "Calculated", "Worth checking", "Not enough evidence"):
        assert label in honest, label


# ---------------------------------------------------------------- R2 declutter: the signed-in app


def sidebar_labels(html):
    side = html.split('id="sidebar"', 1)[1].split("</aside>", 1)[0]
    return re.findall(r'<span class="nav-label">(.*?)</span>', side)


def test_the_sidebar_offers_only_the_one_flow_with_accounts_off(env):
    labels = sidebar_labels(env.page("/workspace")[1])
    assert labels == ["Home", "Find your business", "Help"]   # 2026-10-18: attribution is in the footer


def test_the_sidebar_offers_only_the_one_flow_when_signed_in(tmp_path):
    member = AuthEnv(tmp_path).signed_in("member@test.co")
    labels = sidebar_labels(member.get("/workspace").get_data(as_text=True))
    assert labels == ["Upload a file", "Overview", "Explore", "Files &amp; reports", "Help", "Account"]   # 2026-10-18 redesign: three primary destinations, Help and Account secondary


@pytest.mark.parametrize("path", ["/workspace", "/explore", "/businesses"])
def test_kept_workspace_pages_never_link_to_hidden_pages(env, path):
    status, html = env.page(path)
    assert status == 200 and hidden_links(html) == [], path


def test_signed_in_pages_never_link_to_hidden_pages(tmp_path):
    member = AuthEnv(tmp_path).signed_in("member@test.co")
    for path in ("/workspace", "/businesses", "/financials", "/account"):
        html = member.get(path).get_data(as_text=True)
        assert hidden_links(html) == [], path
        assert "Ask a question" not in html, path


def test_the_data_mode_switch_is_gone_but_sample_data_is_labelled_with_a_way_out(env):
    _, html = env.page("/explore?mode=demo")
    assert "mode-switch" not in html
    assert "Sample data." in html
    assert re.search(r'<a href="/explore">Use real data</a>', html)


def test_the_find_and_list_pages_use_the_flow_names(env):
    explore = main_of(env.page("/explore")[1])
    businesses = main_of(env.page("/businesses")[1])
    assert "<h1>Find your business</h1>" in explore
    assert "<h1>Your businesses</h1>" in businesses


# ---------------------------------------------------------------- M5.2 (5.6) honest wording about the uploaded file


def test_no_template_still_claims_the_upload_is_never_kept():
    """Since M5.2 the file is held for up to 15 minutes while it is checked, so "never stored" and "not kept" are no
    longer true. The one claim that stays true is that it is never sent to the AI."""
    for template in sorted(TEMPLATES.glob("*.html")):
        body = template.read_text(encoding="utf-8").replace("never sent to the AI", "")
        body = body.replace("contact details are never stored", "")  # M6: true (they are dropped at upload)
        for claim in ("never stored", "not kept", "not stored", "never kept", "attach the same file"):
            assert claim not in body.lower(), (template.name, claim)


def test_the_sidebar_marks_business_search_as_coming_soon_when_paused(tmp_path):
    from gambit.web.app import create_app

    app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"), environ={}, search_paused=True)
    html = app.test_client().get("/workspace").get_data(as_text=True)
    side = html.split('id="sidebar"', 1)[1].split("</aside>", 1)[0]
    assert "Find your business" not in side


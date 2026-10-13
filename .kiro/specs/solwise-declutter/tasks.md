# Solwise Declutter and Rebrand Implementation Plan

> **For agentic workers (Kiro):** Work task by task, in order. Steps use checkbox (`- [ ]`) syntax for tracking. Each task is test first: write the failing test, watch it fail, make the change, watch it pass. Stop at the end of Task 6 and report.

**Goal:** Show Solwise everywhere a person can see it, and strip the site down to one path: find your business -> upload your profit and loss -> review the results.

**Architecture:** Template and copy changes only. Hidden pages are unlinked from every kept page but still work at their URLs. Python changes are limited to user-visible string literals. New guard tests live in `tests/test_solwise_declutter.py`.

**Tech Stack:** Python 3.13, Flask 3.1.3 (Jinja templates), pytest 9.1.1, Node `node --test` for `tests/js`.

**Spec:** `.kiro/specs/solwise-declutter/requirements.md` and `design.md` (read both first). Project context: `HANDOFF.md`, `docs/brain/00 Overview.md`, `docs/brain/01 Architecture Rules.md`.

## Global Constraints

- No new dependencies. Python 3.13, Flask 3.1.3, pytest 9.1.1.
- No changes to routes, `PRIVATE_ENDPOINTS`, the database, `gambit.books` logic, `gambit.books_import` logic, authentication or AI behaviour. In Python, edit string literals only.
- Hidden pages stay reachable by URL: `/start`, `/for/owners`, `/for/analysts`, `/analyst`, `/demo/apple*`, `/companies*`, `/deep-research*`, `/owner*`. Do not delete their templates, routes or tests.
- Do NOT rename: the `gambit` package and imports, `GAMBIT_*` env vars, the `%LOCALAPPDATA%\Gambit` data folder, `gambit.css`, `gambit.js`, localStorage keys `gambit.theme` / `gambit.sidebar` / `gambit.visitor`, `GambitPublic`, schema or version ids such as `gambit.books_import.result.v1` and `gambit.financials.clarification.v1`, `USER_AGENT` in `research/groq.py`, `ROBOTS_TOKEN` in `research/safe_fetch.py`, docstrings, comments, `docs/brain` history.
- Brand words: prose uses `Solwise` (possessive `Solwise's`); the logo wordmark is `solwise<span class="dot">.</span>`; the collapsed sidebar mark is `s`; aria-labels read `Solwise home` / `Solwise workspace overview`.
- Exact home copy. Headline: `Upload your profit and loss. See what your numbers show, and what they can't.` Subline: `Every finding points to the row it came from. Nothing is guessed.` Button: `Find your business` -> `/explore`.
- Copy style: plain words, no slogans, no "coming soon".
- This folder has no git. Do not run `git init` or commit. At the end, report every changed file.
- Preserve each file's line endings (some Python files are CRLF).
- Tests use synthetic data only and block the network (`block_network`).
- A running dev server caches templates: restart it after template edits.

## Review Focus

1. A signed-out visitor with accounts on clicks "Find your business": expect sign-in, then back to `/explore`. Test in Task 3.
2. Someone in sample-data mode (`?mode=demo`) after the switch is removed: expect "Sample data." and a "Use real data" link, never a dead end. Test in Task 5.
3. A changed message string that an existing test or JSON fixture compares exactly: expect only the brand word to differ. Handled in Task 2, Step 4.
4. A 320-375 px phone on the new home page: expect no sideways scroll, including the long formula line. Checked in Task 6.
5. Screen-reader users: the logo's aria-label should say "Solwise home", not "gambit. home". Test in Task 1.

---

### Task 1: Rename the brand in templates

**Files:**
- Create: `tests/test_solwise_declutter.py`
- Modify: every file in `src/gambit/web/templates/*.html` that the scan reports (expect about 30, including the unused `home.html` and `analyst.html`)

**Interfaces:**
- Produces in `tests/test_solwise_declutter.py`: fixture `env`, constants `ROOT`, `SRC`, `TEMPLATES`, helper `main_of(html)`. Later tasks add tests to this file.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_solwise_declutter.py`:

```python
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
```

- [ ] **Step 2: Run the tests to see them fail**

Run: `python -m pytest tests/test_solwise_declutter.py -q`
Expected: FAIL. `test_no_template_shows_the_old_name` lists about 77 lines; the logo tests fail. `test_asset_and_storage_names_are_unchanged` passes.

- [ ] **Step 3: Edit every reported line**

Rules (apply to each line the scan lists):
- `gambit<span class="dot">.</span>` -> `solwise<span class="dot">.</span>`
- `<span class="brand-word">gambit</span><span class="brand-mark" aria-hidden="true">g</span>` -> `<span class="brand-word">solwise</span><span class="brand-mark" aria-hidden="true">s</span>`
- `aria-label="gambit. home"` -> `aria-label="Solwise home"`; `aria-label="gambit. workspace overview"` -> `aria-label="Solwise workspace overview"`
- In `<title>` blocks: `&middot; gambit.` -> `&middot; Solwise`; a bare `gambit.` title -> `Solwise`
- In prose: `gambit.` -> `Solwise`, `Gambit` -> `Solwise`, `Gambit's` -> `Solwise's`
- Do not touch `gambit.css`, `gambit.js`, `gambit.theme`, `gambit.sidebar`, `gambit.visitor`, `url_for(...)` names or CSS classes.

Two lines also change meaning, not only the name. Make these exact replacements:
- `_public_base.html` default title: `{% block title %}Solwise &middot; See what your numbers show{% endblock %}`
- `_public_base.html` default description: `{% block description %}Upload your profit and loss and see what your numbers show, with the source row behind every finding.{% endblock %}`
- `base.html` meta description: `content="Upload your profit and loss and see what your numbers show, with the source row behind every finding."`

- [ ] **Step 4: Run the tests to see them pass**

Run: `python -m pytest tests/test_solwise_declutter.py -q`
Expected: PASS (4 tests).

- [ ] **Step 5: Run the existing shell tests and fix brand-only breakage**

Run: `python -m pytest tests/test_ui_shell.py tests/test_public_shell.py tests/test_web_app.py tests/test_welcome_flow.py tests/test_onboarding_routes.py -q`
Expected: PASS, or failures caused only by the brand word. Fix only those (for example `"What brings you to Gambit?"` in `tests/test_welcome_flow.py:137-141` becomes `"What brings you to Solwise?"`). Leave menu and home-page failures for Tasks 3 to 5.

- [ ] **Step 6: Record changed files** (no git; keep a list for the final report)

---

### Task 2: Rename the brand in user-visible Python strings

**Files:**
- Modify: `tests/test_solwise_declutter.py` (add the AST test)
- Modify: each file the AST test reports. Expect about 37 files, including `web/financials.py`, `web/app.py`, `web/onboarding.py`, `web/welcome.py`, `web/apple_story.py`, `insights/diagnosis.py`, `insights/recommendations.py`, `insights/interpret.py`, `insights/metering.py`, `books/normalize.py`, `books/validate.py`, `books/report.py`, `books_import/finish.py`, `books_import/long_layouts.py`, `books_import/wide_layouts.py`, `books_import/importer.py`, `discovery/*.py`, `finance/*.py`, `auth/client.py`, plus `run.py`.
- Possibly modify: tests and JSON fixtures under `tests/` that compare a changed message exactly.

**Interfaces:**
- Consumes: `SRC`, `ROOT` from Task 1.
- Produces: `branded_strings() -> list[str]` (test helper).

The owner approved this rename on 2026-10-11, including message text in `books`, `books_import` and `books_store`. That approval covers string literals only. Change no logic.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_solwise_declutter.py`:

```python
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
```

- [ ] **Step 2: Run it to see it fail**

Run: `python -m pytest tests/test_solwise_declutter.py::test_no_user_facing_python_string_still_says_gambit -q`
Expected: FAIL, listing about 95 strings.

- [ ] **Step 3: Edit each listed string**

- `Gambit` -> `Solwise`, `Gambit's` -> `Solwise's`, `gambit.` (as a word) -> `Solwise`.
- Examples: `web/app.py:1358` becomes `print(f"Solwise is running at http://127.0.0.1:{args.port}  (this computer only, no login)")`. `web/app.py:1084` becomes `"Accounts are not configured in this build of Solwise. The rest of the app works without signing in."`. `web/onboarding.py:107` becomes `"Listed in OpenStreetMap; Solwise has not independently checked it."`.
- Leave the string unchanged and add it to `ALLOWED_PY` with a one-line reason **only** if it is one of these:
  - a value compared against stored data or a file format (for example a marker that `diagnostics/store.py` writes and later reads back);
  - a value sent to another service.

  Check with Grep that the same text isn't written anywhere else before you decide.
- Edit only the literal text. Keep implicit string concatenation, f-string fields and line endings exactly as they are.

- [ ] **Step 4: Run the whole suite and fix brand-only expectations**

Run: `python -m pytest -q`
Expected: failures only where a test or fixture compares a changed message. Find them with `grep -rn "Gambit" tests/`. Change only the brand word, for example in `tests/fixtures/books/*.json`. Leave failures about menus and the home page for Tasks 3 to 5, and write down which ones they are.

- [ ] **Step 5: Run the new test again**

Run: `python -m pytest tests/test_solwise_declutter.py -q`
Expected: PASS (5 tests).

- [ ] **Step 6: Record changed files**

---

### Task 3: Public top nav, footer and login page

**Files:**
- Modify: `src/gambit/web/templates/_public_base.html:17-74`
- Modify: `src/gambit/web/templates/login.html:34`
- Modify: `tests/test_solwise_declutter.py`

**Interfaces:**
- Produces: `HIDDEN_PREFIXES`, `hidden_links(html) -> list[str]`, `AUTH_ENV` import, used again in Task 5.

- [ ] **Step 1: Write the failing tests**

Append:

```python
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


def test_the_public_nav_offers_how_it_works_and_find_your_business_only(env):
    nav = nav_of(env.page("/")[1])
    assert "Apple example" not in nav
    cta = re.search(r'<a class="btn btn-small pub-cta" href="([^"]+)">([^<]+)<', nav)
    assert cta.group(1) == "/explore" and cta.group(2) == "Find your business"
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
```

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_solwise_declutter.py -q -k "public_nav or public_footer or kept_public or sign_in_pages or hidden_pages or signed_out"`
Expected: the nav, footer, kept-pages (`/`) and sign-in-pages tests FAIL. `hidden_pages_still_work` and `signed_out` PASS: they guard behaviour that must not change.

- [ ] **Step 3: Edit `_public_base.html`**

Replace the `<nav class="pub-links">` block (lines 24-27) with:

```html
        <nav class="pub-links" aria-label="Main">
          <a href="{{ url_for('home') }}#how">How it works</a>
        </nav>
```

Replace line 36 (the "Get started" button) with:

```html
          <a class="btn btn-small pub-cta" href="{{ url_for('explore') }}">Find your business</a>
```

Replace the footer brand paragraph, links and note (lines 55-70) with:

```html
      <div class="pub-foot-brand">
        <a class="brand" href="{{ url_for('home') }}" aria-label="Solwise home">solwise<span class="dot">.</span></a>
      </div>
      <nav class="pub-foot-links" aria-label="Footer">
        <h2 class="foot-h">Product</h2>
        <a href="{{ url_for('home') }}#how">How it works</a>
        <a href="{{ url_for('about') }}">Data &amp; attribution</a>
      </nav>
      <div class="pub-foot-note">
        <h2 class="foot-h">Your data</h2>
        <p>Business listings are public. Your uploaded figures stay private to your account.</p>
      </div>
```

- [ ] **Step 4: Edit `login.html`**

Delete line 34 (`<p class="auth-note">You don't need an account to explore. ...Apple example</a></p>`). If `about.html`, `signup.html` or `check_email.html` link to a hidden page, delete that link and the sentence that introduces it.

- [ ] **Step 5: Run the tests to see them pass**

Run: `python -m pytest tests/test_solwise_declutter.py tests/test_public_shell.py -q`
Expected: the new tests PASS. `/` may still fail `kept_public_pages_never_link_to_hidden_pages` until Task 4 rewrites the home page; that is expected here. `test_public_shell.py::test_the_public_nav_only_links_to_pages_that_exist` must PASS.

- [ ] **Step 6: Record changed files**

---

### Task 4: Text-first home page

**Files:**
- Modify (rewrite): `src/gambit/web/templates/landing.html`
- Modify: `src/gambit/web/static/public.css` (append a block at the end)
- Modify: `tests/test_solwise_declutter.py`, `tests/test_photography.py:37-56,57,91-96`, `tests/test_welcome_flow.py:198-211`, `tests/test_onboarding_routes.py:56`
- Do not change: `app.py` `home()` still passes `preview=`; the template simply stops using it.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_solwise_declutter.py`:

```python
# ---------------------------------------------------------------- R3 home page

HEADLINE = "Upload your profit and loss. See what your numbers show, and what they can&#39;t."


def test_the_home_page_says_what_it_does_in_one_sentence(env):
    body = main_of(env.page("/")[1])
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S).group(1)
    assert re.sub(r"<[^>]+>", "", h1).strip() in (HEADLINE, HEADLINE.replace("&#39;", "'"))
    assert "Every finding points to the row it came from. Nothing is guessed." in body


def test_the_home_page_has_exactly_one_primary_action(env):
    body = main_of(env.page("/")[1])
    buttons = re.findall(r'<a class="btn btn-hero[^"]*" href="([^"]+)">([^<]+)<', body)
    assert buttons == [("/explore", "Find your business")]


def test_how_it_works_is_the_three_step_flow(env):
    body = main_of(env.page("/")[1])
    how = body.split('id="how"', 1)[1].split("</section>", 1)[0]
    steps = re.findall(r"<h3>(.*?)</h3>", how)
    assert steps == ["Find your business", "Upload your profit and loss", "Review the results"]


def test_the_example_finding_shows_number_formula_source_and_what_is_not_proven(env):
    body = main_of(env.page("/")[1])
    card = body.split('class="example-card"', 1)[1].split("</figure>", 1)[0]
    for text in ("Net revenue fell 12.5%", "$120,000.00", "$105,000.00", "= −12.5%", "Rows 2 to 9",
                 "Not proven", "Sample figures, not a real business."):
        assert text in card, text


def test_the_home_page_has_no_photos_apple_roles_or_slogan(env):
    html = env.page("/")[1]
    assert "<img" not in html
    for gone in ("Apple", "an analyst", "I run a business", "Ask simply", "data-resume-slot", "apple.css"):
        assert gone not in html, gone
```

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_solwise_declutter.py -q -k "home_page or how_it_works or example_finding"`
Expected: FAIL (5 tests).

- [ ] **Step 3: Rewrite `landing.html`**

Replace the whole file with:

```html
{% extends "_public_base.html" %}

{% block content %}
<section class="hero hero-home" aria-labelledby="hero-title">
  <div class="wrap-pub hero-solo">
    <h1 id="hero-title">Upload your profit and loss. See what your numbers show, and what they can't.</h1>
    <p class="hero-lead">Every finding points to the row it came from. Nothing is guessed.</p>
    <div class="hero-actions">
      <a class="btn btn-hero" href="{{ url_for('explore') }}">Find your business</a>
    </div>
  </div>
</section>

<section class="band band-alt" id="how" aria-labelledby="how-title">
  <div class="wrap-pub">
    <p class="kicker">How it works</p>
    <h2 id="how-title" class="band-title">Three steps</h2>
    <ol class="how-steps">
      <li><span class="how-n" aria-hidden="true">1</span><div><h3>Find your business</h3><p>Search public map data by name or ZIP code.</p></div></li>
      <li><span class="how-n" aria-hidden="true">2</span><div><h3>Upload your profit and loss</h3><p>A CSV export. If something in the file is unclear, you are asked, not guessed for.</p></div></li>
      <li><span class="how-n" aria-hidden="true">3</span><div><h3>Review the results</h3><p>Each finding shows its number, its formula and the rows it came from.</p></div></li>
    </ol>
  </div>
</section>

<section class="band" aria-labelledby="example-title">
  <div class="wrap-pub">
    <p class="kicker">What a result looks like</p>
    <h2 id="example-title" class="band-title">One finding, with its evidence</h2>
    <figure class="example-card" aria-labelledby="example-cap">
      <p class="example-figure">Net revenue fell 12.5%</p>
      <p>From $120,000.00 in 2024 to $105,000.00 in 2025. <span class="chip">Calculated</span></p>
      <dl class="example-facts">
        <div><dt>Formula</dt><dd>(105,000.00 − 120,000.00) ÷ 120,000.00 = −12.5%</dd></div>
        <div><dt>Source</dt><dd>Rows 2 to 9 of the uploaded file</dd></div>
        <div><dt>Not proven</dt><dd>Why it fell. A profit and loss shows that revenue fell, not the cause.</dd></div>
      </dl>
      <figcaption id="example-cap">Sample figures, not a real business.</figcaption>
    </figure>
  </div>
</section>

<section class="band band-alt" aria-labelledby="honest-title">
  <div class="wrap-pub">
    <h2 id="honest-title" class="band-title">Every finding says how sure it is</h2>
    <p class="band-lead">A missing figure is never treated as zero. When your file cannot answer a question, Solwise says so.</p>
  </div>
</section>
{% endblock %}
```

(The `footer_fine` override with photo credits is removed on purpose; the default OpenStreetMap line from `_public_base.html` remains.)

- [ ] **Step 4: Append the styles to `public.css`**

```css
/* Solwise home: text-first hero and the sample finding (2026-10-11) */
.hero-solo { max-width: 46rem; }
.example-card { margin: var(--s4) 0 0; max-width: 46rem; padding: var(--s5); border: 1px solid var(--border); border-radius: var(--r-lg); background: var(--bg); }
.example-figure { font-size: 1.5rem; font-weight: 600; margin: 0 0 var(--s2); }
.example-facts { display: grid; gap: var(--s3); margin: var(--s4) 0; }
.example-facts dt { font-weight: 600; }
.example-facts dd { margin: 0; font-family: var(--mono); overflow-wrap: anywhere; }
.example-card figcaption { color: var(--hero-muted); font-size: 0.875rem; }
```

All variables already exist in `gambit.css`. If `--hero-muted` reads poorly on `--bg` in either theme, use the muted text variable that `.band-lead` uses.

- [ ] **Step 5: Update the old tests that pinned the old home page**

- `tests/test_photography.py`:
  - delete `test_the_home_hero_photo_loads_first_with_its_size_reserved` and `test_the_home_page_has_no_more_than_four_photos_and_the_rest_load_lazily`;
  - change the parametrize on line 57 to `["/for/owners", "/for/analysts"]`;
  - in `test_the_home_page_credits_the_photographers`, rename it to `test_the_owner_page_credits_the_photographers` and change `env.page("/")` to `env.page("/for/owners")`. `for_owners.html` also calls `photo_credits()`. Render the page once, see which names its footer shows, and assert those names plus "Pexels". Do not assert names the page doesn't show;
  - add `"/"` to the photo-free parametrize on line 98.
- `tests/test_welcome_flow.py`: delete `test_the_home_page_primary_action_starts_the_questionnaire` and `test_the_home_page_has_a_hidden_resume_slot_and_never_redirects` (lines 198-211). The new tests replace them. `public.js` already checks `slot &&` before using the resume slot (`static/public.js:87-88`).
- `tests/test_onboarding_routes.py:56`: change `("/", "made understandable")` to `("/", "Upload your profit and loss")`.

- [ ] **Step 6: Run the tests to see them pass**

Run: `python -m pytest tests/test_solwise_declutter.py tests/test_photography.py tests/test_welcome_flow.py tests/test_onboarding_routes.py tests/test_public_shell.py -q`
Expected: PASS.

- [ ] **Step 7: Record changed files**

---

### Task 5: Signed-in sidebar, overview and businesses list

**Files:**
- Modify: `src/gambit/web/templates/base.html:31-82`
- Modify: `src/gambit/web/templates/workspace.html`
- Modify: `src/gambit/web/templates/businesses.html:3,9,67`
- Modify: `src/gambit/web/templates/index.html:3,9`
- Modify: `tests/test_solwise_declutter.py`, `tests/test_ui_shell.py:18-25`, `tests/test_public_shell.py:108-114`, `tests/test_core_workflow.py:134-141,166`, `tests/test_onboarding_routes.py:61`

**Interfaces:**
- Consumes: `hidden_links`, `AuthEnv`, `main_of` from Tasks 1 and 3.

- [ ] **Step 1: Write the failing tests**

Append:

```python
# ---------------------------------------------------------------- R2 declutter: the signed-in app


def sidebar_labels(html):
    side = html.split('id="sidebar"', 1)[1].split("</aside>", 1)[0]
    return re.findall(r'<span class="nav-label">(.*?)</span>', side)


def test_the_sidebar_offers_only_the_one_flow_with_accounts_off(env):
    labels = sidebar_labels(env.page("/workspace")[1])
    assert labels == ["Overview", "Find your business", "Your businesses", "Data &amp; attribution"]


def test_the_sidebar_offers_only_the_one_flow_when_signed_in(tmp_path):
    member = AuthEnv(tmp_path).signed_in("member@test.co")
    labels = sidebar_labels(member.get("/workspace").get_data(as_text=True))
    assert labels == ["Overview", "Find your business", "Your businesses", "Financial analysis",
                      "Data &amp; attribution", "Account"]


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
```

- [ ] **Step 2: Run them to see them fail**

Run: `python -m pytest tests/test_solwise_declutter.py -q -k "sidebar or workspace_pages or signed_in_pages or mode_switch or flow_names"`
Expected: FAIL (6 tests).

- [ ] **Step 3: Edit `base.html`**

Replace the `<nav class="nav" aria-label="Main">` block (lines 31-43) with:

```html
      <nav class="nav" aria-label="Main">
        <a href="{{ mode_url('workspace') }}"{% if page == 'workspace' %} aria-current="page"{% endif %}><svg class="icon"><use href="#i-overview"/></svg><span class="nav-label">Overview</span></a>
        <p class="nav-group" aria-hidden="true">Your business</p>
        <a href="{{ mode_url('explore') }}"{% if page == 'discover' %} aria-current="page"{% endif %}><svg class="icon"><use href="#i-explore"/></svg><span class="nav-label">Find your business</span></a>
        <a href="{{ mode_url('businesses') }}"{% if page == 'saved' %} aria-current="page"{% endif %}><svg class="icon"><use href="#i-saved"/></svg><span class="nav-label">Your businesses</span></a>
        {% if auth_on %}<a href="{{ url_for('financials') }}"{% if page == 'financials' %} aria-current="page"{% endif %}><svg class="icon"><use href="#i-data"/></svg><span class="nav-label">Financial analysis</span></a>{% endif %}
        <p class="nav-group" aria-hidden="true">Reference</p>
        <a href="{{ mode_url('about') }}"{% if page == 'about' %} aria-current="page"{% endif %}><svg class="icon"><use href="#i-data"/></svg><span class="nav-label">Data &amp; attribution</span></a>
      </nav>
```

In the account nav (line 53), remove the Deep research link so the signed-in branch reads:

```html
          {% if nav_user %}<a href="{{ url_for('account') }}"{% if page == 'account' %} aria-current="page"{% endif %}><svg class="icon"><use href="#i-user"/></svg><span class="nav-label">Account</span></a>
```

Delete the mode switch (lines 71-74, from `{% if page != 'financials' %}<div class="mode-switch"` to its `</div>{% endif %}`).

Replace the workspace demo banner text (line 80) with:

```html
        <div class="wrap"><strong>Sample data.</strong> Every business here is fictional, created by Solwise to show how the tools work. Sample businesses are kept in a separate database. <a href="{{ switch_path }}">Use real data</a></div>
```

In the footer (around line 89), replace the sentence that Task 1 left as `Solwise works from public information only.` with `Business listings are public. Your uploaded figures stay private to your account.` The home link (around line 94) should already read `Solwise home` after Task 1; confirm it does.

- [ ] **Step 4: Edit `workspace.html`**

Replace lines 9-48 (the lead and the tool list) with:

```html
    <p class="lead">Find your business, upload its profit and loss, and review what the numbers show.</p>
  </div>
</section>

<section class="wrap section" aria-labelledby="tools-title">
  <h2 id="tools-title" class="block-title">Start here</h2>
  <ul class="tool-grid">
    <li class="tool-card">
      <svg class="icon" aria-hidden="true"><use href="#i-explore"/></svg>
      <h3><a href="{{ mode_url('explore') }}">Find your business</a></h3>
      <p>Search public map data by name or ZIP code, then save it.</p>
    </li>
    <li class="tool-card">
      <svg class="icon" aria-hidden="true"><use href="#i-saved"/></svg>
      <h3><a href="{{ mode_url('businesses') }}">Your businesses</a></h3>
      <p>{{ stats.total }} saved{% if stats.with_website %} &middot; {{ stats.with_website }} with a website{% endif %}. Open one to see its research and upload its figures.</p>
    </li>
    {% if auth_on %}
    <li class="tool-card">
      <svg class="icon" aria-hidden="true"><use href="#i-data"/></svg>
      <h3><a href="{{ url_for('financials') }}">Financial analysis</a></h3>
      <p>Upload a profit-and-loss CSV for verified calculations and findings with their evidence. Private to your account.</p>
    </li>
    {% endif %}
    <li class="tool-card">
      <svg class="icon" aria-hidden="true"><use href="#i-data"/></svg>
      <h3><a href="{{ mode_url('about') }}">Data &amp; attribution</a></h3>
      <p>Where Solwise's data comes from and how it is labelled.</p>
    </li>
  </ul>
</section>
```

(Keep lines 1-8 and `{% endblock %}`; the title on line 2 was renamed in Task 1.)

- [ ] **Step 5: Edit `businesses.html` and `index.html`**

- `businesses.html:3`: `{% block title %}Your businesses &middot; Solwise{% endblock %}`
- `businesses.html:9`: `<h1>Your businesses</h1>`
- `businesses.html:67`: delete the whole `{% if auth_on and row.business_id in researchable %}<a ... >Ask a question</a>{% endif %}` fragment. If `researchable` is now unused in the template, leave the route as it is (no Python change).
- `index.html:3`: `{% block title %}Find your business &middot; Solwise{% endblock %}`
- `index.html:9`: `<h1>Find your business</h1>`

- [ ] **Step 6: Update the old tests that pinned the old sidebar and links**

- `tests/test_ui_shell.py:18-25`: change the parametrize to `("/workspace", "Overview"), ("/explore", "Find your business"), ("/businesses", "Your businesses")`, and add a separate test:

  ```python
  def test_hidden_pages_mark_no_sidebar_item(env):
      _, html = env.page("/companies")
      assert re.findall(r'<a [^>]*aria-current="page"[^>]*>.*?<span class="nav-label">(.*?)</span>', html) == []
  ```

- `tests/test_public_shell.py:108-114`: replace `test_fictional_data_is_labelled_sample_data_and_mode_demo_still_works` with:

  ```python
  def test_fictional_data_is_labelled_sample_data_and_mode_demo_still_works(env):
      status, html = env.page("/explore?mode=demo")
      assert status == 200
      assert "mode-switch" not in html and "Sample data." in html and "Demo mode." not in html
      assert 'href="/explore?mode=demo"' in html  # sidebar links keep the mode
  ```

- `tests/test_core_workflow.py:134-141`: replace `test_saved_businesses_offer_ask_a_question_for_each_real_live_business` with:

  ```python
  def test_saved_businesses_no_longer_link_to_deep_research(tmp_path):
      env = source_first_env(tmp_path)
      client = env.signed_in("owner@test.co")
      html = client.get("/businesses").get_data(as_text=True)
      assert ask_links(html) == [] and "/deep-research" not in html
      assert client.get("/deep-research").status_code == 200  # still works by address
      visitor = env.app.test_client().get("/businesses")
      assert visitor.status_code == 302 and next_target(visitor.headers["Location"]) == "/businesses"
  ```

  In `test_the_whole_workflow_from_saved_business_to_reopened_report_and_ask_again`, delete line 166 (`assert business_id in ask_links(...)`). The rest of that test still proves deep research works by address. If `env.business_id(client)` itself relies on the "Ask a question" link, change that helper to read the business id from the `/research/<id>` links on `/businesses` instead.
- `tests/test_onboarding_routes.py:61`: `("/businesses", "Your businesses")`.

- [ ] **Step 7: Run the tests to see them pass**

Run: `python -m pytest tests/test_solwise_declutter.py tests/test_ui_shell.py tests/test_public_shell.py tests/test_core_workflow.py tests/test_onboarding_routes.py -q`
Expected: PASS.

- [ ] **Step 8: Record changed files**

---

### Task 6: Full verification, browser check and notes

**Files:**
- Modify: `docs/brain/03 Status.md` (add a new entry under the CURRENT banner, under 10 lines)
- Modify: `docs/brain/02 Decisions.md` (append one entry)

- [ ] **Step 1: Full Python suite**

Run: `python -m pytest -q`
Expected: all pass, 1 skipped (the opt-in Apple 10-K check). The count is 2,927 baseline, plus the new tests, minus the 4 deleted ones. Write down the exact numbers.

- [ ] **Step 2: Node suite**

Run: `node --test tests/js/public.test.cjs`
Expected: 10 passed.

- [ ] **Step 3: Browser check (synthetic data, local only)**

Start `python run.py` (restart it if it was already running). At 1280 px and 375 px wide, and again at 320 px for `/`:
- `/`: one headline and one button; the example card fits with no sideways scroll; light and dark themes both readable.
- Click "Find your business": `/explore` opens with heading "Find your business". The sidebar shows only Overview, Find your business, Your businesses, Data & attribution.
- `/explore?mode=demo`: "Sample data." banner with a working "Use real data" link.
- `/demo/apple` and `/for/analysts` still load when typed.

Measure overflow in the browser console: `document.documentElement.scrollWidth <= window.innerWidth` must be `true` on each page. If screenshots time out, read the page text instead.

- [ ] **Step 4: Final scans**

Run: `grep -rn "Gambit" src/gambit/web/templates` (expected: nothing). Run `python -m pytest tests/test_solwise_declutter.py -q` (expected: pass). Check that no secrets were added: `grep -rn "GROQ_API_KEY=" src tests` should find nothing new.

- [ ] **Step 5: Notes**

Append to `docs/brain/02 Decisions.md`:

```markdown
- 2026-10-11: **The visible brand is Solwise; the code, env vars, data folder, asset and storage names stay `gambit`. Analyst, Apple, questionnaire, owner-flow, company and deep-search pages are unlinked, not removed, and still work by address. "Find your business" is `/explore` (it reaches the upload); `/owner` does not.** Why: the owner narrowed the product to one flow (find -> upload -> review); unlinking keeps the work and is reversible; renaming internals would orphan data and break stored keys.
```

Add to `docs/brain/03 Status.md` directly under the CURRENT banner (under 10 lines): what changed, test counts, the browser check results, what is NOT done (the one-flow wiring and messy-CSV preview are the next milestone; inline clarification is not started), and the list of changed files.

- [ ] **Step 6: Report and stop**

Report: changed files, test counts (Python and Node), browser results at 1280/375/320, any string added to `ALLOWED_PY` and why, and anything that did not go to plan. Do not commit or snapshot. Wait for the owner.

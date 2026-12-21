"""The public home page revamp (owner, 2026-11-26): sells the whole product, the main features first, in the style the
owner liked (bold hero, pill buttons, a client story card, numbered steps). Every claim is true in the code; no made up
customers, counts or quotes."""

from __future__ import annotations

import re

from test_brief import env  # noqa: F401  (fixture)
from test_agency_web import text


def home(env):
    response = env.app.test_client().get("/")
    assert response.status_code == 200
    return text(response)


def test_hero_says_what_it_is_and_has_two_ways_in(env):
    """2026-12-09 (flagship redesign): the owner's brief set the new hero line and its two calls to action."""
    page = home(env)
    assert re.search(r"<h1[^>]*>From first contact(<br[^>]*>)? to your next customer\.</h1>", page)
    hero = page[page.index('class="fx-hero'):page.index('id="find"')]
    assert 'href="/signup"' in hero and 'href="#demo"' in hero and 'href="#report"' in hero
    assert "Included in the one $49.99 a month plan" in page or "Paid plan opening soon" in page


def test_the_home_page_names_the_one_plan(env):
    """Owner 2026-12-21: one $49.99 plan; the $49 to $197 tiers and $9.99 report plans are gone."""
    page = home(env)
    hero = page[page.index('class="fx-hero'):page.index('id="find"')]
    assert "$9.99" not in hero
    closing = page[page.index('class="fx-close"'):]
    assert "One plan, $49.99 a month." in closing or "The paid plan opens soon." in closing
    owner = page[page.index('id="brief-title"'):]
    assert "Included in the one $49.99 a month plan" in owner or "Paid plan opening soon" in owner
    assert "$9.99" not in page and "$97" not in page and "$197" not in page


def test_main_features_come_first_then_everything_else(env):
    """2026-12-09 (flagship redesign): demo, the sales journey, the support journey, both together, then proof."""
    page = home(env)
    order = ['id="demo"', 'id="find"', 'id="conversations"', 'id="connected"', 'id="agent"', 'id="workflows"',
             'id="trust-title"', 'id="report"', 'id="brief-title"']
    at = [page.index(words) for words in order]
    assert at == sorted(at)
    for step in ("Prospect", "Outreach", "Client", "Invoice", "Inquiry", "AI response", "CRM", "Human handoff"):
        assert step in page, step


def test_story_card_and_comparison_are_labelled_honestly(env):
    page = home(env)
    assert "Demo data" in page and "fictional" in page and "billed as used" in page
    assert "Trusted by" not in page and "testimonial" not in page.lower()


def test_free_brief_stays_as_a_second_offer(env):
    page = home(env)
    assert "/get-started" in page and "/get-started/example" in page and "/pricing" in page


def test_home_loads_its_own_sheet_and_has_no_inline_style(env):
    page = home(env)
    assert "/static/flagship.css" in page and "onboarding.css" not in page
    main = page[page.index('<main id="main">'):page.index("</main>")]
    assert " style=" not in main and "<script" not in main


def test_home_motion_is_css_only_and_respects_reduced_motion():
    """Owner 2026-11-26: PinDrop style motion. CSS only (no new script); still for reduced motion; scroll effects only
    where the browser supports scroll timelines."""
    from pathlib import Path
    css = (Path(__file__).parents[1] / "src" / "gambit" / "web" / "static" / "site.css").read_text(encoding="utf-8")
    motion = css[css.index("@media (prefers-reduced-motion: no-preference)"):]
    for needed in ("@keyframes st-up", ".st-steps li", ".st-story-total", "@supports (animation-timeline: view())",
                   ".st-w", ".st-marquee-track", "@keyframes st-slide"):
        assert needed in motion, needed


def test_home_demo_has_controls_and_a_spoken_status(env):
    """2026-12-09 (flagship redesign): the product demo can be paused, replayed and stepped, and says what it shows."""
    page = home(env)
    demo = page[page.index('id="demo"'):page.index('id="find"')]
    assert 'aria-live="polite"' in demo and "data-demo-toggle" in demo and "data-demo-replay" in demo
    assert demo.count('aria-label="Step ') == 6


def test_pricing_page_shows_the_one_plan(env):
    page = text(env.app.test_client().get("/pricing"))
    plan = page[page.index('class="ob-plans ob-plans-one"'):]
    plan = plan[:plan.index("</ul>\n  <p")]
    for words in ("Solwise", "$49.99", "$34.99", "$419.88 billed yearly", "Up to 3 clients", "About 250 leads a month",
                  "paid research for about 50"):
        assert words in plan, words
    assert "Opening soon" in plan or "Start 3 day free trial" in plan
    assert "Phone, text and AI usage billed as used" in page
    for gone in ("Agency Pro", "$97", "$197", "1 client.", "Up to 10 clients"):
        assert gone not in page, gone
    assert "<form" not in plan and "checkout" not in plan

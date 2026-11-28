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
    page = home(env)
    assert re.search(r"<h1[^>]*>.*Find local clients\..*Win them\..*Run them with AI\..*</h1>", page, re.S)
    assert 'class="st-btn st-btn--go" href="/signup"' in page
    assert 'href="#everything"' in page
    assert "Plans from $9.99 a month" in page or "Paid plans opening soon" in page


def test_agency_price_is_the_agency_tier_not_the_owner_plan(env):
    """Owner 2026-11-26: agency tiers $49, $97, $197 against the market; the $9.99 plans are for the owner's reports."""
    page = home(env)
    hero = page[page.index('class="st-hero'):page.index('id="mvp-title"')]
    assert "Agency plans from $49 a month" in hero and "$9.99" not in hero
    assert "from $49 a month" in page[page.index('id="compare-title"'):page.index('id="how"')]
    assert "Plans from $9.99 a month for your own reports" in page[page.index('id="brief-title"'):]


def test_main_features_come_first_then_everything_else(env):
    page = home(env)
    order = ["A lead finder that shows its proof", "AI that answers their customers", "AI agents that follow up",
             "Get paid, then prove it", 'id="everything"', 'id="how"']
    at = [page.index(words) for words in order]
    assert at == sorted(at)
    for feature in ("Today", "Booking pages", "Website chat", "Forms", "Deals", "Email a list", "Automations",
                    "Phone app for the owner", "Your brand", "Bring in a list", "Rebilling", "Financial reports",
                    "Assistant", "Plans, tasks and calendar", "Free brief"):
        assert feature in page, feature
    for agent in ("Answer new leads", "Missed call follow up", "Quote follow up", "Win back past customers",
                  "Review after the job", "Rebook no shows"):
        assert agent in page, agent


def test_story_card_and_comparison_are_labelled_honestly(env):
    page = home(env)
    assert "Example client, made up for this page" in page
    assert "Typical published prices, November 2026" in page and "billed as used" in page
    assert "Trusted by" not in page and "testimonial" not in page.lower()


def test_free_brief_stays_as_a_second_offer(env):
    page = home(env)
    assert "/get-started" in page and "/get-started/example" in page and "/pricing" in page


def test_home_loads_its_own_sheet_and_has_no_inline_style(env):
    page = home(env)
    assert "/static/site.css" in page and "onboarding.css" not in page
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


def test_home_has_the_word_lighting_heading_and_a_feature_strip(env):
    page = home(env)
    assert re.search(r'<h2 id="mvp-title" class="st-h2"><span class="st-w">Find\.</span> <span class="st-w">Win\.</span> '
                     r'<span class="st-w">Run\.</span> <span class="st-w st-soft">Get paid\.</span></h2>', page)
    strip = page[page.index('class="st-marquee"'):page.index('id="mvp-title"')]
    assert strip.count('class="st-marquee-list"') == 2 and 'aria-hidden="true"' in strip


def test_pricing_page_shows_the_agency_tiers_as_opening_soon(env):
    page = text(env.app.test_client().get("/pricing"))
    agency = page[page.index('id="agency-plans"'):]
    for words in ("Leads", "$49", "Agency", "$97", "Agency Pro", "$197", "1 client", "Up to 3 clients",
                  "Up to 10 clients", "Phone, text and AI usage billed as used", "Opening soon"):
        assert words in agency, words
    assert "<form" not in agency[:agency.index("</section>")] and "checkout" not in agency[:agency.index("</section>")]


def test_short_brief_sits_under_the_hero_in_plain_words(env):
    """Owner 2026-11-27: the brief on the home page, simple enough for a five year old: four benefits, a few words each."""
    page = home(env)
    hero_end, strip = page.index('id="brief-short-title"'), page.index('class="st-marquee"')
    assert page.index('class="st-hero') < hero_end < strip
    brief = page[hero_end:strip]
    for benefit in ("Finds you new clients", "Answers their customers", "Gets you paid", "Shows what you did"):
        assert f"<strong>{benefit}</strong>" in brief
    for line in re.findall(r"<span>([^<]*)</span>", brief):
        assert len(line.split()) <= 8, line

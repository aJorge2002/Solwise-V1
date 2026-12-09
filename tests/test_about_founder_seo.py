"""2026-12-08 (owner brief): the About Solwise page, the founder page, and the search and sharing basics around them
(canonical addresses, noindex off the production site, robots.txt, sitemap.xml, structured data, sharing tags).

Server-side tests through the real Flask app (no network)."""

from __future__ import annotations

import html as html_lib
import json
import re
import struct
from pathlib import Path

import pytest
from test_auth import AUTH_ENV, make_app
from test_web_app import Env, block_network

STATIC = Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static"
DASHES = re.compile("[‐-―−]| - ")
LIVE = {**AUTH_ENV, "GAMBIT_ENV": "production", "GAMBIT_PUBLIC_URL": "https://solwise.org"}
SITE = "https://solwise.org"


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


@pytest.fixture
def live(tmp_path, monkeypatch):
    block_network(monkeypatch)
    app, _ = make_app(tmp_path, environ=LIVE)
    return app.test_client()


def head(page):
    return page.split("</head>", 1)[0]


def main(page):
    return page.split('<main id="main">', 1)[1].split("</main>", 1)[0]


def words(page):
    """The visible words of the page's main content, entities decoded, spaces collapsed."""
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", main(page), flags=re.S)
    return " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", body)).split())


def meta(page, attr, name):
    match = re.search(rf'<meta {attr}="{re.escape(name)}" content="([^"]*)"', head(page))
    return html_lib.unescape(match.group(1)) if match else None


def title(page):
    return html_lib.unescape(re.search(r"<title>(.*?)</title>", page, re.S).group(1).strip())


def h1(page):
    return " ".join(re.sub(r"<[^>]+>", " ", re.search(r"<h1\b.*?</h1>", page, re.S).group(0)).split())


def graph(page):
    raw = re.search(r'<script type="application/ld\+json" nonce="[^"]+">(.*?)</script>', page, re.S).group(1)
    return {node["@type"]: node for node in json.loads(raw)["@graph"]}


def get(client, path, host=SITE):
    response = client.get(path, base_url=host)
    return response.status_code, response.get_data(as_text=True)


# ---------------------------------------------------------------- About Solwise


def test_about_explains_what_solwise_is_whom_it_serves_and_who_builds_it(env):
    status, page = env.page("/about")
    body = words(page)
    assert status == 200
    assert h1(page) == "Practical AI for the work of building a business."
    for expected in ("software for agencies and consultants who sell to local businesses", "Small business owners",
                     "The problems", "What Solwise does today", "up to 10 cities or ZIP codes", "25 miles",
                     "Nothing is sent until a person approves it", "own Gmail", "Marking a lead Won",
                     "Lower the barriers to starting and running a business", "lower the barriers to entrepreneurship",
                     "The current priority is depth", "not a list of finished features", "Adrian Jorge",
                     "Solwise is a member of NVIDIA Inception"):
        assert expected in body, expected


def test_about_keeps_today_and_direction_apart(env):
    body = words(env.page("/about")[1])
    today, ahead = body.split("Today", 1)[1].split("Direction", 1)
    assert "Finding prospects" in today
    assert "This is where Solwise is heading, not a list of finished features." in ahead


def test_about_links_to_the_founder_the_data_page_and_a_working_next_step(env):
    page = main(env.page("/about")[1])
    assert 'href="/about/adrian-jorge"' in page
    assert 'href="/your-data"' in page
    assert page.count('href="/report/new"') == 2 and 'href="/pricing"' in page
    assert env.client.get("/report/new").status_code == 200


@pytest.mark.parametrize("path", ["/about", "/about/adrian-jorge"])
def test_the_pages_make_no_unsupported_claims(env, path):
    body = words(env.page(path)[1]).lower()
    for banned in ("customers love", "trusted by", "industry leading", "visionary", "pioneer", "guarantee",
                   "fully autonomous", "100%", "investment", "invested", "endorse", "certified", "partnership",
                   "partner", "funded", "award", "team of", "founded in", "since 20", "rating", "review score"):
        assert banned not in body, banned
    assert not DASHES.search(body), DASHES.search(body)


# ---------------------------------------------------------------- the founder page


def test_the_founder_page_uses_the_exact_education_sentence_and_nothing_more(env):
    status, page = env.page("/about/adrian-jorge")
    body = words(page)
    assert status == 200
    assert h1(page) == "Adrian Jorge"
    assert body.count("Adrian studied Information Systems at Cal Poly.") == 1
    for banned in ("graduate", "graduated", "alumnus", "alumni", "degree", "bachelor", "student", "enrolled",
                   "class of", "gpa", "major", "senior year"):
        assert banned not in body.lower(), banned
    assert "technology, business processes and decision making" in body.split("Cal Poly.", 1)[1].split("Startup sales", 1)[0]


def test_the_founder_page_covers_sales_ai_building_and_solwise_without_the_dollar_figure(env):
    body = words(env.page("/about/adrian-jorge")[1])
    for expected in ("calling warm leads", "tax debt", "lead generation and conversion", "The Logos",
                     "Separately from Solwise", "AI business analytics consultant", "current priority is depth",
                     "a direction, not a finished product", "Solwise is a member of NVIDIA Inception"):
        assert expected in body, expected
    assert "$" not in body and "60,000" not in body and "60k" not in body.lower()


def test_the_founder_page_is_written_in_the_third_person(env):
    body = words(env.page("/about/adrian-jorge")[1]) + " " + words(env.page("/about")[1])
    assert not re.search(r"\b(I|I'm|I've|me|my|mine|we|our|us)\b", body), re.search(r"\b(I|I'm|I've|me|my|mine|we|our|us)\b", body)
    assert "“" not in body and "”" not in body          # no quotations attributed to him


def test_the_founder_page_has_no_photo_and_a_breadcrumb_back_to_about(env):
    page = main(env.page("/about/adrian-jorge")[1])
    assert "<img" not in page.split('class="ab-hero', 1)[1].split("</section>", 1)[0]
    crumbs = page.split('aria-label="Breadcrumb"', 1)[1].split("</nav>", 1)[0]
    assert 'href="/"' in crumbs and 'href="/about"' in crumbs and 'aria-current="page"' in crumbs


# ---------------------------------------------------------------- reachable from the home page and the shared chrome


def test_the_home_page_links_to_about_and_the_founder_in_its_own_content(env):
    page = env.page("/")[1]
    content = main(page)
    assert 'href="/about"' in content and 'href="/about/adrian-jorge"' in content
    bar = page.split('class="st-bar', 1)[1].split("</header>", 1)[0]   # the home page's bar adds its own class
    assert 'href="/about"' in bar


@pytest.mark.parametrize("path", ["/", "/about", "/about/adrian-jorge", "/pricing", "/help", "/privacy", "/terms"])
def test_every_public_page_footer_links_the_company_pages(env, path):
    footer = env.page(path)[1].split('class="pub-footer"', 1)[1].split("</footer>", 1)[0]
    for href in ('href="/about"', 'href="/about/adrian-jorge"', 'href="/your-data"', 'href="/privacy"'):
        assert href in footer, (path, href)


def test_the_data_page_moved_to_your_data_with_its_words_intact(env):
    status, page = env.page("/your-data")
    assert status == 200 and "What happens to your files" in page and "Delete all my data" in page
    assert "What happens to your files" not in env.page("/about")[1]


# ---------------------------------------------------------------- titles, descriptions, sharing


def test_about_founder_and_home_have_distinct_titles_descriptions_and_headings(env):
    pages = {path: env.page(path)[1] for path in ("/", "/about", "/about/adrian-jorge")}
    for field in (title, h1, lambda p: meta(p, "name", "description")):
        values = [field(p) for p in pages.values()]
        assert len(set(values)) == 3 and all(values), values
    assert title(pages["/about"]).startswith("About Solwise")
    assert title(pages["/about/adrian-jorge"]) == "Adrian Jorge, founder of Solwise"
    for path in ("/about", "/about/adrian-jorge"):
        assert 50 <= len(meta(pages[path], "name", "description")) <= 165, path


def test_sharing_tags_use_the_canonical_address_and_a_real_image(live):
    _, page = get(live, "/about/adrian-jorge")
    assert '<link rel="canonical" href="https://solwise.org/about/adrian-jorge">' in head(page)
    assert meta(page, "property", "og:url") == "https://solwise.org/about/adrian-jorge"
    assert meta(page, "property", "og:title") == "Adrian Jorge, founder of Solwise"
    assert meta(page, "property", "og:type") == "profile"
    assert meta(page, "name", "twitter:card") == "summary_large_image"
    image = meta(page, "property", "og:image")
    assert image.startswith("https://solwise.org/static/img/solwise-share.png")
    png = (STATIC / "img" / "solwise-share.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (1200, 630)
    assert live.get("/static/img/solwise-share.png").status_code == 200


def test_the_canonical_is_the_public_address_whatever_host_the_request_used(live):
    _, page = get(live, "/about?utm_source=x", host="https://test.solwise.org")
    assert '<link rel="canonical" href="https://solwise.org/about">' in head(page)


# ---------------------------------------------------------------- indexing: production yes, everything else no


def test_the_production_site_is_indexable(live):
    for path in ("/", "/about", "/about/adrian-jorge", "/pricing"):
        _, page = get(live, path)
        assert 'name="robots"' not in head(page), path


@pytest.mark.parametrize("host", ["https://test.solwise.org", "https://www.solwise.org", "http://127.0.0.1:5000"])
def test_previews_and_other_hosts_stay_out_of_search(live, host):
    _, page = get(live, "/about", host=host)
    assert '<meta name="robots" content="noindex">' in head(page)
    assert get(live, "/robots.txt", host=host)[1] == "User-agent: *\nDisallow: /\n"


def test_a_local_build_stays_out_of_search(env):
    assert '<meta name="robots" content="noindex">' in head(env.page("/about")[1])
    assert env.page("/robots.txt")[1] == "User-agent: *\nDisallow: /\n"


def test_robots_on_the_production_site_allows_crawling_and_names_the_sitemap(live):
    status, body = get(live, "/robots.txt")
    assert status == 200
    assert body == "User-agent: *\nAllow: /\n\nSitemap: https://solwise.org/sitemap.xml\n"


def test_the_sitemap_lists_the_public_pages_at_their_canonical_addresses(live):
    status, body = get(live, "/sitemap.xml")
    assert status == 200 and body.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    locs = re.findall(r"<loc>(.*?)</loc>", body)
    for path in ("/", "/about", "/about/adrian-jorge", "/pricing", "/help", "/your-data", "/privacy", "/terms"):
        assert SITE + path in locs, path
    for loc in locs:
        assert get(live, loc.removeprefix(SITE) or "/")[0] == 200, loc
    assert not any(part in body for part in ("/workspace", "/agency", "/report", "/demo/", "/login"))


# ---------------------------------------------------------------- structured data


def test_structured_data_matches_the_pages_with_one_set_of_ids(live):
    about = graph(get(live, "/about")[1])
    founder = graph(get(live, "/about/adrian-jorge")[1])
    org_id, person_id = f"{SITE}/#organization", f"{SITE}/about/adrian-jorge#person"
    assert about["Organization"]["@id"] == founder["Organization"]["@id"] == org_id
    assert about["Person"]["@id"] == founder["Person"]["@id"] == person_id
    assert about["Organization"]["founder"] == {"@id": person_id}
    assert founder["Person"]["worksFor"] == {"@id": org_id}
    assert about["AboutPage"]["url"] == f"{SITE}/about" and founder["WebPage"]["mainEntity"] == {"@id": person_id}
    assert about["Organization"]["memberOf"] == {"@type": "ProgramMembership", "programName": "NVIDIA Inception"}
    assert about["Organization"]["logo"] == f"{SITE}/static/img/solwise-logo-512.png"
    assert live.get("/static/img/solwise-logo-512.png").status_code == 200
    assert founder["Person"]["name"] == "Adrian Jorge" and founder["Person"]["jobTitle"] == "Founder & CEO"


def test_structured_data_invents_nothing(live):
    for path in ("/", "/about", "/about/adrian-jorge"):
        raw = re.search(r'<script type="application/ld\+json" nonce="[^"]+">(.*?)</script>', get(live, path)[1], re.S).group(1)
        for banned in ("aggregateRating", "review", "foundingDate", "alumniOf", "award", "hasCredential",
                       "numberOfEmployees", "funder", "ProfilePage"):
            assert banned not in raw, (path, banned)
        # 2026-12-09: the only outside profile is the LinkedIn the owner gave
        for listed in re.findall(r'"sameAs": \[(.*?)\]', raw):
            assert listed == '"https://www.linkedin.com/in/adrianjorge02/"', (path, listed)


def test_home_page_names_the_site_with_the_same_ids(live):
    """2026-12-09: the homepage carries WebSite + Organization with the About page's ids, so nothing conflicts."""
    home = graph(get(live, "/")[1])
    assert home["WebSite"]["url"] == f"{SITE}/" and home["WebSite"]["publisher"] == {"@id": f"{SITE}/#organization"}
    assert home["Organization"]["@id"] == f"{SITE}/#organization"
    assert home["Person"]["@id"] == f"{SITE}/about/adrian-jorge#person" and home["Person"]["jobTitle"] == "Founder & CEO"


def test_branded_and_signed_out_pages_without_structured_data_still_render(env):
    assert "application/ld+json" not in env.page("/pricing")[1]

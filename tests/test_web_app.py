"""Smoke tests for the gambit. web app. Mocked API, temporary databases, no network."""

from __future__ import annotations

import itertools
import json
import re
import socket
import sqlite3
from pathlib import Path

import pytest

from gambit.db.connection import UnsafeDatabasePathError
from gambit.discovery.overpass import DiscoveryError
from gambit.web.app import create_app

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "overpass" / "cafes.json"
FORM = {"category": "cafe", "area": "san-luis-obispo"}


class Env:
    """An app wired to a mock API and temporary databases."""

    def __init__(self, tmp_path, elements=None, error=None, clock=None):
        self.elements = elements if elements is not None else json.loads(
            FIXTURE.read_text(encoding="utf-8")
        )["elements"]
        self.error = error
        self.calls = 0
        self.live_db = tmp_path / "live.db"
        self.demo_db = tmp_path / "demo.db"
        ticks = itertools.count(0, 60)  # each call is a minute later, so the pause never triggers
        self.app = create_app(
            db_path=str(self.live_db),
            demo_db_path=str(self.demo_db),
            fetch=self._fetch,
            clock=clock or (lambda: next(ticks)),
        )
        self.client = self.app.test_client()

    def _fetch(self, category, area):
        self.calls += 1
        if self.error:
            raise self.error
        return self.elements

    def page(self, path="/explore", **kwargs):
        response = self.client.get(path, **kwargs)
        return response.status_code, response.get_data(as_text=True)

    def discover(self, data=None, **kwargs):
        response = self.client.post("/discover", data=data or FORM, follow_redirects=True, **kwargs)
        return response.status_code, response.get_data(as_text=True)

    def count(self, database, table="businesses"):
        connection = sqlite3.connect(database)
        try:
            return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        finally:
            connection.close()


def block_network(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


def stat(html, label):
    match = re.search(rf'<span class="stat-value">(\d+)</span><span class="stat-label">{label}</span>', html)
    assert match, f"no {label!r} statistic on the page"
    return int(match.group(1))


def test_home_page_shows_branding_form_and_attribution_without_invented_results(env):
    status, html = env.page()
    assert status == 200
    for expected in ("gambit", "Discover Businesses", "San Luis Obispo, CA", "Cafés", "Fitness facilities",
                     "OpenStreetMap contributors", "Open Database License", "Ready when you are"):
        assert expected in html
    assert "Newly saved" not in html and "Test Café" not in html  # nothing shown that did not happen
    assert stat(html, "Businesses saved") == 0
    assert 'name="viewport"' in html and "gambit.css" in html


def test_a_search_saves_businesses_and_shows_them_from_sqlite(env):
    status, html = env.discover()
    assert status == 200
    for name in ("Test Café Alpha", "Test Café Beta", "Test Café Gamma", "Test Café Delta"):
        assert name in html
    assert "View on OpenStreetMap &nearr;" in html and "www.testcafealpha.example" in html
    assert (stat(html, "Returned"), stat(html, "Newly saved"), stat(html, "Previously known")) == (4, 4, 0)
    assert stat(html, "Businesses saved") == 4  # read back from the database
    assert html.count("badge-new") >= 4 and "Counts reconcile" in html
    assert env.count(env.live_db) == 4 and env.calls == 1


def test_repeating_the_search_creates_no_duplicates(env):
    env.discover()
    status, html = env.discover()
    assert status == 200
    assert (stat(html, "Newly saved"), stat(html, "Previously known")) == (0, 4)
    assert "Previously known" in html and "badge-known" in html
    assert env.count(env.live_db) == 4 and env.count(env.live_db, "import_observations") == 4


def test_saved_businesses_page_lists_what_the_database_holds(env):
    _, empty = env.page("/businesses")
    assert "No businesses saved yet" in empty
    env.discover()
    status, html = env.page("/businesses")
    assert status == 200 and "Test Café Gamma" in html and "OpenStreetMap" in html
    assert "4 businesses saved" in html


def test_service_failures_show_a_clear_message_and_save_nothing(tmp_path, monkeypatch):
    block_network(monkeypatch)
    failing = Env(tmp_path, error=DiscoveryError("unreachable", "Gambit could not reach the Overpass service. Check your internet connection."))
    status, html = failing.discover()
    assert status == 200
    assert 'role="alert"' in html and "The search did not complete." in html
    assert "Gambit could not reach the Overpass service" in html
    assert "Newly saved" not in html
    assert failing.count(failing.live_db) == 0


def test_live_searches_are_paced_to_protect_the_public_service(tmp_path):
    paced = Env(tmp_path, clock=lambda: 100.0)  # time never moves
    paced.discover()
    status, html = paced.discover()
    assert status == 200 and "Please wait" in html and "polite to a free service" in html
    assert paced.calls == 1


def test_invalid_choices_get_a_message_and_no_request(env):
    status, html = env.discover({"category": "bakery", "area": "san-luis-obispo"})
    assert status == 200 and "Please choose a location and an industry" in html
    assert env.calls == 0 and env.count(env.live_db) == 0


def test_demo_mode_is_clearly_labelled_and_kept_apart_from_real_data(env):
    status, html = env.discover({**FORM, "mode": "demo"})
    assert status == 200
    assert "Sample data." in html and "fictional" in html and "(demo)" in html and "badge-demo" in html
    assert env.calls == 0  # no network, no API call
    assert env.count(env.demo_db) == 10
    assert not env.live_db.exists()  # the real database was never even created

    _, saved_demo = env.page("/businesses?mode=demo")
    assert "Sample (fictional)" in saved_demo and "(demo)" in saved_demo
    _, saved_live = env.page("/businesses")
    assert "No businesses saved yet" in saved_live and "(demo)" not in saved_live


def test_cross_site_form_posts_are_refused(env):
    for headers in ({"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
        status, _ = env.discover(headers=headers)
        assert status == 403
    assert env.calls == 0 and not env.live_db.exists()  # refused before anything was opened


def test_business_names_are_escaped_in_the_page(tmp_path):
    hostile = [{"type": "node", "id": 1, "lat": 1.0, "lon": 2.0,
                "tags": {"amenity": "cafe", "name": "<script>alert(1)</script> Café"}}]
    env = Env(tmp_path, elements=hostile)
    _, html = env.discover()
    assert "<script>alert(1)" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; Café" in html


def test_unsafe_website_links_are_never_rendered(tmp_path):
    elements = [{"type": "node", "id": 1, "lat": 1.0, "lon": 2.0,
                 "tags": {"amenity": "cafe", "name": "Tricky Café", "website": "javascript:alert(1)"}}]
    env = Env(tmp_path, elements=elements)
    _, html = env.discover()
    assert "javascript:" not in html and "No website listed" in html


def test_about_page_explains_the_data_and_its_limits(env):
    status, html = env.page("/about")
    assert status == 200
    for expected in ("Open Database License", "OpenStreetMap contributors", "What happens to your files",
                     "Email addresses, phone numbers, street addresses and card numbers are removed"):
        assert expected in html


def test_static_style_and_friendly_404(env):
    status, css = env.page("/static/gambit.css")
    assert status == 200 and "#0b1f3a" in css
    status, html = env.page("/nowhere")
    assert status == 404 and "Page not found" in html


def test_an_older_database_gets_a_helpful_page_not_a_crash(env):
    connection = sqlite3.connect(env.live_db)
    connection.execute("PRAGMA user_version = 1")
    connection.commit()
    connection.close()
    status, html = env.page()
    assert status == 500 and "older version" in html and "Move or delete the database file" in html


def test_the_database_cannot_be_placed_in_onedrive(tmp_path):
    with pytest.raises(UnsafeDatabasePathError):
        create_app(db_path=str(tmp_path / "OneDrive" / "gambit.db"))


# --- presentation: sections, filters, states, hidden internals ---


def section(html, name):
    """The part of the page between one section's id and the next."""
    start = html.index(f'id="{name}"')
    following = [html.find(f'id="{other}"', start + 1) for other in ("search", "statistics", "results")]
    ends = [position for position in following if position > start] + [html.find("</main>", start)]
    return html[start : min(position for position in ends if position > start)]


def test_homepage_is_organised_into_search_statistics_and_results(env):
    env.discover()
    _, html = env.page()
    positions = [html.index(f'id="{name}"') for name in ("search", "statistics", "results")]
    assert positions == sorted(positions)
    for heading in (">Search<", ">Discovery statistics<", ">Business results<"):
        assert heading in html
    assert "Test Café Alpha" in section(html, "results") and "Test Café Alpha" not in section(html, "statistics")
    assert "Returned" in section(html, "statistics") and "Returned" not in section(html, "results")


def test_main_results_hide_internal_ids_and_raw_data(env):
    env.discover()
    _, html = env.page()
    results = section(html, "results").split("<details")[0]  # everything above the Details section
    # A saved business id may appear in exactly one place: the target of its "Research" link, which has to
    # name the business. Everything else (and all other internal names) must be absent from the markup,
    # and no id may ever be visible text.
    markup = re.sub(r'href="/research/biz_[A-Za-z0-9_-]+"', 'href="/research/ID"', results)
    visible = re.sub(r"<[^>]*>", " ", results)
    for hidden in ("biz_", "run_", "external_id", "raw_json", "record_hash", "Traceback"):
        assert hidden not in markup
        assert hidden not in visible
    assert "/research/ID" in markup  # the link exists, so the exception above is really exercised
    assert "Details</summary>" in html and "<details" in html and " open" not in html.split("<details")[1][:40]
    assert 'class="mono"' in html  # technical run id lives only inside the collapsed Details


def test_missing_information_is_stated_plainly_not_invented(env):
    _, html = env.discover()
    assert "Address not listed" in html and "No website listed" in html  # Beta has neither
    assert html.count("Address not listed") >= 1
    assert "Not provided" not in html and "None" not in html


def test_statistics_follow_the_real_search_and_database_not_fixed_numbers(tmp_path):
    first = Env(tmp_path, elements=json.loads(FIXTURE.read_text(encoding="utf-8"))["elements"][:2])
    _, html = first.discover()
    assert (stat(html, "Returned"), stat(html, "Newly saved"), stat(html, "Businesses saved")) == (2, 2, 2)
    assert stat(html, "With a website") == 1


def test_result_filters_work_and_show_real_counts(env):
    env.discover()
    env.discover()  # the second pass marks every business as already saved
    _, everything = env.page("/explore")
    assert 'aria-current="true"' in everything and "Already saved<span" in everything
    _, none_new = env.page("/explore?show=new")
    assert "No businesses match this filter" in none_new and "Show all results" in none_new
    _, saved_only = env.page("/explore?show=saved")
    assert "Test Café Alpha" in saved_only and "No businesses match" not in saved_only
    _, with_site = env.page("/explore?show=website")
    assert "Test Café Alpha" in with_site and "Test Café Beta" not in with_site
    _, junk = env.page("/explore?show=%3Cscript%3E")
    assert "Test Café Alpha" in junk  # an unknown filter falls back to showing everything


def test_a_search_with_no_results_has_its_own_friendly_state(tmp_path):
    empty = Env(tmp_path, elements=[])
    status, html = empty.discover()
    assert status == 200 and "No cafés found" in html and "Try another industry" in html
    assert "Newly saved" in html and stat(html, "Returned") == 0  # honest zeros, not an error


def test_loading_state_markup_and_script_are_present(env):
    _, html = env.page()
    assert 'id="loading"' in html and "skeleton" in html and "is-pending" in html
    assert 'id="discover-button"' in html and 'id="progress"' in html


def test_error_state_offers_working_next_steps(tmp_path):
    failing = Env(tmp_path, error=DiscoveryError("timeout", "The Overpass service took too long to answer. Try again in a moment."))
    _, html = failing.discover()
    assert 'role="alert"' in html and "took too long" in html
    assert 'href="#search"' in html and "mode=demo" in html and "Try sample data" in html
    assert "timeout" not in html.lower()  # the internal error code is never shown


def test_demo_and_live_are_distinguished_in_the_search_card_and_results(env):
    _, live = env.discover()
    assert "Live data" in live and "OpenStreetMap contributors" in section(live, "results")
    _, demo = env.discover({**FORM, "mode": "demo"})
    assert "Sample data" in demo and "Sample results." in demo and "fictional" in section(demo, "results")
    assert "OpenStreetMap contributors" not in section(demo, "results")  # no OSM attribution on fictional data


def test_saved_business_filters_work(env):
    env.discover()
    _, by_name = env.page("/businesses?q=gamma")
    assert "Test Café Gamma" in by_name and "Test Café Alpha" not in by_name and "1 match" in by_name
    _, with_site = env.page("/businesses?website=1")
    assert "Test Café Alpha" in with_site and "Test Café Beta" not in with_site
    _, by_industry = env.page("/businesses?industry=Caf%C3%A9")
    assert "Test Café Beta" in by_industry
    _, nothing = env.page("/businesses?q=zzz")
    assert "No businesses match your filters" in nothing and "Clear filters" in nothing
    _, form = env.page("/businesses")
    assert 'name="q"' in form and '<option value="Café">Café</option>' in form  # menu built from the database
    _, wildcard = env.page("/businesses?q=%25")
    assert "No businesses match your filters" in wildcard


def test_filter_links_keep_demo_mode(env):
    env.discover({**FORM, "mode": "demo"})
    _, html = env.page("/explore?mode=demo")
    assert "mode=demo&amp;show=new" in html or "show=new&amp;mode=demo" in html
    _, saved = env.page("/businesses?mode=demo")
    assert 'name="mode" value="demo"' in saved


def test_a_query_failed_error_shows_the_neutral_message_and_offers_demo_mode(tmp_path):
    failing = Env(tmp_path, error=DiscoveryError("query_failed", "The map service could not complete this search. Please try again later."))
    _, html = failing.discover()
    assert 'role="alert"' in html
    assert "The map service could not complete this search. Please try again later." in html
    assert "overloaded" not in html.lower()
    # query_failed is an Overpass failure, not a location/type problem, so demo mode is still offered.
    assert "Try sample data" in html and "mode=demo" in html
    assert "Newly saved" not in html and failing.count(failing.live_db) == 0

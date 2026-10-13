"""M1: search for a business -> select it from the results -> research it -> read the preliminary report.

Before this slice a search result had no way forward: the analyst had to leave the results, open
the saved list and find the business again. Each real result now links to its research page. The
link is a plain GET, so browsing never starts a search, fetch or model request; research still
starts only from the explicit button on that page.

MOCKED: fake Overpass, Groq, Supabase and websites with fictional businesses; real sockets are
blocked. Nothing here is a real search, a real report or a paid call."""

from __future__ import annotations

import re
import socket
import sqlite3

import pytest
from research_support import FakeModel, model_json
from test_research_discovery import Env as DiscoveryEnv
from test_research_discovery import network_with
from test_security_access import Env as AccountsEnv

from research_support import html_response
from test_research_discovery import FOUND, PLACE_HOME


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def result_links(html):
    """business ids linked to a research page from the results table"""
    table = html.split('id="results"', 1)[-1]
    return re.findall(r'href="/research/([^"?]+)', table)


def saved_ids(tmp_path, db="live.db"):
    with sqlite3.connect(tmp_path / db) as conn:
        return [row[0] for row in conn.execute("SELECT id FROM businesses ORDER BY name")]


def counts(env):
    return len(env.model.search_calls), len(env.model.calls), len(env.network.requests)


# ---------------------------------------------------------------- selecting a result


def test_every_real_result_links_to_its_research_page_and_browsing_calls_nothing(tmp_path):
    env = DiscoveryEnv(tmp_path)
    before = counts(env)
    html = env.get("/explore")[1]
    assert sorted(result_links(html)) == sorted(saved_ids(tmp_path)) and len(result_links(html)) == 2
    assert "Opens this business's research page" in html
    assert 'method="post"' not in html.split('id="results"', 1)[-1]  # a link, never a spend button
    page = env.get(f"/research/{result_links(html)[0]}")[1]  # following it is also read-only
    assert "Not researched yet" in page and "Research Business" in page
    assert counts(env) == before == (0, 0, 0)


def test_sample_data_results_offer_no_research_link(tmp_path):
    env = DiscoveryEnv(tmp_path)
    env.client.post("/discover", data={"category": "fitness", "area": "san-luis-obispo", "mode": "demo"})
    html = env.get("/explore?mode=demo")[1]
    assert "Harbor Yoga Studio" not in html and html.count("Sample") >= 1
    assert result_links(html) == [] and "Opens this business's research page" not in html


def test_the_search_to_report_flow_shows_sources_and_what_is_missing(tmp_path):
    env = DiscoveryEnv(tmp_path)
    harbor = env.yoga
    html = env.get("/explore")[1]
    assert harbor in result_links(html)  # 1. search, 2. select from the results
    form = env.get(f"/research/{harbor}")[1]  # 3. open it: nothing has run yet
    assert f'action="/research/{harbor}"' in form and counts(env) == (0, 0, 0)
    status, report = env.research()  # 4. the explicit click: collect, validate, analyse
    assert status == 200 and "Preliminary. Not verified." in report
    for section in ("Observed on the pages", "Pages inspected", "Potential consulting opportunities",
                    "not proven problems", "Unknowns", "Investigated and not investigated"):
        assert section in report, section
    assert "Reported source" in report and "directory.example/listings/harbor-yoga" in report
    assert "Researched at" in report  # the time the pages were read
    assert ">Verified<" not in report  # a found website is never called verified ownership
    assert counts(env)[:2] == (1, 1)  # one search for the website, one analysis
    assert "View research" in env.get("/explore")[1]  # the results now point at the saved report


def test_an_unclear_website_match_stops_and_the_other_business_stays_unresearched(tmp_path):
    two = f"{FOUND}\nCANDIDATE: https://harboryoga-studio.test/ | SOURCE: https://other.example/page"
    network = network_with(**{"harboryoga-studio.test/": html_response(PLACE_HOME), "harboryoga-studio.test/robots.txt": html_response("", 404)})
    env = DiscoveryEnv(tmp_path, model=FakeModel(model_json(), search=two), network=network)
    status, html = env.research()
    assert "could not be told apart" in html and html.count("Review and confirm this website") == 2
    assert env.model.calls == [] and "Potential consulting opportunities" not in html  # nothing was analysed
    listing = env.get("/explore")[1]
    assert "View research" not in listing and len(result_links(listing)) == 2  # no report was saved for anyone
    other = next(i for i in saved_ids(tmp_path) if i != env.yoga)
    assert "Not researched yet" in env.get(f"/research/{other}")[1]


def test_no_findable_website_says_so_and_researches_nothing(tmp_path):
    env = DiscoveryEnv(tmp_path, model=FakeModel(model_json(), search="NONE"))
    status, html = env.research()
    assert "No official website could be found" in html and "nothing was researched" in html
    assert env.model.calls == [] and "Potential consulting opportunities" not in html
    assert "View research" not in env.get("/explore")[1]


# ---------------------------------------------------------------- private to the account


def test_another_account_does_not_see_that_a_business_was_researched(tmp_path):
    env = AccountsEnv(tmp_path)
    harbor = env.saved()
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    for who in (alice, bob):
        who.post("/discover", data={"category": "cafe", "area": "san-luis-obispo"})
    assert harbor in result_links(alice.get("/explore").get_data(as_text=True))
    alice.post(f"/research/{harbor}")
    assert "View research" in alice.get("/explore").get_data(as_text=True)
    bobs = bob.get("/explore").get_data(as_text=True)
    assert "View research" not in bobs and harbor in result_links(bobs)
    assert "Not researched yet" in bob.get(f"/research/{harbor}").get_data(as_text=True)
    assert len(env.model.calls) == 1  # Bob's browsing triggered nothing


def test_a_signed_out_visitor_gets_no_results_and_no_research_link(tmp_path):
    env = AccountsEnv(tmp_path)
    harbor = env.saved()
    visitor = env.app.test_client()
    response = visitor.get("/explore")
    assert response.status_code == 302 and "/login" in response.headers["Location"]
    assert visitor.get(f"/research/{harbor}").status_code == 302

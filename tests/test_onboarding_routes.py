"""Step 1 of the onboarding redesign: every page renders and the old links still land somewhere sensible.

These are smoke tests (status and key text). The flow's behaviour is tested stage by stage later.
Fictional data only; no network.
"""

from __future__ import annotations

import itertools
import socket
import sqlite3

import pytest

from gambit.web.app import create_app

ELEMENTS = [
    {"type": "node", "id": 9400001, "lat": 35.2786, "lon": -120.6651, "tags": {"amenity": "gym", "name": "Harbor Yoga Studio"}},
    {"type": "node", "id": 9400002, "lat": 35.281, "lon": -120.661,
     "tags": {"amenity": "gym", "name": "Listed Gym", "website": "https://listedgym.test/"}},
]


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture
def env(tmp_path):
    ticks = itertools.count(0, 60)
    app = create_app(
        db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
        fetch=lambda category, area: ELEMENTS, clock=lambda: next(ticks),
        research_dir=str(tmp_path / "research"), websites_dir=str(tmp_path / "websites"),
        discovery_dir=str(tmp_path / "discovery"), environ={},
    )
    client = app.test_client()
    client.post("/discover", data={"category": "fitness", "area": "san-luis-obispo"})
    connection = sqlite3.connect(tmp_path / "live.db")
    ids = dict(connection.execute("SELECT name, id FROM businesses").fetchall())
    connection.close()
    return client, ids


def get(client, path):
    response = client.get(path)
    return response.status_code, response.get_data(as_text=True)


STATIC_PAGES = [
    ("/", "Upload your profit and loss"),  # the public landing page; the role choices are checked below
    ("/for/analysts", "Research you can cite"),  # the old /analyst page now redirects here (Phase 2B)
    ("/explore", "Discover Businesses"),
    ("/owner", "Let's get to know your business."),
    ("/owner/not-found?name=Harbor&location=San+Luis+Obispo", "Let's try another way."),
    ("/businesses", "Your businesses"),
    ("/about", "What happens to your files"),
]


@pytest.mark.parametrize("path, text", STATIC_PAGES)
@pytest.mark.parametrize("mode", ["", "mode=demo"])
def test_pages_that_need_no_business_render_in_both_modes(env, path, text, mode):
    client, _ids = env
    joined = path + (("&" if "?" in path else "?") + mode if mode else "")
    status, html = get(client, joined)
    assert status == 200 and text in html


def test_the_home_page_offers_the_one_flow_and_does_not_pretend_to_sign_in(env):
    client, _ = env
    _, html = get(client, "/")
    # Solwise declutter (R3): one sentence, one action; no role choices and no fake sign-in.
    assert "Upload your profit and loss" in html and 'href="/workspace">Upload your statement</a>' in html  # M5.2
    assert "I run a business" not in html and "I'm an analyst" not in html
    assert 'href="/for/owners"' not in html and 'href="/for/analysts"' not in html


def test_the_discovery_search_still_works_and_lands_on_the_explore_page(env):
    client, _ = env
    response = client.post("/discover", data={"category": "fitness", "area": "san-luis-obispo"}, follow_redirects=True)
    html = response.get_data(as_text=True)
    assert response.status_code == 200 and response.request.path == "/explore"
    assert "Business results" in html and "Harbor Yoga Studio" in html


def test_the_owner_flow_pages_render_for_a_saved_business(env):
    client, ids = env
    business_id = ids["Harbor Yoga Studio"]
    query = "name=Harbor+Yoga&location=San+Luis+Obispo"
    status, html = get(client, f"/owner/find?{query}")
    assert status == 200 and "Harbor Yoga Studio" in html and "This is my business" in html
    assert "Find my business" in html  # the explicit map search is offered, never run automatically
    status, html = get(client, f"/owner/confirm/{business_id}?{query}")
    assert status == 200 and "We found a business that may be yours." in html and "does not prove that you own it" in html
    status, html = get(client, f"/owner/goals/{business_id}?{query}")
    assert status == 200 and "What would you like to understand or improve?" in html and "I'm not sure yet" in html
    status, html = get(client, f"/owner/preview/{business_id}?{query}&focus=revenue_growth")
    assert status == 200 and "A preview built only from public information." in html
    assert "No research has been run for this business yet." in html


def test_the_owner_flow_asks_for_missing_answers_and_unknown_businesses_are_404(env):
    client, ids = env
    status, html = get(client, "/owner/find?name=&location=")
    assert status == 400 and "Enter your business" in html and "Enter the city or area" in html
    assert get(client, "/owner/confirm/biz_nope")[0] == 404
    status, html = get(client, f"/owner/preview/{ids['Harbor Yoga Studio']}?name=x&location=y")
    assert status == 400 and "Choose at least one area" in html


def test_the_other_existing_pages_still_render(env):
    client, ids = env
    business_id = ids["Harbor Yoga Studio"]
    for path in (f"/research/{business_id}", f"/website/{business_id}"):
        status, html = get(client, path)
        assert status == 200 and "Harbor Yoga Studio" in html
    assert get(client, "/nowhere")[0] == 404
    status, html = get(client, "/nowhere")
    assert "Page not found" in html and 'href="/"' in html


def test_nothing_in_these_pages_starts_research_or_uses_the_network(env):
    client, ids = env
    for path in ("/", "/for/analysts", "/owner", f"/owner/preview/{ids['Harbor Yoga Studio']}?focus=unsure", f"/research/{ids['Harbor Yoga Studio']}"):
        assert get(client, path)[0] == 200  # a socket attempt would have raised
    assert client.application.extensions["gambit"].research_notes == {}
"""Opening an existing report, and telling "no report exists" apart from "a new attempt failed".

Regression for a live session where the page said "Research did not complete. The website's
robots.txt could not be read." followed by "Not researched yet". Both messages were true for a
business that had never been researched, but the page did not say so, and the cause of the
robots.txt failure was hidden. All businesses and sites here are fictional; nothing touches the
network or a real AI.
"""

from __future__ import annotations

import itertools
import socket
import sqlite3

import pytest
from research_support import HOST, FakeModel, FakeNetwork, html_response, model_json
from test_research_web import ELEMENTS, Env

from gambit.research import safe_fetch, store
from gambit.research.safe_fetch import FetchBlocked, TransportError, TransportTimeout
from gambit.web.app import create_app


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def block_robots(env, status=403):
    env.network.routes[f"{HOST}/robots.txt"] = html_response("", status)


# -- the page tells the two situations apart ---------------------------------------------------


def test_a_failed_new_attempt_does_not_hide_an_existing_report(tmp_path):
    env = Env(tmp_path)
    assert "Research complete." in env.run()[1]
    block_robots(env)
    calls = len(env.model.calls)
    status, html = env.run()
    assert status == 200 and "Research did not complete." in html and "HTTP 403" in html
    assert "earlier report from" in html and "still saved and is shown below" in html
    assert "Potential consulting opportunities" in html  # the earlier report is right there
    assert "Not researched yet" not in html and "No report exists yet" not in html
    assert len(env.model.calls) == calls  # nothing new was asked of the AI


def test_a_failed_attempt_on_a_business_with_no_report_says_that_no_report_exists(tmp_path):
    env = Env(tmp_path)
    block_robots(env)
    status, html = env.run()
    assert status == 200 and "Research did not complete." in html and "robots.txt could not be read" in html
    assert "HTTP 403" in html  # the actual cause is shown
    assert "No report exists yet" in html and "no saved report" in html
    assert "Not researched yet" not in html  # that wording is only for a business nobody has tried
    assert env.model.calls == [] and not (tmp_path / "research").exists()
    assert "Not researched yet" in env.get(f"/research/{env.yoga}")[1]  # later visits: simply not researched


def test_a_business_nobody_has_tried_is_not_researched_yet(tmp_path):
    env = Env(tmp_path)
    html = env.get(f"/research/{env.yoga}")[1]
    assert "Not researched yet" in html and "Research did not complete." not in html and "No report exists yet" not in html


# -- an existing report opens without any website access or AI ---------------------------------


def test_an_existing_report_opens_even_when_the_website_cannot_be_reached(tmp_path):
    env = Env(tmp_path)
    env.run()

    def unreachable(*args, **kwargs):
        raise AssertionError("the website must not be contacted to open a saved report")

    env.network.transport = unreachable  # every later fetch would fail loudly
    calls = len(env.model.calls)
    listing = env.get("/businesses")[1]
    assert "View research" in listing
    status, html = env.get(f"/research/{env.yoga}")
    assert status == 200 and "Potential consulting opportunities" in html and "Preliminary. Not verified." in html
    assert len(env.model.calls) == calls and len(env.model.search_calls) == 0


# -- the browser and the first research run share one storage location -------------------------


def test_the_list_the_view_and_the_research_run_use_the_same_folder_and_id(tmp_path):
    network, model = FakeNetwork(), FakeModel(model_json(), search="NONE")
    ticks = itertools.count(0, 60)
    app = create_app(  # no research_dir given: the default layout beside the database, as run.py uses
        db_path=str(tmp_path / "gambit.db"), demo_db_path=str(tmp_path / "gambit-demo.db"),
        fetch=lambda category, area: ELEMENTS, clock=lambda: next(ticks),
        site_fetcher_factory=network.factory(), client_factory=lambda key: model, environ={"GROQ_API_KEY": "k"},
    )
    client = app.test_client()
    client.post("/discover", data={"category": "cafe", "area": "san-luis-obispo"})  # the fixture's listings are cafés
    connection = sqlite3.connect(tmp_path / "gambit.db")
    business_id = connection.execute("SELECT id FROM businesses WHERE name = 'Harbor Yoga Studio'").fetchone()[0]
    connection.close()

    assert app.extensions["gambit"].research_dir == store.research_dir_for(tmp_path / "gambit.db") == tmp_path / "research"
    client.post(f"/research/{business_id}")
    assert [p.name for p in (tmp_path / "research").iterdir()] == [f"{business_id}.json"]
    assert store.load_report(business_id, tmp_path / "research")["business_id"] == business_id
    listing = client.get("/businesses").get_data(as_text=True)
    assert f'href="/research/{business_id}"' in listing and "View research" in listing
    page = client.get(f"/research/{business_id}").get_data(as_text=True)
    assert "Potential consulting opportunities" in page and "Not researched yet" not in page


def test_a_report_for_one_business_is_never_shown_for_another(tmp_path):
    env = Env(tmp_path)
    env.run()
    other = env.id_of("No Site Cafe")
    html = env.get(f"/research/{other}")[1]
    assert "Not researched yet" in html and "Potential consulting opportunities" not in html
    assert env.get("/businesses")[1].count("View research") == 1


# -- the cause of a robots.txt failure is visible, and the rule is unchanged -------------------


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_an_unreadable_robots_file_names_the_http_status_and_still_blocks_the_site(status):
    network = FakeNetwork({f"{HOST}/robots.txt": html_response("", status)})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(f"https://{HOST}/")
    assert error.value.code == "robots_unavailable" and f"HTTP {status}" in error.value.message
    assert network.paths() == ["/robots.txt"]  # the page itself was never requested


@pytest.mark.parametrize(
    "failure, phrase",
    [
        (TransportTimeout(), "did not answer in time"),
        (TransportError("reset"), "connection failed"),
        (safe_fetch.TransportTooLarge(), "larger than the size limit"),
    ],
)
def test_robots_network_failures_are_described(failure, phrase):
    network = FakeNetwork({f"{HOST}/robots.txt": failure})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(f"https://{HOST}/")
    assert error.value.code == "robots_unavailable" and phrase in error.value.message
    assert network.paths() == ["/robots.txt"]


def test_missing_robots_file_and_explicit_rules_are_handled_as_before():
    allowed = FakeNetwork({f"{HOST}/robots.txt": html_response("", 404)})
    assert allowed.fetcher().fetch_page(f"https://{HOST}/").html
    disallowed = FakeNetwork({f"{HOST}/robots.txt": html_response("User-agent: *\nDisallow: /\n", content_type="text/plain")})
    with pytest.raises(FetchBlocked) as error:
        disallowed.fetcher().fetch_page(f"https://{HOST}/")
    assert error.value.code == "robots_disallowed"


# -- the interface says how many Groq requests a run can use -----------------------------------


def test_the_interface_explains_that_a_run_may_use_two_groq_requests(tmp_path):
    env = Env(tmp_path)
    listing = env.get("/businesses")[1]
    assert "up to two Groq requests" in listing  # on the Research Business button
    page = env.get(f"/research/{env.yoga}")[1]
    assert "up to two Groq requests" in page and "web search to find the website" in page and "Saved results are reused" in page
    env.run()
    assert "up to two Groq requests" in env.get(f"/research/{env.yoga}")[1]  # also next to Research again

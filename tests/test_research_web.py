"""The Research Business action in the web app: explicit POST only, saved reports, safe errors."""

from __future__ import annotations

import itertools
import json
import socket
import sqlite3

import pytest
from research_support import HOST, FakeModel, FakeNetwork, model_json

from gambit.research import groq, store
from gambit.research.groq import GroqError
from gambit.web.app import create_app

SECRET = "AIzaSy-TEST-KEY-do-not-use-0000000000"
FORM = {"category": "cafe", "area": "san-luis-obispo"}
ELEMENTS = [
    {"type": "node", "id": 9100001, "lat": 35.28, "lon": -120.66,
     "tags": {"amenity": "cafe", "name": "Harbor Yoga Studio", "website": f"https://{HOST}/studio"}},
    {"type": "node", "id": 9100002, "lat": 35.281, "lon": -120.661,
     "tags": {"amenity": "cafe", "name": "No Site Cafe"}},
]


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class Env:
    def __init__(self, tmp_path, model=None, environ=None, network=None):
        self.tmp_path = tmp_path
        self.network = network or FakeNetwork()
        self.model = model or FakeModel(model_json())
        self.clients_built = 0
        ticks = itertools.count(0, 60)

        def build_client(key):
            self.clients_built += 1
            return self.model

        self.app = create_app(
            db_path=str(tmp_path / "live.db"),
            demo_db_path=str(tmp_path / "demo.db"),
            fetch=lambda category, area: ELEMENTS,
            clock=lambda: next(ticks),
            research_dir=str(tmp_path / "research"),
            site_fetcher_factory=self.network.factory(),
            client_factory=build_client,
            environ={groq.API_KEY_VARIABLE: SECRET} if environ is None else environ,
        )
        self.client = self.app.test_client()
        self.client.post("/discover", data=FORM)

    def id_of(self, name):
        connection = sqlite3.connect(self.tmp_path / "live.db")
        try:
            return connection.execute("SELECT id FROM businesses WHERE name = ?", (name,)).fetchone()[0]
        finally:
            connection.close()

    @property
    def yoga(self):
        return self.id_of("Harbor Yoga Studio")

    def get(self, path, **kwargs):
        response = self.client.get(path, **kwargs)
        return response.status_code, response.get_data(as_text=True)

    def run(self, business_id=None, **kwargs):
        response = self.client.post(f"/research/{business_id or self.yoga}", follow_redirects=True, **kwargs)
        return response.status_code, response.get_data(as_text=True)


def test_saved_list_offers_the_action_for_every_real_business_and_calls_nothing(tmp_path):
    env = Env(tmp_path)
    status, html = env.get("/businesses")
    assert status == 200
    assert html.count("Research Business</span>") == 2  # both businesses, with or without a website
    assert f'action="/research/{env.yoga}"' in html and 'method="post"' in html
    assert html.count("Finds the website first") == 1  # only the business with no website
    assert env.network.requests == [] and env.model.calls == []


def test_viewing_refreshing_and_filtering_never_start_research(tmp_path):
    env = Env(tmp_path)
    for path in ("/businesses", "/businesses?q=yoga", "/businesses?website=1", "/", f"/research/{env.yoga}",
                 f"/research/{env.yoga}?run=1&research=1", "/about", "/businesses"):
        assert env.get(path)[0] == 200
    assert env.network.requests == [] and env.network.lookups == []
    assert env.model.calls == [] and env.clients_built == 0
    assert not (tmp_path / "research").exists()


def test_the_research_page_before_any_run_invites_the_user_to_start(tmp_path):
    env = Env(tmp_path)
    status, html = env.get(f"/research/{env.yoga}")
    assert "Not researched yet" in html and "Research Business" in html


def test_clicking_research_shows_a_preliminary_evidence_linked_report(tmp_path):
    env = Env(tmp_path)
    status, html = env.run()
    assert status == 200 and len(env.model.calls) == 1
    for expected in (
        "Harbor Yoga Studio", "harboryoga.test", "Preliminary. Not verified.", "AI hypotheses",
        "Potential consulting opportunities", "Operational Efficiency", "Marketing &amp; Customer Acquisition",
        "Private sessions are arranged by phone with the front desk",  # exact evidence quote
        "Evidence from the pages", "Still unverified", "Next research step",
        "Pages inspected", "p1", "p2", "p3", "https://harboryoga.test/services",
        "Unknowns", "Questions to verify", "Quoted from page", "Rule-based check",
        "openai/gpt-oss-20b", "Researched", "Research complete.",
    ):
        assert expected in html, expected
    assert "Traceback" not in html


def test_reopening_and_refreshing_a_report_makes_no_new_requests(tmp_path):
    env = Env(tmp_path)
    env.run()
    requests, calls = len(env.network.requests), len(env.model.calls)
    for _ in range(3):
        status, html = env.get(f"/research/{env.yoga}")
        assert status == 200 and "Potential consulting opportunities" in html
    assert "View research" in env.get("/businesses")[1]
    assert (len(env.network.requests), len(env.model.calls)) == (requests, calls)


def test_one_time_notice_is_not_repeated_on_refresh(tmp_path):
    env = Env(tmp_path)
    assert "Research complete." in env.run()[1]
    assert "Research complete." not in env.get(f"/research/{env.yoga}")[1]


def test_researching_again_with_unchanged_pages_reuses_the_report(tmp_path):
    env = Env(tmp_path)
    env.run()
    status, html = env.run()
    assert "Saved report reused." in html and len(env.model.calls) == 1


def test_no_key_shows_configuration_help_not_an_error_page(tmp_path):
    env = Env(tmp_path, environ={})
    status, html = env.run()
    assert status == 200 and "Research did not complete." in html
    assert "GROQ_API_KEY" in html and "never saved" in html
    assert env.model.calls == [] and "Traceback" not in html
    assert not (tmp_path / "research").exists()


@pytest.mark.parametrize(
    "error, text",
    [
        (GroqError("quota", "Groq's usage limit was reached (HTTP 429). Wait a while."), "usage limit was reached"),
        (GroqError("timeout", "Groq did not answer in time."), "did not answer in time"),
        (RuntimeError("secret internal detail /home/x/file.py line 3"), "stopped unexpectedly"),
    ],
)
def test_model_errors_are_explained_without_tracebacks_or_internal_detail(tmp_path, error, text):
    env = Env(tmp_path, model=FakeModel(error=error))
    status, html = env.run()
    assert status == 200 and text in html and "Research did not complete." in html
    assert "Traceback" not in html and "secret internal detail" not in html
    assert len(env.model.calls) == 1


def test_malformed_model_output_is_explained_and_raw_text_is_not_shown(tmp_path):
    env = Env(tmp_path, model=FakeModel("RAWMARKER <script>x</script> not json"))
    status, html = env.run()
    assert "could not be used" in html and "RAWMARKER" not in html and "<script>x" not in html


def test_unvalidated_model_fields_never_reach_the_page(tmp_path):
    env = Env(tmp_path, model=FakeModel(model_json(debug="RAWMARKER", raw_response="RAWMARKER")))
    assert "RAWMARKER" not in env.run()[1]
    assert "RAWMARKER" not in (tmp_path / "research" / f"{env.yoga}.json").read_text(encoding="utf-8")


def test_the_api_key_never_appears_in_pages_or_stored_files(tmp_path):
    env = Env(tmp_path)
    pages = [env.run()[1], env.get("/businesses")[1], env.get(f"/research/{env.yoga}")[1]]
    stored = [path.read_text(encoding="utf-8") for path in (tmp_path / "research").iterdir()]
    assert not any(SECRET in text for text in pages + stored)
    assert SECRET not in json.dumps(env.model.calls)


def test_post_from_another_website_is_refused(tmp_path):
    env = Env(tmp_path)
    for headers in ({"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
        response = env.client.post(f"/research/{env.yoga}", headers=headers)
        assert response.status_code == 403
    assert env.network.requests == [] and env.model.calls == []


def test_research_cannot_be_triggered_with_other_methods(tmp_path):
    env = Env(tmp_path)
    for method in ("put", "delete", "patch"):
        assert getattr(env.client, method)(f"/research/{env.yoga}").status_code == 405
    assert env.network.requests == [] and env.model.calls == []


def test_unknown_businesses_and_demo_mode_are_not_found(tmp_path):
    env = Env(tmp_path)
    assert env.client.post("/research/biz_nope").status_code == 404
    assert env.client.get("/research/biz_nope").status_code == 404
    assert env.client.post(f"/research/{env.yoga}?mode=demo").status_code == 404
    assert env.client.get(f"/research/{env.yoga}?mode=demo").status_code == 404
    assert env.network.requests == [] and env.model.calls == []


def test_a_business_without_a_website_that_cannot_be_found_stops_with_a_clear_message(tmp_path):
    env = Env(tmp_path)
    status, html = env.run(env.id_of("No Site Cafe"))
    assert status == 200 and "No official website could be found" in html and "Add website" in html
    assert len(env.model.search_calls) == 1 and env.model.calls == []  # the search ran, the analysis did not
    assert env.network.requests == []


def test_only_one_research_run_at_a_time(tmp_path):
    env = Env(tmp_path)
    state = env.app.extensions["gambit"]
    assert state.research_lock.acquire(blocking=False)
    try:
        status, html = env.run()
    finally:
        state.research_lock.release()
    assert "still in progress" in html and env.model.calls == []
    assert "Not researched yet" in env.get(f"/research/{env.yoga}")[1]


def test_blocked_websites_are_explained(tmp_path):
    network = FakeNetwork(addresses={HOST: ["10.1.2.3"]})
    env = Env(tmp_path, network=network)
    status, html = env.run()
    assert "not a public internet address" in html and env.model.calls == []


def test_stored_text_is_escaped_when_displayed(tmp_path):
    env = Env(tmp_path)
    env.run()
    directory = tmp_path / "research"
    report = store.load_report(env.yoga, directory)
    report["hypotheses"][0]["description"] = "<script>alert('x')</script> & more"
    report["business_name"] = "<img src=x onerror=alert(1)>"
    store.save_report(report, directory)
    html = env.get(f"/research/{env.yoga}")[1]
    assert "<script>alert" not in html and "&lt;script&gt;alert" in html


def test_a_corrupt_report_is_reported_not_crashed_on(tmp_path):
    env = Env(tmp_path)
    env.run()
    (tmp_path / "research" / f"{env.yoga}.json").write_text("{broken", encoding="utf-8")
    status, html = env.get(f"/research/{env.yoga}")
    assert status == 200 and "cannot be shown" in html and "Traceback" not in html
    status, html = env.run()  # running again replaces it
    assert "Potential consulting opportunities" in html


def test_discovery_alone_never_researches(tmp_path):
    env = Env(tmp_path)  # Env already ran a discovery search
    env.client.post("/discover", data=FORM)
    assert env.network.requests == [] and env.model.calls == []

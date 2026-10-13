"""Pages are classified by what they actually are, and coverage never counts one address twice.

Regression for the first live run, where /schedule was fetched as "services" (its link was labelled
"Classes") and the coverage list also said the booking page had not been read.
All sites here are fictional; no network and no AI are used.
"""

from __future__ import annotations

import copy
import json
import socket

import pytest
from research_support import HOST, SITE, FakeModel, FakeNetwork, html_response, model_json
from test_research_web import Env

from gambit.discovery import overpass
from gambit.discovery.service import BusinessRow
from gambit.research import pages, service, store
from gambit.research.pages import classify_page, reclassify_saved_report, topic_for_url


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def links(*pairs):
    return [{"href": href, "text": text} for href, text in pairs]


def business():
    return BusinessRow(
        business_id="biz_0123456789abcdef", name="Harbor Yoga Studio", industry="Yoga studio", location="Harbor Street",
        domain=HOST, website_url=SITE, source_url=None, provider=overpass.PROVIDER, lat=None, lon=None, created_at=None,
    )


# -- classification --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url, topic",
    [
        (SITE + "/schedule", "booking"),
        (SITE + "/class-schedule", "services"),  # "class" appears first in priority order
        (SITE + "/rates", "pricing"),
        (SITE + "/Membership/", "pricing"),
        (SITE + "/classes", "services"),
        (SITE + "/faq", "faq"),
        (SITE + "/about-us", "about"),
        (SITE + "/p/17", None),
        (SITE + "/", None),
    ],
)
def test_the_address_names_the_topic(url, topic):
    assert topic_for_url(url) == topic


def test_a_fetched_page_is_classified_by_its_address_not_by_why_it_was_chosen():
    assert classify_page(SITE + "/schedule", "services", "<html></html>") == ("booking", "url")
    assert classify_page(SITE + "/rates", "booking", "<html></html>") == ("pricing", "url")


def test_content_is_the_fallback_when_the_address_says_nothing():
    assert classify_page(SITE + "/p/17", "about", "<title>Our Services | Harbor</title>") == ("services", "content")
    assert classify_page(SITE + "/p/18", "about", "<title>Harbor</title><h1>Pricing and Plans</h1>") == ("pricing", "content")


def test_the_chosen_topic_is_kept_only_when_nothing_else_is_known():
    assert classify_page(SITE + "/p/19", "faq", "<title>Harbor</title><h1>Welcome</h1>") == ("faq", "link_text")
    assert classify_page(SITE + "/p/19", "faq", "") == ("faq", "link_text")


def test_a_link_labelled_classes_that_points_to_schedule_is_a_scheduling_page():
    fetcher = FakeNetwork().fetcher()
    found = pages.candidate_links(SITE + "/", links(("/schedule", "Classes"), ("/rates", "Rates")), fetcher)
    assert found["booking"] == [SITE + "/schedule"] and found["services"] == []
    assert found["pricing"] == [SITE + "/rates"]


def test_link_text_still_works_when_the_address_says_nothing():
    fetcher = FakeNetwork().fetcher()
    assert pages.candidate_links(SITE + "/", links(("/p/17", "Our Services")), fetcher)["services"] == [SITE + "/p/17"]


# -- research on a site shaped like the live one ---------------------------------------------

LIVE_LIKE_HOME = (
    "<html><head><title>Harbor Yoga Studio</title></head><body><h1>Harbor Yoga Studio</h1>"
    "<p>" + "A creekside studio with daily classes and a vibrant community. " * 6 + "</p>"
    '<nav><a href="/schedule">Classes</a> <a href="/rates">Rates</a> <a href="/about">About</a></nav></body></html>'
)
SCHEDULE = "<html><body><h1>Class schedule</h1><p>" + "Morning and evening classes run every day of the week. " * 4 + "</p></body></html>"
RATES = "<html><body><h1>Rates</h1><p>" + "Drop-in classes and monthly memberships are available. " * 4 + "</p></body></html>"


def live_like_network():
    return FakeNetwork({
        f"{HOST}/": html_response(LIVE_LIKE_HOME), f"{HOST}/schedule": html_response(SCHEDULE),
        f"{HOST}/rates": html_response(RATES), f"{HOST}/about": html_response(RATES),
    })


def test_the_live_scenario_is_now_read_and_reported_consistently():
    result = pages.collect_pages(SITE + "/", live_like_network().fetcher())
    by_topic = {p.topic: p for p in result.pages}
    assert [p.topic for p in result.pages] == ["homepage", "pricing", "booking"] or set(by_topic) == {"homepage", "pricing", "booking"}
    schedule = by_topic["booking"]
    assert schedule.url.endswith("/schedule") and schedule.selected_as == "booking" and schedule.classified_by == "url"
    coverage = {entry["topic"]: entry for entry in result.coverage}
    assert coverage["booking"]["status"] == "read" and coverage["booking"]["page_id"] == schedule.id
    assert coverage["pricing"]["status"] == "read"
    assert coverage["services"]["status"] == "not_found_on_homepage"  # no address or link text pointed to a services page
    assert coverage["about"]["status"] == "not_read_page_limit"


SCENARIOS = {
    "default site": FakeNetwork,
    "live-like": live_like_network,
    "failing services page": lambda: FakeNetwork({f"{HOST}/services": html_response("boom", 500)}),
    "no links": lambda: FakeNetwork({f"{HOST}/": html_response("<html><body><h1>Harbor</h1><p>" + "Welcome to the studio. " * 20 + "</p></body></html>")}),
    "opaque links": lambda: FakeNetwork({
        f"{HOST}/": html_response('<html><body><h1>Harbor</h1><a href="/p/1">Our Services</a><a href="/p/2">Pricing</a><p>' + "Hello there. " * 30 + "</p></body></html>"),
        f"{HOST}/p/1": html_response(SCHEDULE), f"{HOST}/p/2": html_response(RATES),
    }),
}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_no_address_is_both_read_and_not_read(name):
    result = pages.collect_pages(SITE + "/", SCENARIOS[name]().fetcher())
    read_urls = [p.url for p in result.pages]
    for entry in result.coverage:
        if entry["status"] in ("not_read_page_limit", "could_not_read"):
            assert not any(pages._same_page(entry["url"], url) for url in read_urls), (name, entry)
    read_ids = [e["page_id"] for e in result.coverage if e["status"] == "read" and not e.get("note")]
    assert len(read_ids) == len(set(read_ids))  # a page is the answer for one topic only
    assert len(result.pages) <= 3
    assert {e["topic"] for e in result.coverage} == {"services", "pricing", "booking", "faq", "about"}


def test_new_reports_carry_the_classification_details(tmp_path):
    outcome = service.run_research(
        business(), research_dir=tmp_path, fetcher_factory=live_like_network().factory(),
        client_factory=lambda key: FakeModel(model_json("p3")), environ={"GROQ_API_KEY": "k"},
    )
    report = outcome.report
    assert report["classification_version"] == pages.CLASSIFICATION_VERSION == 2
    assert all({"topic", "selected_as", "classified_by"} <= set(p) for p in report["source_pages"])
    assert reclassify_saved_report(report) is report  # nothing to correct


# -- correcting a report saved before the fix -------------------------------------------------


def legacy_report(tmp_path):
    """A report as the first live run saved it: /schedule labelled services, booking 'not read'."""
    fresh = service.run_research(
        business(), research_dir=tmp_path / "unused", fetcher_factory=FakeNetwork().factory(),
        client_factory=lambda key: FakeModel(model_json()), environ={"GROQ_API_KEY": "k"},
    ).report
    report = copy.deepcopy(fresh)
    report.pop("classification_version")
    for page in report["source_pages"]:
        page.pop("selected_as", None)
        page.pop("classified_by", None)
    report["source_pages"][1].update(url=SITE + "/schedule", topic="services")
    report["source_pages"][2].update(url=SITE + "/rates", topic="pricing")
    report["topic_coverage"] = [
        {"topic": "services", "status": "read", "page_id": "p2", "url": SITE + "/schedule"},
        {"topic": "pricing", "status": "read", "page_id": "p3", "url": SITE + "/rates"},
        {"topic": "booking", "status": "not_read_page_limit", "url": SITE + "/schedule"},
        {"topic": "faq", "status": "not_found_on_homepage"},
        {"topic": "about", "status": "not_read_page_limit", "url": SITE + "/about"},
    ]
    return report


def test_a_saved_report_is_corrected_from_what_it_already_holds(tmp_path):
    old = legacy_report(tmp_path)
    snapshot = copy.deepcopy(old)
    new = reclassify_saved_report(old)
    assert old == snapshot  # the input is not modified
    schedule = new["source_pages"][1]
    assert schedule["topic"] == "booking" and schedule["selected_as"] == "services"
    assert schedule["classified_by"] == "url" and schedule["reclassified_from_saved_report"] is True
    assert new["source_pages"][2]["topic"] == "pricing" and "reclassified_from_saved_report" not in new["source_pages"][2]
    coverage = {entry["topic"]: entry for entry in new["topic_coverage"]}
    assert coverage["booking"] == {"topic": "booking", "status": "read", "page_id": "p2", "url": SITE + "/schedule"}
    assert coverage["pricing"]["status"] == "read" and coverage["faq"]["status"] == "not_found_on_homepage"
    assert coverage["about"]["status"] == "not_read_page_limit"
    # The links that would settle "services" were not saved, so it is not guessed.
    assert coverage["services"] == {"topic": "services", "status": "not_rechecked"}
    assert "Run Research again" in pages.COVERAGE_LABELS["not_rechecked"]
    assert new["classification_version"] == 2


def test_the_correction_leaves_the_evidence_and_the_cached_results_alone(tmp_path):
    old = legacy_report(tmp_path)
    new = reclassify_saved_report(old)
    for key in ("hypotheses", "observed_signals", "verification_questions", "unknowns", "cache_key", "model_usage",
                "researched_at", "model_id", "provenance", "website_source", "website_verification", "rejected_items"):
        assert new[key] == old[key], key
    assert [p["content_sha256"] for p in new["source_pages"]] == [p["content_sha256"] for p in old["source_pages"]]
    assert [p["url"] for p in new["source_pages"]] == [p["url"] for p in old["source_pages"]]
    store.validate_report(new)


def test_the_correction_is_idempotent(tmp_path):
    once = reclassify_saved_report(legacy_report(tmp_path))
    assert reclassify_saved_report(once) is once


def test_a_report_whose_pages_were_already_right_only_gains_the_marker_and_keeps_its_coverage(tmp_path):
    report = legacy_report(tmp_path)
    report["source_pages"][1].update(url=SITE + "/services", topic="services")
    report["topic_coverage"][0]["url"] = SITE + "/services"
    new = reclassify_saved_report(report)
    assert new["source_pages"][1]["topic"] == "services" and "reclassified_from_saved_report" not in new["source_pages"][1]
    coverage = {entry["topic"]: entry for entry in new["topic_coverage"]}
    assert coverage["services"]["status"] == "read" and coverage["booking"]["status"] == "not_read_page_limit"


def test_researching_again_corrects_the_saved_file_without_asking_the_ai(tmp_path):
    network, model = FakeNetwork(), FakeModel(model_json())
    first = service.run_research(business(), research_dir=tmp_path, fetcher_factory=network.factory(),
                                 client_factory=lambda key: model, environ={"GROQ_API_KEY": "k"})
    legacy = legacy_report(tmp_path)
    legacy["cache_key"] = first.report["cache_key"]  # the saved report still matches the unchanged pages
    store.save_report(legacy, tmp_path)
    again = service.run_research(business(), research_dir=tmp_path, fetcher_factory=FakeNetwork().factory(),
                                 client_factory=lambda key: pytest.fail("the AI must not be used"), environ={})
    assert again.from_cache and again.api_calls == 0 and len(model.calls) == 1
    saved = store.load_report(business().business_id, tmp_path)
    assert saved["classification_version"] == 2 and saved["source_pages"][1]["topic"] == "booking"
    assert saved["hypotheses"] == legacy["hypotheses"] and saved["cache_key"] == legacy["cache_key"]


def test_the_page_shows_the_corrected_report_without_fetching_asking_or_writing(tmp_path):
    env = Env(tmp_path)
    env.run()
    path = tmp_path / "research" / f"{env.yoga}.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report.pop("classification_version")
    report["source_pages"][1].update(url=SITE + "/schedule", topic="services")
    report["topic_coverage"] = [
        {"topic": "services", "status": "read", "page_id": "p2", "url": SITE + "/schedule"},
        {"topic": "pricing", "status": "read", "page_id": "p3", "url": SITE + "/pricing"},
        {"topic": "booking", "status": "not_read_page_limit", "url": SITE + "/schedule"},
        {"topic": "faq", "status": "not_found_on_homepage"},
        {"topic": "about", "status": "not_read_page_limit", "url": SITE + "/about-us"},
    ]
    path.write_text(json.dumps(report), encoding="utf-8")
    before = path.read_bytes()
    requests, calls = len(env.network.requests), len(env.model.calls)
    status, html = env.get(f"/research/{env.yoga}")
    assert status == 200 and "(chosen as services)" in html and "Not rechecked" in html
    assert "p2" in html and "Linked on the homepage but not read" in html  # about is still genuinely unread
    booking = html[html.index("<strong>Booking</strong>"):][:200]
    assert "Read" in booking and "not yet investigated" not in booking
    assert path.read_bytes() == before  # a GET writes nothing
    assert (len(env.network.requests), len(env.model.calls)) == (requests, calls)

"""A website address on the Leads page starts the client search by itself (2026-12-21)."""

from __future__ import annotations

import pytest
from test_business_list import place
from test_outreach_web import OutEnv, text
from test_site_to_clients import ECHO, ROOFING, SOLWISE

from gambit.discovery import business_list as bl
from gambit.outreach import runs, sources
from gambit.research.safe_fetch import FetchBlocked
from gambit.web import outreach_routes

SITES = {"solwise.org": SOLWISE, "echoboomerdesign.com": ECHO, "mountain-roofing.com": ROOFING}


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "businesses.sqlite"
    bl.build([place(1, "marketing_agency", ("services_and_business", "professional_service", "marketing_agency"))], path,
             meta={"release": "2026-12-16.0"}, min_rows=1)
    monkeypatch.setenv("GAMBIT_BUSINESSES_DB", str(path))

    def read(url, factory):
        site = SITES.get(url.split("//")[1].split("/")[0].lower().removeprefix("www."))
        if site is None:
            raise FetchBlocked("not_found", "That page could not be read.")
        return [site]
    monkeypatch.setattr(outreach_routes, "read_own_site", read)
    monkeypatch.setattr("gambit.research.safe_fetch.check_url", lambda url: url)
    monkeypatch.setattr(sources, "osm_candidates", lambda *a, **k: sources.Found())
    monkeypatch.setattr(runs, "execute", lambda owner, run_id, *, store, deps: None)
    env = OutEnv(tmp_path, {"GAMBIT_OUTREACH_MODE": "live", "GAMBIT_BUSINESSES_DB": str(path)})
    client = env.signed_in("alice@test.co")
    client.env, client.token = env, env.csrf(client)
    return client


def search(client, **form):
    response = client.post("/work/outreach/runs", data={"csrf": client.token, "count": "10", **form})
    assert response.status_code == 302
    where = response.headers["Location"]
    if "/runs/" not in where:
        return None, text(client.get("/work/outreach"))
    run = client.env.app.config["OUTREACH_STORE"]().run("id-alice@test.co", int(where.rsplit("/", 1)[-1]))
    return run["inputs"], text(client.get(where))


@pytest.mark.parametrize("typed", ["solwise.org", "https://www.solwise.org/pricing", " Solwise.org "])
def test_the_solwise_address_finds_agencies_and_consultants_nationwide(client, typed):
    inputs, page = search(client, service=typed)
    assert inputs["service"] == "software for agencies and consultants" and inputs["count"] == 10
    assert inputs["categories"] == ["marketing_agencies", "consultancies"] and inputs["cities"] == ["Nationwide"]
    assert "From your website: you sell software for agencies and consultants." in page and "nationwide" in page
    assert "Looking for marketing and advertising agencies, consulting firms, nationwide." in page


def test_words_kept_from_an_older_search_do_not_stop_it(client):
    assert search(client, service="solwise.org", extra_words="dentists")[0]["categories"] == ["marketing_agencies", "consultancies"]


@pytest.mark.parametrize("typed,cities", [({}, ["Boulder, CO"]), ({"where": "Denver, CO"}, ["Denver, CO"]),
                                          ({"scope": "nationwide"}, ["Nationwide"])])
def test_a_business_with_an_address_searches_near_it_and_a_typed_place_wins(client, typed, cities):
    assert search(client, service="echoboomerdesign.com", **typed)[0]["cities"] == cities


def test_local_work_without_an_address_asks_where(client):
    inputs, page = search(client, service="mountain-roofing.com")
    assert inputs is None and "where your buyers are" in page and 'value="roofing Repair &amp; Replacement"' in page


def test_a_site_that_cannot_be_read_says_so_and_keeps_the_address(client):
    inputs, page = search(client, service="nothing.example.com")
    assert inputs is None and "could not be read" in page and 'value="nothing.example.com"' in page


def test_plain_words_still_search_as_before(client):
    inputs, _ = search(client, service="bookkeeping", extra_words="dentists", scope="nationwide", buyer_kind="other")
    assert inputs["service"] == "bookkeeping" and inputs["categories"] == ["dental_offices"]


def test_the_page_says_a_website_is_enough_and_what_the_list_holds(client):
    page = text(client.get("/work/outreach"))
    assert "Or just your website" in page and "Searches 1 US businesses with a website, from Overture Maps" in page

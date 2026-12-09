"""The free client report (2026-11-28, owner): the brief high on the home page, a real lead preview with details blacked
out on purpose, and the full report unlocked by a free account."""

from __future__ import annotations

import re

import pytest
from test_agency_web import text
from test_outreach_web import OutEnv

from gambit.leadreport import engine, form
from gambit.leadreport.store import ReportStore
from gambit.outreach.sources import Candidate
from gambit.research.safe_fetch import FetchBlocked, FetchedPage

PLAIN_SITE = "<html><head><title>Ace</title></head><body><h1>Ace Plumbing</h1><p>Call us any time.</p></body></html>"
GOOD_SITE = ("<html><head><meta name='viewport' content='width=device-width'><title>Best</title></head><body>"
             "<a href='https://calendly.com/best'>Book a visit</a><script src='https://embed.tawk.to/x.js'></script>"
             "<a href='mailto:office@best.example'>office@best.example</a></body></html>")


class FakeFetcher:
    pages = {"https://ace.example/": PLAIN_SITE, "https://best.example/": GOOD_SITE}

    def __init__(self, url):
        self.url = url

    def same_site(self, url):
        return url.startswith(self.url)

    def fetch_page(self, url):
        if url.startswith("https://down.example"):
            raise FetchBlocked("dns_failed", "The address could not be found.")
        return FetchedPage(url=url, html=self.pages.get(url, PLAIN_SITE))


def inputs(offer="websites", kind="trades"):
    return form.ReportInputs(offer, "Fresno, CA", kind)


def candidates(_run_inputs):
    return [Candidate("Ace Plumbing", "https://ace.example/", "openstreetmap", phone="+1 559 555 0100", address="1 Main St, Fresno"),
            Candidate("Best Electric", "https://best.example/", "openstreetmap"),
            Candidate("Down Roofing", "https://down.example/", "openstreetmap"),
            Candidate("No Site Painting", "", "openstreetmap", phone="+1 559 555 0199")]


# ---------------------------------------------------------------- the form


def test_form_accepts_a_city_or_a_zip_and_refuses_the_rest():
    good, errors = form.parse({"offer": "websites", "place": "  Fresno,  CA ", "kind": "trades"})
    assert errors == {} and good.place == "Fresno, CA" and not good.is_zip
    assert form.parse({"offer": "answering", "place": "93721", "kind": "restaurants"})[0].is_zip
    for bad in ({"offer": "x", "place": "Fresno", "kind": "trades"}, {"offer": "websites", "place": "", "kind": "trades"},
                {"offer": "websites", "place": "1234", "kind": "trades"}, {"offer": "websites", "place": "<b>", "kind": "trades"},
                {"offer": "websites", "place": "Fresno", "kind": "other"}):
        assert form.parse(bad)[0] is None, bad
    assert "other" not in {k.key for k in form.KINDS}   # Other needs free words; the report keeps to map kinds


# ---------------------------------------------------------------- the engine


def test_market_reads_each_site_and_notes_only_what_it_saw():
    market = engine.build_market(inputs(), candidates=candidates, fetcher_factory=FakeFetcher)
    by_name = {b["name"]: {n["key"] for n in b["needs"]} for b in market["businesses"]}
    assert market["found"] == 4 and market["checked"] == 4
    assert by_name["Ace Plumbing"] == {"not_mobile", "no_booking", "no_chat", "no_contact_online"}
    assert by_name["Best Electric"] == set()            # booking, chat, email and phone ready: nothing to sell
    assert by_name["Down Roofing"] == {"site_down"}
    assert by_name["No Site Painting"] == {"no_website"}


def test_report_ranks_by_what_this_visitor_sells_and_counts_honestly():
    market = engine.build_market(inputs(), candidates=candidates, fetcher_factory=FakeFetcher)
    web = engine.report_for(inputs("websites"), market)
    assert web["checked"] == 4 and web["with_gaps"] == 3   # Best Electric has nothing to fix
    assert [lead["name"] for lead in web["leads"]][0] == "Ace Plumbing"
    tallies = {t["key"]: t["count"] for t in web["tallies"]}
    assert tallies["no_website"] == 1 and tallies["no_booking"] == 1
    answering = engine.report_for(inputs("answering"), market)
    ace = next(lead for lead in answering["leads"] if lead["name"] == "Ace Plumbing")
    assert [g["key"] for g in ace["gaps"] if g["fits"]][:1] == ["no_booking"]   # booking first for an answering service
    assert not next(g for g in ace["gaps"] if g["key"] == "not_mobile")["fits"]


def test_a_slow_market_stops_at_the_deadline_and_keeps_what_it_has():
    ticks = iter([0, 0, 0, 100, 100, 100, 100, 100])
    market = engine.build_market(inputs(), candidates=candidates, fetcher_factory=FakeFetcher, clock=lambda: next(ticks, 100))
    assert market["found"] == 4 and any(b["name"] == "No Site Painting" for b in market["businesses"])


def test_a_failing_map_is_an_empty_market_not_a_crash():
    def broken(_inputs):
        raise RuntimeError("map down")
    market = engine.build_market(inputs(), candidates=broken, fetcher_factory=FakeFetcher)
    assert market == {"found": 0, "checked": 0, "businesses": [], "problems": ["The map did not answer."], "uncovered": False}


def test_mask_shows_one_letter_and_bars_only():
    parts = engine.mask("Valley Oak Property Group")
    assert parts[0] == {"shown": "V", "hidden": 5} and [p["shown"] for p in parts[1:]] == ["", "", ""]


# ---------------------------------------------------------------- the store


def test_store_claims_once_caches_markets_and_caps_the_day(tmp_path):
    now = [1_000_000.0]
    store = ReportStore(tmp_path / "reports.db", clock=lambda: now[0])
    token = store.create({"offer": "websites", "place": "Fresno", "kind": "trades"})
    assert store.get(token).status == "running" and store.get("nope") is None
    assert store.claim(token, "u1") and not store.claim(token, "u2")
    store.save_market("trades|fresno", {"found": 1})
    assert store.cached_market("trades|fresno") == {"found": 1}
    now[0] += 25 * 3600
    assert store.cached_market("trades|fresno") is None
    assert store.take_daily(2) and store.take_daily(2) and not store.take_daily(2)
    lost = store.create({"offer": "websites", "place": "Fresno", "kind": "trades"})
    now[0] += 600
    assert store.get(lost).status == "failed"   # a report lost to a restart says so


# ---------------------------------------------------------------- the pages


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def post_report(client, **values):
    page = text(client.get("/"))
    csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    return client.post("/report", data={"csrf": csrf, "offer": "websites", "place": "Fresno", "kind": "property_managers", **values})


def test_home_page_keeps_the_report_form_and_links_it_from_the_hero(env):
    """2026-12-09 (owner brief): the hero leads with Get started and the product demo; the free client report form
    keeps its own section further down, and the hero still points to it."""
    page = text(env.app.test_client().get("/"))
    hero = page[page.index('class="fx-hero'):page.index('id="workflows"')]
    assert 'href="#report"' in hero and "free client report" in hero
    form = page[page.index('id="report"'):]
    assert 'action="/report"' in form and "Get my free client report" in form
    assert 'name="offer"' in form and 'name="place"' in form and 'name="kind"' in form


def test_signed_out_report_blacks_out_names_and_never_sends_them(env):
    client = env.app.test_client()
    response = post_report(client)
    assert response.status_code == 302 and response.headers["Location"].endswith("/report")
    page = text(client.get("/report"))
    assert "property managers near Fresno" in page and "Unlock the full report" in page
    assert "rp-redact" in page and "/signup?next=/report" in page
    for hidden in ("Valley Oak", "Tulare Street", "Kings River", "Cedar Court", "Pinecrest", "Rivergate", "fixture://"):
        assert hidden not in page, hidden
    assert 'name="robots" content="noindex"' in page
    assert "How we checked." in page and "Nothing was sent to any of these businesses." in page
    for feature in ("AI receptionist", "missed calls get a text back", "Booking pages", "monthly plans", "results report", "phone app"):
        assert feature in page, feature


def test_signing_up_unlocks_the_same_report(env):
    client = env.app.test_client()
    post_report(client)
    locked = text(client.get("/report"))
    count = re.search(r'class="rp-big">(\d+)<', locked)
    with client.session_transaction() as sess:
        csrf = sess["csrf"]
    client.post("/signup", data={"csrf": csrf, "email": "new@agency.example", "password": "longenough"})
    env.holder["client"].confirm("new@agency.example")
    client.post("/login", data={"csrf": csrf, "email": "new@agency.example", "password": "longenough"})
    full = text(client.get("/report"))
    assert "Unlock the full report" not in full and "fixture://" in full and "Find leads like this in Leads" in full
    for name in ("Valley Oak", "Tulare Street", "Kings River", "Cedar Court", "Pinecrest", "Rivergate"):
        assert name in full, name   # every lead, not just the top three
    if count:
        assert f'class="rp-big">{count.group(1)}<' in full
    # someone else never sees it
    other = env.signed_in("other@agency.example")
    assert text(other.get("/report", follow_redirects=True)).count("fixture://") == 0
    # Leads opens with the same search filled in
    leads = client.get("/report/leads")
    assert leads.headers["Location"].endswith("/work/outreach")
    form_page = text(client.get("/work/outreach"))
    assert 'value="Fresno"' in form_page and 'value="property_managers" selected' in form_page


def test_bad_answers_and_an_old_token_come_back_as_the_form(env):
    client = env.app.test_client()
    bad = post_report(client, place="")
    assert bad.status_code == 400 and "Type a city or a ZIP code." in text(bad)
    client.get("/")
    old = client.post("/report", data={"csrf": "stale", "offer": "websites", "place": "Fresno", "kind": "trades"})
    assert old.status_code == 400 and "Press the button again" in text(old) and 'value="Fresno"' in text(old)


def test_no_report_yet_goes_to_the_form_and_status_is_private(env):
    client = env.app.test_client()
    assert client.get("/report").headers["Location"].endswith("/report/new")
    assert client.get("/report/status").status_code == 404
    post_report(client)
    assert client.get("/report/status").get_json()["status"] == "done"


def test_one_address_gets_a_few_reports_an_hour_then_a_kind_message(env):
    client = env.app.test_client()
    places = ["Fresno", "Clovis", "Visalia", "Madera", "Sanger"]
    codes = [post_report(client, place=p).status_code for p in places]
    assert codes[:4] == [302, 302, 302, 302] and codes[4] == 429
    assert post_report(client, place="Fresno").status_code == 302   # the same place again reuses the saved market


def test_a_server_without_map_search_says_so(tmp_path):
    env = OutEnv(tmp_path, extra_env={"GAMBIT_OUTREACH_MODE": "live"})
    response = post_report(env.app.test_client())
    assert response.status_code == 503 and "switched off on this server" in text(response)


def test_a_busy_map_says_so_and_offers_to_try_again(env):
    from gambit.outreach.sources import Found
    client = env.app.test_client()
    post_report(client)
    store = env.app.extensions["report_store"]()
    token = client.get_cookie("solwise_report").value
    market = {"found": 0, "checked": 0, "businesses": [], "problems": ["The map service did not answer for Fresno (service busy)."]}
    store.finish(store.get(token).token_hash, engine.report_for(inputs(kind="property_managers"), market))
    page = text(client.get("/report"))
    assert "The map is busy right now" in page and ">Try again</button>" in page and 'name="place" value="Fresno"' in page
    assert isinstance(Found([], ["x"]).problems, list)


def test_the_report_asks_the_mirror_first_then_the_main_map_without_waiting():
    from gambit.discovery import overpass
    from gambit.outreach import sources
    from gambit.outreach.buyers import RunInputs

    asked = []

    class Geo:
        def resolve_zip(self, _zip):
            return type("P", (), {"lat": 36.7, "lon": -119.8})()

    def opener(request, timeout):
        asked.append(request.full_url)
        raise TimeoutError()

    run = RunInputs("websites", (), ("93721",), "restaurants", (), "a call", 10)
    found = sources.osm_candidates(run, geocoder=Geo(), opener=opener, pause=lambda s: asked.append("paused"),
                                   endpoints=(overpass.MIRROR_ENDPOINT, overpass.ENDPOINT))
    assert asked == [overpass.MIRROR_ENDPOINT, overpass.ENDPOINT] and found.problems
    with pytest.raises(ValueError):
        overpass.fetch_elements(None, None, endpoint="https://example.com/api")


def test_the_per_address_limit_can_be_raised_for_a_shared_network(tmp_path):
    # 2026-12-09 (event readiness): a room on one Wi-Fi shares one address
    env = OutEnv(tmp_path, extra_env={"GAMBIT_REPORT_PER_ADDRESS_HOUR": "6"})
    client = env.app.test_client()
    for i in range(6):
        assert post_report(client, place=f"Fresno {i}").status_code == 302
    assert post_report(client, place="Visalia").status_code == 429   # the 7th is refused kindly

"""Analyst-confirmed websites: URL rules, identity checks, provenance, replacement and the web flow.

Every business, address and page here is fictional. No network or AI is used.
"""

from __future__ import annotations

import itertools
import json
import socket
import sqlite3

import pytest
from research_support import HOME, HOST, SITE, FakeModel, FakeNetwork, html_response, model_json

from gambit.db.connection import connect, init_db
from gambit.discovery import overpass
from gambit.discovery.service import BusinessRow
from gambit.research import identity, store, websites
from gambit.research.websites import WebsiteError, confirm_website, normalize_website_url
from gambit.web.app import create_app

PLACE_HOME = HOME.replace("<h1>Harbor Yoga Studio</h1>", "<h1>Harbor Yoga Studio</h1><p>Yoga in San Luis Obispo, California.</p>")
# Coordinates inside the San Luis Obispo discovery area (the saved record has no street address).
LAT, LON = 35.2786, -120.6651


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the real network was used")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def business(**overrides):
    values = dict(
        business_id="biz_aaaa", name="Harbor Yoga Studio", industry="Fitness facility", location=None,
        domain=None, website_url=None, source_url=None, provider=overpass.PROVIDER, lat=LAT, lon=LON,
        created_at=None, website_source=None,
    )
    values.update(overrides)
    return BusinessRow(**values)


@pytest.fixture
def conn(tmp_path):
    connection = connect(tmp_path / "t.db")
    init_db(connection)
    for business_id, name, domain in (
        ("biz_aaaa", "Harbor Yoga Studio", None),
        ("biz_bbbb", "Other Gym", "www.othergym.test"),
        ("biz_cccc", "Third Place", None),
    ):
        connection.execute(
            "INSERT INTO businesses (id, name, primary_domain, industry, location, created_at) VALUES (?, ?, ?, 'Fitness facility', NULL, '2026-01-01T00:00:00Z')",
            (business_id, name, domain),
        )
    connection.commit()
    yield connection
    connection.close()


def confirm(conn, tmp_path, biz=None, url=SITE + "/", network=None, **kwargs):
    network = network or FakeNetwork({f"{HOST}/": html_response(PLACE_HOME)})
    outcome = confirm_website(
        conn, biz or business(), url, directory=tmp_path / "websites", fetcher_factory=network.factory(), **kwargs
    )
    return outcome, network


# -- URL rules ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("harboryoga.test", "https://harboryoga.test/"),
        ("  https://HarborYoga.test  ", "https://harboryoga.test/"),
        ("HTTP://WWW.Harboryoga.TEST/Studio/?x=1#top", "http://www.harboryoga.test/Studio/"),
        ("https://harboryoga.test:443/a", "https://harboryoga.test/a"),
        ("https://harboryoga.test./", "https://harboryoga.test/"),
    ],
)
def test_addresses_are_tidied(raw, expected):
    assert normalize_website_url(raw) == expected


@pytest.mark.parametrize(
    "raw, code",
    [
        ("", "invalid_url"),
        ("two words.test", "invalid_url"),
        ("x" * 400, "invalid_url"),
        ("javascript:alert(1)", "unsafe_url"),
        ("ftp://harboryoga.test/", "unsafe_url"),
        ("file:///etc/passwd", "unsafe_url"),
        ("https://user:pw@harboryoga.test/", "unsafe_url"),
        ("https://harboryoga.test:8443/", "unsafe_url"),
        ("http://127.0.0.1/", "blocked_network"),
        ("http://[::1]/", "unsafe_url"),  # an IPv6 literal has no public host name
        ("https://localhost/", "unsafe_url"),
        ("https://www.facebook.com/harboryoga", "not_official_site"),
        ("https://m.facebook.com/harboryoga", "not_official_site"),
        ("instagram.com/harboryoga", "not_official_site"),
        ("https://www.yelp.com/biz/harbor-yoga", "not_official_site"),
        ("https://www.google.com/maps/place/x", "not_official_site"),
        ("https://www.linkedin.com/company/harbor", "not_official_site"),
    ],
)
def test_unsafe_or_non_official_addresses_are_refused(raw, code):
    with pytest.raises(WebsiteError) as error:
        normalize_website_url(raw)
    assert error.value.code == code and error.value.message


def test_same_address_ignores_www_scheme_and_trailing_slash():
    assert websites.same_address("http://www.harboryoga.test/", "https://harboryoga.test")
    assert not websites.same_address("https://harboryoga.test/a", "https://harboryoga.test/b")
    assert not websites.same_address("https://harboryoga.test/", "https://other.test/")
    assert not websites.same_address(None, "https://harboryoga.test/")


# -- identity evidence ----------------------------------------------------------------------


def assess(html, name="Harbor Yoga Studio", **kwargs):
    kwargs.setdefault("location", None)
    kwargs.setdefault("lat", LAT)
    kwargs.setdefault("lon", LON)
    return identity.assess(html, page_url="https://harboryoga.test/", name=name, **kwargs)


def test_saved_places_come_only_from_the_saved_record():
    assert identity.saved_places("81 Higuera Street, San Luis Obispo, CA", None, None) == ("81 higuera", ["san luis obispo"])
    assert identity.saved_places("Grand, San Luis Obispo, 93407", None, None) == (None, ["san luis obispo"])
    assert identity.saved_places(None, LAT, LON) == (None, ["san luis obispo"])  # from the discovery area
    assert identity.saved_places(None, 10.0, 10.0) == (None, [])
    assert identity.saved_places(None, None, None) == (None, [])
    assert identity.area_city(LAT, LON) == "San Luis Obispo"


def test_name_and_city_alone_are_only_partially_corroborated():
    result = assess(PLACE_HOME)
    assert result.level == "partial" and result.partial and not result.verified
    assert result.name_match == "exact" and result.locality == ["city"]
    assert any("full saved name" in line for line in result.evidence)
    assert result.reasons == [] and result.page_title == "Harbor Yoga Studio"
    assert any("no street address" in line for line in result.missing)
    assert any("No independent source" in line for line in result.missing)


def test_the_distinctive_part_of_a_longer_saved_name_can_match():
    page = (
        "<html><head><title>The Garden | Pilates in Testville</title></head><body><h1>The Garden</h1>"
        "<p>Our studio and boutique are on Orchard Road in Testville.</p></body></html>"
    )
    result = assess(page, name="The Garden Pilates Studio & Boutique", location="12 Orchard Road, Testville, ZZ", lat=None, lon=None)
    assert result.level == "partial" and result.name_match == "partial" and result.locality == ["city"]


def test_a_street_address_counts_as_place_evidence():
    page = "<title>Maple Lane Pilates</title><p>Find us at 12 Orchard Road.</p>"
    result = assess(page, name="Maple Lane Pilates", location="12 Orchard Road, Faraway, ZZ", lat=None, lon=None)
    assert result.level == "verified" and result.verified and result.locality == ["street"]
    assert result.missing == []


def test_map_coordinates_near_the_saved_ones_count_as_place_evidence():
    near = json.dumps({"@type": "LocalBusiness", "name": "Maple Lane Pilates", "geo": {"latitude": "35.2790", "longitude": "-120.6655"}})
    far = json.dumps({"@type": "LocalBusiness", "name": "Maple Lane Pilates", "geo": {"latitude": "40.0", "longitude": "-100.0"}})
    page = '<title>Maple Lane Pilates</title><script type="application/ld+json">%s</script>'
    close = assess(page % near, name="Maple Lane Pilates")
    assert close.locality == ["map"] and close.level == "verified"
    result = assess(page % far, name="Maple Lane Pilates", location="1 Elm Street, Nowhere, ZZ", lat=35.27, lon=-120.66)
    assert not result.verified and result.locality == [] and result.level == "unverified"


def test_the_right_name_in_the_wrong_place_is_not_verified():
    page = "<title>Harbor Yoga Studio</title><p>Classes in Springfield, Illinois.</p>"
    result = assess(page, location="12 Orchard Road, Testville, ZZ", lat=None, lon=None)
    assert result.name_match == "exact" and result.level == "unverified"
    assert any("does not mention" in reason for reason in result.reasons)


def test_the_right_place_with_another_name_is_not_verified():
    page = "<title>Sunrise Pottery</title><p>Pottery classes in San Luis Obispo.</p>"
    result = assess(page)
    assert result.name_match == "none" and not result.verified
    assert "name was not found" in result.reasons[0]


def test_a_generic_word_shared_with_the_name_is_not_enough():
    page = "<title>Gym equipment reviews</title><p>Best gym gear in San Luis Obispo.</p>"
    assert assess(page, name="Big Gym").name_match == "none"


def test_a_business_with_no_saved_place_cannot_be_verified_by_name_alone():
    result = assess("<title>Harbor Yoga Studio</title><p>Hello.</p>", lat=None, lon=None)
    assert result.name_match == "exact" and not result.verified
    assert "none is stored" in result.reasons[0]


def test_malformed_pages_do_not_crash_the_check():
    for html in ("", "<<<>>>", '<script type="application/ld+json">{broken</script>', "\x00\x01"):
        assert not assess(html).verified


# -- confirming ------------------------------------------------------------------------------


def test_name_and_city_are_saved_as_partially_corroborated_with_provenance_after_one_read(conn, tmp_path):
    outcome, network = confirm(conn, tmp_path)
    assert outcome.status == "saved" and "partially corroborated" in outcome.message
    record = websites.load_confirmed("biz_aaaa", tmp_path / "websites")
    assert record["url"] == SITE + "/" and record["host"] == HOST
    assert record["source"] == "analyst_confirmed" and record["replaces"] is None and record["history"] == []
    assert record["identity"]["method"] == "partially_corroborated" and record["identity"]["level"] == "partial"
    assert record["identity"]["name_match"] == "exact" and record["identity"]["locality"] == ["city"]
    assert record["identity"]["evidence"] and record["identity"]["missing"] and record["confirmed_at"]
    assert network.paths() == ["/robots.txt", "/"]  # one robots.txt read and one page, nothing else


def test_an_unverified_website_is_not_saved_unless_the_analyst_attests(conn, tmp_path):
    network = FakeNetwork({f"{HOST}/": html_response("<title>Sunrise Pottery</title><p>Pottery in San Luis Obispo.</p>")})
    outcome, _ = confirm(conn, tmp_path, network=network)
    assert outcome.status == "needs_attestation" and outcome.identity.reasons
    assert websites.load_confirmed("biz_aaaa", tmp_path / "websites") is None
    outcome, _ = confirm(conn, tmp_path, network=network, attest=True)
    assert outcome.status == "saved"
    record = websites.load_confirmed("biz_aaaa", tmp_path / "websites")
    assert record["identity"]["method"] == "analyst_attested" and record["identity"]["reasons"]


def test_a_site_that_cannot_be_read_can_still_be_saved_on_attestation(conn, tmp_path):
    robots = FakeNetwork({f"{HOST}/robots.txt": html_response("User-agent: *\nDisallow: /\n", content_type="text/plain")})
    outcome, _ = confirm(conn, tmp_path, network=robots)
    assert outcome.status == "needs_attestation" and outcome.identity.checked is False
    assert "robots.txt" in outcome.identity.reasons[0]
    outcome, _ = confirm(conn, tmp_path, network=robots, attest=True)
    assert outcome.status == "saved" and outcome.record["identity"]["checked"] is False


def test_addresses_that_point_to_private_networks_can_never_be_saved(conn, tmp_path):
    network = FakeNetwork(addresses={HOST: ["10.0.0.9"]})
    for attest in (False, True):
        with pytest.raises(WebsiteError) as error:
            confirm(conn, tmp_path, network=network, attest=attest)
        assert error.value.code == "blocked_network"
    assert network.requests == [] and not (tmp_path / "websites").exists()


def test_a_redirect_to_another_site_cannot_be_saved(conn, tmp_path):
    from research_support import redirect_to

    network = FakeNetwork({f"{HOST}/": redirect_to("https://elsewhere.test/")})
    with pytest.raises(WebsiteError) as error:
        confirm(conn, tmp_path, network=network, attest=True)
    assert error.value.code == "off_site"


def test_an_existing_openstreetmap_website_is_never_replaced_silently(conn, tmp_path):
    osm = business(website_url="https://old-site.test/", website_source="openstreetmap", domain="old-site.test")
    outcome, network = confirm(conn, tmp_path, biz=osm)
    assert outcome.status == "needs_replace" and outcome.current == {"url": "https://old-site.test/", "source": "openstreetmap"}
    assert network.requests == [] and websites.load_confirmed("biz_aaaa", tmp_path / "websites") is None
    outcome, _ = confirm(conn, tmp_path, biz=osm, replace=True)
    assert outcome.status == "saved"
    record = websites.load_confirmed("biz_aaaa", tmp_path / "websites")
    assert record["replaces"] == {"url": "https://old-site.test/", "source": "openstreetmap"}
    assert osm.website_url == "https://old-site.test/"  # the OpenStreetMap observation is untouched


def test_confirming_the_openstreetmap_address_itself_needs_no_replacement(conn, tmp_path):
    osm = business(website_url=SITE + "/", website_source="openstreetmap", domain=HOST)
    outcome, _ = confirm(conn, tmp_path, biz=osm)
    assert outcome.status == "saved" and outcome.record["replaces"] is None


def test_replacing_a_confirmed_website_keeps_the_history(conn, tmp_path):
    first, _ = confirm(conn, tmp_path)
    assert first.status == "saved"
    other = FakeNetwork({"newsite.test/": html_response(PLACE_HOME), "newsite.test/robots.txt": html_response("", 404)})
    blocked, network = confirm(conn, tmp_path, url="https://newsite.test/", network=other)
    assert blocked.status == "needs_replace" and blocked.current["source"] == "analyst_confirmed" and network.requests == []
    saved, _ = confirm(conn, tmp_path, url="https://newsite.test/", network=other, replace=True)
    record = websites.load_confirmed("biz_aaaa", tmp_path / "websites")
    assert saved.status == "saved" and record["url"] == "https://newsite.test/"
    assert record["replaces"]["url"] == SITE + "/" and record["replaces"]["source"] == "analyst_confirmed"
    assert [item["url"] for item in record["history"]] == [SITE + "/"]


def test_a_website_used_by_another_saved_business_is_not_merged(conn, tmp_path):
    other = business(business_id="biz_cccc", name="Third Place")
    network = FakeNetwork({"othergym.test/": html_response(PLACE_HOME)})
    outcome, net = confirm(conn, tmp_path, url="https://othergym.test/", network=network)
    assert outcome.status == "domain_in_use" and outcome.owner == {"business_id": "biz_bbbb", "name": "Other Gym"}
    assert net.requests == []
    # ...and one that another business confirmed.
    confirm(conn, tmp_path, biz=other, attest=True)  # Third Place confirms harboryoga.test
    outcome, net = confirm(conn, tmp_path)  # Harbor Yoga Studio now tries the same site
    assert outcome.status == "domain_in_use" and outcome.owner["name"] == "Third Place"


def test_unsaved_businesses_cannot_have_a_website_confirmed(conn, tmp_path):
    with pytest.raises(WebsiteError):
        confirm(conn, tmp_path, biz=business(business_id=None))


def test_confirmed_websites_overlay_rows_without_touching_the_database(conn, tmp_path):
    confirm(conn, tmp_path)
    row = business()
    other = business(business_id="biz_cccc", name="Third Place")
    websites.apply_confirmed([row, other], tmp_path / "websites")
    assert (row.website_url, row.website_source, row.domain) == (SITE + "/", "analyst_confirmed", HOST)
    assert other.website_url is None and other.website_source is None
    assert conn.execute("SELECT primary_domain FROM businesses WHERE id='biz_aaaa'").fetchone()[0] is None
    assert websites.confirmed_ids(tmp_path / "websites") == ("biz_aaaa",)


def test_tampered_or_foreign_files_are_ignored_not_trusted(conn, tmp_path):
    confirm(conn, tmp_path)
    path = tmp_path / "websites" / "biz_aaaa.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    for change in ({"url": "http://127.0.0.1/admin"}, {"url": "javascript:alert(1)"}, {"source": "openstreetmap"},
                   {"business_id": "biz_other"}, {"schema": "something.else"}):
        path.write_text(json.dumps(dict(record, **change)), encoding="utf-8")
        with pytest.raises(store.ReportError):
            websites.load_confirmed("biz_aaaa", tmp_path / "websites")
        row = business()
        websites.apply_confirmed([row], tmp_path / "websites")
        assert row.website_url is None
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(store.ReportError):
        websites.load_confirmed("biz_aaaa", tmp_path / "websites")


def test_unsafe_ids_cannot_reach_the_filesystem(tmp_path):
    with pytest.raises(store.ReportError):
        websites.load_confirmed("../evil", tmp_path)


# -- the web flow ---------------------------------------------------------------------------

ELEMENTS = [
    {"type": "node", "id": 9200001, "lat": LAT, "lon": LON, "tags": {"amenity": "gym", "name": "Harbor Yoga Studio"}},
    {"type": "node", "id": 9200002, "lat": 35.281, "lon": -120.661,
     "tags": {"amenity": "gym", "name": "Listed Gym", "website": "https://listedgym.test/"}},
]


class Env:
    def __init__(self, tmp_path, routes=None, model=None):
        self.tmp_path = tmp_path
        self.network = FakeNetwork({f"{HOST}/": html_response(PLACE_HOME), **(routes or {})})
        self.model = model or FakeModel(model_json())
        ticks = itertools.count(0, 60)
        self.app = create_app(
            db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
            fetch=lambda category, area: ELEMENTS, clock=lambda: next(ticks),
            research_dir=str(tmp_path / "research"), websites_dir=str(tmp_path / "websites"),
            site_fetcher_factory=self.network.factory(), client_factory=lambda key: self.model,
            environ={"GROQ_API_KEY": "test-key-not-real"},
        )
        self.client = self.app.test_client()
        self.client.post("/discover", data={"category": "fitness", "area": "san-luis-obispo"})

    def id_of(self, name):
        connection = sqlite3.connect(self.tmp_path / "live.db")
        try:
            return connection.execute("SELECT id FROM businesses WHERE name = ?", (name,)).fetchone()[0]
        finally:
            connection.close()

    @property
    def yoga(self):
        return self.id_of("Harbor Yoga Studio")

    def get(self, path):
        response = self.client.get(path)
        return response.status_code, response.get_data(as_text=True)

    def submit(self, business_id=None, **data):
        response = self.client.post(f"/website/{business_id or self.yoga}", data=data, follow_redirects=True)
        return response.status_code, response.get_data(as_text=True)



# -- verification levels: regression tests ----------------------------------------------------

STREET_HOME = (
    "<html><head><title>Harbor Yoga Studio</title></head><body><h1>Harbor Yoga Studio</h1>"
    "<p>Visit us at 12 Orchard Road in San Luis Obispo.</p></body></html>"
)
STREET_BUSINESS = dict(location="12 Orchard Road, San Luis Obispo, CA")


def method_of(directory, business_id="biz_aaaa"):
    return websites.load_confirmed(business_id, directory)["identity"]["method"]


def test_partial_match_is_never_labelled_verified(conn, tmp_path):
    outcome, _ = confirm(conn, tmp_path)
    assert outcome.identity.level == "partial" and not outcome.identity.verified
    assert method_of(tmp_path / "websites") == "partially_corroborated"
    assert websites.METHODS["partially_corroborated"] == "Partially corroborated"
    assert "Verified" not in outcome.message.replace("verified", "")  # no "Verified" claim in the wording


def test_a_matching_street_address_gives_full_verification(conn, tmp_path):
    network = FakeNetwork({f"{HOST}/": html_response(STREET_HOME)})
    outcome, _ = confirm(conn, tmp_path, biz=business(**STREET_BUSINESS), network=network)
    assert outcome.identity.level == "verified" and "street" in outcome.identity.locality
    assert outcome.identity.missing == []
    assert method_of(tmp_path / "websites") == "verified_by_gambit"


def test_an_independent_source_listing_the_same_website_gives_full_verification(conn, tmp_path):
    listed = business(website_url=SITE + "/", website_source="openstreetmap", domain=HOST)
    outcome, _ = confirm(conn, tmp_path, biz=listed)
    assert outcome.identity.level == "verified" and outcome.identity.locality == ["city"]
    assert any("independent source" in line for line in outcome.identity.evidence)
    assert method_of(tmp_path / "websites") == "verified_by_gambit"


def test_an_independent_listing_does_not_rescue_a_page_with_the_wrong_name(conn, tmp_path):
    listed = business(website_url=SITE + "/", website_source="openstreetmap", domain=HOST)
    network = FakeNetwork({f"{HOST}/": html_response("<title>Sunrise Pottery</title><p>Pots in San Luis Obispo.</p>")})
    outcome, _ = confirm(conn, tmp_path, biz=listed, network=network)
    assert outcome.status == "needs_attestation" and outcome.identity.level == "unverified"


def test_a_listing_for_a_different_address_is_not_an_independent_source(conn, tmp_path):
    listed = business(website_url="https://old-site.test/", website_source="openstreetmap", domain="old-site.test")
    outcome, _ = confirm(conn, tmp_path, biz=listed, replace=True)
    assert outcome.identity.level == "partial"


def test_analyst_attestation_stays_distinct_from_both_automatic_levels(conn, tmp_path):
    pottery = FakeNetwork({f"{HOST}/": html_response("<title>Sunrise Pottery</title><p>Pots in San Luis Obispo.</p>")})
    blocked, _ = confirm(conn, tmp_path, network=pottery)
    assert blocked.status == "needs_attestation" and websites.confirmed_ids(tmp_path / "websites") == ()
    saved, _ = confirm(conn, tmp_path, network=pottery, attest=True)
    assert saved.status == "saved" and saved.identity.level == "unverified"
    assert method_of(tmp_path / "websites") == "analyst_attested"
    assert websites.METHODS["analyst_attested"] not in (websites.METHODS["verified_by_gambit"], websites.METHODS["partially_corroborated"])


def test_ticking_attestation_cannot_upgrade_a_partial_match(conn, tmp_path):
    outcome, _ = confirm(conn, tmp_path, attest=True)
    assert outcome.status == "saved" and method_of(tmp_path / "websites") == "partially_corroborated"


def test_strengthening_a_website_later_keeps_the_history(conn, tmp_path):
    confirm(conn, tmp_path)  # name + city only
    network = FakeNetwork({f"{HOST}/": html_response(STREET_HOME)})
    outcome, _ = confirm(conn, tmp_path, biz=business(**STREET_BUSINESS), network=network)
    record = websites.load_confirmed("biz_aaaa", tmp_path / "websites")
    assert outcome.status == "saved" and record["identity"]["method"] == "verified_by_gambit"
    assert [item["identity"]["method"] for item in record["history"]] == ["partially_corroborated"]
    assert record["replaces"] is None and record["source"] == "analyst_confirmed"


def test_unknown_verification_statuses_are_rejected_when_loading(conn, tmp_path):
    confirm(conn, tmp_path)
    path = tmp_path / "websites" / "biz_aaaa.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["identity"]["method"] = "totally_verified"
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(store.ReportError):
        websites.load_confirmed("biz_aaaa", tmp_path / "websites")


def test_rows_carry_the_verification_status_for_the_interface(conn, tmp_path):
    confirm(conn, tmp_path)
    row = business()
    websites.apply_confirmed([row], tmp_path / "websites")
    assert (row.website_source, row.website_verification) == ("analyst_confirmed", "partially_corroborated")


# -- the interface and AI research record the real status ------------------------------------




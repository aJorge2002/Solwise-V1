"""Outreach Pro (2026-11-26): the Google listings add on. Off without a key; a fake opener; no network."""

from __future__ import annotations

import io
import json

from gambit.outreach.buyers import RunInputs
from gambit.outreach.details import free_details
from gambit.outreach.places import FIELDS, URL, PlacesClient
from gambit.outreach.store import OutreachStore

REPLY = {"places": [{"displayName": {"text": "Altec Roofing"}, "nationalPhoneNumber": "(561) 747-1990",
                     "websiteUri": "https://altec.example/", "formattedAddress": "1200 Main St, West Palm Beach, FL 33401, USA",
                     "rating": 4.6, "userRatingCount": 212, "googleMapsUri": "https://maps.google.com/?cid=1"},
                    {"displayName": {"text": "No Link"}}]}


class Opener:
    def __init__(self):
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        return io.BytesIO(json.dumps(REPLY).encode())


def test_off_without_a_key(tmp_path):
    assert PlacesClient.from_env({}, OutreachStore(tmp_path / "o.db")) is None
    assert PlacesClient.from_env({"GAMBIT_GOOGLE_PLACES_KEY": "k", "GAMBIT_GOOGLE_PLACES_DAILY": "5"},
                                 OutreachStore(tmp_path / "o.db")).daily == 5


def test_find_makes_one_request_per_trade_and_place_with_the_field_mask(tmp_path):
    store, opener = OutreachStore(tmp_path / "o.db"), Opener()
    client = PlacesClient("secret", store, opener=opener, today=lambda: "2026-11-26")
    found = client.find(RunInputs("AI receptionist", (), ("33418",), "trades", (), "a call", 5), "alice")
    assert len(opener.requests) == 4 and opener.requests[0].full_url == URL
    headers = {k.lower(): v for k, v in opener.requests[0].header_items()}
    assert headers["x-goog-fieldmask"] == FIELDS and headers["x-goog-api-key"] == "secret"
    assert json.loads(opener.requests[0].data)["textQuery"] == "HVAC near 33418"
    altec = found[0]
    assert (altec.name, altec.rating, altec.reviews, altec.source) == ("Altec Roofing", "4.6", 212, "google")
    assert all(c.name != "No Link" for c in found)
    d = free_details([], altec)
    assert d.phones[0].value == "(561) 747-1990" and d.phones[0].how == "Google listing"


def test_daily_limit(tmp_path):
    store, opener = OutreachStore(tmp_path / "o.db"), Opener()
    client = PlacesClient("k", store, daily=2, opener=opener, today=lambda: "2026-11-26")
    client.find(RunInputs("AI receptionist", (), ("33418",), "trades", (), "a call", 5), "alice")
    assert len(opener.requests) == 2 and store.places_used("alice", "2026-11-26") == 2
    client.find(RunInputs("AI receptionist", (), ("33418",), "trades", (), "a call", 5), "alice")
    assert len(opener.requests) == 2


def test_find_mixes_the_trades_instead_of_one_trade_first(tmp_path):
    # 2026-11-28: the first ten businesses of a trades run were all HVAC, so plumbing, roofing and electrical were never reached
    class ByTrade(Opener):
        def __call__(self, request, timeout):
            self.requests.append(request)
            trade = json.loads(request.data)["textQuery"].split(" near ")[0]
            return io.BytesIO(json.dumps({"places": [{"displayName": {"text": f"{trade} {n}"},
                                                      "googleMapsUri": f"https://maps.google.com/?cid={trade}{n}"}
                                                     for n in range(3)]}).encode())
    client = PlacesClient("k", OutreachStore(tmp_path / "o.db"), opener=ByTrade(), today=lambda: "2026-11-26")
    found = client.find(RunInputs("Website creation", (), ("33410",), "trades", (), "a call", 10), "alice")
    assert [c.name for c in found[:4]] == ["HVAC 0", "plumbing 0", "roofing 0", "electrical 0"]
    assert len(found) == 12


def test_app_wide_daily_limit_across_owners(tmp_path):
    """2026-12-07 audit: the daily limit was per owner only, so many owners could each spend 30 Enterprise-priced
    requests a day (phone, website and rating in the field mask) with no ceiling for the whole server."""
    store, opener = OutreachStore(tmp_path / "o.db"), Opener()
    client = PlacesClient("k", store, daily=30, app_daily=3, opener=opener, today=lambda: "2026-11-26")
    inputs = RunInputs("AI receptionist", (), ("33418",), "trades", (), "a call", 5)
    client.find(inputs, "alice")          # 4 trade words: stops at the server's 3
    client.find(inputs, "bob")            # nothing left today for anyone
    assert len(opener.requests) == 3 and store.places_used_total("2026-11-26") == 3


def test_app_wide_limit_from_env(tmp_path):
    store = OutreachStore(tmp_path / "o.db")
    assert PlacesClient.from_env({"GAMBIT_GOOGLE_PLACES_KEY": "k"}, store).app_daily == 150
    assert PlacesClient.from_env({"GAMBIT_GOOGLE_PLACES_KEY": "k", "GAMBIT_GOOGLE_PLACES_APP_DAILY": "40"},
                                 store).app_daily == 40

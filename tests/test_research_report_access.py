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



# -- an existing report opens without any website access or AI ---------------------------------



# -- the browser and the first research run share one storage location -------------------------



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



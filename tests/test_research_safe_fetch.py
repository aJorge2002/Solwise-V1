"""Safe retrieval: URL and network policy, redirects, robots.txt, limits. No internet is used."""

from __future__ import annotations

import http.server
import threading

import pytest
from research_support import HOST, PUBLIC_IP, SITE, FakeNetwork, html_response, redirect_to

from gambit.research import safe_fetch
from gambit.research.safe_fetch import FetchBlocked, RawResponse, check_url, http_transport, is_public_ip


@pytest.mark.parametrize(
    "url",
    [
        "ftp://harboryoga.test/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://user:secret@harboryoga.test/",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://2130706433/",
        "http://localhost/",
        "http://intranet/",
        "https://harboryoga.test:8443/",
        "http://harboryoga.test:22/",
        "",
        "not a url",
    ],
)
def test_unsafe_urls_are_refused_before_any_network_use(url):
    network = FakeNetwork()
    with pytest.raises(FetchBlocked):
        network.fetcher(url).fetch_page(url)
    assert network.lookups == [] and network.requests == []


@pytest.mark.parametrize(
    "address, public",
    [
        (PUBLIC_IP, True),
        ("8.8.8.8", True),
        ("2606:4700:4700::1111", True),
        ("127.0.0.1", False),
        ("10.0.0.5", False),
        ("172.16.4.4", False),
        ("192.168.1.10", False),
        ("169.254.169.254", False),  # cloud metadata
        ("100.64.0.1", False),  # carrier-grade NAT
        ("0.0.0.0", False),
        ("::1", False),
        ("fe80::1", False),
        ("fc00::1", False),
        ("::ffff:127.0.0.1", False),  # IPv4 hidden inside IPv6
        ("64:ff9b::a00:1", False),  # NAT64 wrapping 10.0.0.1
        ("64:ff9b::7f00:1", False),  # NAT64 wrapping 127.0.0.1
        ("64:ff9b::5db8:d822", True),  # NAT64 wrapping a public address
        ("64:ff9b:1::5", False),  # local use NAT64
        ("2002:a00:1::1", False),  # 6to4 wrapping 10.0.0.1
        ("224.0.0.1", False),
        ("not-an-ip", False),
    ],
)
def test_only_public_addresses_pass(address, public):
    assert is_public_ip(address) is public


@pytest.mark.parametrize("addresses", [["10.0.0.5"], [PUBLIC_IP, "127.0.0.1"], ["::ffff:10.0.0.1"]])
def test_a_host_resolving_to_a_private_address_is_never_contacted(addresses):
    network = FakeNetwork(addresses={HOST: addresses})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/")
    assert error.value.code == "blocked_network"
    assert network.requests == []


def test_connection_is_pinned_to_the_checked_address():
    network = FakeNetwork()
    network.fetcher().fetch_page(SITE + "/")
    assert {request["ip"] for request in network.requests} == {PUBLIC_IP}
    assert network.requests[0]["headers"]["User-Agent"].startswith("GambitResearchBot/")
    assert network.requests[0]["headers"]["Accept-Encoding"] == "identity"
    assert network.requests[0]["headers"]["Host"] == HOST


def test_redirect_to_a_private_network_is_blocked_without_connecting():
    network = FakeNetwork(
        {f"{HOST}/": redirect_to("https://www.harboryoga.test/")},
        addresses={"www.harboryoga.test": ["192.168.0.20"]},
    )
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/")
    assert error.value.code == "blocked_network"
    assert all(request["ip"] != "192.168.0.20" for request in network.requests)


@pytest.mark.parametrize("target", ["http://127.0.0.1/admin", "http://169.254.169.254/latest/meta-data/", "file:///etc/hosts"])
def test_redirect_to_unsafe_destinations_is_blocked(target):
    network = FakeNetwork({f"{HOST}/": redirect_to(target, 302)})
    with pytest.raises(FetchBlocked):
        network.fetcher().fetch_page(SITE + "/")
    assert all(request["ip"] == PUBLIC_IP for request in network.requests)


def test_redirect_to_another_website_is_refused():
    network = FakeNetwork({f"{HOST}/": redirect_to("https://elsewhere.test/")})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/")
    assert error.value.code == "off_site"
    assert "elsewhere.test" not in network.lookups


def test_redirect_to_the_www_twin_is_followed_and_checked():
    network = FakeNetwork(
        {
            f"{HOST}/": redirect_to("https://www.harboryoga.test/"),
            "www.harboryoga.test/robots.txt": html_response("", 404),
            "www.harboryoga.test/": html_response("<p>Hello from the twin site, welcome.</p>"),
        }
    )
    page = network.fetcher().fetch_page(SITE + "/")
    assert page.url == "https://www.harboryoga.test/"
    assert "www.harboryoga.test" in network.lookups


def test_redirect_loops_stop():
    network = FakeNetwork({f"{HOST}/": redirect_to(SITE + "/"), f"{HOST}/a": redirect_to(SITE + "/a")})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/a")
    assert error.value.code == "too_many_redirects"
    assert len([r for r in network.requests if r["target"] == "/a"]) <= safe_fetch.MAX_REDIRECTS + 1


def test_robots_disallow_blocks_the_page_and_it_is_never_requested():
    network = FakeNetwork({f"{HOST}/robots.txt": html_response("User-agent: *\nDisallow: /services\n", content_type="text/plain")})
    fetcher = network.fetcher()
    fetcher.fetch_page(SITE + "/")
    with pytest.raises(FetchBlocked) as error:
        fetcher.fetch_page(SITE + "/services")
    assert error.value.code == "robots_disallowed"
    assert "/services" not in network.paths()


def test_robots_rule_for_our_own_name_is_obeyed():
    network = FakeNetwork({f"{HOST}/robots.txt": html_response("User-agent: GambitResearchBot\nDisallow: /\n", content_type="text/plain")})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/")
    assert error.value.code == "robots_disallowed"
    assert network.paths() == ["/robots.txt"]


def test_robots_is_applied_to_redirect_targets():
    network = FakeNetwork(
        {
            f"{HOST}/old": redirect_to(SITE + "/private/"),
            f"{HOST}/robots.txt": html_response("User-agent: *\nDisallow: /private\n", content_type="text/plain"),
        }
    )
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/old")
    assert error.value.code == "robots_disallowed"
    assert "/private/" not in network.paths()


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_unreadable_robots_stops_the_site_cleanly(status):
    network = FakeNetwork({f"{HOST}/robots.txt": html_response("", status)})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/")
    assert error.value.code == "robots_unavailable"
    assert network.paths() == ["/robots.txt"]


def test_robots_network_failure_stops_the_site_cleanly():
    network = FakeNetwork({f"{HOST}/robots.txt": safe_fetch.TransportError("boom")})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/")
    assert error.value.code == "robots_unavailable"


def test_missing_robots_means_allowed_and_is_read_only_once_per_host():
    network = FakeNetwork()
    fetcher = network.fetcher()
    fetcher.fetch_page(SITE + "/")
    fetcher.fetch_page(SITE + "/services")
    assert network.paths().count("/robots.txt") == 1


@pytest.mark.parametrize(
    "response, code",
    [
        (RawResponse(200, {"content-type": "application/pdf"}, b"%PDF"), "not_html"),
        (RawResponse(200, {"content-type": "image/png"}, b"\x89PNG"), "not_html"),
        (RawResponse(200, {}, b"<p>no type</p>"), "not_html"),
        (RawResponse(404, {"content-type": "text/html"}, b"gone"), "http_error"),
        (RawResponse(500, {"content-type": "text/html"}, b"oops"), "http_error"),
        (RawResponse(301, {}, b""), "http_error"),
    ],
)
def test_only_successful_html_pages_are_accepted(response, code):
    network = FakeNetwork({f"{HOST}/": response})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/")
    assert error.value.code == code


@pytest.mark.parametrize(
    "failure, code",
    [
        (safe_fetch.TransportTimeout(), "timeout"),
        (safe_fetch.TransportTooLarge(), "too_large"),
        (safe_fetch.TransportError("reset"), "network_error"),
    ],
)
def test_transport_failures_become_clear_errors(failure, code):
    network = FakeNetwork({f"{HOST}/": failure})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher().fetch_page(SITE + "/")
    assert error.value.code == code


def test_oversized_page_is_rejected():
    big = html_response("<p>" + "word " * 500 + "</p>")
    network = FakeNetwork({f"{HOST}/": big})
    with pytest.raises(FetchBlocked) as error:
        network.fetcher(max_page_bytes=1000).fetch_page(SITE + "/")
    assert error.value.code == "too_large"


def test_unreachable_first_address_falls_through_to_the_next():
    calls = []

    def transport(scheme, host, ip, port, target, headers, timeout, max_bytes, time_left):
        calls.append(ip)
        if ip == "2606:4700:4700::1111":
            raise safe_fetch.TransportConnectError("unreachable")
        return html_response("<p>Reached by the second address.</p>")

    fetcher = safe_fetch.SiteFetcher(
        SITE + "/", resolver=lambda h, p: ["2606:4700:4700::1111", PUBLIC_IP], transport=transport
    )
    page = fetcher.fetch_page(SITE + "/")
    assert "second address" in page.html
    assert calls[:2] == ["2606:4700:4700::1111", PUBLIC_IP]


def test_total_time_limit_stops_the_run():
    now = [0.0]
    network = FakeNetwork()
    fetcher = network.fetcher(clock=lambda: now[0], total_timeout=10)
    fetcher.fetch_page(SITE + "/")
    now[0] = 11.0
    with pytest.raises(FetchBlocked) as error:
        fetcher.fetch_page(SITE + "/services")
    assert error.value.code == "deadline"


def test_same_site_accepts_only_the_approved_host_and_its_twin():
    fetcher = FakeNetwork().fetcher()
    assert fetcher.same_site(f"https://{HOST}/x")
    assert fetcher.same_site(f"http://www.{HOST}/x")
    assert not fetcher.same_site("https://other.test/x")
    assert not fetcher.same_site(f"https://sub.{HOST}/x")
    assert not fetcher.same_site(f"https://user@{HOST}/x")
    assert not fetcher.same_site(f"{SITE}:8443/x")


def test_dns_failure_is_reported_cleanly():
    def failing(host, port):
        raise OSError("no such host")

    fetcher = safe_fetch.SiteFetcher(SITE + "/", resolver=failing, transport=FakeNetwork().transport)
    with pytest.raises(FetchBlocked) as error:
        fetcher.fetch_page(SITE + "/")
    assert error.value.code == "dns_failed"


# -- the real transport, against a local server (policy is enforced by SiteFetcher, not here) --


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output quiet
        pass

    def do_GET(self):
        if self.path == "/ok":
            body = b"<p>local fixture page</p>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/never")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/big":
            body = b"x" * 5000
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/gzip":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/slow":
            import time

            time.sleep(1.5)
            self.send_response(200)
            self.end_headers()
        elif self.path in ("/drip-body", "/drip-headers"):
            # a byte every 0.1 s: each single wait is short, so only the whole-request stop can end it
            import time

            try:
                if self.path == "/drip-body":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                else:
                    self.wfile.write(b"HTTP/1.1 200 OK\r\n")
                for _ in range(100):
                    self.wfile.write(b"x" if self.path == "/drip-body" else b"X-Slow: x\r\n")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                pass  # the client hung up, as it should


@pytest.fixture
def local_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _get(port, target, **kwargs):
    arguments = dict(
        scheme="http", host=HOST, ip="127.0.0.1", port=port, target=target,
        headers={"Host": HOST, "User-Agent": "test", "Connection": "close"},
        timeout=5.0, max_bytes=1000, time_left=30.0,
    )
    arguments.update(kwargs)
    return http_transport(**arguments)


def test_real_transport_reads_a_page_from_the_pinned_address(local_server):
    response = _get(local_server, "/ok")
    assert response.status == 200 and b"local fixture page" in response.body
    assert response.headers["content-type"] == "text/html"


def test_real_transport_never_follows_redirects(local_server):
    response = _get(local_server, "/redirect")
    assert response.status == 302 and response.headers["location"].endswith("/never")


def test_real_transport_enforces_the_size_limit(local_server):
    with pytest.raises(safe_fetch.TransportTooLarge):
        _get(local_server, "/big")


def test_real_transport_refuses_compressed_bodies(local_server):
    with pytest.raises(safe_fetch.TransportError):
        _get(local_server, "/gzip")


def test_real_transport_times_out(local_server):
    with pytest.raises(safe_fetch.TransportTimeout):
        _get(local_server, "/slow", timeout=0.3)


def test_real_transport_reports_a_closed_port_as_a_connect_error():
    import socket

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()  # nothing is listening here any more
    with pytest.raises(safe_fetch.TransportConnectError):
        _get(closed_port, "/ok", timeout=8.0)


def test_https_connects_to_the_checked_address_but_verifies_the_host_name(monkeypatch):
    import ssl

    seen = {}

    def fake_open(ip, port, timeout):
        seen["connected_to"] = (ip, port)
        return "raw-socket"

    class FakeContext:
        def wrap_socket(self, sock, server_hostname=None):
            seen["verified_name"] = server_hostname
            return "tls-socket"

    monkeypatch.setattr(safe_fetch, "_open_socket", fake_open)
    connection = safe_fetch._PinnedHTTPSConnection(HOST, 443, PUBLIC_IP, 5.0)
    assert connection._tls_context.verify_mode == ssl.CERT_REQUIRED and connection._tls_context.check_hostname
    connection._tls_context = FakeContext()
    connection.connect()
    assert seen == {"connected_to": (PUBLIC_IP, 443), "verified_name": HOST}
    assert connection.sock == "tls-socket"


# -- deployment (2026-12-19): no single slow step can hold a search past its time limit -----------------------------


@pytest.mark.parametrize("target", ["/drip-body", "/drip-headers"])
def test_real_transport_stops_a_dripping_server_at_its_time_limit(local_server, target):
    import time

    started = time.monotonic()
    with pytest.raises(safe_fetch.TransportTimeout):
        _get(local_server, target, timeout=5.0, time_left=0.8, max_bytes=100_000)
    assert time.monotonic() - started < 3.0          # not the 10 s the drip would take


def test_a_slow_address_lookup_is_given_up_within_the_time_left():
    import time

    def hanging(host, port):
        time.sleep(3)
        return [PUBLIC_IP]
    fetcher = safe_fetch.SiteFetcher(SITE + "/", resolver=hanging, transport=FakeNetwork().transport,
                                     request_timeout=0.3)
    started = time.monotonic()
    with pytest.raises(FetchBlocked) as caught:
        fetcher.fetch_page(SITE + "/")
    assert caught.value.code == "dns_failed" and "in time" in caught.value.message
    assert time.monotonic() - started < 2.0


def test_a_lookup_never_gets_more_than_the_run_has_left():
    seen = []

    def resolver(host, port):
        return [PUBLIC_IP]
    real = safe_fetch.resolve_within

    def spy(resolver_, host, port, seconds):
        seen.append(seconds)
        return real(resolver_, host, port, seconds)
    import unittest.mock
    with unittest.mock.patch.object(safe_fetch, "resolve_within", spy):
        fetcher = safe_fetch.SiteFetcher(SITE + "/", resolver=resolver, transport=FakeNetwork().transport,
                                         total_timeout=2.0)
        try:
            fetcher.fetch_page(SITE + "/")
        except FetchBlocked:
            pass
    assert seen and all(0 < s <= 2.0 for s in seen)

"""Careful retrieval of a few public pages from one business website.

This module is the only place in the research feature that touches the network for page
content. It is deliberately strict:

* only http and https, only ports 80 and 443, no credentials in the URL, no IP-address hosts
* every address a host name resolves to must be a public (globally routable) address, so
  localhost, private ranges, link-local and cloud-metadata addresses are refused
* the connection is made to the address that was checked ("pinned"), not to a second DNS
  lookup, so DNS cannot change its answer between the check and the request
* redirects are followed by hand, at most MAX_REDIRECTS of them, and every hop passes the same
  checks and must stay on the approved host (the site's own host plus its www/bare twin)
* robots.txt is read and obeyed for every page and every redirect hop
* HTML only, with a response size cap, per-request timeouts and a total time limit

Resolution and transport are injectable so tests can run without a network.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import SplitResult, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

ROBOTS_TOKEN = "GambitResearchBot"
USER_AGENT = f"{ROBOTS_TOKEN}/0.1 (local research tool; fetches a few pages when its user asks)"
MAX_REDIRECTS = 3
MAX_PAGE_BYTES = 1_000_000
MAX_ROBOTS_BYTES = 500_000
REQUEST_TIMEOUT = 10.0  # seconds, per network operation
TOTAL_TIMEOUT = 45.0  # seconds, for everything one research run fetches
ALLOWED_PORTS = (80, 443)
_REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_HTML_TYPES = ("text/html", "application/xhtml+xml")


class FetchBlocked(Exception):
    """A page was not retrieved. ``code`` is stable; ``message`` is safe to show to the user."""

    def __init__(self, code: str, message: str, *, target: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        # 2026-12-19: for "off_site", the public address the site redirected to (already checked by check_url, never
        # requested). Website discovery treats a listed site that forwards to another domain as a lead to check.
        self.target = target


class TransportError(Exception):
    """The connection or response failed."""


class TransportConnectError(TransportError):
    """No connection could be made to this address (another address may still work)."""


class TransportTimeout(TransportError):
    """The server did not answer in time."""


class TransportTooLarge(TransportError):
    """The response body is larger than the allowed size."""


@dataclass(frozen=True)
class RawResponse:
    status: int
    headers: dict[str, str]  # lower-case names
    body: bytes


@dataclass(frozen=True)
class FetchedPage:
    url: str  # the final address, after any permitted redirects
    html: str


Resolver = Callable[[str, int], list[str]]
Transport = Callable[..., RawResponse]


def system_resolver(host: str, port: int) -> list[str]:
    """Look the host up with the operating system's resolver."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]).split("%", 1)[0] for info in infos]


def resolve_within(resolver: Resolver, host: str, port: int, seconds: float) -> list[str]:
    """``resolver(host, port)``, given at most ``seconds`` (2026-12-19, deployment). The operating system's lookup has
    no time limit of its own (a slow DNS server can hold it for tens of seconds), so it runs in a helper thread; when
    time runs out the site is reported as not looked up and the search moves on. The helper finishes on its own."""
    answer: dict[str, object] = {}

    def run() -> None:
        try:
            answer["addresses"] = resolver(host, port)
        except BaseException as error:   # handed back to the caller below
            answer["error"] = error
    helper = threading.Thread(target=run, name="safe-fetch-dns", daemon=True)
    helper.start()
    helper.join(max(seconds, 0.0))
    if helper.is_alive():
        raise FetchBlocked("dns_failed", "The website's address could not be looked up in time.")
    if "error" in answer:
        raise answer["error"]  # type: ignore[misc]
    return answer["addresses"]  # type: ignore[return-value]


def is_public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if isinstance(address, ipaddress.IPv6Address):
        # 2026-11-24 review: NAT64 hides an IPv4 address in the last 32 bits of 64:ff9b::/96 (judged by that address);
        # the local use NAT64 range 64:ff9b:1::/48 is refused outright, and 6to4 (2002::/16) is judged by the
        # IPv4 address inside it.
        if address in _NAT64_LOCAL:
            return False
        if address in _NAT64:
            address = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        elif address.sixtofour is not None:
            address = address.sixtofour
    return address.is_global and not address.is_multicast


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")


def check_url(url: str) -> SplitResult:
    """Validate the shape of a URL before any network use. Raises FetchBlocked."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        raise FetchBlocked("unsafe_url", "That web address is not valid.") from None
    if parts.scheme not in ("http", "https"):
        raise FetchBlocked("unsafe_url", "Only http and https web addresses can be researched.")
    if parts.username is not None or parts.password is not None:
        raise FetchBlocked("unsafe_url", "Web addresses containing a login are not researched.")
    if not host or "." not in host:
        raise FetchBlocked("unsafe_url", "That web address does not have a public host name.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise FetchBlocked("blocked_network", "Web addresses that are bare IP numbers are not researched.")
    if port is not None and port not in ALLOWED_PORTS:
        raise FetchBlocked("unsafe_url", "Only the standard web ports (80 and 443) are used.")
    try:
        host.encode("idna")
    except UnicodeError:
        raise FetchBlocked("unsafe_url", "That host name is not valid.") from None
    return parts


def _host(parts: SplitResult) -> str:
    return (parts.hostname or "").rstrip(".").lower()


def _approved_hosts(start_host: str) -> frozenset[str]:
    """The site's host plus its www/bare twin (example.com <-> www.example.com)."""
    twin = start_host[4:] if start_host.startswith("www.") else "www." + start_host
    return frozenset({start_host, twin})


def _decode(body: bytes, content_type: str) -> str:
    charset = "utf-8"
    for piece in content_type.split(";")[1:]:
        name, _, value = piece.strip().partition("=")
        if name.lower() == "charset" and value.strip(" \"'"):
            charset = value.strip(" \"'")
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


_ROBOTS_REASONS = {
    "timeout": "the server did not answer in time",
    "network_error": "the connection failed",
    "too_large": "the file was larger than the size limit",
    "http_error": "the server sent an unusable answer",
    "too_many_redirects": "the server redirected too many times",
}


def _robots_unavailable(reason: str) -> FetchBlocked:
    """robots.txt could not be checked. The reason is shown so the cause can be told apart (a refusal,
    a server error and a timeout are different problems); the rule itself is unchanged: a site whose
    robots.txt cannot be checked is not read."""
    return FetchBlocked(
        "robots_unavailable",
        f"The website's robots.txt could not be read ({reason}), so the site was not researched. "
        "Solwise only reads a site when it can check what the site allows.",
    )


class SiteFetcher:
    """Fetches pages from one approved site. Create one per research run."""

    def __init__(
        self,
        start_url: str,
        *,
        resolver: Resolver | None = None,
        transport: Transport | None = None,
        clock: Callable[[], float] = time.monotonic,
        total_timeout: float = TOTAL_TIMEOUT,
        request_timeout: float = REQUEST_TIMEOUT,
        max_page_bytes: int = MAX_PAGE_BYTES,
    ):
        start = check_url(start_url)
        self.start = start
        self.hosts = _approved_hosts(_host(start))
        self._resolver = resolver or system_resolver
        self._transport = transport or http_transport
        self._clock = clock
        self._request_timeout = request_timeout
        self._max_page_bytes = max_page_bytes
        self._deadline = clock() + total_timeout
        self._robots: dict[tuple[str, str], RobotFileParser] = {}
        self.requests_made = 0

    # -- public ---------------------------------------------------------------------------

    def limit_total(self, seconds: float) -> None:
        """Tighten this fetcher's whole-run deadline (it can only get shorter)."""
        self._deadline = min(self._deadline, self._clock() + seconds)

    def same_site(self, url: str) -> bool:
        """True when the URL is acceptable and on an approved host (no network use)."""
        try:
            return _host(check_url(url)) in self.hosts
        except FetchBlocked:
            return False

    def fetch_page(self, url: str) -> FetchedPage:
        """Fetch one HTML page, obeying robots.txt. Raises FetchBlocked with a clear reason."""
        return self._html_page(url, self._max_page_bytes)[0]

    def outreach_start(self, url: str) -> tuple[FetchedPage, bool]:
        """Allow a large homepage only with a corresponding reduction in follow-up pages."""
        limit = self._max_page_bytes
        if limit == MAX_PAGE_BYTES:
            limit *= 2
        return self._html_page(url, limit)

    def _html_page(self, url: str, limit: int) -> tuple[FetchedPage, bool]:
        response, final_url = self._get(url, check_robots=True, max_bytes=limit)
        if response.status != 200:
            raise FetchBlocked(
                "http_error", f"The website answered with HTTP status {response.status} for this page."
            )
        content_type = response.headers.get("content-type", "")
        if content_type.split(";")[0].strip().lower() not in _HTML_TYPES:
            raise FetchBlocked("not_html", "This address is not an HTML web page.")
        return FetchedPage(url=final_url, html=_decode(response.body, content_type)), len(response.body) > MAX_PAGE_BYTES

    # -- internals ------------------------------------------------------------------------

    def _remaining(self) -> float:
        remaining = self._deadline - self._clock()
        if remaining <= 0:
            raise FetchBlocked("deadline", "Reading the website took longer than the time limit.")
        return remaining

    def _get(self, url: str, *, check_robots: bool, max_bytes: int | None = None) -> tuple[RawResponse, str]:
        current = url
        for _hop in range(MAX_REDIRECTS + 1):
            self._remaining()
            parts = check_url(current)
            if _host(parts) not in self.hosts:
                raise FetchBlocked(
                    "off_site", "The page is on a different website than the one being researched.",
                    target=current if current != url else "",
                )
            if check_robots:
                self._require_robots_allow(parts, current)
            response = self._request(parts, max_bytes or self._max_page_bytes)
            if response.status in _REDIRECT_STATUSES:
                location = response.headers.get("location", "").strip()
                if not location:
                    raise FetchBlocked("http_error", "The website sent a redirect without a destination.")
                current = urljoin(current, location)
                continue
            return response, current
        raise FetchBlocked("too_many_redirects", "The website redirected too many times.")

    def _request(self, parts: SplitResult, max_bytes: int) -> RawResponse:
        host = _host(parts)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        try:
            addresses = resolve_within(self._resolver, host, port, min(self._request_timeout, self._remaining()))
        except OSError:
            raise FetchBlocked("dns_failed", "The website's address could not be looked up.") from None
        if not addresses:
            raise FetchBlocked("dns_failed", "The website's address could not be looked up.")
        if not all(is_public_ip(address) for address in addresses):
            raise FetchBlocked(
                "blocked_network",
                "The website's address is not a public internet address, so it was not contacted.",
            )
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        headers = {
            "Host": host if parts.port in (None, 80, 443) else f"{host}:{parts.port}",
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,text/plain;q=0.5",
            "Accept-Encoding": "identity",
            "Connection": "close",
        }
        last_error: TransportError | None = None
        for address in addresses[:4]:
            timeout = min(self._request_timeout, self._remaining())
            self.requests_made += 1
            try:
                return self._transport(
                    parts.scheme, host, address, port, target, headers, timeout, max_bytes, self._deadline - self._clock()
                )
            except TransportConnectError as error:
                last_error = error
            except TransportTimeout:
                raise FetchBlocked("timeout", "The website did not answer in time.") from None
            except TransportTooLarge:
                raise FetchBlocked("too_large", "The page is larger than the size limit.") from None
            except TransportError:
                raise FetchBlocked("network_error", "The website could not be read.") from None
        raise FetchBlocked("network_error", "The website could not be reached.") from last_error

    def _require_robots_allow(self, parts: SplitResult, url: str) -> None:
        key = (parts.scheme, _host(parts))
        parser = self._robots.get(key)
        if parser is None:
            parser = self._load_robots(parts)
            self._robots[key] = parser
        if not parser.can_fetch(ROBOTS_TOKEN, url):
            raise FetchBlocked("robots_disallowed", "The website's robots.txt asks automated tools not to read this page.")

    def _load_robots(self, parts: SplitResult) -> RobotFileParser:
        robots_url = f"{parts.scheme}://{_host(parts)}/robots.txt"
        parser = RobotFileParser()
        try:
            response, _ = self._get(robots_url, check_robots=False, max_bytes=MAX_ROBOTS_BYTES)
        except FetchBlocked as error:
            if error.code in ("deadline", "blocked_network", "dns_failed", "off_site"):
                raise
            raise _robots_unavailable(_ROBOTS_REASONS.get(error.code, error.message.rstrip("."))) from None
        if response.status in (404, 410):
            parser.parse([])  # no robots.txt: nothing is disallowed
        elif response.status == 200:
            parser.parse(response.body.decode("utf-8", errors="replace").splitlines())
        else:
            raise _robots_unavailable(f"the server answered HTTP {response.status}")
        return parser


# -- the real network transport ---------------------------------------------------------------


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connects to a given, already-checked IP address instead of looking the host up again."""

    def __init__(self, host: str, port: int, ip: str, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self) -> None:
        self.sock = _open_socket(self._ip, self.port, self.timeout)


def _open_socket(ip: str, port: int, timeout: float) -> socket.socket:
    try:
        return socket.create_connection((ip, port), timeout)
    except TimeoutError:
        raise
    except OSError as error:
        raise TransportConnectError(str(error)) from None


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """As above, with TLS verified against the real host name (not the IP address)."""

    def __init__(self, host: str, port: int, ip: str, timeout: float):
        self._tls_context = ssl.create_default_context()
        super().__init__(host, port, timeout=timeout, context=self._tls_context)
        self._ip = ip

    def connect(self) -> None:
        raw = _open_socket(self._ip, self.port, self.timeout)
        try:
            self.sock = self._tls_context.wrap_socket(raw, server_hostname=self.host)
        except TimeoutError:
            raw.close()
            raise
        except OSError as error:  # includes TLS certificate failures
            raw.close()
            raise TransportConnectError(str(error)) from None


def http_transport(
    scheme: str,
    host: str,
    ip: str,
    port: int,
    target: str,
    headers: dict[str, str],
    timeout: float,
    max_bytes: int,
    time_left: float,
) -> RawResponse:
    """One GET request to ``ip`` (already checked by the caller). Never follows redirects."""
    connection_class = _PinnedHTTPSConnection if scheme == "https" else _PinnedHTTPConnection
    started = time.monotonic()
    connection = connection_class(host, port, ip, timeout)
    # 2026-12-19 (deployment): a hard stop at ``time_left``. The socket timeout bounds each single wait, but a server
    # that sends a byte every few seconds (in the headers or the body) would never trip it, so a timer shuts the
    # socket when the time is up; whatever the read was doing then ends as a timeout, never as a short page.
    expired = threading.Event()
    opened: dict[str, socket.socket] = {}   # http.client lets go of the socket once a closing answer starts

    def stop() -> None:
        expired.set()
        sock = opened.get("sock") or getattr(connection, "sock", None)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
    watchdog = threading.Timer(max(time_left, 0.0), stop)
    watchdog.daemon = True
    watchdog.start()
    try:
        response = _exchange(connection, target, headers, started, max_bytes, time_left, opened)
    except TransportTimeout:
        raise
    except TransportError:
        if expired.is_set():
            raise TransportTimeout() from None
        raise
    finally:
        watchdog.cancel()
        connection.close()
    if expired.is_set():
        raise TransportTimeout()
    return response


def _exchange(connection: http.client.HTTPConnection, target: str, headers: dict[str, str], started: float,
              max_bytes: int, time_left: float, opened: dict[str, socket.socket]) -> RawResponse:
    """The request and the capped read of its answer (``http_transport`` closes the connection)."""
    try:
        connection.request("GET", target, headers=headers)
        if connection.sock is not None:
            opened["sock"] = connection.sock
        response = connection.getresponse()
    except TransportError:
        raise
    except TimeoutError:
        raise TransportTimeout() from None
    except (OSError, http.client.HTTPException) as error:
        raise TransportError(str(error)) from None
    response_headers = {name.lower(): value for name, value in response.getheaders()}
    if response_headers.get("content-encoding", "identity").lower() not in ("", "identity"):
        raise TransportError("unsupported content encoding")
    declared = response_headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise TransportTooLarge()
    chunks: list[bytes] = []
    size = 0
    try:
        while True:
            if time.monotonic() - started > time_left:
                raise TransportTimeout()
            chunk = response.read(16384)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise TransportTooLarge()
            chunks.append(chunk)
    except TimeoutError:
        raise TransportTimeout() from None
    except (OSError, http.client.HTTPException) as error:
        raise TransportError(str(error)) from None
    return RawResponse(response.status, response_headers, b"".join(chunks))

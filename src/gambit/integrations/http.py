"""One small HTTP client for the calendar providers (2026-10-20). Only the hosts listed here, only https, a hard timeout and a
size limit on every reply, no redirects followed, no retries. The opener is injected so tests never touch the network. Error
messages are Solwise's own words: a provider's reply text is never shown or logged (it could echo a token)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

ALLOWED_HOSTS = frozenset({"oauth2.googleapis.com", "www.googleapis.com", "accounts.google.com", "auth.calendly.com",
                           "api.calendly.com", "gmail.googleapis.com"})   # gmail: the outreach tab (2026-11-21)
TIMEOUT = 15
MAX_BYTES = 2 * 1024 * 1024
USER_AGENT = "Solwise/1.0 (calendar connection)"
Opener = Callable[..., Any]


class ProviderError(Exception):
    """A call failed. ``code``: auth (sign in again), denied, not_found, rate, timeout, network, malformed, failed."""

    def __init__(self, code: str, status: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def default_opener() -> Opener:
    return urllib.request.build_opener(_NoRedirect).open


def call(opener: Opener, method: str, url: str, *, token: str | None = None, form: Mapping[str, str] | None = None,
         body: Mapping[str, Any] | None = None, query: Mapping[str, str] | None = None) -> Any:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS or parts.port not in (None, 443):
        raise ProviderError("failed")
    if query:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with opener(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        status = error.code
        raise ProviderError({400: "denied", 401: "auth", 403: "denied", 404: "not_found", 410: "not_found",
                             429: "rate"}.get(status, "failed"), status) from None
    except TimeoutError:
        raise ProviderError("timeout") from None
    except (urllib.error.URLError, OSError):
        raise ProviderError("network") from None
    if len(raw) > MAX_BYTES:
        raise ProviderError("malformed")
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        raise ProviderError("malformed") from None


MESSAGES = {
    "auth": "{name} asked you to sign in again. Reconnect it from Connected calendars.",
    "denied": "{name} refused that request. Nothing was changed.",
    "not_found": "{name} no longer has that item. Nothing was changed.",
    "rate": "{name} is busy right now. Try again in a minute; nothing was changed.",
    "timeout": "{name} did not answer in time. Try again; nothing was changed.",
    "network": "Solwise could not reach {name}. Try again; nothing was changed.",
    "malformed": "{name} sent a reply Solwise could not read. Nothing was changed.",
    "failed": "That did not work with {name}. Nothing was changed.",
}

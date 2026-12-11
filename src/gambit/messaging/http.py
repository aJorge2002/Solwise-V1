"""The one HTTPS helper for Twilio and Amazon (project 2). Only the listed hosts, https only, no redirects, a timeout and a
size cap on every reply, no retries (the outbox retries). Errors use Solwise's own words: a provider's reply text is never
shown or logged, since it can echo a token or a customer's details. The opener is injected so tests never touch the
network."""

from __future__ import annotations

import http.client
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from gambit.integrations.http import ProviderError

ALLOWED_HOSTS = frozenset({
    "api.twilio.com", "messaging.twilio.com", "trusthub.twilio.com", "numbers.twilio.com", "numbers-upload.twilio.com",
    "email.us-west-2.amazonaws.com", "sns.us-west-2.amazonaws.com", "s3.us-west-2.amazonaws.com",
    "ntfy.sh",   # 2026-12-11: hand-over pushes to the owner's phone
})
_BUCKET_HOST = re.compile(r"^[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]\.s3\.us-west-2\.amazonaws\.com$")
TIMEOUT = 15
MAX_BYTES = 2 * 1024 * 1024
MAX_OBJECT_BYTES = 25 * 1024 * 1024
USER_AGENT = "Solwise/1.0 (messaging)"
Opener = Callable[..., Any]
_CODES = {401: "auth", 403: "denied", 404: "not_found", 429: "rate"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def default_opener() -> Opener:
    return urllib.request.build_opener(_NoRedirect).open


def host_allowed(host: str) -> bool:
    return host in ALLOWED_HOSTS or bool(_BUCKET_HOST.match(host))


def request(opener: Opener, method: str, url: str, *, headers: Mapping[str, str] | None = None,
            form: Mapping[str, Any] | None = None, body: bytes | None = None, timeout: int = TIMEOUT,
            limit: int = MAX_BYTES, follow_to: re.Pattern[str] | None = None,
            _redirected: bool = False) -> tuple[int, dict[str, str], bytes]:
    """(status, headers, body). Raises ProviderError for refusals, timeouts and non-2xx replies. ``follow_to``: a
    redirect to a matching https host is followed once, without the request's headers (Twilio media and recordings)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not (host_allowed(parts.hostname or "") or _redirected):
        raise ProviderError("denied")
    data = body
    sent = {"User-Agent": USER_AGENT, **(headers or {})}
    if form is not None:
        pairs: list[tuple[str, str]] = []
        for key, value in form.items():
            for item in (value if isinstance(value, (list, tuple)) else [value]):
                if item is not None:
                    pairs.append((key, str(item)))
        data = urllib.parse.urlencode(pairs).encode("ascii")
        sent.setdefault("Content-Type", "application/x-www-form-urlencoded")
    req = urllib.request.Request(url, data=data, headers=sent, method=method)
    try:
        with opener(req, timeout=timeout) as reply:
            payload = reply.read(limit + 1)
            if len(payload) > limit:
                raise ProviderError("malformed")
            return reply.status, {k.lower(): v for k, v in reply.headers.items()}, payload
    except urllib.error.HTTPError as error:
        location = str((error.headers or {}).get("Location", "")) if 300 <= error.code < 400 else ""
        target = urllib.parse.urlsplit(location) if location else None
        if follow_to is not None and target is not None and target.scheme == "https" and \
                follow_to.match(target.hostname or ""):
            # one hop to the provider's storage, with no credentials (the stored file is reached by its signed link)
            return request(opener, "GET", location, timeout=timeout, limit=limit, _redirected=True)
        raise ProviderError(_CODES.get(error.code, "failed"), error.code) from None
    except TimeoutError:
        raise ProviderError("timeout") from None
    except urllib.error.URLError:   # raised while connecting or sending: the request never completed
        raise ProviderError("network") from None
    except (OSError, http.client.HTTPException):   # dropped while reading the reply: it may have landed
        raise ProviderError("timeout") from None

"""Phone pushes through ntfy.sh (2026-12-11, owner: a free alert on the phone today). The agency owner installs the
ntfy app and subscribes to a private topic; a POST to ``https://ntfy.sh/<topic>`` shows up as a notification. The
topic is the only secret: anyone who knows it can read the pushes, so it is long and random and a push carries no
customer details beyond a first name and the business."""

from __future__ import annotations

import json
from typing import Any

from gambit.messaging import http

HOST = "https://ntfy.sh/"


class PushApi:
    def __init__(self, opener: Any) -> None:
        self._open = opener

    def send_push(self, *, topic: str, title: str, body: str, link: str = "") -> dict[str, Any]:
        headers = {"Title": _ascii(title), "Priority": "high", "Tags": "bell"}
        if link:
            headers["Click"] = _ascii(link)
        _status, _headers, reply = http.request(self._open, "POST", HOST + topic, headers=headers,
                                                body=body.encode("utf-8"))

        try:
            return json.loads(reply or b"{}")
        except ValueError:
            return {}


def _ascii(text: str) -> str:
    """HTTP headers carry Latin-1 only; a name in another script keeps its readable part."""
    return text.encode("ascii", "replace").decode("ascii").replace("?", "")[:200].strip() or "Solwise"

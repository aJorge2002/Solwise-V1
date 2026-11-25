"""Email the owner when Solwise shows someone an error page (2026-11-23).

At most one email an hour; the next one says how many error pages there were since. The email names the page (the
Flask endpoint) and the kind of error (the exception's class) only: never the address with its query, the error's
message, the visitor or their data, which stay in the server log. Sending runs off the request thread and a failing
send is logged, never raised, so an alert can never break a page."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

log = logging.getLogger(__name__)
EVERY = 60 * 60


def _in_background(job: Callable[[], None]) -> None:
    threading.Thread(target=job, name="error-alert", daemon=True).start()


class ErrorAlerts:
    def __init__(self, send: Callable[[list[str]], None], *, every: float = EVERY,
                 clock: Callable[[], float] = time.monotonic,
                 run: Callable[[Callable[[], None]], None] = _in_background) -> None:
        self.send, self.every, self.clock, self.run = send, every, clock, run
        self._lock = threading.Lock()
        self._sent_at: float | None = None
        self._count = 0

    def record(self, where: str, kind: str) -> None:
        with self._lock:
            self._count += 1
            now = self.clock()
            if self._sent_at is not None and now - self._sent_at < self.every:
                return
            count, self._count, self._sent_at = self._count, 0, now
        times = "once" if count == 1 else f"{count} times"
        at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        reasons = [f"Solwise showed an error page {times} since the last alert. The latest: {kind} on the page "
                   f"\"{where}\" at {at}. The details are in the server log (sudo docker compose logs --tail 200 app)."]
        send = self.send

        def job() -> None:
            try:
                send(reasons)
            except Exception as error:   # noqa: BLE001 - an alert must never break anything
                log.warning("The error page alert could not be sent (%s)", type(error).__name__)
        self.run(job)

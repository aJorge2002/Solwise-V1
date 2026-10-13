"""Upload rate limit per account (launch gate D5): 20 files an hour and 60 a day, P&L and sales counted together,
refused files included. Kept in memory: a restart clears the counts, which owners cannot trigger. One process only,
like sessions' memory fallback and held uploads."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable

HOUR = 60 * 60
DAY = 24 * HOUR


class UploadRateLimit:
    def __init__(self, clock: Callable[[], float] = time.monotonic, per_hour: int = 20, per_day: int = 60) -> None:
        self.clock, self.per_hour, self.per_day = clock, per_hour, per_day
        self._lock = threading.Lock()
        self._seen: dict[str, deque[float]] = {}

    def _trim(self, owner_id: str, now: float) -> deque[float]:
        times = self._seen.setdefault(owner_id, deque())
        while times and now - times[0] >= DAY:
            times.popleft()
        return times

    def check(self, owner_id: str) -> tuple[str, int] | None:
        """None when an upload is allowed now; otherwise ("hour" or "day", seconds until one is)."""
        with self._lock:
            now = self.clock()
            times = self._trim(owner_id, now)
            if len(times) >= self.per_day:
                return "day", max(1, math.ceil(times[-self.per_day] + DAY - now))
            recent = [t for t in times if now - t < HOUR]
            if len(recent) >= self.per_hour:
                return "hour", max(1, math.ceil(recent[-self.per_hour] + HOUR - now))
            return None

    def record(self, owner_id: str) -> None:
        with self._lock:
            now = self.clock()
            times = self._trim(owner_id, now)
            times.append(now)
            while len(times) > self.per_day:
                times.popleft()

    def forget(self, owner_id: str) -> None:
        with self._lock:
            self._seen.pop(owner_id, None)


def limit_message(kind: str, seconds: int, limits: UploadRateLimit) -> str:
    if kind == "day":
        hours = max(1, math.ceil(seconds / HOUR))
        return (f"You have uploaded {limits.per_day} files today, the most Solwise takes for now. You can upload again in "
                f"about {hours} hour{'s' if hours != 1 else ''}. Nothing was saved.")
    minutes = max(1, math.ceil(seconds / 60))
    return (f"You have uploaded {limits.per_hour} files in the last hour, the most Solwise takes for now. You can upload "
            f"again in about {minutes} minute{'s' if minutes != 1 else ''}. Nothing was saved.")

"""Report chat limit per account (D4, design D5): 20 questions an hour and 60 a day, counted when a provider request is
reserved, plus one question at a time. Kept in memory like the upload limit (``upload_limits.py``): a restart clears
the counts, which owners cannot trigger. One process only."""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable

HOUR = 60 * 60
DAY = 24 * HOUR


class ChatRateLimit:
    def __init__(self, clock: Callable[[], float] = time.monotonic, per_hour: int = 20, per_day: int = 60) -> None:
        self.clock, self.per_hour, self.per_day = clock, per_hour, per_day
        self._lock = threading.Lock()
        self._seen: dict[str, deque[float]] = {}
        self._busy: set[str] = set()

    def _trim(self, owner_id: str, now: float) -> deque[float]:
        times = self._seen.setdefault(owner_id, deque())
        while times and now - times[0] >= DAY:
            times.popleft()
        return times

    def check(self, owner_id: str) -> tuple[str, int] | None:
        """None when a question is allowed now; otherwise ("hour" or "day", seconds until one is)."""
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

    def try_begin(self, owner_id: str) -> bool:
        """Start this account's question; False while another one is still being answered."""
        with self._lock:
            if owner_id in self._busy:
                return False
            self._busy.add(owner_id)
            return True

    def end(self, owner_id: str) -> None:
        with self._lock:
            self._busy.discard(owner_id)

    def forget(self, owner_id: str) -> None:
        with self._lock:
            self._seen.pop(owner_id, None)
            self._busy.discard(owner_id)


def limit_message(kind: str, seconds: int, limits: ChatRateLimit) -> str:
    if kind == "day":
        hours = max(1, math.ceil(seconds / HOUR))
        return (f"You have asked {limits.per_day} questions today, the most Solwise takes for now. You can ask again in "
                f"about {hours} hour{'s' if hours != 1 else ''}. Nothing was charged.")
    minutes = max(1, math.ceil(seconds / 60))
    return (f"You have asked {limits.per_hour} questions in the last hour, the most Solwise takes for now. You can ask "
            f"again in about {minutes} minute{'s' if minutes != 1 else ''}. Nothing was charged.")

"""The one background worker (a daemon thread in the web process). Only the lease holder works; a holder silent for
60 seconds can be replaced. Each tick: recover stuck sends, send what is due, retry failed webhook events, back-fill from
the providers every 15 minutes, run due status polls, beat the heartbeat, raise alerts."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import closing
from datetime import timedelta
from typing import Any

from gambit.crm.store import CrmStore
from gambit.messaging import alerts, outbox
from gambit.messaging.rules import utc_naive

log = logging.getLogger(__name__)
LEASE_SECONDS = 60
PERIODIC: list[Callable[[Any], None]] = []   # back-fill and status polls register here (tasks 6 to 8)
TICK: list[Callable[[Any], None]] = []       # run every tick (project 5: automations)


class Worker:
    def __init__(self, store: CrmStore, msg: Any, *, holder: str | None = None, interval: float = 5.0,
                 backfill_every: float = 900.0, retry_event: Callable[[dict[str, Any]], None] | None = None,
                 notify: Callable[[list[str]], None] | None = None, events: Any = None,
                 notify_agency: Callable[[int, list[str]], None] | None = None, watch_every: float = 60.0) -> None:
        self.store, self.msg = store, msg
        self.holder = holder or uuid.uuid4().hex
        self.interval, self.backfill_every = interval, backfill_every
        self.retry_event, self.notify, self.events = retry_event, notify, events
        self.notify_agency, self.watch_every = notify_agency, watch_every
        self._watch_thread: threading.Thread | None = None
        self._last_periodic = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _lease(self) -> bool:
        now = self.msg.now()
        with closing(self.store.connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT holder, heartbeat_at FROM worker_lease WHERE id = 1").fetchone()
            if row is None:
                conn.execute("INSERT INTO worker_lease (id, holder, heartbeat_at) VALUES (1, ?, ?)", (self.holder, now))
            elif row["holder"] != self.holder and row["heartbeat_at"] and \
                    utc_naive(now) - utc_naive(row["heartbeat_at"]) < timedelta(seconds=LEASE_SECONDS):
                conn.execute("COMMIT")
                return False
            else:
                conn.execute("UPDATE worker_lease SET holder = ?, heartbeat_at = ? WHERE id = 1", (self.holder, now))
            conn.execute("COMMIT")
        return True

    def tick(self) -> None:
        if not self._lease():
            return
        now = self.msg.now()
        outbox.recover_stuck(self.msg, now)
        with self.msg.crm.transaction() as conn:
            due = outbox.claim_due(conn, now)
        for row in due:
            if row is not due[0]:
                self._lease()   # a slow provider must not make the worker look stalled (rows stay ours: 'sending')
            try:
                outbox.send_one(self.msg, row)
            except Exception:   # noqa: BLE001 - one bad row must not stop the queue
                log.exception("Outbox row %s could not be processed", row["id"])
        for i, job in enumerate(TICK):   # every tick: automations' due steps (project 5)
            # 2026-12-07 audit: beat between jobs too; AI replies and agents can spend minutes on Claude calls
            if i and not self._lease():
                return
            try:
                job(self.msg)
            except Exception:   # noqa: BLE001
                log.exception("Messaging tick job failed")
        if self.events is not None and self.retry_event is not None:
            for event in self.events.due_retries():
                try:
                    self.retry_event(event)
                    self.events.mark(event["id"], "done")
                except Exception as error:   # noqa: BLE001
                    self.events.mark(event["id"], "failed", type(error).__name__)
        if time.monotonic() - self._last_periodic >= self.backfill_every:
            self._last_periodic = time.monotonic()
            if self.events is not None:
                self.events.purge()   # webhook events (and the texts in them) are kept 30 days at most
            for job in PERIODIC:
                if not self._lease():   # beat between jobs, so a long back-fill never looks like a stalled worker
                    return
                try:
                    job(self.msg)
                except Exception:   # noqa: BLE001
                    log.exception("Messaging periodic job failed")
        self._lease()   # heartbeat
        if self.notify_agency is not None:   # each agency hears only about its own sends and webhooks
            alerts.run_agencies(self.store, now=self.msg.now(), notify_agency=self.notify_agency)
        elif self.notify is not None:
            alerts.run(self.store, now=self.msg.now(), notify=self.notify, check_heartbeat=False)

    def watch(self) -> None:
        """The watchdog's check (its own thread, so a stalled or dead worker loop cannot silence it): when the
        heartbeat is over 2 minutes old, every agency with messaging hears once an hour. A live worker beats every
        tick, so it never alerts about itself."""
        now = self.msg.now()
        if self.notify_agency is not None:
            alerts.run_agencies(self.store, now=now, notify_agency=self.notify_agency, check_heartbeat=True,
                                only_heartbeat=True)
        elif self.notify is not None:
            alerts.run(self.store, now=now, notify=self.notify, check_heartbeat=True, only_heartbeat=True)

    def start(self) -> None:
        if self._thread is not None:
            return

        def loop() -> None:
            while not self._stop.wait(self.interval):
                try:
                    self.tick()
                except Exception:   # noqa: BLE001 - the worker never dies quietly; the heartbeat alert covers a stall
                    log.exception("Messaging worker tick failed")
        self._thread = threading.Thread(target=loop, name="messaging-worker", daemon=True)
        self._thread.start()

        def watchdog() -> None:   # first check after one wait, so a fresh start has beaten by then
            while not self._stop.wait(self.watch_every):
                try:
                    self.watch()
                except Exception as error:   # noqa: BLE001
                    log.warning("Messaging watchdog check failed (%s)", type(error).__name__)
        self._watch_thread = threading.Thread(target=watchdog, name="messaging-watchdog", daemon=True)
        self._watch_thread.start()

    def stop(self) -> None:
        self._stop.set()

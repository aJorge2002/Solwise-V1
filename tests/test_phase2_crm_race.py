"""Phase 2 CRM: the first open of crm.db by many threads at once never fails (was flaky)."""

from __future__ import annotations

import threading

import pytest
from agency_support import Clock

from gambit.crm.store import CrmStore


@pytest.mark.parametrize("attempt", range(40))
def test_phase2_store_first_run_race_many(tmp_path, attempt):
    errors = []
    start = threading.Barrier(8)

    def open_it():
        try:
            start.wait()
            CrmStore(tmp_path / "race.db", clock=Clock())
        except Exception as e:   # noqa: BLE001
            errors.append(repr(e))
    threads = [threading.Thread(target=open_it) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

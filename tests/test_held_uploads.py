"""M5.2: the in-memory store that holds an uploaded file for up to 15 minutes while its owner checks it.

Pure unit tests: an injected clock, no Flask, no disk."""

from __future__ import annotations

import os
import re

import pytest

from gambit.web.held_uploads import HOLD_SECONDS, MAX_HELD, HeldUploads, HeldUploadsFull


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(clock):
    return HeldUploads(clock)


def hold(store, owner="alice", data=b"a,b\n1,2\n", **extra):
    values = {"business_id": None, "business_label": "Harbor Cafe", "filename": "pl.csv", "data": data}
    values.update(extra)
    return store.hold(owner_id=owner, **values)


def test_a_held_file_can_be_read_back_by_its_owner(store):
    held = hold(store)
    assert re.fullmatch(r"[A-Za-z0-9_-]{16,32}", held.upload_id)
    found = store.get("alice", held.upload_id)
    assert found is not None and found.data == b"a,b\n1,2\n" and found.filename == "pl.csv"
    assert len(found.sha256) == 64 and found.unit_scale is None and dict(found.answers) == {}


def test_another_owner_never_sees_it(store):
    held = hold(store)
    assert store.get("bob", held.upload_id) is None
    assert store.update("bob", held.upload_id, unit_scale=1, answers={}, category_changes={}) is None
    assert store.discard("bob", held.upload_id) is False
    assert store.get("alice", held.upload_id) is not None


def test_it_expires_exactly_fifteen_minutes_after_upload(store, clock):
    held = hold(store)
    clock.now += HOLD_SECONDS - 1
    assert store.get("alice", held.upload_id) is not None
    clock.now += 1
    assert store.get("alice", held.upload_id) is None
    assert len(store) == 0


def test_updates_do_not_extend_the_fifteen_minutes(store, clock):
    held = hold(store)
    clock.now += HOLD_SECONDS - 10
    store.update("alice", held.upload_id, unit_scale=1000, answers={"q": "yes"}, category_changes={})
    clock.now += 10
    assert store.get("alice", held.upload_id) is None


def test_an_update_stores_units_answers_and_category_changes(store):
    held = hold(store)
    updated = store.update("alice", held.upload_id, unit_scale=1000, answers={"category:Misc": "opex"},
                           category_changes={"Sales": "revenue"})
    assert updated.unit_scale == 1000 and dict(updated.answers) == {"category:Misc": "opex"}
    assert dict(updated.category_changes) == {"Sales": "revenue"}
    assert store.get("alice", held.upload_id).unit_scale == 1000


def test_records_cannot_be_changed_from_outside(store):
    held = hold(store)
    with pytest.raises((AttributeError, TypeError)):
        held.unit_scale = 1  # type: ignore[misc]
    with pytest.raises(TypeError):
        held.answers["x"] = "y"  # type: ignore[index]


def test_a_new_upload_replaces_the_owners_older_one(store):
    first = hold(store)
    second = hold(store, data=b"x,y\n3,4\n")
    assert store.get("alice", first.upload_id) is None
    assert store.get("alice", second.upload_id).data == b"x,y\n3,4\n"
    assert len(store) == 1


def test_discard_deletes_it(store):
    held = hold(store)
    assert store.discard("alice", held.upload_id) is True
    assert store.get("alice", held.upload_id) is None
    assert store.discard("alice", held.upload_id) is False


def test_the_store_refuses_a_twenty_first_owner_but_lets_an_owner_replace_their_own(store):
    for n in range(MAX_HELD):
        hold(store, owner=f"owner{n}")
    with pytest.raises(HeldUploadsFull):
        hold(store, owner="late")
    replaced = hold(store, owner="owner0", data=b"new\n")  # replacement happens before the cap check
    assert store.get("owner0", replaced.upload_id).data == b"new\n"


def test_expired_records_free_their_place(store, clock):
    for n in range(MAX_HELD):
        hold(store, owner=f"owner{n}")
    clock.now += HOLD_SECONDS
    assert hold(store, owner="late") is not None


def test_labels_and_file_names_are_trimmed_for_display(store):
    held = hold(store, business_label="  Harbor \n  Cafe  " + "x" * 200, filename="C:\\fakepath\\" + "n" * 200 + ".csv")
    assert held.business_label.startswith("Harbor Cafe") and len(held.business_label) <= 80
    assert "\\" not in held.filename and "/" not in held.filename and len(held.filename) <= 80


def test_expires_at_is_upload_time_plus_fifteen_minutes(store, clock):
    held = hold(store)
    assert held.expires_at == clock.now + HOLD_SECONDS
    assert store.remaining_seconds(held) == HOLD_SECONDS


def test_nothing_is_written_to_disk(store, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("TMP", "TEMP", "TMPDIR", "HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path))
    held = hold(store, data=b"secret,figures\n1,2\n")
    store.update("alice", held.upload_id, unit_scale=1, answers={}, category_changes={})
    store.discard("alice", held.upload_id)
    assert list(os.scandir(tmp_path)) == []


# ---------------------------------------------------------------- accuracy milestone (2026-10-13): "then deleted" is true on an idle server


def test_a_sweep_deletes_an_expired_file_with_no_other_call(store, clock):
    held = hold(store)
    clock.now += HOLD_SECONDS
    store.sweep()
    assert held.upload_id not in store._records  # gone from memory, not only refused on the next read


def test_the_background_sweeper_removes_expired_files_and_stops_when_asked(store, clock):
    import time
    held = hold(store)
    clock.now += HOLD_SECONDS
    stop = store.start_sweeper(interval=0.01)
    try:
        deadline = time.monotonic() + 2
        while held.upload_id in store._records and time.monotonic() < deadline:
            time.sleep(0.01)
        assert held.upload_id not in store._records
    finally:
        stop.set()

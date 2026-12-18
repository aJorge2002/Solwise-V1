"""The review-draft store's database rules (2026-12-17): one saved draft per owner and request, claim tokens a stale
press cannot use, and deletion that stops a press already under way. A scratch database and a hand-moved clock; no
sleeps and no threads (the route tests drive real overlapping presses)."""

from __future__ import annotations

import itertools
import sqlite3
from contextlib import closing

import pytest

from gambit.outreach.buyers import ANYWHERE, RunInputs
from gambit.outreach.qualify import Decision
from gambit.outreach.review_drafts import ClaimLost, ReviewDraftStore

OWNER, OTHER, KEY = "owner-a", "owner-b", "manual-abc123"
_emails = itertools.count()


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(ReviewDraftStore, "seconds", fake)
    return fake


@pytest.fixture
def db(tmp_path, clock):
    return ReviewDraftStore(tmp_path / "proposal_preview.db")


def inputs(key=KEY):
    return RunInputs(service="an evaluation", cities=(ANYWHERE,), zips=(), buyer_kind="other",
                     extra_words=(f"preview:{key}",), next_step="a short call", count=1)


def start(store, owner=OWNER, key=KEY):
    """Create the run and prospect a press writes before its draft. Returns (run id, prospect id). The plain store
    gets a finished run, as the claimed path makes, so the "one running run" rule does not get in the way."""
    plain = isinstance(store, ReviewDraftStore)
    run_id = store.create_run(owner, inputs(key), **({"status": "done"} if plain else {}))
    decision = Decision("qualified", "Published request", contact_email=f"p{next(_emails)}@buyer.example",
                        email_status="published", evidence=[])
    return run_id, store.add_prospect(owner, run_id, "Buyer", "buyer.example", "https://buyer.example",
                                      "published_request", decision)


def draft(store, run_id, pid, owner=OWNER):
    return store.add_draft(owner, run_id, pid, "Subject", "Body", [], "proposed", [])


def rows(db, table):
    with closing(sqlite3.connect(db.path)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table}")]


def test_one_press_saves_and_a_second_claim_waits_or_finds_it_saved(db, clock):
    token = db.claim(OWNER, KEY, clock())
    assert token and db.claim(OWNER, KEY, clock()) is None        # held
    claimed = db.claimed(OWNER, KEY, token)
    draft_id = draft(claimed, *start(claimed))
    assert db.claim(OWNER, KEY, clock()) is None                  # saved
    clock.now += ReviewDraftStore.STALE_SECONDS + 1
    assert db.claim(OWNER, KEY, clock()) is None                  # a saved draft is never taken over
    [claim] = rows(db, "review_claims")
    assert claim["draft_id"] == draft_id
    assert db.claim(OTHER, KEY, clock())                          # another owner is separate


def test_the_database_refuses_a_second_draft_for_the_same_owner_and_request(db, clock):
    """Even a write that skips the claims (the plain store methods) cannot save a second draft for the request."""
    draft(db, *start(db))
    with pytest.raises(sqlite3.IntegrityError, match="one review draft per owner and request"):
        draft(db, *start(db))
    draft(db, *start(db, key="sos"))                              # another request is fine
    draft(db, *start(db, owner=OTHER))                            # and another owner


def test_a_saved_claim_is_never_pointed_at_another_draft(db, clock):
    token = db.claim(OWNER, KEY, clock())
    claimed = db.claimed(OWNER, KEY, token)
    draft(claimed, *start(claimed))
    with closing(sqlite3.connect(db.path)) as conn, pytest.raises(sqlite3.IntegrityError, match="not replaced"):
        conn.execute("UPDATE review_claims SET draft_id = draft_id + 100")


def test_a_stale_press_can_neither_save_under_nor_release_a_newer_claim(db, clock):
    old = db.claim(OWNER, KEY, clock())
    stale = db.claimed(OWNER, KEY, old)
    old_run, old_pid = start(stale)                               # alive, mid-save
    clock.now += ReviewDraftStore.STALE_SECONDS - 1
    assert db.claim(OWNER, KEY, clock()) is None                  # not stale yet
    clock.now += 2
    new = db.claim(OWNER, KEY, clock())                           # taken over
    assert new and new != old
    assert db.run(OWNER, old_run) is None and db.prospect(OWNER, old_pid) is None   # its rows went with it
    with pytest.raises(ClaimLost):
        draft(stale, old_run, old_pid)                            # cannot save under the new claim
    with pytest.raises(ClaimLost):
        start(stale)                                              # nor write anything else
    assert db.abandon(OWNER, KEY, old) is False                   # nor release it
    fresh = db.claimed(OWNER, KEY, new)
    new_run, new_pid = start(fresh)
    draft_id = draft(fresh, new_run, new_pid)
    assert db.abandon(OWNER, KEY, old) is False                   # a late cleanup removes nothing of the new press
    [claim] = rows(db, "review_claims")
    assert claim["token"] == new and claim["draft_id"] == draft_id and db.run(OWNER, new_run) is not None
    assert len(rows(db, "drafts")) == 1


def test_a_failed_press_releases_only_its_own_claim_and_rows(db, clock):
    token = db.claim(OWNER, KEY, clock())
    claimed = db.claimed(OWNER, KEY, token)
    start(claimed)
    assert db.abandon(OWNER, KEY, token) is True
    assert rows(db, "review_claims") == [] and rows(db, "runs") == [] and rows(db, "prospects") == []
    assert db.claim(OWNER, KEY, clock())                          # draftable again


def test_start_over_stops_a_press_already_under_way(db, clock):
    began = clock()
    token = db.claim(OWNER, KEY, began)
    claimed = db.claimed(OWNER, KEY, token)
    run_id, pid = start(claimed)
    other = db.claim(OWNER, "sos", began)                         # the owner's other request is not touched
    clock.now += 1
    db.forget(OWNER, KEY)
    assert rows(db, "runs") == [] and [r["request_key"] for r in rows(db, "review_claims")] == ["sos"]
    with pytest.raises(ClaimLost):
        draft(claimed, run_id, pid)                               # the press in flight writes nothing more
    with pytest.raises(ClaimLost):
        db.claim(OWNER, KEY, began)                               # a press that began before Start over cannot claim
    assert rows(db, "drafts") == [] and rows(db, "runs") == []
    assert db.claimed(OWNER, "sos", other).create_run(OWNER, inputs("sos"))
    clock.now += 1
    assert db.claim(OWNER, KEY, clock())                          # a new press after Start over can


def test_delete_all_data_stops_a_press_already_under_way_and_keeps_no_owner_id(db, clock):
    began = clock()
    token = db.claim(OWNER, KEY, began)
    claimed = db.claimed(OWNER, KEY, token)
    run_id, pid = start(claimed)
    theirs = db.claim(OTHER, KEY, began)
    clock.now += 1
    db.delete_owner(OWNER)
    with pytest.raises(ClaimLost):
        draft(claimed, run_id, pid)
    with pytest.raises(ClaimLost):
        db.claim(OWNER, "sos", began)                             # any request of that owner
    for table in ("runs", "prospects", "evidence", "drafts", "review_claims"):
        assert all(r["owner_id"] != OWNER for r in rows(db, table)), table
    [reset] = rows(db, "review_resets")
    assert OWNER not in str(reset)                                # only a hash of the owner id, for a while
    draft(db.claimed(OTHER, KEY, theirs), *start(db.claimed(OTHER, KEY, theirs), owner=OTHER), owner=OTHER)
    clock.now += ReviewDraftStore.MAX_PRESS_SECONDS + 1
    assert db.claim(OWNER, KEY, clock())                          # the marker has expired and is removed
    assert rows(db, "review_resets") == []


def test_a_press_older_than_the_limit_is_refused(db, clock):
    began = clock()
    token = db.claim(OWNER, KEY, began)
    claimed = db.claimed(OWNER, KEY, token)
    run_id, pid = start(claimed)
    clock.now += ReviewDraftStore.MAX_PRESS_SECONDS + 1
    with pytest.raises(ClaimLost):
        draft(claimed, run_id, pid)
    assert db.abandon(OWNER, KEY, token) is True and rows(db, "runs") == []

"""Proposal request preview (2026-12-17): a private, labelled fixture page under Leads for the SOS and Kepler requests.

Signs in, opens the preview, drafts the SOS response through the existing offline draft workflow, and checks the draft
waits for human review with nothing sent, queued or added to the Leads list. Kepler cannot be drafted, and the page and
its POST are private, CSRF and same-origin protected. Demo mode, a temporary data folder, outbound adapters blocked and
counted; no network and no AI call.
"""

from __future__ import annotations

import html as htmllib
import re
import sqlite3
import threading
from contextlib import closing

import pytest
from test_outreach_web import SENDER_FORM, OutEnv, text
from test_proposal_requests import outbound_blocked

from gambit.outreach import runs
from gambit.outreach.proposal_fixtures import KEPLER, SOS
from gambit.outreach.review_drafts import ReviewDraftStore
from gambit.outreach.store import OutreachStore

PAGE = "/work/outreach/proposal-preview"
SOS_EMAIL = "Rosana.Martinelli@sos-kd.org"


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def ready(env):
    """A signed-in owner with sender details saved, and the CSRF token."""
    client = env.signed_in("solo@test.co")
    csrf = env.csrf(client)
    client.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM})
    return client, csrf


def section(html, key):
    return re.search(rf'<li class="ui-lead" id="request-{key}">(.*?)</li>\s*(?:<li class="ui-lead"|</ol>)', html, re.S).group(1)


def stores(env):
    main = env.app.config["OUTREACH_STORE"]()
    return main, OutreachStore(main.path.with_name("proposal_preview.db"))


def test_the_preview_is_private_when_signed_out(env):
    anon = env.app.test_client()
    response = anon.get(PAGE)
    assert response.status_code == 302 and "/login" in response.headers["Location"]
    response = anon.post(f"{PAGE}/sos/draft", data={})
    assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_the_preview_is_labelled_and_shows_both_requests(env):
    client, _csrf = ready(env)
    response = client.get(PAGE)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    html = text(response)
    assert "Fixture preview, private to you." in html and "not checked live" in html
    sos = htmllib.unescape(section(html, "sos"))
    for part in (SOS.deliverable, SOS.source_url, "Not listed", "Dec 22, 2026 (no time or time zone published)",
                 SOS.direct_proposals.excerpt, SOS_EMAIL, "Qualifies", ">Draft for review</button>"):
        assert part in sos, part
    kepler = htmllib.unescape(section(html, "kepler"))
    for part in (KEPLER.deliverable, KEPLER.source_url, "Not listed", "Dec 30, 2026, close of business Kigali time",
                 KEPLER.direct_proposals.excerpt, "Needs review", "Drafting is unavailable: this request needs review.",
                 "No email the buyer's own submission instruction names for proposals"):
        assert part in kepler, part
    assert "Draft for review</button>" not in kepler and 'action="/work/outreach/proposal-preview/kepler/draft"' not in kepler


def test_drafting_sos_saves_a_draft_for_review_with_nothing_sent_or_queued(env):
    client, csrf = ready(env)
    main, preview = stores(env)
    with outbound_blocked() as calls:
        response = client.post(f"{PAGE}/sos/draft", data={"csrf": csrf})
        assert response.status_code == 303 and response.headers["Location"].endswith(PAGE)
        html = htmllib.unescape(text(client.get(PAGE)))
        again = client.post(f"{PAGE}/sos/draft", data={"csrf": csrf})   # a second press makes no second draft
    assert again.status_code == 303
    assert "Draft saved for your review. Nothing was sent or queued." in html
    sos = section(html, "sos")
    assert "Draft for your review" in sos and "Not sent" in sos and f"To {SOS_EMAIL}" in sos
    assert "Draft for review</button>" not in sos   # the action is replaced by the saved draft
    [owner] = {r["owner_id"] for r in _all_runs(preview)}               # one owner, one preview run
    [run] = preview.runs(owner)
    [draft] = preview.drafts(owner, run["id"])
    assert draft["status"] in ("proposed", "held")                     # waiting for human review
    assert draft["subject"].strip() and draft["body"].strip() and draft["body"].strip()[:40] in sos
    assert preview.prospect(owner, draft["prospect_id"])["contact_email"] == SOS_EMAIL.lower()
    assert preview.send_record(owner, draft["id"]) is None             # no send started
    assert preview.due_followups(owner, "2099-01-01T00:00:00") == []   # no follow up scheduled
    assert main.runs(owner) == []                                      # kept out of the Leads list
    assert "proposal-preview" not in text(client.get("/work/outreach"))
    assert calls == []
    assert not env.outbox.exists() or not any(env.outbox.rglob("*"))   # the outbox is empty
    assert env.app.config["OUTREACH_DEPS_FOR"](owner).ledger.latest_request() is None   # no AI call reserved


def _all_runs(store):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(store.path)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT owner_id FROM runs")]


def test_kepler_cannot_be_drafted_through_the_route(env):
    client, csrf = ready(env)
    _main, preview = stores(env)
    with outbound_blocked() as calls:
        response = client.post(f"{PAGE}/kepler/draft", data={"csrf": csrf})
    assert response.status_code == 409
    assert "Kepler College needs review, so it cannot be drafted. Nothing was saved or sent." in htmllib.unescape(
        text(response))
    assert _all_runs(preview) == [] and calls == []
    assert client.post(f"{PAGE}/unknown/draft", data={"csrf": csrf}).status_code == 404


def test_the_draft_post_needs_csrf_and_the_same_origin(env):
    client, csrf = ready(env)
    _main, preview = stores(env)
    assert client.post(f"{PAGE}/sos/draft", data={"csrf": "wrong"}).status_code == 403
    assert client.post(f"{PAGE}/sos/draft", data={"csrf": csrf},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert _all_runs(preview) == []


def test_delete_all_data_removes_only_that_owners_preview_drafts(env):
    """Account Delete all data (the existing flow that clears Outreach) also clears the owner's preview drafts."""
    alice = env.signed_in("alice@test.co")
    alice_csrf = env.csrf(alice)
    alice.post("/work/outreach/sender", data={"csrf": alice_csrf, **SENDER_FORM})
    bob = env.signed_in("bob@test.co")
    bob_csrf = env.csrf(bob)
    bob.post("/work/outreach/sender", data={"csrf": bob_csrf, **SENDER_FORM})
    with outbound_blocked() as calls:
        assert alice.post(f"{PAGE}/sos/draft", data={"csrf": alice_csrf}).status_code == 303
        assert bob.post(f"{PAGE}/sos/draft", data={"csrf": bob_csrf}).status_code == 303
    _main, preview = stores(env)
    owners = {r["owner_id"] for r in _all_runs(preview)}
    assert len(owners) == 2
    alice.post("/account/delete-data", data={"csrf": env.csrf(alice), "confirm": "DELETE"})
    left = {r["owner_id"] for r in _all_runs(preview)}
    assert len(left) == 1 and left < owners                      # only Alice's preview run is gone
    [bob_owner] = left
    [run] = preview.runs(bob_owner)
    [draft] = preview.drafts(bob_owner, run["id"])
    assert draft["status"] in ("proposed", "held")                # Bob's draft is still waiting for review
    assert "Draft for your review" in section(text(bob.get(PAGE)), "sos")
    alice_sos = section(text(alice.get(PAGE)), "sos")
    assert "Draft for your review" not in alice_sos                # her draft is gone (and her sender details with it)
    assert "Save your sender details" in alice_sos
    assert calls == []


def test_delete_all_data_does_not_create_a_preview_store(env):
    alice = env.signed_in("alice@test.co")
    main = env.app.config["OUTREACH_STORE"]()
    alice.post("/account/delete-data", data={"csrf": env.csrf(alice), "confirm": "DELETE"})
    assert not main.path.with_name("proposal_preview.db").exists()


SOS_QUOTE = ("the International Board is commissioning this independent review to evaluate governance effectiveness, "
             "safeguarding oversight, and federation-wide representation")


def test_the_sos_draft_attributes_the_quote_to_the_request_and_keeps_it_as_posted(env):
    """2026-12-17: the preview draft says the words come from the posted request, not the buyer's website, and keeps the
    quote exactly as posted ("federation-wide" keeps its hyphen)."""
    client, csrf = ready(env)
    _main, preview = stores(env)
    with outbound_blocked() as calls:
        assert client.post(f"{PAGE}/sos/draft", data={"csrf": csrf}).status_code == 303
    [owner] = {r["owner_id"] for r in _all_runs(preview)}
    [run] = preview.runs(owner)
    [draft] = preview.drafts(owner, run["id"])
    opening = draft["body"].split("\n", 1)[0]
    assert opening.startswith(f'The posted request for proposals says, "{SOS_QUOTE}."')
    assert "federation-wide" in draft["body"] and "Your website" not in draft["body"]
    assert draft["status"] == "proposed" and draft["problems"] in ([], "", None, "[]")   # passed the copy checks
    assert preview.send_record(owner, draft["id"]) is None and calls == []
    assert not env.outbox.exists() or not any(env.outbox.rglob("*"))
    shown = htmllib.unescape(section(text(client.get(PAGE)), "sos"))
    assert f'The posted request for proposals says, "{SOS_QUOTE}."' in shown


# ------------------------------------------------------------------ concurrency helpers (review_drafts, 2026-12-17)
class Clock:
    """The claim clock, moved by hand (no sleeps)."""

    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(ReviewDraftStore, "seconds", fake)
    return fake


def claims(preview):
    """The draft claims in the preview database, as (owner, request key) pairs."""
    with closing(sqlite3.connect(preview.path)) as conn:
        return {tuple(r) for r in conn.execute("SELECT owner_id, request_key FROM review_claims")}


def claim_rows(preview):
    with closing(sqlite3.connect(preview.path)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM review_claims")]


def owner_rows(preview, owner):
    """Every row this owner has in the preview database, by table (empty tables left out)."""
    with closing(sqlite3.connect(preview.path)) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        found = {t: conn.execute(f"SELECT COUNT(*) FROM {t} WHERE owner_id = ?", (owner,)).fetchone()[0]
                 for t in tables if "owner_id" in [c[1] for c in conn.execute(f"PRAGMA table_info({t})")]}
    return {t: n for t, n in found.items() if n}


def twin(env, client):
    """A second browser for the same signed-in owner (the same session cookie), so two presses can overlap."""
    other = env.app.test_client()
    name = env.app.config["SESSION_COOKIE_NAME"]
    other.set_cookie(name, client.get_cookie(name).value)
    return other


def start_held_press(monkeypatch, client, url, csrf, *, fail_late=False):
    """Start one Draft for review press in a thread and hold it inside the draft writer: it has claimed the request
    and written its run and prospect, and is still alive. Later writer calls run normally. Returns ``finish``, which
    lets the held press go on (or fail, with ``fail_late``) and returns its response."""
    entered, release, calls, result = threading.Event(), threading.Event(), [], {}
    real = runs.make_draft

    def held(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            if not release.wait(10):
                raise RuntimeError("the test never let the held press go on")
            if fail_late:
                raise RuntimeError("the old press failed late (test)")
        return real(*args, **kwargs)

    monkeypatch.setattr(runs, "make_draft", held)
    worker = threading.Thread(target=lambda: result.setdefault("response", client.post(url, data={"csrf": csrf})))
    worker.start()

    def finish():
        release.set()
        worker.join(10)
        assert not worker.is_alive(), "the held press never finished"
        return result["response"]

    if not entered.wait(10):
        finish()
        raise AssertionError("the press never reached the draft writer")
    return finish


def press_twice_at_once(env, monkeypatch, client, url, csrf):
    """Two Draft for review presses for the same owner and request, overlapping deterministically: the first is held
    inside the draft writer (after it has claimed the request) while the second runs start to finish. Returns both
    responses and the second browser."""
    other = twin(env, client)
    finish = start_held_press(monkeypatch, client, url, csrf)
    try:
        second = other.post(url, data={"csrf": csrf})
    finally:
        first = finish()
    return first, second, other


def fail_once(monkeypatch):
    """The draft writer fails on its first call only (a save that breaks part way)."""
    real, calls = runs.make_draft, []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("disk full (test)")
        return real(*args, **kwargs)

    monkeypatch.setattr(runs, "make_draft", flaky)


def test_two_presses_at_once_save_one_sos_draft(env, monkeypatch):
    client, csrf = ready(env)
    _main, preview = stores(env)
    with outbound_blocked() as calls:
        first, second, other = press_twice_at_once(env, monkeypatch, client, f"{PAGE}/sos/draft", csrf)
        assert first.status_code == 303 and second.status_code == 303
        assert "A draft for this request is already waiting for your review." in text(other.get(PAGE))
        assert "Draft saved for your review. Nothing was sent or queued." in text(client.get(PAGE))
    [owner] = {r["owner_id"] for r in _all_runs(preview)}
    [run] = preview.runs(owner)
    assert len(preview.drafts(owner, run["id"])) == 1
    assert claims(preview) == {(owner, "sos")}
    assert calls == []
    assert not env.outbox.exists() or not any(env.outbox.rglob("*"))   # the outbox is empty


def test_a_failed_sos_save_leaves_it_draftable(env, monkeypatch):
    client, csrf = ready(env)
    _main, preview = stores(env)
    fail_once(monkeypatch)
    with outbound_blocked() as calls:
        assert client.post(f"{PAGE}/sos/draft", data={"csrf": csrf}).status_code == 303
        assert "The draft could not be saved." in text(client.get(PAGE))
        assert _all_runs(preview) == [] and claims(preview) == set()
        assert client.post(f"{PAGE}/sos/draft", data={"csrf": csrf}).status_code == 303
    [owner] = {r["owner_id"] for r in _all_runs(preview)}
    [run] = preview.runs(owner)
    assert len(preview.drafts(owner, run["id"])) == 1
    assert calls == []


def test_a_sos_takeover_while_the_first_press_is_alive_saves_one_draft(env, monkeypatch, clock):
    client, csrf = ready(env)
    _main, preview = stores(env)
    with outbound_blocked() as calls:
        finish = start_held_press(monkeypatch, client, f"{PAGE}/sos/draft", csrf)
        try:
            [stale] = claim_rows(preview)
            clock.now += ReviewDraftStore.STALE_SECONDS + 1
            other = twin(env, client)
            assert other.post(f"{PAGE}/sos/draft", data={"csrf": csrf}).status_code == 303
        finally:
            first = finish()
        assert first.status_code == 303
        assert "Draft saved for your review. Nothing was sent or queued." in text(other.get(PAGE))
        assert "This request changed while the draft was being saved" in text(client.get(PAGE))
    [owner] = {r["owner_id"] for r in _all_runs(preview)}
    [run] = preview.runs(owner)
    [draft] = preview.drafts(owner, run["id"])
    [claim] = claim_rows(preview)
    assert claim["token"] != stale["token"] and claim["draft_id"] == draft["id"]
    assert calls == []
    assert not env.outbox.exists() or not any(env.outbox.rglob("*"))


def test_a_stale_sos_press_that_fails_after_a_takeover_leaves_the_new_draft(env, monkeypatch, clock):
    client, csrf = ready(env)
    _main, preview = stores(env)
    with outbound_blocked() as calls:
        finish = start_held_press(monkeypatch, client, f"{PAGE}/sos/draft", csrf, fail_late=True)
        try:
            clock.now += ReviewDraftStore.STALE_SECONDS + 1
            other = twin(env, client)
            assert other.post(f"{PAGE}/sos/draft", data={"csrf": csrf}).status_code == 303
            [saved] = claim_rows(preview)
        finally:
            first = finish()
        assert first.status_code == 303
        assert "The draft could not be saved." in text(client.get(PAGE))
    [owner] = {r["owner_id"] for r in _all_runs(preview)}
    [run] = preview.runs(owner)
    [draft] = preview.drafts(owner, run["id"])
    assert claim_rows(preview) == [saved] and saved["draft_id"] == draft["id"]
    assert calls == []


def test_delete_all_data_during_a_sos_save_leaves_nothing(env, monkeypatch, clock):
    client, csrf = ready(env)
    _main, preview = stores(env)
    with outbound_blocked() as calls:
        finish = start_held_press(monkeypatch, client, f"{PAGE}/sos/draft", csrf)
        try:
            [held] = _all_runs(preview)
            clock.now += 1
            other = twin(env, client)
            other.post("/account/delete-data", data={"csrf": env.csrf(other), "confirm": "DELETE"})
        finally:
            finish()
    assert owner_rows(preview, held["owner_id"]) == {}   # no run, prospect, evidence, draft or claim came back
    assert calls == []
    assert not env.outbox.exists() or not any(env.outbox.rglob("*"))

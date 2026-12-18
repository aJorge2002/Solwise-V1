"""One manually entered proposal request (Phase 2, 2026-12-17).

A signed-in owner enters one public request with fake details, confirms the deadline and proposal email against the
posting (saved as user-confirmed evidence), and drafts a response for review through the existing offline workflow.
Checks: the normal path, an email the instruction does not name, a missing, expired or ambiguous deadline, a paid
second service, repeat and concurrent drafting, a failed save, private access, CSRF and same-origin, and owner-scoped
deletion. Demo mode, a temporary
data folder, outbound adapters blocked and counted; no network, no source fetch and no AI call.
"""

from __future__ import annotations

import html as htmllib
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

import pytest
from test_outreach_web import SENDER_FORM, OutEnv, text
from test_proposal_preview_web import (claim_rows, claims, clock, fail_once, owner_rows,  # noqa: F401 (clock: fixture)
                                       press_twice_at_once, start_held_press, twin)
from test_proposal_requests import outbound_blocked

from gambit.outreach.proposal_manual import ManualRequestStore
from gambit.outreach.review_drafts import ReviewDraftStore
from gambit.outreach.store import OutreachStore

PAGE = "/work/outreach/proposal-request"
EMAIL = "proposals@northwind-test.example"
QUOTE = "We are seeking an independent evaluator for our three-year literacy programme"
REQUEST = {
    "buyer": "Northwind Test Foundation",
    "source_url": "https://northwind-test.example/rfp/evaluation",
    "scope": "Independent evaluation of a literacy programme",
    "budget": "Up to USD 20,000",
    "deadline_date": "2099-03-15", "deadline_time": "17:00", "deadline_tz": "1",
    "deadline_text": "15 March 2099, 17:00 CET",
    "email": EMAIL,
    "instruction": f"Send your proposal by email to {EMAIL} before the deadline.",
    "quote": QUOTE,
    "paid": "",
}
ALL_CONFIRMED = {name: "yes" for name in ("deadline", "email", "remote", "project", "solo", "free")}


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def ready(env, who="solo@test.co"):
    client = env.signed_in(who)
    csrf = env.csrf(client)
    client.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM})
    return client, csrf


def stores(env):
    main = env.app.config["OUTREACH_STORE"]()
    return (main, OutreachStore(main.path.with_name("proposal_preview.db")),
            ManualRequestStore(main.path.with_name("proposal_manual.db")))


def page(client):
    return htmllib.unescape(text(client.get(PAGE)))


def enter(client, csrf, confirm=ALL_CONFIRMED, **changes):
    assert client.post(PAGE, data={"csrf": csrf, **REQUEST, **changes}).status_code == 303
    if confirm:
        assert client.post(f"{PAGE}/confirm", data={"csrf": csrf, **confirm}).status_code == 303


def all_drafts(preview):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(preview.path)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM drafts")]


def nothing_sent(env, calls):
    assert calls == []
    assert not env.outbox.exists() or not any(env.outbox.rglob("*"))   # the outbox is empty


def test_the_page_and_every_action_are_private_when_signed_out(env):
    anon = env.app.test_client()
    for method, path in (("get", PAGE), ("post", PAGE), ("post", f"{PAGE}/confirm"), ("post", f"{PAGE}/draft"),
                         ("post", f"{PAGE}/remove")):
        response = getattr(anon, method)(path, data={} if method == "post" else None)
        assert response.status_code == 302 and "/login" in response.headers["Location"], path


def test_the_posts_need_csrf_and_the_same_origin(env):
    client, csrf = ready(env)
    assert client.post(PAGE, data={"csrf": "wrong", **REQUEST}).status_code == 403
    assert client.post(PAGE, data={"csrf": csrf, **REQUEST}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert "Save and review" in page(client)   # still no request saved
    enter(client, csrf, confirm=None)
    assert client.post(f"{PAGE}/confirm", data={"csrf": "wrong", **ALL_CONFIRMED}).status_code == 403
    assert client.post(f"{PAGE}/draft", data={"csrf": csrf}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post(f"{PAGE}/remove", data={"csrf": "wrong"}).status_code == 403
    assert REQUEST["buyer"] in page(client)


def test_the_normal_path_confirms_and_drafts_one_response_for_review(env):
    client, csrf = ready(env)
    main, preview, manual = stores(env)
    html = page(client)
    assert "Private to you." in html and "does not open the link" in html
    with outbound_blocked() as calls:
        enter(client, csrf, confirm=None)
        before = page(client)
        assert "Needs review" in before and "Confirm the deadline against the posting." in before
        assert "Draft for review</button>" not in before
        assert client.post(f"{PAGE}/confirm", data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        after = page(client)
        for part in (REQUEST["buyer"], REQUEST["scope"], REQUEST["source_url"], "Up to USD 20,000",
                     "Mar 15, 2099, 5 p.m. UTC+1", "15 March 2099, 17:00 CET", EMAIL, REQUEST["instruction"], "Qualifies", "Confirmed by you",
                     ">Draft for review</button>"):
            assert part in after, part
        assert 'rel="noopener noreferrer" target="_blank"' in after
        response = client.post(f"{PAGE}/draft", data={"csrf": csrf})
        assert response.status_code == 303 and response.headers["Location"].endswith(PAGE)
        shown = page(client)
    [draft] = all_drafts(preview)
    owner = draft["owner_id"]
    entry = manual.get(owner)
    assert set(entry["confirmed"]) == set(ALL_CONFIRMED)                # user-confirmed, with the time
    assert all(v.endswith("UTC") for v in entry["confirmed"].values())
    assert draft["status"] == "proposed"                                # waiting for human review
    opening = draft["body"].split("\n", 1)[0]
    assert opening.startswith(f'The posted request for proposals says, "{QUOTE}."')   # attributed, kept as posted
    assert "three-year" in draft["body"] and "Your website" not in draft["body"]
    assert preview.prospect(owner, draft["prospect_id"])["contact_email"] == EMAIL
    assert "Draft saved for your review. Nothing was sent or queued." in shown and "Not sent" in shown
    assert f'The posted request for proposals says, "{QUOTE}."' in shown
    assert "Draft for review</button>" not in shown
    for word in ("Approve", "Queue", "Send now", ">Send<"):
        assert word not in shown
    assert preview.send_record(owner, draft["id"]) is None
    assert preview.due_followups(owner, "2099-12-31T00:00:00") == []
    assert main.runs(owner) == []                                       # kept out of the Leads list
    assert REQUEST["buyer"] not in text(client.get("/work/outreach"))
    assert env.app.config["OUTREACH_DEPS_FOR"](owner).ledger.latest_request() is None   # no AI call
    nothing_sent(env, calls)


def test_drafting_twice_keeps_one_draft(env):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)
        assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
        assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
        html = page(client)
    assert len(all_drafts(preview)) == 1
    assert "A draft for this request is already waiting for your review." in html
    nothing_sent(env, calls)


def test_an_instruction_that_does_not_name_the_email_needs_review(env):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, instruction="Send your proposal to info@northwind-test.example.")
        html = page(client)
        response = client.post(f"{PAGE}/draft", data={"csrf": csrf})
    assert "Needs review" in html and f"The submission instruction you entered does not name {EMAIL}." in html
    assert "Draft for review</button>" not in html
    assert response.status_code == 409 and "needs review, so it cannot be drafted" in htmllib.unescape(text(response))
    assert all_drafts(preview) == []
    nothing_sent(env, calls)


def test_an_unconfirmed_email_needs_review(env):
    client, csrf = ready(env)
    enter(client, csrf, confirm={k: v for k, v in ALL_CONFIRMED.items() if k != "email"})
    html = page(client)
    assert "Needs review" in html
    assert "Confirm that the buyer's submission instruction names this email for proposals." in html


def _today_utc():
    return datetime.now(timezone.utc).date().isoformat()


@pytest.mark.parametrize("changes,reason", [
    ({"deadline_date": "", "deadline_time": "", "deadline_tz": "", "deadline_text": ""}, "No deadline is listed."),
    ({"deadline_date": "2020-01-15", "deadline_text": ""}, "The deadline has passed."),
    ({"deadline_date": "today", "deadline_time": "", "deadline_tz": "", "deadline_text": ""},
     "The deadline is today in some time zones, so it may already have closed."),
], ids=["missing", "expired", "ambiguous"])
def test_a_missing_expired_or_ambiguous_deadline_needs_review(env, changes, reason):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    if changes.get("deadline_date") == "today":
        changes = {**changes, "deadline_date": _today_utc()}
    with outbound_blocked() as calls:
        enter(client, csrf, **changes)
        html = page(client)
        response = client.post(f"{PAGE}/draft", data={"csrf": csrf})
    assert "Needs review" in html and reason in html, reason
    assert response.status_code == 409 and all_drafts(preview) == []
    if not changes["deadline_date"]:
        assert "Not listed" in html
    nothing_sent(env, calls)


def test_a_paid_second_service_is_excluded(env):
    client, csrf = ready(env)
    enter(client, csrf, paid="Bidders must buy a tender portal subscription to submit.")
    html = page(client)
    assert "Needs review" in html
    assert "Responding requires paying a second service, so this request is excluded." in html
    assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 409


@pytest.mark.parametrize("email,instruction", [
    ("info@northwind-test.example", "Send your proposal to grantsinfo@northwind-test.example."),
    ("bids@northwind-test.example", "Send your proposal to bids@northwind-test.example.org only."),
], ids=["longer-local-part", "longer-domain"])
def test_an_email_inside_a_longer_address_needs_review_and_cannot_be_drafted(env, email, instruction):
    """2026-12-17 (review): the instruction must name the complete address, even when the user ticks the email box."""
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, email=email, instruction=instruction)
        html = page(client)
        response = client.post(f"{PAGE}/draft", data={"csrf": csrf})
    assert "Needs review" in html and f"The submission instruction you entered does not name {email}." in html
    assert "Draft for review</button>" not in html
    assert response.status_code == 409 and all_drafts(preview) == []
    nothing_sent(env, calls)


def test_a_complete_email_followed_by_punctuation_qualifies(env):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, instruction=f"Proposals: email {EMAIL.upper()}, attaching your CV.")
        assert "Qualifies" in page(client)
        assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
    assert len(all_drafts(preview)) == 1
    nothing_sent(env, calls)


def test_a_blank_paid_service_field_needs_its_own_confirmation(env):
    """2026-12-17 (review): a blank paid-service field is not evidence that responding is free. Without the tick the
    request needs review and the draft POST refuses it; with the tick it qualifies."""
    client, csrf = ready(env)
    _main, preview, manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, confirm={k: v for k, v in ALL_CONFIRMED.items() if k != "free"})
        html = page(client)
        response = client.post(f"{PAGE}/draft", data={"csrf": csrf})
        assert "Needs review" in html
        assert ("Confirm: the posting lets you respond without paying for another service (a tender portal, bid "
                "credits, a membership).") in html
        assert "Draft for review</button>" not in html
        assert response.status_code == 409 and all_drafts(preview) == []
        assert client.post(f"{PAGE}/confirm", data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert "Qualifies" in page(client)
        assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
    [owner] = {d["owner_id"] for d in all_drafts(preview)}
    assert "free" in manual.get(owner)["confirmed"]                      # saved with its time, like the others
    assert len(all_drafts(preview)) == 1
    nothing_sent(env, calls)


def test_a_paid_requirement_excludes_the_request_even_when_free_is_ticked(env):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, paid="Bidders must buy a tender portal subscription to submit.")   # every box ticked
        html = page(client)
        response = client.post(f"{PAGE}/draft", data={"csrf": csrf})
    assert "Needs review" in html and "so this request is excluded" in html
    assert response.status_code == 409 and all_drafts(preview) == []
    nothing_sent(env, calls)


def test_a_marketplace_listing_is_not_permission_to_email(env):
    client, csrf = ready(env)
    enter(client, csrf, source_url="https://www.upwork.com/jobs/~01test")
    html = page(client)
    assert "Needs review" in html and "marketplace listing is not permission to email" in html


def test_bad_input_saves_nothing(env):
    client, csrf = ready(env)
    response = client.post(PAGE, data={"csrf": csrf, **REQUEST, "source_url": "javascript:alert(1)", "email": "nope"})
    html = htmllib.unescape(text(response))
    assert response.status_code == 400 and "Nothing was saved." in html
    assert "Enter the public link to the request" in html and "does not look like an email address" in html
    assert "Save and review" in page(client)


def test_one_request_per_owner_and_start_over_removes_it_and_its_draft(env):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)
        assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
        client.post(PAGE, data={"csrf": csrf, **REQUEST, "buyer": "Another Buyer"})
        html = page(client)
        assert "You already have a request here." in html and "Another Buyer" not in html
        assert client.post(f"{PAGE}/remove", data={"csrf": csrf}).status_code == 303
        after = page(client)
    assert "Save and review" in after and REQUEST["buyer"] not in after
    assert all_drafts(preview) == []
    nothing_sent(env, calls)


def test_delete_all_data_removes_only_that_owners_request_and_draft(env):
    alice, alice_csrf = ready(env, "alice@test.co")
    bob, bob_csrf = ready(env, "bob@test.co")
    _main, preview, manual = stores(env)
    with outbound_blocked() as calls:
        enter(alice, alice_csrf)
        enter(bob, bob_csrf, buyer="Bob Test Trust")
        assert alice.post(f"{PAGE}/draft", data={"csrf": alice_csrf}).status_code == 303
        assert bob.post(f"{PAGE}/draft", data={"csrf": bob_csrf}).status_code == 303
    owners = {d["owner_id"] for d in all_drafts(preview)}
    assert len(owners) == 2
    alice.post("/account/delete-data", data={"csrf": env.csrf(alice), "confirm": "DELETE"})
    left = {d["owner_id"] for d in all_drafts(preview)}
    assert len(left) == 1 and left < owners
    [alice_owner] = owners - left
    [bob_owner] = left
    assert manual.get(alice_owner) is None                       # her request is gone
    assert {owner for owner, _key in claims(preview)} == {bob_owner}   # her draft claim too; Bob's stays
    assert manual.get(bob_owner)["fields"]["buyer"] == "Bob Test Trust"
    assert "Save and review" in page(alice)
    bob_page = page(bob)
    assert "Bob Test Trust" in bob_page and "Draft for your review" in bob_page
    nothing_sent(env, calls)


def test_delete_all_data_does_not_create_the_manual_store(env):
    alice = env.signed_in("alice@test.co")
    main = env.app.config["OUTREACH_STORE"]()
    alice.post("/account/delete-data", data={"csrf": env.csrf(alice), "confirm": "DELETE"})
    assert not main.path.with_name("proposal_manual.db").exists()


def test_without_a_quote_the_draft_quotes_nothing(env):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, quote="")
        assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
        html = page(client)
    [draft] = all_drafts(preview)
    assert '"' not in draft["body"].split("\n", 1)[0]                  # nothing is presented as their words
    assert "The posted request for proposals says" not in draft["body"]
    assert draft["status"] == "held"          # the copy checks want one verified detail; it waits, explained
    assert "Held by the copy checks:" in html and "add words from the posting to quote" in html
    nothing_sent(env, calls)


def test_two_presses_at_once_save_one_draft(env, monkeypatch):
    client, csrf = ready(env)
    _main, preview, manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)
        first, second, other = press_twice_at_once(env, monkeypatch, client, f"{PAGE}/draft", csrf)
        assert first.status_code == 303 and second.status_code == 303
        assert "A draft for this request is already waiting for your review." in page(other)   # the normal reply
        assert "Draft saved for your review. Nothing was sent or queued." in page(client)
    [draft] = all_drafts(preview)
    owner = draft["owner_id"]
    assert len(preview.runs(owner)) == 1 and draft["status"] in ("proposed", "held")
    assert claims(preview) == {(owner, f"manual-{manual.get(owner)['id']}")}
    with outbound_blocked() as more:
        assert client.post(f"{PAGE}/remove", data={"csrf": csrf}).status_code == 303   # Start over clears the claim
    assert all_drafts(preview) == [] and claims(preview) == set()
    nothing_sent(env, calls + more)


def test_a_failed_save_leaves_the_request_draftable(env, monkeypatch):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    fail_once(monkeypatch)
    with outbound_blocked() as calls:
        enter(client, csrf)
        assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
        html = page(client)
        assert "The draft could not be saved. Nothing was sent; try Draft for review again." in html
        assert ">Draft for review</button>" in html
        assert all_drafts(preview) == [] and claims(preview) == set()          # no half-saved run, claim released
        assert preview_runs(preview) == []
        assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303   # the retry drafts
        assert "Draft saved for your review." in page(client)
    assert len(all_drafts(preview)) == 1
    nothing_sent(env, calls)


def preview_runs(preview):
    with closing(sqlite3.connect(preview.path)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM runs")]


def test_a_takeover_while_the_first_press_is_alive_saves_one_draft(env, monkeypatch, clock):
    """The first press is slow but alive past the stale limit; a second press takes the claim over and saves. When the
    first press goes on, the database refuses its draft (its token no longer holds), so there is still one draft."""
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)
        finish = start_held_press(monkeypatch, client, f"{PAGE}/draft", csrf)
        try:
            [stale] = claim_rows(preview)
            assert stale["run_id"] is not None and stale["draft_id"] is None   # it has written its run, no draft yet
            clock.now += ReviewDraftStore.STALE_SECONDS + 1
            other = twin(env, client)
            assert other.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
        finally:
            first = finish()
        assert first.status_code == 303
        assert "Draft saved for your review. Nothing was sent or queued." in page(other)
        assert "This request changed while the draft was being saved, so this press saved nothing." in page(client)
    [draft] = all_drafts(preview)
    [claim] = claim_rows(preview)
    assert claim["token"] != stale["token"] and claim["draft_id"] == draft["id"] and claim["run_id"] == draft["run_id"]
    assert [r["id"] for r in preview_runs(preview)] == [draft["run_id"]]   # the old press's run went with the takeover
    nothing_sent(env, calls)


def test_a_stale_press_that_fails_after_a_takeover_leaves_the_new_draft(env, monkeypatch, clock):
    """The old press fails after the takeover. Its cleanup releases and removes only what its own token holds: the new
    press's claim and draft stay (even when the new run reuses the old run's id)."""
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)
        finish = start_held_press(monkeypatch, client, f"{PAGE}/draft", csrf, fail_late=True)
        try:
            clock.now += ReviewDraftStore.STALE_SECONDS + 1
            other = twin(env, client)
            assert other.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
            [saved] = claim_rows(preview)
        finally:
            first = finish()
        assert first.status_code == 303
        assert "The draft could not be saved." in page(client)
        assert "Draft for your review" in page(other)
    [draft] = all_drafts(preview)
    assert claim_rows(preview) == [saved] and saved["draft_id"] == draft["id"]
    assert [r["id"] for r in preview_runs(preview)] == [draft["run_id"]]
    nothing_sent(env, calls)


def test_start_over_during_a_save_leaves_no_draft(env, monkeypatch, clock):
    """Start over while a press is writing: the request, the run it wrote and its claim go in one step, and the press's
    later draft insert is refused, so nothing is recreated. The user can then enter and draft again."""
    client, csrf = ready(env)
    _main, preview, manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)
        finish = start_held_press(monkeypatch, client, f"{PAGE}/draft", csrf)
        try:
            [held] = preview_runs(preview)
            owner = held["owner_id"]
            clock.now += 1
            assert twin(env, client).post(f"{PAGE}/remove", data={"csrf": csrf}).status_code == 303
        finally:
            first = finish()
        assert first.status_code == 303
        assert manual.get(owner) is None
        assert owner_rows(preview, owner) == {}          # no run, prospect, evidence, draft or claim came back
        assert "This request changed while the draft was being saved" in page(client)
        clock.now += 1
        enter(client, csrf)
        assert client.post(f"{PAGE}/draft", data={"csrf": csrf}).status_code == 303
        assert "Draft saved for your review." in page(client)
    assert len(all_drafts(preview)) == 1
    nothing_sent(env, calls)


def test_delete_all_data_during_a_save_leaves_nothing(env, monkeypatch, clock):
    client, csrf = ready(env)
    _main, preview, manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)
        finish = start_held_press(monkeypatch, client, f"{PAGE}/draft", csrf)
        try:
            [held] = preview_runs(preview)
            owner = held["owner_id"]
            clock.now += 1
            other = twin(env, client)
            other.post("/account/delete-data", data={"csrf": env.csrf(other), "confirm": "DELETE"})
        finally:
            finish()
    assert manual.get(owner) is None
    assert owner_rows(preview, owner) == {}
    nothing_sent(env, calls)

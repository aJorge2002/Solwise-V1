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
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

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
QUOTE = "We are seeking an independent evaluator for our three-year literacy programme, starting in 2099."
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
ALL_CONFIRMED = {name: "yes" for name in ("deadline", "email", "remote", "project", "solo", "free", "quote")}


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
        assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **confirm}).status_code == 303


def shown_url(client, action):
    """The URL the shown page's form posts to for ``action``: bound to the request the page displays."""
    found = re.search(rf'action="(/work/outreach/proposal-request/[0-9a-f]+/{action})"', text(client.get(PAGE)))
    assert found, f"the page shows no {action} form"
    return found.group(1)


def act(env, action, who="solo@test.co"):
    """The bound URL for ``action`` on the request ``who`` has now (what their open page would post to)."""
    entry = stores(env)[2].get(f"id-{who}")
    assert entry is not None, f"{who} has no request"
    return f"{PAGE}/{entry['id']}/{action}"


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
                         ("post", f"{PAGE}/remove"), ("post", f"{PAGE}/abc123/confirm"),
                         ("post", f"{PAGE}/abc123/draft"), ("post", f"{PAGE}/abc123/remove")):
        response = getattr(anon, method)(path, data={} if method == "post" else None)
        assert response.status_code == 302 and "/login" in response.headers["Location"], path


def test_the_posts_need_csrf_and_the_same_origin(env):
    client, csrf = ready(env)
    assert client.post(PAGE, data={"csrf": "wrong", **REQUEST}).status_code == 403
    assert client.post(PAGE, data={"csrf": csrf, **REQUEST}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert "Save and review" in page(client)   # still no request saved
    enter(client, csrf, confirm=None)
    assert client.post(act(env, "confirm"), data={"csrf": "wrong", **ALL_CONFIRMED}).status_code == 403
    assert client.post(act(env, "draft"), data={"csrf": csrf}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post(act(env, "remove"), data={"csrf": "wrong"}).status_code == 403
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
        assert client.post(act(env, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        after = page(client)
        for part in (REQUEST["buyer"], REQUEST["scope"], REQUEST["source_url"], "Up to USD 20,000",
                     "Mar 15, 2099, 5 p.m. UTC+1", "15 March 2099, 17:00 CET", EMAIL, REQUEST["instruction"], "Qualifies", "Confirmed by you",
                     ">Draft for review</button>"):
            assert part in after, part
        assert 'rel="noopener noreferrer" target="_blank"' in after
        response = client.post(act(env, "draft"), data={"csrf": csrf})
        assert response.status_code == 303 and response.headers["Location"].endswith(PAGE)
        shown = page(client)
    [draft] = all_drafts(preview)
    owner = draft["owner_id"]
    entry = manual.get(owner)
    assert set(entry["confirmed"]) == set(ALL_CONFIRMED)                # user-confirmed, with the time
    assert all(v.endswith("UTC") for v in entry["confirmed"].values())
    assert draft["status"] == "proposed"                                # waiting for human review
    opening = draft["body"].split("\n", 1)[0]
    assert opening.startswith(f'The posted request for proposals says, "{QUOTE}"')   # attributed, kept as posted
    assert "three-year" in draft["body"] and "Your website" not in draft["body"]
    assert preview.prospect(owner, draft["prospect_id"])["contact_email"] == EMAIL
    assert "Draft saved for your review. Nothing was sent or queued." in shown and "Not sent" in shown
    assert f'The posted request for proposals says, "{QUOTE}"' in shown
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
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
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
        response = client.post(act(env, "draft"), data={"csrf": csrf})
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
        response = client.post(act(env, "draft"), data={"csrf": csrf})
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
    assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 409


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
        response = client.post(act(env, "draft"), data={"csrf": csrf})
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
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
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
        response = client.post(act(env, "draft"), data={"csrf": csrf})
        assert "Needs review" in html
        assert ("Confirm: the posting lets you respond without paying for another service (a tender portal, bid "
                "credits, a membership).") in html
        assert "Draft for review</button>" not in html
        assert response.status_code == 409 and all_drafts(preview) == []
        assert client.post(act(env, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert "Qualifies" in page(client)
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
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
        response = client.post(act(env, "draft"), data={"csrf": csrf})
    assert "Needs review" in html and "so this request is excluded" in html
    assert response.status_code == 409 and all_drafts(preview) == []
    nothing_sent(env, calls)


LONG_QUOTE = ("The consultant will review the federation-wide monitoring framework, interview programme staff in four "
              "regions, and recommend practical, low-cost changes that the board can adopt within one budget cycle.")


@pytest.mark.parametrize("quote,error", [
    (LONG_QUOTE, "The quote is longer than the draft can show intact (170 characters). Enter a shorter exact excerpt"),
    ("We need an evaluator. The work is remote.", "The draft can show one sentence intact. Enter a shorter exact excerpt"),
    ("We need an independent evaluator", "End the quote where the posting's sentence ends, with its period"),
], ids=["long", "two-sentences", "no-closing-period"])
def test_a_quote_the_draft_cannot_show_intact_is_refused_not_cut(env, quote, error):
    """2026-12-17 (review): a quote the free writer would cut or change is never saved; the user is asked for a
    shorter exact excerpt instead, and the entered words are kept in the form, uncut."""
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    response = client.post(PAGE, data={"csrf": csrf, **REQUEST, "quote": quote})
    html = htmllib.unescape(text(response))
    assert response.status_code == 400 and error in html
    assert quote in html                                                # shown back whole, never shortened
    assert _owner(env) == "nobody"                                      # nothing saved
    assert all_drafts(preview) == []


def _owner(env):
    with closing(sqlite3.connect(env.app.config["OUTREACH_STORE"]().path.with_name("proposal_manual.db"))) as conn:
        row = conn.execute("SELECT owner_id FROM manual_requests").fetchone()
    return row[0] if row else "nobody"


def test_a_confirmed_quote_is_kept_verbatim_in_the_draft(env):
    """Punctuation, parentheses, numbers and hyphenated words come through exactly as entered."""
    quote = "Applicants must deliver a cross-country, mixed-methods review (two phases) by 30 June 2099."
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, quote=quote)
        html = page(client)
        assert "Qualifies" in html and quote in html                     # shown for comparison against the posting
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
    [draft] = all_drafts(preview)
    assert f'The posted request for proposals says, "{quote}"' in draft["body"]
    assert f'"{quote}."' not in draft["body"]                            # nothing added after the posted period
    nothing_sent(env, calls)


def test_a_quote_must_be_confirmed_against_the_posting(env):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, confirm={k: v for k, v in ALL_CONFIRMED.items() if k != "quote"})
        html = page(client)
        response = client.post(act(env, "draft"), data={"csrf": csrf})
    assert "Needs review" in html
    assert "Confirm: the quote above appears in the posting exactly as entered, including its punctuation." in html
    assert response.status_code == 409 and all_drafts(preview) == []
    nothing_sent(env, calls)


def test_without_a_quote_there_is_no_quote_box_to_tick(env):
    client, csrf = ready(env)
    _main, _preview, manual = stores(env)
    enter(client, csrf, quote="")                                       # ALL_CONFIRMED still posts quote=yes
    html = page(client)
    assert "The quote above appears in the posting" not in html and "Qualifies" in html
    assert "quote" not in manual.get(_owner(env))["confirmed"]


LONG_SCOPE = ("Coordinate and facilitate the Northwind regional learning series for community literacy partners, "
              "including eight virtual sessions, guest speakers and a final learnings report")


def test_a_long_scope_gives_a_complete_subject_and_a_natural_opening(env):
    """2026-12-17 (AWID scratch review): a long scope that begins with a verb gave a subject cut mid phrase and "We
    offer coordinate and facilitate ...". The manual draft now has a short complete subject, quotes the confirmed
    quote verbatim and attributed, says what the request seeks, and makes no claim about the sender's services."""
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, scope=LONG_SCOPE)
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
        shown = htmllib.unescape(page(client))
    [draft] = all_drafts(preview)
    assert draft["subject"] == f"Proposal for {REQUEST['buyer']}"      # complete, never a cut phrase
    first, ask = draft["body"].split("\n\n")
    assert first == (f'The posted request for proposals says, "{QUOTE}" I would like to send a proposal for the work '
                     "it describes: coordinate and facilitate the Northwind regional learning series for community "
                     "literacy partners, including eight virtual sessions, guest speakers and a final learnings report. "
                     "I am with Clear View Windows. We clean windows for 40 office buildings in the Central Valley.")
    assert ask == "Would a short call to confirm the scope work for you?"
    for claim in ("We offer", "We do", "we provide", "our experience"):    # the scope is never the sender's claim
        assert claim not in draft["body"]
    assert draft["status"] == "proposed" and json.loads(draft["problems"]) == []    # the copy checks ran and passed
    assert f"<strong>Subject:</strong> {draft['subject']}" in shown and "Not sent" in shown
    nothing_sent(env, calls)


def test_without_an_approved_sender_fact_the_manual_draft_stays_held(env):
    client = env.signed_in("solo@test.co")
    csrf = env.csrf(client)
    client.post("/work/outreach/sender", data={"csrf": csrf, **SENDER_FORM, "facts": ""})
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, scope=LONG_SCOPE)
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
        html = htmllib.unescape(page(client))
    [draft] = all_drafts(preview)
    assert draft["status"] == "held"
    assert json.loads(draft["problems"]) == ["Use one verified detail about them and one approved fact about you."]
    assert "Held by the copy checks:</strong> Use one verified detail about them and one approved fact about you." in html
    assert f'"{QUOTE}"' in draft["body"] and draft["subject"] == f"Proposal for {REQUEST['buyer']}"
    nothing_sent(env, calls)


def test_the_copy_checks_still_hold_a_manual_draft_that_breaks_a_rule(env):
    """The manual writer goes through the same copy checks: a scope with a banned phrase keeps the draft held."""
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, scope="Run an amazing literacy evaluation for partners")
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
    [draft] = all_drafts(preview)
    assert draft["status"] == "held" and "Remove the phrase 'amazing'." in json.loads(draft["problems"])
    nothing_sent(env, calls)


def test_manual_subjects_and_scope_phrases_stay_complete():
    from gambit.outreach.proposal_manual import FALLBACK_SUBJECT, manual_subject, manual_write
    assert manual_subject("AWID") == "Proposal for AWID"
    long_buyer = "The Northwind Regional Community Literacy and Learning Partnership Test Trust"
    assert manual_subject(long_buyer) == FALLBACK_SUBJECT == "Proposal for the posted request"
    packet = {"recipient": {"organization": "Northwind Test"}, "next_step": "a short call to confirm the scope",
              "recipient_facts": [{"evidence_id": "R1", "kind": "request", "excerpt": "We fund literacy hubs."}],
              "sender": {"business_name": "Fictional Studio", "service": "x", "facts": []}}
    acronym = manual_write(packet, buyer="Northwind Test", scope="AFM hub facilitation.")
    assert "the work it describes: AFM hub facilitation." in acronym["body"]   # an acronym keeps its capitals
    verb = manual_write(packet, buyer="Northwind Test", scope="Facilitate hub sessions")
    assert "the work it describes: facilitate hub sessions." in verb["body"] and verb["facts_used"] == ["R1"]


def test_a_draft_that_would_change_the_quote_saves_nothing_and_can_be_retried(env):
    """If the writer's text does not carry the confirmed quote intact, no draft is kept and the user is asked for a
    shorter exact excerpt; the claim is released, so a later press can still draft."""
    from unittest import mock

    from gambit.outreach import proposal_manual
    real = proposal_manual.manual_write

    def altered(packet, **kwargs):
        draft = real(packet, **kwargs)
        return {**draft, "body": draft["body"].replace("three-year", "three year")}


    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)
        with mock.patch.object(proposal_manual, "manual_write", altered):
            assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
        html = page(client)
        assert "could not show your quote exactly as posted, so nothing was saved or sent" in html
        assert all_drafts(preview) == [] and preview.runs(_owner(env)) == []
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303   # retry with the real writer
    [draft] = all_drafts(preview)
    assert f'"{QUOTE}"' in draft["body"]
    nothing_sent(env, calls)


@pytest.mark.parametrize("changes,reason", [
    ({"deadline_tz": ""}, "No time zone is entered for the deadline. Solwise does not assume one"),
    ({"deadline_time": ""}, "No submission cutoff time is entered. Solwise does not assume one"),
    ({"deadline_time": "", "deadline_tz": ""}, "No time zone is entered for the deadline."),
], ids=["no-time-zone", "no-cutoff-time", "date-only"])
def test_a_deadline_without_its_time_zone_or_cutoff_needs_review(env, changes, reason):
    """2026-12-17 (review): a manually entered deadline needs the posting's time zone and cutoff time; neither is
    inferred, even when the date is far off."""
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, **changes)
        html = page(client)
        response = client.post(act(env, "draft"), data={"csrf": csrf})
    assert "Needs review" in html and reason in html
    assert "Draft for review</button>" not in html
    assert response.status_code == 409 and all_drafts(preview) == []
    nothing_sent(env, calls)


def test_a_deadline_with_its_time_zone_and_cutoff_qualifies(env):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, deadline_date="2099-06-30", deadline_time="23:59", deadline_tz="-5",
              deadline_text="June 30, 2099 at 11:59 PM EST")
        html = page(client)
        assert "Qualifies" in html and "UTC-5" in html and "No time zone" not in html
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
    assert len(all_drafts(preview)) == 1
    nothing_sent(env, calls)


def test_the_phase_1_fixtures_keep_their_deadline_reading():
    """The time zone and cutoff rule is for manually entered requests only: the SOS fixture, published as a date with
    no time or zone, still qualifies on its replay date."""
    from gambit.outreach.proposal_fixtures import PREVIEW, REPLAY_DATE
    from gambit.outreach.proposal_requests import qualify
    sos = next(r for r in PREVIEW if r.key == "sos")
    assert sos.deadline.times == () and sos.deadline.utc_offset_hours is None
    assert qualify(sos, REPLAY_DATE).may_draft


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
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
        client.post(PAGE, data={"csrf": csrf, **REQUEST, "buyer": "Another Buyer"})
        html = page(client)
        assert "You already have a request here." in html and "Another Buyer" not in html
        assert client.post(act(env, "remove"), data={"csrf": csrf}).status_code == 303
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
        assert alice.post(act(env, "draft", "alice@test.co"), data={"csrf": alice_csrf}).status_code == 303
        assert bob.post(act(env, "draft", "bob@test.co"), data={"csrf": bob_csrf}).status_code == 303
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
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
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
        first, second, other = press_twice_at_once(env, monkeypatch, client, act(env, "draft"), csrf)
        assert first.status_code == 303 and second.status_code == 303
        assert "A draft for this request is already waiting for your review." in page(other)   # the normal reply
        assert "Draft saved for your review. Nothing was sent or queued." in page(client)
    [draft] = all_drafts(preview)
    owner = draft["owner_id"]
    assert len(preview.runs(owner)) == 1 and draft["status"] in ("proposed", "held")
    assert claims(preview) == {(owner, f"manual-{manual.get(owner)['id']}")}
    with outbound_blocked() as more:
        assert client.post(act(env, "remove"), data={"csrf": csrf}).status_code == 303   # Start over clears the claim
    assert all_drafts(preview) == [] and claims(preview) == set()
    nothing_sent(env, calls + more)


def test_a_failed_save_leaves_the_request_draftable(env, monkeypatch):
    client, csrf = ready(env)
    _main, preview, _manual = stores(env)
    fail_once(monkeypatch)
    with outbound_blocked() as calls:
        enter(client, csrf)
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
        html = page(client)
        assert "The draft could not be saved. Nothing was sent; try Draft for review again." in html
        assert ">Draft for review</button>" in html
        assert all_drafts(preview) == [] and claims(preview) == set()          # no half-saved run, claim released
        assert preview_runs(preview) == []
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303   # the retry drafts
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
        finish = start_held_press(monkeypatch, client, act(env, "draft"), csrf)
        try:
            [stale] = claim_rows(preview)
            assert stale["run_id"] is not None and stale["draft_id"] is None   # it has written its run, no draft yet
            clock.now += ReviewDraftStore.STALE_SECONDS + 1
            other = twin(env, client)
            assert other.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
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
        finish = start_held_press(monkeypatch, client, act(env, "draft"), csrf, fail_late=True)
        try:
            clock.now += ReviewDraftStore.STALE_SECONDS + 1
            other = twin(env, client)
            assert other.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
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
        finish = start_held_press(monkeypatch, client, act(env, "draft"), csrf)
        try:
            [held] = preview_runs(preview)
            owner = held["owner_id"]
            clock.now += 1
            assert twin(env, client).post(act(env, "remove"), data={"csrf": csrf}).status_code == 303
        finally:
            first = finish()
        assert first.status_code == 303
        assert manual.get(owner) is None
        assert owner_rows(preview, owner) == {}          # no run, prospect, evidence, draft or claim came back
        assert "This request changed while the draft was being saved" in page(client)
        clock.now += 1
        enter(client, csrf)
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
        assert "Draft saved for your review." in page(client)
    assert len(all_drafts(preview)) == 1
    nothing_sent(env, calls)


STALE = "This request changed in another tab or window, so nothing was saved or sent. Reload the page"


def replace_in_another_tab(env, client, csrf, **y_changes):
    """Request X is shown in this tab; in another tab of the same session the user starts over and enters request Y,
    ticking nothing. Returns X's three form URLs (as the stale tab still shows them) and Y's request id."""
    stale = {action: act(env, action) for action in ("confirm", "draft", "remove")}
    other = twin(env, client)
    assert other.post(act(env, "remove"), data={"csrf": csrf}).status_code == 303
    enter(other, csrf, confirm=None, **{"buyer": "Second Buyer Y", "source_url": "https://second-y.example/rfp",
                                        **y_changes})
    return stale, stores(env)[2].get("id-solo@test.co")["id"]


def test_every_store_and_the_outbox_are_in_this_runs_scratch_folder(env, tmp_path_factory):
    """Guards the checks below: the outreach, manual and preview databases and the outbox are in pytest's temporary
    folder for this run (conftest), never the real data folder."""
    from conftest import REAL_DATA_FOLDER
    main, preview, manual = stores(env)
    scratch, real = tmp_path_factory.getbasetemp().resolve(), REAL_DATA_FOLDER.resolve()
    for path in (main.path, preview.path, manual.path, env.outbox, env.tmp_path / "live.db"):
        full = Path(path).resolve()
        assert full.is_relative_to(scratch) and not full.is_relative_to(real), full


def test_the_store_confirms_and_removes_only_the_named_request(tmp_path):
    """Owner and request id both match in the update and the delete, so a press that read an older request changes
    nothing even if the request is replaced between the route's check and the write."""
    manual = ManualRequestStore(tmp_path / "proposal_manual.db")
    assert manual.add("id-a", {"buyer": "Y"}) and manual.add("id-b", {"buyer": "B"})
    y_id = manual.get("id-a")["id"]
    assert manual.confirm("id-a", "0123456789ab", {"email"}) is False      # an older request's id
    assert manual.delete("id-a", "0123456789ab") is False
    assert manual.confirm("id-b", y_id, {"email"}) is False                 # another owner, the same id
    assert manual.delete("id-b", y_id) is False
    assert manual.get("id-a")["confirmed"] == {} and manual.get("id-b") is not None
    assert manual.confirm("id-a", y_id, {"email"}) is True and set(manual.get("id-a")["confirmed"]) == {"email"}
    assert manual.delete("id-a", y_id) is True and manual.get("id-a") is None and manual.get("id-b") is not None


def test_stale_forms_for_a_replaced_request_change_nothing_on_the_new_one(env):
    """2026-12-17 (review): open X, replace it with Y in another tab, then press X's Confirm, Draft for review and
    Start over. Each is refused with a reload message; Y stays unconfirmed, undrafted and in place."""
    client, csrf = ready(env)
    _main, preview, manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, confirm=None)                                # request X, shown in this tab
        x_id = manual.get("id-solo@test.co")["id"]
        stale, y_id = replace_in_another_tab(env, client, csrf)
        assert y_id != x_id
        for action, data in (("confirm", {"csrf": csrf, **ALL_CONFIRMED}), ("draft", {"csrf": csrf}),
                             ("remove", {"csrf": csrf})):
            response = client.post(stale[action], data=data)
            assert response.status_code == 409, action
            assert STALE in htmllib.unescape(text(response)), action
        for action in ("confirm", "draft", "remove"):                    # a form that names no request at all
            response = client.post(f"{PAGE}/{action}", data={"csrf": csrf, **ALL_CONFIRMED})
            assert response.status_code == 409 and STALE in htmllib.unescape(text(response)), action
        y = manual.get("id-solo@test.co")
        assert y["id"] == y_id and y["fields"]["buyer"] == "Second Buyer Y"   # not removed
        assert y["confirmed"] == {}                                      # X's ticks never reached Y
        assert all_drafts(preview) == [] and preview.runs("id-solo@test.co") == []   # not drafted
        assert "Second Buyer Y" in page(client) and "Needs review" in page(client)
    nothing_sent(env, calls)


def test_the_new_requests_own_forms_still_work_after_a_stale_press(env):
    client, csrf = ready(env)
    _main, preview, manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf, confirm=None)
        stale, y_id = replace_in_another_tab(env, client, csrf)
        assert client.post(stale["confirm"], data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 409
        y_confirm, y_remove = shown_url(client, "confirm"), shown_url(client, "remove")   # the reloaded page
        assert y_id in y_confirm and y_id in y_remove
        assert client.post(y_confirm, data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert set(manual.get("id-solo@test.co")["confirmed"]) == set(ALL_CONFIRMED)
        assert "Qualifies" in page(client)
        y_draft = shown_url(client, "draft")                             # shown once Y qualifies
        assert y_id in y_draft
        assert client.post(y_draft, data={"csrf": csrf}).status_code == 303
        [draft] = all_drafts(preview)
        [run] = preview.runs("id-solo@test.co")
        assert run["inputs"]["extra_words"] == [f"preview:manual-{y_id}"]   # Y's draft, under Y's key
        assert client.post(stale["remove"], data={"csrf": csrf}).status_code == 409   # X's Start over still refused
        assert len(all_drafts(preview)) == 1 and manual.get("id-solo@test.co")["id"] == y_id
        assert client.post(y_remove, data={"csrf": csrf}).status_code == 303
        assert manual.get("id-solo@test.co") is None and all_drafts(preview) == []
    nothing_sent(env, calls)


def test_a_press_in_flight_for_a_request_replaced_meanwhile_saves_nothing(env, monkeypatch, clock):
    """X's Draft for review is writing when another tab starts over and enters Y: X's press is fenced (it saves
    nothing), Y is left as entered, and Y can then be drafted."""
    client, csrf = ready(env)
    _main, preview, manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)                                              # X, every box ticked
        finish = start_held_press(monkeypatch, client, act(env, "draft"), csrf)
        try:
            clock.now += 1
            other = twin(env, client)
            assert other.post(act(env, "remove"), data={"csrf": csrf}).status_code == 303
            enter(other, csrf, confirm=None, buyer="Second Buyer Y", source_url="https://second-y.example/rfp")
        finally:
            first = finish()
        assert first.status_code == 303
        y = manual.get("id-solo@test.co")
        assert y["fields"]["buyer"] == "Second Buyer Y" and y["confirmed"] == {}
        assert all_drafts(preview) == [] and preview.runs("id-solo@test.co") == []
        assert "This request changed while the draft was being saved" in page(client)
        clock.now += 1
        assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert client.post(act(env, "draft"), data={"csrf": csrf}).status_code == 303
        [run] = preview.runs("id-solo@test.co")
        assert run["inputs"]["extra_words"] == [f"preview:manual-{y['id']}"]
    assert len(all_drafts(preview)) == 1
    nothing_sent(env, calls)


def test_delete_all_data_during_a_save_leaves_nothing(env, monkeypatch, clock):
    client, csrf = ready(env)
    _main, preview, manual = stores(env)
    with outbound_blocked() as calls:
        enter(client, csrf)
        finish = start_held_press(monkeypatch, client, act(env, "draft"), csrf)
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

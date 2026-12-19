"""Search and match in the app (2026-12-19): Find matches → Take into review → draft POST, with injected adapters.

Demo mode, a temporary data folder, fictional pages on ``.example`` hosts served by a counting fetcher, an injected
search provider, outbound adapters blocked and counted. No network, no AI call, nothing sent.
"""

from __future__ import annotations

import html as htmllib
import re

import pytest
from proposal_discovery_fixtures import CAVEATED, write
from test_outreach_web import OutEnv, text
from test_proposal_discovery_web import folder
from test_proposal_manual_web import ALL_CONFIRMED, all_drafts, nothing_sent, ready, shown_url, stores
from test_proposal_match import PLAN_FACT
from test_proposal_requests import outbound_blocked
from test_proposal_sources import BOARD, BUYER_URL, LINES, SITE, Fetch, html

from gambit.outreach.proposal_sources import FoundStore

PAGE = "/work/outreach/proposal-match"
MANUAL = "/work/outreach/proposal-request"


@pytest.fixture
def env(tmp_path):
    e = OutEnv(tmp_path)
    e.fetch = Fetch()
    e.searches = []
    e.app.config.update(PROPOSAL_FETCH=e.fetch, PROPOSAL_SOURCES=[BOARD], PROPOSAL_WEB_SEARCH=None)
    return e


def approve(env, who, text=PLAN_FACT):
    """Add ``text`` to ``who``'s sender facts as a fact approved from the résumé (what the approve press saves)."""
    main = stores(env)[0]
    main.edit_sender_facts(f"id-{who}", lambda facts: [*facts, {"id": f"S{len(facts) + 1}", "text": text,
                                                                "approved": True, "source": "resume",
                                                                "excerpt_id": "e1"}])


def signed(env, who="solo@test.co", fact=PLAN_FACT):
    client, csrf = ready(env, who)
    if fact:
        approve(env, who, fact)
    return client, csrf


def page(client):
    return htmllib.unescape(text(client.get(PAGE)))


def search(client, csrf):
    assert client.post(f"{PAGE}/search", data={"csrf": csrf}).status_code == 303
    return page(client)


def take_form(html_, buyer_key_prefix="match-f-"):
    found = re.search(r'name="key" value="([^"]+)"><input type="hidden" name="origin" value="(\w+)">'
                      r'<input type="hidden" name="version" value="([0-9a-f]+)">', html_)
    assert found, "no take form"
    return dict(zip(("key", "origin", "version"), found.groups()))


def found_store(env):
    return FoundStore(stores(env)[0].path.with_name("proposal_found.db"))


# ------------------------------------------------------------------------------------------- the page
def test_the_page_and_every_action_are_private(env):
    client = env.app.test_client()
    assert client.get(PAGE).status_code in (302, 401)
    assert client.post(f"{PAGE}/search").status_code in (302, 400, 401, 403)
    assert client.post(f"{PAGE}/take").status_code in (302, 400, 401, 403)
    assert env.fetch.calls == []


def test_without_approved_facts_nothing_is_searched(env):
    client, csrf = ready(env)
    stores(env)[0].edit_sender_facts("id-solo@test.co", lambda facts: [{**f, "approved": False} for f in facts])
    html_ = search(client, csrf)
    assert "Approve a résumé excerpt or add a sender fact on Leads first." in html_
    assert env.fetch.calls == []


def test_the_web_stage_is_shown_as_unavailable_without_a_provider(env):
    client, csrf = signed(env)
    html_ = search(client, csrf)
    assert "The wider web search is not available: no web search provider is configured" in html_
    assert re.search(r'data-stage="web" data-status="(unavailable|skipped)"', html_)


# ------------------------------------------------------------------------------------------- the journey
def test_from_an_approved_fact_through_fallback_to_one_unsent_draft(env):
    env.app.config["PROPOSAL_WEB_SEARCH"] = lambda q: env.searches.append(q) or []
    client, csrf = signed(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        html_ = search(client, csrf)
        assert 'data-stage="saved" data-status="ran"' in html_ and 'data-stage="curated" data-status="ran"' in html_
        assert 'data-stage="web" data-status="ran"' in html_ and env.searches     # fewer than five qualified
        card = html_[html_.index("Lantern Test Fund"):]
        assert f'<span class="match-fact">{PLAN_FACT}</span>' in card             # exact, labelled, not quoted
        assert f"<q>{PLAN_FACT}</q>" not in html_
        assert "Qualifies on the checks" in card and f'href="{BUYER_URL}"' in card
        form = take_form(html_[html_.index('id="match-f-'):])
        assert client.post(f"{PAGE}/take", data={"csrf": csrf, **form}).status_code == 303
        entry = manual.get("id-solo@test.co")
        assert entry["confirmed"] == {}
        assert entry["fields"]["found_key"] == form["key"] and entry["fields"]["found_version"] == form["version"]
        assert entry["fields"]["evidence_sources"]["solo"] == BUYER_URL
        review = htmllib.unescape(text(client.get(MANUAL)))
        assert re.findall(r'type="checkbox" name="(\w+)" value="yes" checked', review) == []
        assert "Individual consultants and firms are welcome to apply." in review
        assert "the buyer's words as read from the posting by your search" in review
        assert "Draft for review</button>" not in review
        assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
        assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 303   # once only
    [draft] = all_drafts(preview)
    assert draft["status"] == "proposed" and PLAN_FACT.rstrip(".") in draft["body"]   # the approved words, unchanged
    assert preview.send_record(draft["owner_id"], draft["id"]) is None
    nothing_sent(env, calls)


def test_a_second_search_reuses_recent_pages(env):
    client, csrf = signed(env)
    search(client, csrf)
    count = len(env.fetch.calls)
    search(client, csrf)
    assert len(env.fetch.calls) == count


def test_a_failed_source_keeps_the_saved_results(env):
    write(folder(env), [CAVEATED])
    env.fetch.blocked.add(BOARD.url)
    client, csrf = signed(env)
    html_ = search(client, csrf)
    assert 'data-stage="curated" data-status="failed"' in html_
    assert "Beacon Test Network" in html_                                     # the saved stage's match is kept


def test_zero_matches_says_so(env):
    client, csrf = signed(env, fact="Restored antique pipe organs in three cathedrals.")
    assert 'id="match-none"' in search(client, csrf)


# ------------------------------------------------------------------------------------------- holds
def test_a_blocked_listing_cannot_be_taken(env):
    env.fetch.pages[BUYER_URL] = html("Strategic Plan Facilitation Consultant",
                                      [l for l in LINES if "email" not in l])
    client, csrf = signed(env)
    html_ = search(client, csrf)
    key = next(k for k in re.findall(r'id="match-(f-[0-9a-f]+)"', html_)
               if found_store(env).get("id-solo@test.co", k).buyer == "Lantern Test Fund")
    card = html_[html_.index(f'id="match-{key}"'):]
    assert "Blocked: No proposal email designated by the buyer was found." in card[:card.index("</article>")]
    assert "Take into review</button>" not in card[:card.index("</article>")]
    saved = found_store(env).get("id-solo@test.co", key)
    response = client.post(f"{PAGE}/take", data={"csrf": csrf, "key": key, "origin": "found", "version": saved.version})
    assert response.status_code == 409 and stores(env)[2].get("id-solo@test.co") is None


def test_a_caveat_on_the_list_stays_a_hold_however_relevant(env):
    write(folder(env), [CAVEATED])
    client, csrf = signed(env)
    html_ = search(client, csrf)
    card = html_[html_.index('id="match-beacon-hub-2099"'):]
    assert "Blocked: Unresolved caveat" in card[:card.index("</article>")]


def test_a_tampered_or_stale_take_changes_nothing(env):
    client, csrf = signed(env)
    form = take_form(search(client, csrf))
    assert client.post(f"{PAGE}/take", data={"csrf": csrf, **form, "version": "0" * 12}).status_code == 409
    assert client.post(f"{PAGE}/take", data={"csrf": "wrong", **form}).status_code == 403
    assert stores(env)[2].get("id-solo@test.co") is None


def test_a_removed_fact_holds_the_draft(env):
    client, csrf = signed(env)
    form = take_form(search(client, csrf))
    assert client.post(f"{PAGE}/take", data={"csrf": csrf, **form}).status_code == 303
    assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
    stores(env)[0].edit_sender_facts("id-solo@test.co", lambda facts: [f for f in facts if f["text"] != PLAN_FACT])
    review = htmllib.unescape(text(client.get(MANUAL)))
    assert f'An approved fact this match relied on is no longer approved: "{PLAN_FACT}"' in review
    entry = stores(env)[2].get("id-solo@test.co")
    assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409
    assert all_drafts(stores(env)[1]) == []


def test_a_listing_that_changed_after_it_was_taken_holds_the_draft(env):
    client, csrf = signed(env)
    form = take_form(search(client, csrf))
    assert client.post(f"{PAGE}/take", data={"csrf": csrf, **form}).status_code == 303
    assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
    store = found_store(env)
    changed = store.get("id-solo@test.co", form["key"])
    store.save("id-solo@test.co", [changed.__class__(**{**changed.__dict__, "version": "1" * 12})])
    review = htmllib.unescape(text(client.get(MANUAL)))
    assert "The listing you took from a search changed or is no longer saved." in review
    entry = stores(env)[2].get("id-solo@test.co")
    assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409


def test_a_change_during_draft_preparation_removes_the_draft_before_success(env, monkeypatch):
    from gambit.outreach import proposal_manual
    client, csrf = signed(env)
    form = take_form(search(client, csrf))
    assert client.post(f"{PAGE}/take", data={"csrf": csrf, **form}).status_code == 303
    assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
    real = proposal_manual.manual_write
    store = found_store(env)

    def changes_the_listing(packet, **kwargs):
        c = store.get("id-solo@test.co", form["key"])
        store.save("id-solo@test.co", [c.__class__(**{**c.__dict__, "version": "2" * 12})])
        return real(packet, **kwargs)

    monkeypatch.setattr(proposal_manual, "manual_write", changes_the_listing)
    response = client.post(shown_url(client, "draft"), data={"csrf": csrf})
    assert response.status_code == 409
    assert "The source changed while the draft was prepared, so the draft was removed." in htmllib.unescape(text(response))
    assert [d for d in all_drafts(stores(env)[1]) if d["status"] != "deleted"] == []


# ------------------------------------------------------------------------------------------- owners
def test_one_owners_facts_and_finds_never_reach_another(env):
    a, a_csrf = signed(env, "a@test.co")
    b, b_csrf = signed(env, "b@test.co", fact="Restored antique pipe organs in three cathedrals.")
    form = take_form(search(a, a_csrf))
    assert 'id="match-none"' in search(b, b_csrf)                              # A's fact never matches for B
    assert b.post(f"{PAGE}/take", data={"csrf": b_csrf, **form}).status_code == 409   # nor can B take A's find
    assert found_store(env).saved("id-b@test.co") == []


def test_delete_all_data_removes_this_owners_finds_only(env):
    from gambit.web.outreach_routes import delete_preview_owner
    a, a_csrf = signed(env, "a@test.co")
    b, b_csrf = signed(env, "b@test.co")
    search(a, a_csrf)
    search(b, b_csrf)
    delete_preview_owner(stores(env)[0], "id-a@test.co")
    store = found_store(env)
    assert store.saved("id-a@test.co") == [] and store.last("id-a@test.co") is None
    assert store.saved("id-b@test.co") and store.last("id-b@test.co")


def test_old_evidence_from_a_search_holds_the_draft(env):
    from dataclasses import replace
    from gambit.outreach.proposal_match import Fact
    client, csrf = signed(env)
    form = take_form(search(client, csrf))
    assert client.post(f"{PAGE}/take", data={"csrf": csrf, **form}).status_code == 303
    assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
    store = found_store(env)
    c = store.get("id-solo@test.co", form["key"])
    old = {k: Fact(v.text, v.source, "2001-01-01 09:00 UTC") for k, v in c.evidence.items()}
    store.save("id-solo@test.co", [replace(c, evidence=old)])                  # same version, read long ago
    review = htmllib.unescape(text(client.get(MANUAL)))
    assert "The listing was last read on 2001-01-01 09:00 UTC, more than 7 days ago." in review
    entry = stores(env)[2].get("id-solo@test.co")
    assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409

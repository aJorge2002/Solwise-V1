"""Semantic ranking and main-text reading in the app (2026-12-19), with injected adapters only.

A temporary data folder, fictional pages on ``.example`` hosts, an injected fake encoder (no model, no download),
outbound adapters blocked and counted. Ranking changes order and explanations only: checks, confirmations and drafts
are exactly as without it.
"""

from __future__ import annotations

import re

from test_proposal_libraries import FakeEncoder
from test_proposal_manual_web import ALL_CONFIRMED, all_drafts, nothing_sent, shown_url, stores
from test_proposal_match import PLAN_FACT
from test_proposal_match_web import MANUAL, PAGE, env, page, search, signed, take_form  # noqa: F401 (fixture)
from test_proposal_requests import outbound_blocked
from test_outreach_web import text

import html as htmllib


def test_a_page_load_never_loads_or_runs_the_model(env):
    enc = FakeEncoder()
    env.app.config["PROPOSAL_ENCODER"] = enc
    client, _ = signed(env)
    page(client)
    assert enc.calls == 0


def test_semantic_ranking_is_named_and_explained_by_approved_facts(env):
    enc = FakeEncoder()
    env.app.config["PROPOSAL_ENCODER"] = enc
    client, csrf = signed(env)
    with outbound_blocked() as calls:
        html_ = search(client, csrf)
    assert 'id="match-ranking" data-method="semantic"' in html_ and "revision 1110a24" in html_
    assert "it never changes a check" in html_
    assert enc.calls >= 1 and PLAN_FACT in enc.seen
    assert all(t == PLAN_FACT or "@" not in t for t in enc.seen)          # no account data, only facts and requests
    nothing_sent(env, calls)


def test_a_match_kept_by_meaning_alone_says_no_fact_shares_words(env):
    env.app.config["PROPOSAL_ENCODER"] = FakeEncoder()
    client, csrf = signed(env, fact="Assessed youth coaching initiatives for three grantmakers.")
    from proposal_discovery_fixtures import CLOSED, write
    from test_proposal_discovery_web import folder
    write(folder(env), [CLOSED])                                          # a closed mentoring evaluation
    html_ = search(client, csrf)
    card = html_[html_.index("Lantern Test Trust"):]
    assert "No approved fact shares words with this request." in card
    assert "Close in meaning" in card and "Blocked: The deadline has passed." in card


def test_without_the_model_the_page_says_ranking_is_by_shared_words(env):
    client, csrf = signed(env)                                            # nothing set up in the scratch data folder
    html_ = search(client, csrf)
    assert 'data-method="words"' in html_
    assert "Ranked by shared words only: the semantic model is not set up on this computer" in html_


def test_a_turned_off_encoder_is_reported_as_such(env):
    env.app.config["PROPOSAL_ENCODER"] = "semantic ranking is turned off for this test"
    client, csrf = signed(env)
    assert "Ranked by shared words only: semantic ranking is turned off for this test." in search(client, csrf)


def test_ranking_leaves_confirmations_unticked_and_the_draft_unsent(env):
    env.app.config["PROPOSAL_ENCODER"] = FakeEncoder()
    client, csrf = signed(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        html_ = search(client, csrf)
        form = take_form(html_[html_.index('id="match-f-'):])
        assert client.post(f"{PAGE}/take", data={"csrf": csrf, **form}).status_code == 303
        review = htmllib.unescape(text(client.get(MANUAL)))
        assert re.findall(r'type="checkbox" name="(\w+)" value="yes" checked', review) == []
        assert "Draft for review</button>" not in review                  # nothing drafted before confirming
        assert all_drafts(preview) == []
        assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
    [draft] = all_drafts(preview)
    assert draft["status"] == "proposed" and PLAN_FACT.rstrip(".") in draft["body"]
    assert preview.send_record(draft["owner_id"], draft["id"]) is None
    nothing_sent(env, calls)


def test_taking_a_match_kept_by_meaning_cites_that_fact_and_holds_if_it_is_removed(env):
    from proposal_discovery_fixtures import OPEN, record, write
    from test_proposal_discovery_web import folder
    fact = "Assessed youth coaching initiatives for three grantmakers."
    env.app.config["PROPOSAL_ENCODER"] = FakeEncoder()
    client, csrf = signed(env, fact=fact)
    write(folder(env), [record(OPEN, scope="Appraisal of a mentorship scheme for teenagers")])
    html_ = search(client, csrf)
    card = html_[html_.index("Harbor Test Alliance"):]
    assert "No approved fact shares words with this request." in card and "Close in meaning" in card
    form = take_form(card)
    assert client.post(f"{PAGE}/take", data={"csrf": csrf, **form}).status_code == 303
    _, _, manual = stores(env)
    entry = manual.get("id-solo@test.co")
    assert entry["fields"]["match_facts"] == [fact]
    assert entry["confirmed"] == {}                                       # nothing ticked for the user


# ------------------------------------------------------------------------------------------- required subjects (review)
SUBJECT = "Lantern Test Strategy Proposal"


def posting_with(env, *extra, aside=""):
    from test_proposal_sources import BUYER_URL, LINES
    title = "Strategic Plan Facilitation Consultant"
    body = "".join(f"<p>{line}</p>" for line in [*LINES, *extra])
    env.fetch.pages[BUYER_URL] = (f"<html><head><title>{title}</title></head><body><nav><a href='/'>Home</a></nav>"
                                  f"<aside class='sidebar'>{aside}</aside><main><article><h1>{title}</h1>{body}"
                                  "</article></main><footer>Copyright Lantern Test Fund</footer></body></html>")


def lantern(html_):
    start = html_.index('id="match-f-', html_.index("Lantern Test Fund") - 2000)
    card = html_[start:]
    return card[:card.index("</article>")]


def test_a_found_required_subject_is_used_exactly_through_review_to_an_unsent_draft(env):
    posting_with(env, f'Please use the email subject line "{SUBJECT}" for your proposal.')
    client, csrf = signed(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        card = lantern(search(client, csrf))
        assert ("Required subject, as the posting displays it (the same words and punctuation; spacing as shown on "
                f"the page): <strong>{SUBJECT}</strong>") in card and "used exactly as written" not in card
        assert "Qualifies on the checks" in card
        assert client.post(f"{PAGE}/take", data={"csrf": csrf, **take_form(card)}).status_code == 303
        entry = manual.get("id-solo@test.co")
        assert entry["fields"]["subject"] == SUBJECT and entry["confirmed"] == {}
        review = htmllib.unescape(text(client.get(MANUAL)))
        assert f"<strong>{SUBJECT}</strong> <span class=\"ui-note\">(used as the posting displays it" in review
        assert re.findall(r'type="checkbox" name="(\w+)" value="yes" checked', review) == []
        assert "Draft for review</button>" not in review                  # nothing drafted before confirming
        partial = {k: v for k, v in ALL_CONFIRMED.items() if k != "solo"}
        assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **partial}).status_code == 303
        assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409   # all still needed
        assert all_drafts(preview) == []
        assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
    [draft] = all_drafts(preview)
    assert draft["subject"] == SUBJECT                                    # the buyer's subject, never "Proposal for ..."
    assert preview.send_record(draft["owner_id"], draft["id"]) is None
    nothing_sent(env, calls)


def test_a_subject_that_could_not_be_read_exactly_blocks_drafting(env):
    posting_with(env, "Please include Lantern Test RFP in the email subject line.")
    client, csrf = signed(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        card = lantern(search(client, csrf))
        assert "could not be read exactly, so this cannot be drafted until reviewed" in card
        assert "Qualifies on the checks" not in card
        assert client.post(f"{PAGE}/take", data={"csrf": csrf, **take_form(card)}).status_code == 303
        entry = manual.get("id-solo@test.co")
        assert entry["fields"]["subject"] == "" and "Lantern Test RFP" in entry["fields"]["subject_instruction"]
        review = htmllib.unescape(text(client.get(MANUAL)))
        assert "Not read exactly." in review and "never writes another subject in its place" in review
        assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert "Draft for review</button>" not in htmllib.unescape(text(client.get(MANUAL)))
        assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409
    assert all_drafts(preview) == []                                      # no generated subject in its place
    nothing_sent(env, calls)


def test_a_paid_requirement_outside_the_main_text_still_blocks_taking(env):
    import pytest
    pytest.importorskip("trafilatura")
    posting_with(env, aside="<p>Important: all bidders must pay a $50 registration fee to submit a proposal.</p>")
    client, csrf = signed(env)
    card = lantern(search(client, csrf))
    assert "Blocked: Responding requires paying for another service." in card and "Take into review</button>" not in card
    assert "read outside the posting text used, on" in card
    from test_proposal_match_web import found_store
    key = re.search(r'id="match-(f-[0-9a-f]+)"', card)[1]
    saved = found_store(env).get("id-solo@test.co", key)
    response = client.post(f"{PAGE}/take", data={"csrf": csrf, "key": key, "origin": "found", "version": saved.version})
    assert response.status_code == 409 and stores(env)[2].get("id-solo@test.co") is None


# ------------------------------------------------------------------------------------------- structured postings (review)
def structured_posting(env, extra=""):
    """The buyer's page publishes the request as a schema.org JobPosting whose description qualifies on its own;
    ``extra`` is posting-specific text elsewhere on the page."""
    import json
    from test_proposal_sources import BUYER_URL, LINES
    title = "Strategic Plan Facilitation Consultant"
    description = "".join(f"<p>{line}</p>" for line in LINES if not line.startswith("Issued by"))
    ld = {"@context": "https://schema.org", "@type": "JobPosting", "title": title, "description": description,
          "hiringOrganization": {"@type": "Organization", "name": "Lantern Test Fund"}}
    env.fetch.pages[BUYER_URL] = (f'<html><head><title>{title}</title><script type="application/ld+json">'
                                  f"{json.dumps(ld)}</script></head><body><nav><a href='/'>Home</a> <a href='/submit'>"
                                  f"Submit a proposal</a></nav><main><h1>{title}</h1>{description}{extra}</main>"
                                  "<footer>Value Membership $9.99 a month</footer></body></html>")
    return BUYER_URL


def test_a_structured_posting_with_nothing_else_qualifies(env):
    structured_posting(env)
    client, csrf = signed(env)
    assert "Qualifies on the checks" in lantern(search(client, csrf))     # navigation and adverts change nothing


def test_a_paid_requirement_outside_a_structured_description_blocks_even_a_direct_take(env):
    from test_proposal_match_web import found_store
    url = structured_posting(env, "<p>All bidders must pay a $50 registration fee to submit a proposal.</p>")
    client, csrf = signed(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        card = lantern(search(client, csrf))
        assert "Blocked: Responding requires paying for another service." in card
        assert f"read outside the posting text used, on {url}" in card and "Take into review</button>" not in card
        key = re.search(r'id="match-(f-[0-9a-f]+)"', card)[1]
        saved = found_store(env).get("id-solo@test.co", key)
        for version in (saved.version, "0" * 12):                         # the shown version, then a forged one
            response = client.post(f"{PAGE}/take", data={"csrf": csrf, "key": key, "origin": "found", "version": version})
            assert response.status_code == 409
        assert manual.get("id-solo@test.co") is None
        assert client.post(f"{MANUAL}/abc123/draft", data={"csrf": csrf}).status_code in (303, 409)
    assert all_drafts(preview) == []
    nothing_sent(env, calls)


def test_a_subject_outside_a_structured_description_is_shown_in_review_and_refuses_drafting(env):
    url = structured_posting(env, '<p>Proposals must use the subject line "Lantern Plan 2099".</p>')
    client, csrf = signed(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        card = lantern(search(client, csrf))
        assert "Qualifies on the checks" not in card and "could not be read exactly" in card
        assert client.post(f"{PAGE}/take", data={"csrf": csrf, **take_form(card)}).status_code == 303
        entry = manual.get("id-solo@test.co")
        assert entry["fields"]["subject"] == "" and "Lantern Plan 2099" in entry["fields"]["subject_instruction"]
        assert any(f"read outside the posting text used, on {url}" in x for x in entry["fields"]["search_review"])
        review = htmllib.unescape(text(client.get(MANUAL)))
        assert 'id="manual-search-review"' in review and "Lantern Plan 2099" in review
        assert re.findall(r'type="checkbox" name="(\w+)" value="yes" checked', review) == []
        assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409   # before ticking
        assert client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 303
        assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409   # and after
    assert all_drafts(preview) == []                                      # never a generated subject in its place
    nothing_sent(env, calls)


def test_a_second_email_outside_a_structured_description_is_carried_into_review(env):
    url = structured_posting(env, "<p>Proposals may also be emailed to bids@lantern-test.example.</p>")
    client, csrf = signed(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        card = lantern(search(client, csrf))
        assert "Qualifies on the checks" not in card and "bids@lantern-test.example" in card
        assert client.post(f"{PAGE}/take", data={"csrf": csrf, **take_form(card)}).status_code == 303
        entry = manual.get("id-solo@test.co")
        review = htmllib.unescape(text(client.get(MANUAL)))
        flagged = review[review.index('id="manual-search-review"'):]
        assert "bids@lantern-test.example" in flagged and f"read outside the posting text used, on {url}" in flagged
        assert entry["confirmed"] == {}
        assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409   # nothing ticked
    assert all_drafts(preview) == []
    nothing_sent(env, calls)


# ------------------------------------------------------------------------------------------- deployment (2026-12-19)
def test_a_search_past_its_reading_time_limit_keeps_the_saved_results(env):
    from proposal_discovery_fixtures import CAVEATED, write
    from test_proposal_discovery_web import folder
    write(folder(env), [CAVEATED])
    env.app.config["PROPOSAL_FETCH_SECONDS"] = 1e-9                       # already over when the first page is read
    client, csrf = signed(env)
    html_ = search(client, csrf)
    assert env.fetch.calls == []                                          # nothing was read past the limit
    assert "Beacon Test Network" in html_                                 # the saved stage's results are kept
    assert "time limit" in html_


def test_the_model_warm_up_runs_only_when_asked_and_reports_in_the_log(tmp_path, monkeypatch, caplog):
    import logging
    from test_outreach_web import OutEnv
    monkeypatch.delenv("GAMBIT_SEMANTIC_PRELOAD", raising=False)
    started = []
    import threading
    real = threading.Thread

    def spy(*a, **k):
        started.append(k.get("name"))
        return real(*a, **k)
    monkeypatch.setattr(threading, "Thread", spy)
    OutEnv(tmp_path / "off")
    assert "semantic-warm-up" not in started
    monkeypatch.setenv("GAMBIT_SEMANTIC_PRELOAD", "1")
    with caplog.at_level(logging.INFO):
        OutEnv(tmp_path / "on")
        for t in threading.enumerate():
            if t.name == "semantic-warm-up":
                t.join(10)
    assert "semantic-warm-up" in started
    assert any("semantic ranking not ready: the semantic model is not set up" in r.getMessage() for r in caplog.records)


def test_two_searches_run_together_and_a_third_is_turned_away_at_once(env):
    import threading
    gate, inside = threading.Event(), threading.Semaphore(0)
    real = env.fetch

    def held(url):                         # each running search waits here until the test lets it go
        inside.release()
        assert gate.wait(20)
        return real(url)
    env.app.config["PROPOSAL_FETCH"] = held
    users = [signed(env, f"user{i}@test.co") for i in range(3)]
    codes: list[int] = []

    def run(client, csrf):
        codes.append(client.post(f"{PAGE}/search", data={"csrf": csrf}).status_code)
    running = [threading.Thread(target=run, args=users[i]) for i in range(2)]
    for t in running:
        t.start()
    assert inside.acquire(timeout=20) and inside.acquire(timeout=20)     # both are reading pages now
    calls_before = len(real.calls)
    client, csrf = users[2]
    assert client.post(f"{PAGE}/search", data={"csrf": csrf}).status_code == 303
    assert "Other searches are running right now. Try again in a minute. Nothing was sent." in page(client)
    assert len(real.calls) == calls_before                                # the third read nothing
    gate.set()
    for t in running:
        t.join(20)
    assert codes == [303, 303]
    for c, _ in users[:2]:
        assert "Search finished. Nothing was sent." in page(c)
    assert "Search finished. Nothing was sent." in search(client, csrf)   # a slot is free again

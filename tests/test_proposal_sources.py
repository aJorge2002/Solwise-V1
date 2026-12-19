"""Stages 2 and 3 of search and match (2026-12-19): curated sources and the wider web, with injected fetch and search.

Fictional pages on ``.example`` hosts only. The fetcher is a dictionary that counts every call, so caching, call
counts, deduplication, failures and the unavailable web stage are checked with no network and no AI call.
"""

from __future__ import annotations

from datetime import date

import pytest
from test_proposal_match import PLAN_FACT, cand, sender, stage
from proposal_discovery_fixtures import CAVEATED

from gambit.outreach.htmlparse import parse
from gambit.outreach.proposal_match import Capabilities, eligibility, find_matches
from gambit.outreach.proposal_sources import (FoundStore, Source, curated_stage, extract_posting, web_stage)
from gambit.research.safe_fetch import FetchBlocked, FetchedPage

ON = date(2098, 12, 20)
BOARD = Source("board", "Test Board", "https://board.example/rfps", ("general",), "html_listing", "Follow the link.")
STRATEGY_ONLY = Source("niche", "Niche Board", "https://niche.example/rfps", ("falconry",), "html_listing", "-")
MANUAL = Source("closed", "Members Board", "https://members.example/rfps", ("general",), "manual", "Needs a login.")
BUYER_URL = "https://lantern-test.example/rfp"
LINES = ["Issued by: Lantern Test Fund",
         "Lantern Test Fund seeks a consultant to facilitate a strategic plan with staff and board.",
         "This is a remote engagement; work can be done from anywhere in the United States.",
         "Individual consultants and firms are welcome to apply.",
         "Deliverables include a board retreat and a written three-year plan over a 4-month engagement.",
         "Proposals are due January 18, 2099 at 5:00 PM PST.",
         "Please email your proposal to rfp@lantern-test.example.",
         "Budget: not to exceed $30,000."]


def html(title, lines=(), links=()):
    body = "".join(f"<p>{line}</p>" for line in lines)
    body += "".join(f'<p><a href="{href}">{text}</a></p>' for href, text in links)
    return f"<html><head><title>{title}</title></head><body><h1>{title}</h1>{body}</body></html>"


SITE = {
    BOARD.url: html("Requests", links=[("/rfps/123", "RFP: Strategic plan facilitation consultant"),
                                       ("/rfps/123", "RFP: Strategic plan facilitation consultant"),
                                       ("/jobs/9", "Bookkeeper wanted"),
                                       ("/rfps/77", "RFP: Strategic plan refresh for a test museum")]),
    "https://board.example/rfps/123": html("Strategic Plan Facilitation Consultant",
                                           ["Issued by: Lantern Test Fund", "A summary of a request."],
                                           [(BUYER_URL, "View the full RFP")]),
    "https://board.example/rfps/77": html("Strategic Plan Refresh", [
        "Issued by: Willow Test Museum", "Willow Test Museum wants a strategic plan refresh.",
        "Proposals are due January 20, 2099 at noon EST.", "Send proposals to bids@willow-test.example."]),
    BUYER_URL: html("Strategic Plan Facilitation Consultant", LINES),
}


class Fetch:
    def __init__(self, pages=SITE, blocked=()):
        self.pages, self.blocked, self.calls = dict(pages), set(blocked), []

    def __call__(self, url):
        self.calls.append(url)
        if url in self.blocked or url not in self.pages:
            raise FetchBlocked("robots", "The site's robots.txt does not allow this page.")
        return FetchedPage(url, self.pages[url])


def caps():
    return Capabilities.from_sender(sender(PLAN_FACT))


def read(lines, url=BUYER_URL, title="Strategic Plan Facilitation Consultant", listing=False):
    return extract_posting(parse(url, html(title, lines)), url, "2098-12-20 10:00 UTC", origin="web",
                           source_name="Test", listing=listing)


# ------------------------------------------------------------------------------------------- reading a posting
def test_a_posting_is_read_from_its_own_words_with_a_source_and_time_per_fact():
    c = read(LINES)
    assert c.buyer == "Lantern Test Fund" and c.fields["email"] == "rfp@lantern-test.example"
    assert c.fields["instruction"] == "Please email your proposal to rfp@lantern-test.example."
    assert (c.fields["deadline_date"], c.fields["deadline_time"], c.fields["deadline_tz"]) == ("2099-01-18", "17:00", "-8")
    assert c.evidence["solo"].text == "Individual consultants and firms are welcome to apply."
    assert c.evidence["project"].text.startswith("Deliverables include a board retreat")   # not the remote sentence
    assert all(f.source == BUYER_URL and f.checked_at == "2098-12-20 10:00 UTC" for f in c.evidence.values())
    assert c.missing == () and c.conflicts == () and eligibility(c, ON).status == "qualifying"


@pytest.mark.parametrize("change, expect", [
    (lambda ls: ls + ["Some meetings are in-person at our office."], "remote work, but also"),
    (lambda ls: ls + ["Firms only: no individual applicants."], "individual eligibility, but also"),
    (lambda ls: ls + ["You may also email your proposal to grants@lantern-test.example."], "more than one proposal email"),
    (lambda ls: [l.replace("PST", "Pacific time") for l in ls], "standard or daylight"),
    (lambda ls: ls + ["Proposals are due February 2, 2099 at 5:00 PM PST."], "two different deadline dates"),
    (lambda ls: ls + ["Register on our supplier portal before you respond."], "registration or portal"),
])
def test_conflicting_evidence_is_recorded_as_needs_review(change, expect):
    c = read(change(list(LINES)))
    e = eligibility(c, ON)
    assert e.status in ("needs_review", "blocked") and any(expect in r for r in e.review + e.blockers)


def test_missing_evidence_is_never_filled_in():
    c = read([l for l in LINES if "email" not in l and "Individual" not in l and "PST" not in l])
    assert c.fields["email"] == "" and c.fields["deadline_date"] == "" and "solo" not in c.evidence
    e = eligibility(c, ON)
    assert e.status == "blocked" and "No proposal email designated by the buyer was found." in e.blockers
    assert "The posting does not show a deadline with its time and time zone." in e.review


def test_a_page_without_a_buyer_is_not_a_posting():
    assert read(LINES[1:]) is None


def test_a_fee_to_respond_blocks_it():
    c = read(LINES + ["A $50 bid fee is required with each proposal."])
    assert "Responding requires paying for another service." in eligibility(c, ON).blockers


def test_a_listing_page_is_marked_unless_its_email_is_the_buyers_own_domain():
    assert read(LINES, url="https://board.example/rfps/9", listing=True).notes      # board host, buyer's email
    assert read(LINES, listing=True).notes == ()                                    # email on the page's own domain


# ------------------------------------------------------------------------------------------- curated sources
def test_curated_sources_follow_listings_to_the_buyers_posting_and_skip_what_does_not_apply():
    fetch = Fetch()
    _, _, run = curated_stage(fetch, [BOARD, STRATEGY_ONLY, MANUAL])
    found = run(caps(), ON)
    assert MANUAL.url not in fetch.calls and STRATEGY_ONLY.url not in fetch.calls   # manual or unrelated: never read
    assert "https://board.example/jobs/9" not in fetch.calls                         # not a request
    assert fetch.calls.count("https://board.example/rfps/123") == 1                  # deduplicated link
    lantern = next(c for c in found if c.buyer == "Lantern Test Fund")
    assert lantern.fields["source_url"] == BUYER_URL and lantern.notes == ()          # the buyer's own posting
    assert eligibility(lantern, ON).status == "qualifying"
    willow = next(c for c in found if c.buyer == "Willow Test Museum")
    assert any("listing page" in n for n in willow.notes)                            # no buyer page to follow


def test_a_source_category_never_verifies_a_request():
    remote_board = Source("remote", "Remote Board", BOARD.url, ("general", "remote"), "html_listing", "-")
    pages = {**SITE, BUYER_URL: html("Strategic Plan Facilitation Consultant",
                                     [l for l in LINES if "remote" not in l])}
    found = curated_stage(Fetch(pages), [remote_board])[2](caps(), ON)
    lantern = next(c for c in found if c.buyer == "Lantern Test Fund")
    assert "remote" not in lantern.evidence and eligibility(lantern, ON).status == "needs_review"


def test_recent_pages_are_reused_from_the_cache(tmp_path):
    store, fetch = FoundStore(tmp_path / "found.db"), Fetch()
    run = curated_stage(store.fetcher(fetch), [BOARD])[2]
    first = run(caps(), ON)
    count = len(fetch.calls)
    again = run(caps(), ON)
    assert len(fetch.calls) == count and [c.key for c in again] == [c.key for c in first]


def test_a_blocked_source_is_reported_and_the_others_still_read():
    fetch = Fetch(blocked={"https://board.example/rfps/77"})
    found = curated_stage(fetch, [BOARD])[2](caps(), ON)
    assert [c.buyer for c in found] == ["Lantern Test Fund"]
    with pytest.raises(RuntimeError):
        curated_stage(Fetch(blocked={BOARD.url}), [BOARD])[2](caps(), ON)


# ------------------------------------------------------------------------------------------- the wider web
def test_without_a_provider_the_web_stage_is_unavailable_and_fetches_nothing():
    fetch = Fetch()
    out = find_matches(caps(), [stage("saved", []), web_stage(None, fetch)], on=ON, target=1)
    assert out.stages[1].status == "unavailable" and "No web search provider" in out.stages[1].note
    assert fetch.calls == []


def test_web_results_are_followed_and_new_sources_proposed_for_review(tmp_path):
    store, fetch, queries = FoundStore(tmp_path / "found.db"), Fetch(), []

    def search(q):
        queries.append(q)
        return [{"url": "https://board.example/rfps/123", "title": "RFP"}, {"url": "javascript:alert(1)"}]

    found = web_stage(search, fetch, store, "id-a")[2](caps(), ON)
    assert 1 <= len(queries) <= 4 and all("request for proposals" in q for q in queries)
    assert {c.buyer for c in found} == {"Lantern Test Fund"}
    assert [p["host"] for p in store.proposed("id-a")] == ["lantern-test.example"] and store.proposed("id-b") == []


def test_the_full_fallback_runs_each_stage_once_and_keeps_counts():
    fetch, searches = Fetch(), []
    blocked = cand(CAVEATED)
    stages = [stage("saved", [blocked]), curated_stage(fetch, [BOARD]),
              web_stage(lambda q: searches.append(q) or [], fetch)]
    out = find_matches(caps(), stages, on=ON, target=3)
    assert [(s.name, s.status) for s in out.stages] == [("saved", "ran"), ("curated", "ran"), ("web", "ran")]
    assert out.stages[1].found == 2 and out.qualifying == 1 and searches
    assert out.matches[0].candidate.buyer == "Lantern Test Fund"


# ------------------------------------------------------------------------------------------- the store
def test_found_requests_are_kept_per_owner_and_deleted_with_the_owner(tmp_path):
    store = FoundStore(tmp_path / "found.db")
    c = read(LINES)
    store.save("id-a", [c])
    assert [x.key for x in store.saved("id-a")] == [c.key] and store.saved("id-b") == []
    assert store.get("id-a", c.key).evidence["solo"].source == BUYER_URL and store.get("id-b", c.key) is None
    store.remember("id-a", {"n": 1})
    store.delete_owner("id-a")
    assert store.saved("id-a") == [] and store.last("id-a") is None


def test_an_unreadable_saved_row_is_left_out(tmp_path):
    import sqlite3
    store = FoundStore(tmp_path / "found.db")
    store.save("id-a", [read(LINES)])
    with sqlite3.connect(store.path) as conn:
        conn.execute("INSERT INTO found VALUES ('id-a', 'bad', '{not json', 'x', 0)")
    assert len(store.saved("id-a")) == 1

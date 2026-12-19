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
    assert read([line.replace("Lantern Test Fund seeks", "We seek") for line in LINES[1:]]) is None


# ------------------------------------------------------------------- review findings on PR #153 (2026-12-18)
def test_a_buyer_named_only_in_the_opening_sentence_is_read_and_held_for_review():
    c = read(LINES[1:])                                     # no "Issued by:" label and no structured data
    assert c is not None and c.buyer == "Lantern Test Fund"
    status = eligibility(c, ON)
    assert status.status == "needs_review" and any("not from a labeled field" in r for r in status.review)


@pytest.mark.parametrize("line", ["Proposals should state the consultant's daily fee and expenses.",
                                  "There is no application fee to respond.",
                                  "Please do not purchase materials before the contract is signed.",
                                  "A paid membership is not required to apply."])
def test_a_fee_word_that_is_not_a_cost_to_respond_does_not_block(line):
    c = read(LINES + [line])
    assert c.fields["paid"] == "" and eligibility(c, ON).status == "qualifying"


@pytest.mark.parametrize("line", ["A $50 bid fee is required, though a site visit is not required.",
                                  "A $50 bid fee applies with no exceptions for late payment."])
def test_a_real_cost_to_respond_is_not_cancelled_by_other_words_in_the_sentence(line):
    assert "Responding requires paying for another service." in eligibility(read(LINES + [line]), ON).blockers


def test_an_unclear_cost_to_respond_is_held_for_review_not_blocked():
    c = read(LINES + ["Membership in the Test Network is required to submit a proposal."])
    status = eligibility(c, ON)
    assert status.status == "needs_review" and not status.blockers and "free" not in c.evidence
    assert any("may need a paid service" in r for r in status.review)


def test_a_questions_inbox_is_never_the_proposal_email():
    no_proposal_email = [l for l in LINES if "rfp@" not in l]
    c = read(no_proposal_email + ["Send questions about the proposal to questions@lantern-test.example."])
    assert c.fields["email"] == "" and "No proposal email designated by the buyer was found." in eligibility(c, ON).blockers
    assert any("questions@lantern-test.example" in n and "not where proposals go" in n for n in c.notes)
    both = read(LINES + ["Questions may be emailed to questions@lantern-test.example by January 5, 2099."])
    assert both.fields["email"] == "rfp@lantern-test.example" and eligibility(both, ON).status == "qualifying"
    split = read(no_proposal_email + ["Submit proposals to rfp@lantern-test.example; send questions to "
                                      "questions@lantern-test.example."])
    assert split.fields["email"] == "rfp@lantern-test.example" and split.conflicts == ()


def test_one_sentence_naming_the_inbox_for_proposals_and_questions_is_held_for_review():
    c = read([l for l in LINES if "rfp@" not in l] + ["Submit proposals and any questions to rfp@lantern-test.example."])
    status = eligibility(c, ON)
    assert c.fields["email"] == "rfp@lantern-test.example" and status.status == "needs_review"
    assert any("for proposals and for questions" in r for r in status.review)


def test_a_questions_deadline_is_never_the_proposal_deadline():
    c = read([LINES[0], "Questions are due by January 5, 2099 at 5:00 PM PST.", *LINES[1:]])
    assert c.fields["deadline_date"] == "2099-01-18" and c.conflicts == ()
    only_questions = read([l for l in LINES if "Proposals are due" not in l]
                          + ["Questions are due by January 5, 2099 at 5:00 PM PST."])
    assert only_questions.fields["deadline_date"] == "" and "deadline" in only_questions.missing
    mixed = read([l for l in LINES if "Proposals are due" not in l]
                 + ["Questions are due January 5, 2099 and proposals are due January 18, 2099 at 5:00 PM PST."])
    assert mixed.fields["deadline_date"] == "" and eligibility(mixed, ON).status == "needs_review"
    assert any("deadline for questions and for proposals" in x for x in mixed.conflicts)


def test_an_off_site_apply_link_is_not_assumed_to_be_the_buyers_own_page():
    listing_url, ats = "https://board.example/rfps/123", "https://apply-host.example/jobs/55"
    pages = {**SITE, listing_url: html("Strategic Plan Facilitation Consultant",
                                       ["Issued by: Lantern Test Fund", "A summary of a request."], [(ats, "Apply")]),
             ats: html("Strategic Plan Facilitation Consultant", LINES)}
    found = curated_stage(Fetch(pages), [BOARD])[2](caps(), ON)
    lantern = next(c for c in found if c.buyer == "Lantern Test Fund")
    assert lantern.fields["source_url"] == ats and lantern.fields["found_via"] == listing_url
    assert all(f.source == ats for f in lantern.evidence.values())                  # each fact keeps its own page
    status = eligibility(lantern, ON)
    assert status.status == "needs_review" and any("not shown to be the buyer's own" in r for r in status.review)


class Broken(Fetch):
    """A fetcher whose one page raises an error no reader expects (a malformed or unexpected posting)."""

    def __init__(self, broken, **kw):
        super().__init__(**kw)
        self.broken = broken

    def __call__(self, url):
        if url == self.broken:
            self.calls.append(url)
            raise KeyError("unexpected")
        return super().__call__(url)


def test_one_posting_that_fails_never_loses_the_other_results():
    found = curated_stage(Broken("https://board.example/rfps/77"), [BOARD])[2](caps(), ON)
    assert [c.buyer for c in found] == ["Lantern Test Fund"]
    out = find_matches(caps(), [curated_stage(Broken(BUYER_URL), [BOARD])], on=ON, target=5)
    assert out.stages[0].status == "ran" and {m.candidate.buyer for m in out.matches} >= {"Willow Test Museum"}
    web = web_stage(lambda q: [{"url": "https://board.example/rfps/77"}, {"url": "https://board.example/rfps/123"}],
                    Broken("https://board.example/rfps/77"))[2](caps(), ON)
    assert "Lantern Test Fund" in {c.buyer for c in web}


def test_an_address_with_an_underscore_is_read_whole():
    c = read([l for l in LINES if "rfp@" not in l] + ["Please email your proposal to plan_rfp@lantern-test.example."])
    assert c.fields["email"] == "plan_rfp@lantern-test.example" and eligibility(c, ON).status == "qualifying"


def test_a_fresh_read_replaces_the_saved_copy_of_the_same_posting(tmp_path):
    from dataclasses import replace
    old = read([l for l in LINES if "Proposals are due" not in l] + ["Proposals are due January 1, 2099 at 5:00 PM PST."])
    fresh = read(LINES)
    out = find_matches(caps(), [stage("saved", [replace(old, origin="saved")]), stage("curated", [fresh])],
                       on=ON, target=5)
    assert len(out.matches) == 1 and out.matches[0].candidate.origin == "web" and out.matches[0].stage == "curated"
    assert out.matches[0].candidate.fields["deadline_date"] == "2099-01-18"


def test_a_saved_copy_older_than_a_week_does_not_count_and_is_read_again(tmp_path):
    now = [1_000_000_000.0]
    store = FoundStore(tmp_path / "found.db", clock=lambda: now[0])
    store.save("id-a", [read(LINES)])
    assert eligibility(store.saved("id-a")[0], ON).status == "qualifying"          # a recent copy still counts
    now[0] += 8 * 86400
    stale = store.saved("id-a")[0]
    assert eligibility(stale, ON).status == "needs_review" and any("read afresh" in n for n in stale.notes)
    fetch = Fetch()
    out = find_matches(caps(), [stage("saved", [stale]), curated_stage(fetch, [BOARD])], on=ON, target=1)
    assert out.stages[1].status == "ran" and fetch.calls                             # the stale copy did not stop it
    lantern = next(m for m in out.matches if m.candidate.buyer == "Lantern Test Fund")
    assert lantern.candidate.origin == "curated" and lantern.eligibility.status == "qualifying"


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


# ------------------------------------------------- curated-source fixes from the live check (2026-12-18)
import json as _json

from gambit.outreach.proposal_match import StageFailed
from gambit.outreach.proposal_sources import SOURCES, posting_view

JOB_HOST = "https://jobs-board.example"
JOB_URL = f"{JOB_HOST}/jobdescription.aspx?job_id=501"
JOB_DESCRIPTION = ("<div><strong>Lantern Test Fund</strong></div><div>Terms of Reference: Individual Consultants</div>"
                   "<p>Lantern Test Fund seeks a consultant to facilitate a strategic plan with staff and board.</p>"
                   "<p>This is a remote engagement; work can be done from anywhere in the United States.</p>"
                   "<p>Deliverables include a board retreat and a written three-year plan over a 4-month engagement.</p>"
                   "<p>Inquiries regarding this request should be directed by email before 5:00 PM PST on January 5, "
                   "2099 to rfp@lantern-test.example with the subject Questions.</p>"
                   "<p>All applications must be submitted by email before 5:00 PM PST on January 18, 2099 to "
                   "rfp@lantern-test.example.</p>")


def job_page(description=JOB_DESCRIPTION, trailing="}", escaped=False, org=True):
    """A fictional board posting page: site menus, a membership offer and other listings around a JobPosting."""
    node = {"@context": "https://schema.org", "@type": "JobPosting", "title": "Strategic Plan Facilitation Consultant",
            "description": description.replace("<", "&lt;").replace(">", "&gt;") if escaped else description,
            "validThrough": "2099-01-18"}
    if org:
        node["hiringOrganization"] = {"@type": "Organization", "name": "Lantern Test Fund"}
    chrome = ["Jobseekers: Login | Register", "Subscribe to Value Membership to get access to similar jobs and apply.",
              "Finance Officer, Other Test Org. Location: Test City. Apply by: 01 Jan 2099",
              "Strategic Plan Facilitation Consultant, Lantern Test Fund (Test Country)"]
    body = "".join(f"<p>{c}</p>" for c in chrome) + description
    return (f'<html><head><title>Strategic Plan Facilitation Consultant, Lantern Test Fund | Jobs Board</title>'
            f'<script type="application/ld+json">{_json.dumps(node)}{trailing}</script></head><body>{body}</body></html>')


def read_view(raw, url=JOB_URL, listing=True):
    view = posting_view(parse(url, raw), raw)
    return extract_posting(view, url, "2098-12-20 10:00 UTC", origin="curated", source_name="Jobs Board",
                           listing=listing)


@pytest.mark.parametrize("escaped", [False, True])
def test_a_job_posting_is_read_from_its_own_description_not_the_site_around_it(escaped):
    c = read_view(job_page(escaped=escaped))          # the JSON-LD has a stray "}" after it, as seen live
    assert c.buyer == "Lantern Test Fund" and c.fields["scope"] == "Strategic Plan Facilitation Consultant"
    assert c.fields["email"] == "rfp@lantern-test.example" and "applications must be submitted" in c.fields["instruction"]
    assert c.fields["deadline_date"] == "2099-01-18" and c.fields["deadline_tz"] == "-8"   # not the questions date
    assert c.fields["source_url"] == JOB_URL and all(f.source == JOB_URL for f in c.evidence.values())
    assert not any("paid service" in x for x in c.conflicts) and c.fields["paid"] == ""    # the site's upsell is not read
    assert not any("Apply by" in f.text for f in c.evidence.values())                     # nor its other listings
    # Read on a board, not the buyer's own site: held for review, never qualifying on its own.
    assert eligibility(c, ON).status == "needs_review"


def test_a_posting_named_in_an_ambiguous_time_zone_keeps_the_deadline_for_review():
    c = read_view(job_page(JOB_DESCRIPTION.replace("PST", "Pacific Time")), listing=False)
    assert c.fields["deadline_tz"] == "" and "deadline" in c.missing
    assert any("standard or daylight" in x for x in c.conflicts) and eligibility(c, ON).status == "needs_review"


def test_a_page_whose_structured_data_has_no_description_is_read_as_a_page():
    raw = job_page(description="")
    view = posting_view(parse(JOB_URL, raw), raw)
    assert view.title.endswith("| Jobs Board") and view.jsonld   # unchanged page, structured data still kept
    assert read_view(job_page(org=False)).buyer == "Lantern Test Fund"   # buyer read from the opening sentence
    assert any("not from a labeled field" in n for n in read_view(job_page(org=False)).notes)


BOARD2 = Source("jobs", "Jobs Board", f"{JOB_HOST}/", ("general",), "html_listing", "-",
                posting_link=rf"^{JOB_HOST}/jobdescription\.aspx\?job_id=\d+$")


def board_site(**extra):
    home = html("Jobs", links=[("/valuemembership.aspx", "Individual Consultant (Value Members only)"),
                               ("/jobdescription.aspx?job_id=501", "Strategic Plan Facilitation Consultant"),
                               ("/jobdescription.aspx?job_id=502", "Finance Officer"),
                               ("javascript:__doPostBack('grd$ctl02')", "Strategic plan consultant (postback)")])
    return {BOARD2.url: home, JOB_URL: job_page(), **extra}


def test_only_addresses_matching_a_sources_posting_pattern_are_followed():
    fetch = Fetch(board_site())
    found = curated_stage(fetch, [BOARD2])[2](caps(), ON)
    assert [c.buyer for c in found] == ["Lantern Test Fund"]
    assert f"{JOB_HOST}/valuemembership.aspx" not in fetch.calls                  # members-only: never followed
    assert f"{JOB_HOST}/jobdescription.aspx?job_id=502" not in fetch.calls        # not a consultancy or request
    assert found.notes == ["Jobs Board: 1 of 1 relevant posting read."]


def test_each_source_says_what_happened_and_working_sources_keep_their_results():
    empty = Source("empty", "Empty Board", "https://empty.example/", ("general",), "html_listing", "-")
    staff = Source("staff", "Staff Board", "https://staff.example/", ("general",), "html_listing", "-",
                   posting_link=r"^https://staff\.example/job/\d+$")
    junk = Source("junk", "Junk Board", "https://junk.example/", ("general",), "html_listing", "-")
    pages = {**board_site(), "https://empty.example/": html("Nothing here"),
             "https://staff.example/": html("Jobs", links=[("/job/1", "Office Manager")]),
             "https://junk.example/": html("Requests", links=[("/rfp/1", "RFP: Strategic plan consultant")]),
             "https://junk.example/rfp/1": html("Strategic Plan Consultant", ["No buyer is named on this page."])}
    refused = Source("refused", "Refusing Board", "https://refused.example/", ("general",), "html_listing", "-")
    out = find_matches(caps(), [curated_stage(Fetch(pages, blocked={refused.url}), [refused, empty, staff, junk, BOARD2])],
                       on=ON, target=5)
    report = out.stages[0]
    assert report.status == "ran" and [m.candidate.buyer for m in out.matches] == ["Lantern Test Fund"]
    assert "Refusing Board: the listing page was not read: The site's robots.txt does not allow this page." in report.note
    assert "Empty Board: the listing page was read but showed no posting links, so it may have changed" in report.note
    assert "Staff Board: 1 posting listed, none a consultancy or request for proposals." in report.note
    assert "Junk Board: 0 of 1 relevant posting read; 1 page did not show a buyer and a title" in report.note
    assert "Jobs Board: 1 of 1 relevant posting read." in report.note


def test_when_every_source_is_refused_the_stage_fails_with_each_reason():
    other = Source("other", "Other Board", "https://other.example/", ("general",), "html_listing", "-")
    fetch = Fetch({}, blocked={BOARD.url, other.url})
    with pytest.raises(StageFailed) as failed:
        curated_stage(fetch, [BOARD, other])[2](caps(), ON)
    assert "Test Board: the listing page was not read" in str(failed.value) and "Other Board:" in str(failed.value)
    out = find_matches(caps(), [stage("saved", [read(LINES)]), curated_stage(fetch, [BOARD, other])], on=ON, target=5)
    assert out.stages[1].status == "failed" and "RuntimeError" not in out.stages[1].note and "Test Board" in out.stages[1].note
    assert [m.candidate.buyer for m in out.matches] == ["Lantern Test Fund"]    # the saved result is kept


def test_the_directory_reads_only_sources_checked_live_and_explains_the_rest():
    automated = [s for s in SOURCES if s.access == "html_listing"]
    assert {s.key for s in automated} == {"devnetjobs", "unjobnet"} and all(s.posting_link for s in automated)
    for key in ("pnd-rfps", "reliefweb-jobs", "ungm-notices", "chronicle-jobs", "candid-learning"):
        source = next(s for s in SOURCES if s.key == key)
        assert source.access == "manual" and source.note        # never fetched, and the reason is shown
    fetch = Fetch({})
    out = find_matches(caps(), [curated_stage(fetch, [s for s in SOURCES if s.access == "manual"])], on=ON, target=5)
    assert out.stages[0].status == "unavailable" and fetch.calls == []   # manual only: reported, nothing fetched


@pytest.mark.parametrize("line, expect", [
    ("Closing Date: 1/6/2099 (MM/DD/YYYY) at 11:59pm UTC.", ("2099-01-06", "23:59", "0")),
    ("Proposals are due 25/01/2099 at 17:00 UTC.", ("2099-01-25", "17:00", "0")),        # 25 cannot be a month
    ("Proposals are due 18 Jan 2099 at 5:00 PM PST.", ("2099-01-18", "17:00", "-8")),    # abbreviated month
])
def test_a_numeric_or_abbreviated_deadline_is_read_when_its_order_is_certain(line, expect):
    c = read([l for l in LINES if "Proposals are due" not in l] + [line])
    assert (c.fields["deadline_date"], c.fields["deadline_time"], c.fields["deadline_tz"]) == expect


def test_a_numeric_deadline_that_could_be_day_or_month_first_is_held_for_review():
    c = read([l for l in LINES if "Proposals are due" not in l] + ["Application Deadline: 11/01/2099 at 17:00 UTC."])
    assert c.fields["deadline_date"] == "" and "deadline" in c.missing
    assert any('"11/01/2099" could be day/month or month/day' in x for x in c.conflicts)
    assert eligibility(c, ON).status == "needs_review"


@pytest.mark.parametrize("line", ["The Test Fund does not charge any application, processing or other fee.",
                                  "THE TEST FUND DOES NOT CHARGE A FEE AT ANY STAGE OF THE APPLICATION PROCESS."])
def test_a_notice_that_no_fee_is_charged_is_not_a_cost_to_respond(line):
    c = read(LINES + [line])
    assert c.fields["paid"] == "" and not any("paid service" in x for x in c.conflicts)
    assert eligibility(c, ON).status == "qualifying"


def test_a_label_line_and_its_value_on_the_next_line_are_read_together():
    description = JOB_DESCRIPTION.replace(
        "<p>All applications must be submitted by email before 5:00 PM PST on January 18, 2099 to "
        "rfp@lantern-test.example.</p>",
        "<p><b>Closing Date:</b></p><p>1/18/2099 (MM/DD/YYYY) at 11:59pm UTC</p>"
        "<p>Please email your proposal to rfp@lantern-test.example.</p>")
    c = read_view(job_page(description))
    assert (c.fields["deadline_date"], c.fields["deadline_time"], c.fields["deadline_tz"]) == ("2099-01-18", "23:59", "0")
    assert c.fields["deadline_text"].startswith("Closing Date: 1/18/2099")


def test_a_virtual_course_is_not_remote_work_but_a_virtual_assignment_is():
    plain = [l for l in LINES if "remote" not in l]
    assert "remote" not in read(plain + ["The consultant will deliver a virtual training course for staff."]).evidence
    assert "remote" in read(plain + ["This is a virtual assignment with no travel."]).evidence


def test_an_instruction_and_the_inbox_on_the_lines_after_it_are_read_together():
    description = JOB_DESCRIPTION.replace(
        "<p>Inquiries regarding this request should be directed by email before 5:00 PM PST on January 5, "
        "2099 to rfp@lantern-test.example with the subject Questions.</p>"
        "<p>All applications must be submitted by email before 5:00 PM PST on January 18, 2099 to "
        "rfp@lantern-test.example.</p>",
        "<p>Inquiries regarding this request should be directed by email before 5:00 PM PST on January 5, 2099 to:</p>"
        "<p>Lantern Test Fund Procurement Office</p><p>Email: questions@lantern-test.example</p>"
        "<p>Subject Line: Questions about the plan</p>"
        "<p>All applications must be submitted by email before 5:00 PM PST on January 18, 2099 to:</p>"
        "<p>Lantern Test Fund Procurement Office</p><p>Email: rfp@lantern-test.example</p>"
        "<p>Subject Line: Application for the plan</p>")
    c = read_view(job_page(description))
    assert c.fields["email"] == "rfp@lantern-test.example" and c.fields["deadline_date"] == "2099-01-18"
    assert c.fields["instruction"].startswith("All applications must be submitted by email")
    assert "Email: rfp@lantern-test.example" in c.fields["instruction"]       # the buyer's words, in order
    assert not any("more than one proposal email" in x for x in c.conflicts)  # the questions inbox stays apart

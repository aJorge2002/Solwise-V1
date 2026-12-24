"""Business on Discover (2026-12-23): your leads, requests buyers published and small business research funding in one list, with
what is known kept apart from what is guessed. Every business here is fictional."""

from __future__ import annotations

import pytest
from opportunity_fixtures import FakeHttp, build, grant

from gambit.outreach.proposal_match import Candidate, Fact
from gambit.web import discover_business as biz

TODAY = "2026-12-23"


def lead(n, name, *, city="Fresno", service="commercial window cleaning", stage="new", step=None, email="hello@x.example", phones=(), why=None, **details):
    evidence = [{"kind": "vendor_page", "excerpt": "Vendors: tell us about your services.", "url": f"https://biz{n}.example/vendors"}] if why == "invites" else []
    if why == "need":
        details["needs"] = [{"fits": True, "gap": "their site lists no window cleaner", "source_url": f"https://biz{n}.example/"}]
    if why == "type":
        details["buyer_type"] = {"text": "We manage office buildings", "url": f"https://biz{n}.example/", "label": "Property managers", "ok": True}
    p = {"id": n, "run_id": 1, "organization": name, "website": f"https://biz{n}.example/", "site_city": city, "inputs": {"service": service}, "contact_email": email, "contact_name": "",
         "email_status": "published" if email else "", "details": {**details, "phones": [{"value": v} for v in phones]}, "evidence": evidence, "created_at": f"2026-12-{10 + n:02}T10:00:00", "stage": stage,
         "decision": "qualified", "draft": None}
    step = step or {"kind": "write", "words": "You can email them.", "button": "Write email", "needs": False, "rank": 7, "at": ""}
    return {"p": p, "stage": stage, "step": step, "steps": [step]}


REVIEW = {"kind": "review", "words": "Solwise wrote an email. Read it, then accept it.", "button": "Review email", "needs": True, "rank": 6, "at": ""}
LEADS = [lead(1, "Harbor Lane Property", why="need"), lead(2, "Rivergate Services", city="Clovis", why="type"), lead(3, "Valley Oak Group", why="invites", step=REVIEW),
         lead(4, "Kings Canyon Lofts", email=None, phones=("559 555 0104",), service="pressure washing", why="type"), lead(5, "Closed Co", stage="won")]
REQUEST = Candidate("r1", "saved", {"buyer": "Maple Test Network", "scope": "A new website for a literacy program", "source_url": "https://maple.example/rfp", "budget": "Up to USD 18,000",
                                    "deadline_date": "2027-01-04", "deadline_text": "Due January 4, 2027, 5 PM Pacific", "email": "rfp@maple.example"},
                    {"remote": Fact("Work may be done remotely.", "https://maple.example/rfp", "2026-12-20")}, "v1", missing=("free",), source_name="Philanthropy News Digest: RFPs")


@pytest.fixture(scope="module")
def funding(tmp_path_factory):
    http = FakeHttp()
    http.grants = [grant(1, "Small Business Innovation Research Grant (Parent SBIR [R43/R44])", "<p>Supports small companies.</p>", who=("23",)),
                   grant(2, "Center Grant (P30)", "<p>Large centers.</p>", who=("20", "23")), grant(3, "SBIR Phase II", "<p>Old.</p>", close="01/01/2026", who=("23",))]
    cat, _, _ = build(tmp_path_factory.mktemp("f") / "o.db", http, sources="grants_gov")
    return biz.small_business_funding(cat, TODAY)


@pytest.fixture
def everything(funding):
    return biz.items(LEADS, [REQUEST], funding, TODAY)


def names(found):
    return [i["title"] for i in found.rows]


def test_only_real_small_business_funding_that_is_still_open(funding):
    assert [o["title"] for o in funding] == ["Small Business Innovation Research Grant (Parent SBIR [R43/R44])"]


def test_what_was_asked_is_kept_apart_from_what_was_guessed(everything):
    demand = {i["title"]: i["demand"] for i in everything}
    assert demand == {"Harbor Lane Property": "need", "Rivergate Services": "type", "Valley Oak Group": "invites", "Kings Canyon Lofts": "type", "Closed Co": "",
                      "A new website for a literacy program": "asked", "Small Business Innovation Research Grant (Parent SBIR [R43/R44])": ""}   # funding is not a buyer asking
    assert "asked" not in {i["demand"] for i in everything if i["kind"] == "lead"}


def test_what_needs_you_comes_first_then_the_strongest_reason_and_closed_ones_last(everything):
    found = biz.run(everything, biz.Look())
    assert names(found)[0] == "Valley Oak Group" and names(found)[-1] == "Closed Co"
    assert names(found).index("A new website for a literacy program") < names(found).index("Harbor Lane Property") < names(found).index("Rivergate Services")


def test_filters_counts_and_words(everything):
    found = biz.run(everything, biz.Look(filters={"service": ("commercial window cleaning",), "reach": ("email",)}))
    assert found.total == 4
    for facet, options in biz.run(everything, biz.Look()).facets.items():
        for o in options:
            assert biz.run(everything, biz.Look(filters={facet: (o.value,)})).total == o.count > 0
    assert names(biz.run(everything, biz.Look(q="clovis window"))) == ["Rivergate Services"]
    assert names(biz.run(everything, biz.Look(q="literacy"))) == ["A new website for a literacy program"]
    assert biz.run(everything, biz.Look(q="zebra")).total == 0


def test_closing_soonest_puts_dates_first(everything):
    assert names(biz.run(everything, biz.Look(sort="deadline")))[0] == "A new website for a literacy program"


def test_a_leads_detail_says_what_it_rests_on(everything):
    d = biz.detail(next(i for i in everything if i["title"] == "Harbor Lane Property"))
    assert d["fit"]["label"] == "A need was seen" and d["fit"]["basis"] == "Checked" and d["fit"]["url"] == "https://biz1.example/"
    assert "have not asked" in d["fit"]["words"]   # an inferred need is never presented as a request
    quiet = biz.detail(next(i for i in everything if i["title"] == "Rivergate Services"))
    assert quiet["fit"]["label"] == "The kind of buyer you asked for" and "No specific need was seen" in quiet["fit"]["words"]


def test_a_requests_detail_keeps_the_buyers_words_and_says_what_is_missing(everything):
    d = biz.detail(next(i for i in everything if i["kind"] == "request"))
    assert d["org"] == "Maple Test Network" and d["closes"] == "Closes Jan 4, 2027, in 12 days" and d["pay"] == "Up to USD 18,000"
    assert {"head": "Remote", "quote": "Work may be done remotely.", "url": "https://maple.example/rfp"} in d["quotes"]
    assert d["silent"] and d["source"]["url"] == "https://maple.example/rfp"


def test_a_request_past_its_date_is_closed_and_last():
    old = Candidate("r2", "saved", {**REQUEST.fields, "deadline_date": "2026-12-01"}, {}, "v1")
    items = biz.items(LEADS, [old], [], TODAY)
    assert items[-1]["kind"] != "request" or items[-1]["status"] == "closed"
    assert next(i for i in items if i["kind"] == "request")["status"] == "closed"


def test_the_address_round_trips_and_ignores_nonsense(everything):
    look = biz.from_pairs([("for", "business"), ("q", "window"), ("service", "commercial window cleaning"), ("reach", "email"), ("stage", "evil"), ("sort", "x"), ("id", "L3"), ("n", "50")], everything)
    assert look == biz.Look(q="window", filters={"service": ("commercial window cleaning",), "reach": ("email",)}, pick="L3", n=50)
    assert biz.from_pairs(biz.pairs_of(look), everything) == look
    assert ("service", "commercial window cleaning") not in biz.pairs_of(biz.without(look, "service", "commercial window cleaning"))


def test_a_script_in_a_website_field_is_never_a_link():
    bad = lead(9, "Odd Co")
    bad["p"]["website"] = "javascript:alert(1)"
    item = biz.items([bad], [], [], TODAY)[0]
    assert biz.detail(item)["source"]["url"] == ""

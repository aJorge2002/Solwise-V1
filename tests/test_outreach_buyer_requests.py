"""Buyer requests (2026-12-12): what a post says (intent), whether it can still be answered (availability), and which
fetches are the same post (dedupe). Fixtures only; no source is fetched."""

from __future__ import annotations

import dataclasses

import pytest

from gambit.outreach.buyer_requests import RequestRecord, assess, dedupe, read_availability, read_intent

SEEN = "2026-12-12T18:00:00Z"
LATER = "2026-12-13T09:30:00Z"
POSTED = "2026-12-11T15:04:00Z"
GENUINE_TEXT = ("Looking for someone to clean up our inventory spreadsheet this month. Budget is $400, paid on delivery. "
                "Email ops@northbay-supply.example with your rate.")


def record(text: str = GENUINE_TEXT, **fields) -> RequestRecord:
    base = dict(source="partner_feed", source_id="req-1001", text=text, observed_at=SEEN,
                url="https://partner.example/requests/1001", author="Dana Ruiz", author_kind="person",
                organization="North Bay Supply", posted_at=POSTED)
    base.update(fields)
    return RequestRecord(**base)


# Fixtures from the brief
GENUINE_OPEN = record(source_status="Accepting responses")
RECOMMENDATION = record("Can anyone recommend a good Excel consultant? Our inventory sheet is a mess.",
                        source_id="req-1002")
QUOTE_BUTTON = record("Request a free quote from our licensed contractors today.", source_id="page-77",
                      source="website", author="", author_kind="organization", organization="Acme Plumbing")
VISIBLE_UNKNOWN = record()
CLOSED = record("UPDATE: filled, thanks everyone. We were looking for help cleaning up our inventory spreadsheet.",
                source_id="req-1003")
REMOVED = record(source_id="req-1004", removed=True)


def test_genuine_paid_request_is_a_request_and_open_only_because_the_source_says_so():
    result = assess(GENUINE_OPEN)
    assert result.intent.kind == "request"
    assert result.intent.excerpt == "Looking for someone to clean up our inventory spreadsheet this month."
    assert result.intent.excerpt in GENUINE_OPEN.text
    assert result.availability.status == "open"
    assert result.availability.basis == "source"
    assert result.availability.evidence == "Accepting responses"
    assert result.availability.as_of == SEEN
    # the record keeps the source's own facts as given
    assert (GENUINE_OPEN.source, GENUINE_OPEN.source_id) == GENUINE_OPEN.key == ("partner_feed", "req-1001")
    assert GENUINE_OPEN.url == "https://partner.example/requests/1001"
    assert GENUINE_OPEN.author == "Dana Ruiz" and GENUINE_OPEN.posted_at == POSTED and GENUINE_OPEN.observed_at == SEEN


def test_recommendation_question_is_ambiguous():
    intent = read_intent(RECOMMENDATION.text)
    assert intent.kind == "ambiguous"
    assert intent.excerpt == "Can anyone recommend a good Excel consultant?"
    assert "recommendation" in intent.reason
    assert read_availability(RECOMMENDATION).status == "unknown"


def test_seller_quote_button_is_an_advertisement():
    intent = read_intent(QUOTE_BUTTON.text)
    assert intent.kind == "advertisement"
    assert intent.excerpt == "Request a free quote from our licensed contractors today."


def test_visible_recent_request_has_unknown_availability():
    result = assess(VISIBLE_UNKNOWN)
    assert result.intent.kind == "request"
    assert result.availability.status == "unknown"
    assert result.availability.basis == "none"
    assert result.availability.evidence == ""


def test_explicitly_closed_request_keeps_its_intent_but_is_closed():
    result = assess(CLOSED)
    assert result.intent.kind == "request"
    assert result.intent.excerpt == "We were looking for help cleaning up our inventory spreadsheet."
    assert result.availability.status == "closed"
    assert result.availability.basis == "text"
    assert result.availability.evidence == "UPDATE: filled"


def test_source_status_closed_is_closed():
    availability = read_availability(record(source_status="Filled"))
    assert (availability.status, availability.basis, availability.evidence) == ("closed", "source", "Filled")


def test_removed_listing_cannot_be_answered():
    for removed in (REMOVED, record(source_id="req-1005", source_status="deleted")):
        availability = read_availability(removed)
        assert availability.status == "closed"
        assert availability.removed
    assert read_intent(REMOVED.text).kind == "request"   # what it said is unchanged


def test_repeat_fetches_collapse_to_the_latest_and_distinct_requests_stay():
    first = record(source_id="req-2001")
    again = record(source_id="req-2001")
    later = record(source_id="req-2001", observed_at=LATER, removed=True)
    other = record("We need a one-time Excel macro to merge two price lists.", source_id="req-2002")
    kept = dedupe([first, other, again, later, again])
    assert [r.source_id for r in kept] == ["req-2001", "req-2002"]
    assert kept[0].observed_at == LATER and kept[0].removed
    assert kept[1] is other
    assert {r.author for r in kept} == {"Dana Ruiz"}      # same buyer, two requests


def test_same_id_from_different_sources_is_not_a_duplicate():
    assert len(dedupe([record(), record(source="intake_form")])) == 2


@pytest.mark.parametrize("text, kind", [
    ("Looking for a reliable bookkeeper? Call now for a free consultation.", "advertisement"),
    ("We're looking for new clients in Fresno. We offer spreadsheet cleanup.", "advertisement"),
    ("We need someone to fix our inventory sheet. We offer flexible hours.", "ambiguous"),
    ("We need a bookkeeper for our shop. Any recommendations?", "ambiguous"),
    ("We’re looking for a contract bookkeeper for Q1.", "request"),
    ("Seeking a freelance data analyst to tidy two years of sales records.", "request"),
    ("Our office needs someone to set up shared calendars.", "request"),
    ("We just moved into a new office downtown.", "none"),
])
def test_intent_cases(text, kind):
    intent = read_intent(text)
    assert intent.kind == kind
    assert intent.excerpt in text


def test_intent_does_not_depend_on_the_offer():
    # A request for something no Excel seller offers is still a request: matching is a separate question.
    assert read_intent("Looking for a dog walker for weekday afternoons.").kind == "request"


def test_closure_outranks_an_open_status():
    availability = read_availability(record("Seeking a bookkeeper. Update: the position has been filled.",
                                            source_status="open"))
    assert availability.status == "closed"
    assert availability.basis == "text"


def test_requester_saying_still_open():
    availability = read_availability(record("Still looking for help with our inventory spreadsheet."))
    assert (availability.status, availability.evidence) == ("open", "Still looking")


def test_record_needs_its_source_facts():
    with pytest.raises(ValueError):
        record(observed_at="")
    with pytest.raises(ValueError):
        record(url="javascript:alert(1)")
    with pytest.raises(ValueError):
        record(posted_at="last Tuesday")
    with pytest.raises(ValueError):
        record(author_kind="bot")
    unknown_author = record(author="", author_kind="unknown", posted_at="", url="")
    assert unknown_author.author == "" and unknown_author.posted_at == ""
    with pytest.raises(dataclasses.FrozenInstanceError):
        GENUINE_OPEN.text = "changed"  # type: ignore[misc]


@pytest.mark.parametrize("status", ["live", "published", "Live"])
def test_a_visible_listing_status_is_not_open(status):
    # Review of PR #132 (R2): a listing that can be seen is not thereby still open
    availability = read_availability(record(source_status=status))
    assert availability.status == "unknown"

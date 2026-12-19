"""Reviewer context from the verified list, kept visible through review and drafting (2026-12-18).

A verified record may carry the reviewer's notes, eligibility caveats, location restrictions or preferences and a
recheck date, kept apart from the buyer's own words. Checks: both pages show the context and only the buyer's words are
quoted; Take into review carries it with every confirmation unticked; an unresolved caveat holds drafting even when
ticked; a hard restriction and a preference are shown for what they are; a due recheck needs renewed review before
drafting; broken contexts are refused or held without crashing; older records and saved requests still work; stale
forms and owner-scoped deletion still hold. Demo mode, a temporary data folder, fictional fixtures (``.example``
domains), outbound adapters blocked and counted; no network and no AI call.
"""

from __future__ import annotations

import copy
import html as htmllib
import re
from datetime import date, timedelta

import pytest
from proposal_discovery_fixtures import CAVEATED, OPEN, QA_REASON, QA_SOURCE, RESTRICTED, with_recheck, without, write
from test_outreach_web import OutEnv, text
from test_proposal_discovery_web import LIST, MANUAL, folder, listing, take_form
from test_proposal_manual_web import ALL_CONFIRMED, all_drafts, nothing_sent, ready, shown_url, stores
from test_proposal_requests import outbound_blocked

from gambit.outreach import proposal_context
from gambit.outreach.proposal_manual import assess, today

OWNER = "id-solo@test.co"


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path)


def take(client, csrf, key):
    url, version = take_form(client, key)
    assert client.post(url, data={"csrf": csrf, "version": version}).status_code == 303
    return review_page(client)


def review_page(client):
    return htmllib.unescape(text(client.get(MANUAL)))


def confirm(client, csrf, **extra):
    response = client.post(shown_url(client, "confirm"), data={"csrf": csrf, **ALL_CONFIRMED, **extra})
    assert response.status_code == 303


def beside(html, name):
    """The block for one confirmation on the review page."""
    start = html.index(f'id="confirm-{name}"')
    return html[start:html.index("</div>", start)]


def quoted(html):
    """Every buyer quotation shown on the page."""
    return re.findall(r"<q[^>]*>(.*?)</q>", html, re.S)


def reviewer_texts(record):
    ctx = record["review_context"]
    out = [c["note"] for c in ctx.get("caveats", [])] + [n["text"] for n in ctx.get("notes", [])]
    out += [x["note"] for x in ctx.get("locations", []) if x.get("note")]
    return out + ([ctx["recheck"]["reason"]] if ctx.get("recheck") else [])


def iso(days=0):
    return (today() + timedelta(days=days)).isoformat()


# ------------------------------------------------------------------------------------------------ the verified list
def test_the_list_shows_the_reviewer_context_apart_from_the_buyers_words(env):
    write(folder(env), [CAVEATED, RESTRICTED, with_recheck(RESTRICTED, iso(5), key="lighthouse-qa-2099")])
    client, _ = ready(env)
    html = listing(client)
    card = html[html.index('id="discovery-context-beacon-hub-2099"'):]
    card = card[:card.index("</div>")]
    assert "Unresolved caveat, Individual applicants:" in card
    assert "Reviewer's reading, not the buyer's words:" in card
    assert "Location preference (the buyer prefers it; not a requirement):" in card
    assert "Only words in quotation marks are the buyer's own." in card
    restricted = html[html.index('id="discovery-context-lighthouse-plan-2099"'):]
    assert "Location restriction (the buyer requires it):" in restricted[:restricted.index("</div>")]
    qa = html[html.index('id="discovery-context-lighthouse-qa-2099"'):]
    qa = qa[:qa.index("</div>")]
    assert f"Recheck scheduled for" in qa and QA_REASON in qa and f'href="{QA_SOURCE}"' in qa
    shown_quotes = quoted(html)
    for record in (CAVEATED, RESTRICTED):
        for words in [c.get("buyer_words") for c in record["review_context"].get("caveats", [])] + \
                     [x["buyer_words"] for x in record["review_context"].get("locations", [])]:
            if words:
                assert words in shown_quotes, words                    # the buyer's words, in quotation marks
        for note in reviewer_texts(record):
            assert note in html and not any(note in q for q in shown_quotes), note   # the reviewer's, never quoted
    assert QA_REASON not in "".join(shown_quotes)


def test_a_due_recheck_is_marked_on_the_list(env):
    write(folder(env), [with_recheck(RESTRICTED, iso(-1))])
    client, _ = ready(env)
    assert "Recheck due since" in listing(client)


@pytest.mark.parametrize("context", [
    "not a dict",
    {"unknown": []},                                                                  # a part the list does not know
    {"caveats": [{"applies_to": "solo", "note": ""}]},                                # a caveat without the reading
    {"caveats": [{"applies_to": "budget", "note": "Not a fact the user confirms."}]},  # beside no confirmation
    {"caveats": [{"applies_to": "solo", "note": "Inferred.", "status": "maybe"}]},     # an unknown status
    {"caveats": [{"applies_to": "solo", "note": "Settled.", "status": "resolved"}]},   # resolved without buyer words
    {"caveats": [{"applies_to": "solo", "note": "Inferred.", "buyer_words": "CV", "source": "ftp://x.example"}]},
    {"locations": [{"kind": "rule", "buyer_words": "Anywhere", "source": "https://x.example"}]},
    {"locations": [{"kind": "restriction", "buyer_words": "", "source": "https://x.example"}]},
    {"notes": [{"text": "x" * 601}]},                                                 # too long to show whole
    {"notes": "one note"},
    {"recheck": {"on": "soon", "reason": "Q&A", "source": "https://x.example"}},
    {"recheck": {"on": "2099-01-01", "reason": "", "source": "https://x.example"}},
    {"recheck": {"on": "2099-01-01", "reason": "Q&A", "source": ""}},
])
def test_a_record_with_a_broken_context_is_not_shown(env, context):
    write(folder(env), [{**copy.deepcopy(CAVEATED), "review_context": context}, OPEN])
    client, _ = ready(env)
    html = listing(client)
    assert CAVEATED["fields"]["buyer"] not in html and OPEN["fields"]["buyer"] in html
    assert "1 record in the file could not be shown" in html


def test_a_record_without_a_context_is_unchanged(env):
    write(folder(env), [OPEN])
    client, _ = ready(env)
    html = listing(client)
    assert "Reviewer notes" not in html and OPEN["fields"]["buyer"] in html and "Take into review" in html


# ---------------------------------------------------------------------------------------------- the handoff to review
def test_take_carries_the_context_beside_the_confirmations_with_nothing_ticked(env):
    write(folder(env), [CAVEATED])
    client, csrf = ready(env)
    review = take(client, csrf, CAVEATED["key"])
    entry = stores(env)[2].get(OWNER)
    assert entry["confirmed"] == {}
    assert re.findall(r'type="checkbox" name="(\w+)" value="yes" checked', review) == []
    assert entry["fields"]["review_context"] == proposal_context.parse(CAVEATED["review_context"]).to_json()
    assert entry["fields"]["posting_evidence"] == CAVEATED["evidence"]
    solo = beside(review, "solo")
    caveat = CAVEATED["review_context"]["caveats"][0]
    assert "Unresolved caveat, Individual applicants:" in solo and caveat["note"] in solo
    assert f"<q>{caveat['buyer_words']}</q>" in solo and f'href="{caveat["source"]}"' in solo
    assert f"<q>{CAVEATED['evidence']['solo']}</q>" in solo           # the buyer's words for the fact, quoted
    assert "Preference for consultants based in the Test Coast region" in solo and "not a requirement" in solo
    assert "Location preference" in solo and "A language preference, not a requirement." in solo
    assert "Not established." in solo
    general = review[review.index('id="manual-context"'):]
    assert CAVEATED["review_context"]["notes"][0]["text"] in general[:general.index("</div>")]
    # The exact deadline, email, subject and terms, unchanged.
    f = CAVEATED["fields"]
    assert f["deadline_text"] in review and f["email"] in review and f["instruction"] in review
    assert f"<strong>{CAVEATED['subject']['text']}</strong>" in review
    for term in CAVEATED["contract_terms"]:
        assert term["text"] in review
    for note in reviewer_texts(CAVEATED):
        assert not any(note in q for q in quoted(review)), note


def test_an_inferred_individual_eligibility_holds_drafting_even_when_ticked(env):
    write(folder(env), [CAVEATED])
    client, csrf = ready(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        take(client, csrf, CAVEATED["key"])
        confirm(client, csrf)
        review = review_page(client)
        entry = manual.get(OWNER)
        assert "solo" in entry["confirmed"]                           # the tick is saved, but does not establish it
        reasons = review[review.index('id="manual-reasons"'):]
        assert "Not established: the posting says an individual consultant may apply." in reasons
        assert "not the buyer's words, so your tick does not settle it" in reasons
        assert "Needs review" in review and "Draft for review</button>" not in review
        refused = client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf})
        assert refused.status_code == 409 and all_drafts(preview) == []
    nothing_sent(env, calls)


def test_a_resolved_caveat_shows_the_buyers_words_and_lets_the_request_draft(env):
    resolved = copy.deepcopy(CAVEATED)
    resolved["review_context"]["caveats"][0].update(status="resolved", buyer_words="Individual consultants may apply.")
    write(folder(env), [resolved])
    client, csrf = ready(env)
    review = take(client, csrf, resolved["key"])
    assert "Resolved caveat, Individual applicants:" in beside(review, "solo")
    assert "<q>Individual consultants may apply.</q>" in beside(review, "solo")
    confirm(client, csrf)
    assert ">Draft for review</button>" in review_page(client)


def test_a_hard_location_restriction_is_shown_and_the_full_path_drafts_once(env):
    write(folder(env), [RESTRICTED])
    client, csrf = ready(env)
    _, preview, _ = stores(env)
    with outbound_blocked() as calls:
        review = take(client, csrf, RESTRICTED["key"])
        remote = beside(review, "remote")
        place = RESTRICTED["review_context"]["locations"][0]
        assert "Location restriction (the buyer requires it):" in remote
        assert f"<q>{place['buyer_words']}</q>" in remote and f'href="{place["source"]}"' in remote
        assert "Reviewer note: " + place["note"] in remote
        assert f"<q>{RESTRICTED['evidence']['geography']}</q>" in remote
        assert "Draft for review</button>" not in review              # nothing confirmed yet
        confirm(client, csrf)
        assert ">Draft for review</button>" in review_page(client)
        assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
        shown = review_page(client)
    [draft] = all_drafts(preview)
    assert draft["status"] == "proposed" and draft["subject"] == RESTRICTED["subject"]["text"]
    assert f'"{RESTRICTED["fields"]["quote"]}"' in draft["body"]
    assert "Location restriction (the buyer requires it):" in shown   # still shown beside the draft
    nothing_sent(env, calls)


def test_before_its_date_a_recheck_is_scheduled_and_cannot_be_ticked(env):
    write(folder(env), [with_recheck(RESTRICTED, iso(5))])
    client, csrf = ready(env)
    review = take(client, csrf, RESTRICTED["key"])
    assert 'name="recheck"' not in review and "Recheck scheduled for" in review and QA_REASON in review
    confirm(client, csrf, recheck="yes")                              # a forged early tick is not kept
    assert "recheck" not in stores(env)[2].get(OWNER)["confirmed"]
    assert ">Draft for review</button>" in review_page(client)        # drafting is allowed until the date


def test_a_due_recheck_needs_renewed_review_before_drafting(env):
    write(folder(env), [with_recheck(RESTRICTED, iso(-1))])
    client, csrf = ready(env)
    _, preview, manual = stores(env)
    with outbound_blocked() as calls:
        review = take(client, csrf, RESTRICTED["key"])
        assert 'name="recheck" value="yes"' in review
        recheck = beside(review, "recheck")
        assert "Recheck due since" in recheck and QA_REASON in recheck and f'href="{QA_SOURCE}"' in recheck
        confirm(client, csrf)                                         # everything but the recheck
        held = review_page(client)
        assert "A recheck was due on" in held and "Draft for review</button>" not in held
        entry = manual.get(OWNER)
        assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409
        assert all_drafts(preview) == []
        confirm(client, csrf, recheck="yes")
        assert ">Draft for review</button>" in review_page(client)
        assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
    assert len(all_drafts(preview)) == 1
    nothing_sent(env, calls)


def test_a_recheck_ticked_before_its_date_does_not_count():
    # No time zone given: none is assumed, so it falls due from the start of the date in UTC (as in #152).
    entry = {"id": "x", "fields": {**OPEN["fields"], "review_context": {"recheck": {
        "on": iso(0), "reason": QA_REASON, "source": QA_SOURCE}}},
        "confirmed": {**{k: "2000-01-01 00:00 UTC" for k in ALL_CONFIRMED}, "recheck": f"{iso(-1)} 23:59 UTC"}}
    view = assess(entry, today())
    assert not view["may_draft"] and any("A recheck was due on" in r and "no time zone given" in r
                                         for r in view["reasons"])
    entry["confirmed"]["recheck"] = f"{iso(0)} 00:00 UTC"
    assert assess(entry, today())["may_draft"]
    entry["confirmed"]["recheck"] = "soon"                             # a malformed time never counts
    assert not assess(entry, today())["may_draft"]


def test_a_zoneless_recheck_falls_due_on_its_date_not_a_day_later():
    from datetime import datetime, timezone
    from gambit.outreach.proposal_context import Recheck
    r = Recheck(date(2099, 1, 1), "Q&A", QA_SOURCE)
    assert r.due_at() == datetime(2099, 1, 1, 0, 0, tzinfo=timezone.utc)
    assert r.due_on(date(2099, 1, 1)) and r.due_on(date(2099, 1, 1), datetime(2099, 1, 1, 0, 0, tzinfo=timezone.utc))
    assert not r.due_on(date(2098, 12, 31), datetime(2098, 12, 31, 23, 59, tzinfo=timezone.utc))
    assert proposal_context.rechecked("2099-01-01 00:00 UTC", r) and not proposal_context.rechecked("2098-12-31 23:59 UTC", r)
    assert "start of that date in UTC" in r.when()


def test_a_recheck_with_the_buyers_time_zone_falls_due_at_that_moment():
    from datetime import datetime, timezone
    from gambit.outreach.proposal_context import Recheck
    r = proposal_context.parse({"recheck": {"on": "2099-01-01", "time": "17:00", "tz": "-8", "reason": "Q&A",
                                            "source": QA_SOURCE}}).recheck
    assert r.due_at() == datetime(2099, 1, 2, 1, 0, tzinfo=timezone.utc)
    assert not r.due_on(date(2099, 1, 1), datetime(2099, 1, 2, 0, 59, tzinfo=timezone.utc))
    assert r.due_on(date(2099, 1, 2), datetime(2099, 1, 2, 1, 0, tzinfo=timezone.utc))
    assert not proposal_context.rechecked("2099-01-02 00:59 UTC", r) and proposal_context.rechecked("2099-01-02 01:00 UTC", r)
    assert "17:00 UTC-8" in r.when() and "no time zone" in Recheck(date(2099, 1, 1), "Q&A", QA_SOURCE).when()
    for broken in ({"time": "17:00"}, {"tz": "PST"}, {"tz": "-15"}, {"time": "5pm", "tz": "-8"}):
        assert proposal_context.parse({"recheck": {"on": "2099-01-01", "reason": "Q&A", "source": QA_SOURCE,
                                                   **broken}}) is None


# ---------------------------------------------------------------------------------------- saved requests, old and new
@pytest.mark.parametrize("carried", ["garbage", {"caveats": "x"}, {"recheck": {"on": "never"}}])
def test_a_saved_request_whose_context_cannot_be_read_is_held_without_crashing(env, carried):
    client, csrf = ready(env)
    _, preview, manual = stores(env)
    fields = {**OPEN["fields"], "added_from": "verified_list", "review_context": carried}
    assert manual.add(OWNER, fields)
    confirm(client, csrf)
    response = client.get(MANUAL)
    assert response.status_code == 200
    page = htmllib.unescape(text(response))
    assert "The reviewer notes carried from the verified list could not be read" in page
    entry = manual.get(OWNER)
    assert client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf}).status_code == 409
    assert all_drafts(preview) == []


def test_a_request_saved_before_contexts_were_carried_still_drafts(env):
    client, csrf = ready(env)
    _, preview, manual = stores(env)
    old = {**OPEN["fields"], "added_from": "verified_list", "subject": OPEN["subject"]["text"],
           "subject_instruction": OPEN["subject"]["instruction"], "subject_source": OPEN["subject"]["source"]}
    assert manual.add(OWNER, old)                                     # no posting_evidence, no review_context
    review = review_page(client)
    assert "Reviewer notes" not in review and 'name="recheck"' not in review
    confirm(client, csrf)
    assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
    assert len(all_drafts(preview)) == 1


def test_malformed_carried_evidence_is_ignored(env):
    client, csrf = ready(env)
    manual = stores(env)[2]
    assert manual.add(OWNER, {**OPEN["fields"], "posting_evidence": ["not", "a", "dict"]})
    assert client.get(MANUAL).status_code == 200
    assert manual.add("id-other@test.co", {**OPEN["fields"], "posting_evidence": {"solo": 5, "remote": "Remote."}})
    other, _ = ready(env, "other@test.co")
    assert "<q>Remote.</q>" in beside(review_page(other), "remote")


# ------------------------------------------------------------------------------------- stale forms and owner scoping
def test_a_stale_take_or_confirm_changes_nothing(env):
    write(folder(env), [CAVEATED])
    client, csrf = ready(env)
    url, version = take_form(client, CAVEATED["key"])
    changed = copy.deepcopy(CAVEATED)
    changed["review_context"]["caveats"][0]["note"] = "A newer reading."
    write(folder(env), [changed])
    assert client.post(url, data={"csrf": csrf, "version": version}).status_code == 409
    assert stores(env)[2].get(OWNER) is None
    take(client, csrf, CAVEATED["key"])
    old_confirm = shown_url(client, "confirm")
    assert client.post(shown_url(client, "remove"), data={"csrf": csrf}).status_code == 303
    take(client, csrf, CAVEATED["key"])
    assert client.post(old_confirm, data={"csrf": csrf, **ALL_CONFIRMED}).status_code == 409
    assert stores(env)[2].get(OWNER)["confirmed"] == {}


def test_deleting_an_owner_removes_only_their_request_and_context(env):
    from gambit.web.outreach_routes import delete_preview_owner
    write(folder(env), [CAVEATED])
    a, a_csrf = ready(env, "a@test.co")
    b, b_csrf = ready(env, "b@test.co")
    take(a, a_csrf, CAVEATED["key"])
    take(b, b_csrf, CAVEATED["key"])
    main, _, manual = stores(env)
    delete_preview_owner(main, "id-a@test.co")
    assert manual.get("id-a@test.co") is None
    kept = manual.get("id-b@test.co")
    assert kept is not None and kept["fields"]["review_context"]["caveats"][0]["status"] == "unresolved"
    assert "Unresolved caveat" in review_page(b) and "Take into review" in listing(a)


def test_the_context_parser_round_trips_and_keeps_nothing_partial():
    ctx = proposal_context.parse(CAVEATED["review_context"])
    assert ctx and proposal_context.parse(ctx.to_json()) == ctx
    assert proposal_context.parse(None) is proposal_context.EMPTY and not proposal_context.EMPTY
    assert proposal_context.parse({"notes": [{"text": "ok"}, {"text": ""}]}) is None
    assert [c.applies_to for c in ctx.unresolved()] == ["solo"]
    recheck = proposal_context.parse({"recheck": {"on": "2099-01-01", "reason": "Q&A", "source": QA_SOURCE}}).recheck
    assert recheck.due(date(2099, 1, 1)) and not recheck.due(date(2098, 12, 31))   # no zone: from the start of the date
    assert not proposal_context.rechecked(None, recheck) and not proposal_context.rechecked("soon", recheck)


# ------------------------------------------------------------- the list record changes after it was taken (2026-12-18)
LIST_CHANGED = "The verified list changed since you took this request. Start over and take it again."


def held_by_the_list(env, client, csrf, preview):
    """The review page shows the hold, and a draft POST sent directly is refused with nothing saved."""
    review = review_page(client)
    assert LIST_CHANGED in review[review.index('id="manual-reasons"'):]
    assert "Draft for review</button>" not in review
    entry = stores(env)[2].get(OWNER)
    response = client.post(f"{MANUAL}/{entry['id']}/draft", data={"csrf": csrf})
    assert response.status_code == 409 and LIST_CHANGED in htmllib.unescape(text(response))
    assert all_drafts(preview) == []


def taken_and_confirmed(env, record):
    write(folder(env), [record])
    client, csrf = ready(env)
    take(client, csrf, record["key"])
    confirm(client, csrf)
    assert ">Draft for review</button>" in review_page(client)      # it qualified before the list changed
    return client, csrf


def test_take_saves_the_record_identity_on_the_server(env):
    write(folder(env), [RESTRICTED])
    client, csrf = ready(env)
    url, version = take_form(client, RESTRICTED["key"])
    assert client.post(url, data={"csrf": csrf, "version": version}).status_code == 303
    fields = stores(env)[2].get(OWNER)["fields"]
    assert fields["discovery_key"] == RESTRICTED["key"] and fields["discovery_version"] == version


@pytest.mark.parametrize("change", ["caveat", "restriction", "recheck", "removed", "invalid", "unreadable"])
def test_a_record_that_changed_after_it_was_taken_holds_the_request_even_when_confirmed(env, change):
    with outbound_blocked() as calls:
        client, csrf = taken_and_confirmed(env, RESTRICTED)
        _, preview, _ = stores(env)
        changed = copy.deepcopy(RESTRICTED)
        if change == "caveat":
            changed["review_context"]["caveats"] = [{"applies_to": "solo", "note": "Individual eligibility is now unclear."}]
        elif change == "restriction":
            changed["review_context"]["locations"].append({"kind": "restriction", "buyer_words": "Testland residents only",
                                                           "source": "https://lighthouse-test.example/qa"})
        elif change == "recheck":
            changed = with_recheck(changed, iso(30))
        if change == "removed":
            write(folder(env), [OPEN])
        elif change == "invalid":
            write(folder(env), [{**RESTRICTED, "review_context": {"caveats": "broken"}}])
        elif change == "unreadable":
            (folder(env) / "proposal_discovery.json").write_text("{not json", encoding="utf-8")
        else:
            write(folder(env), [changed])
        held_by_the_list(env, client, csrf, preview)
    nothing_sent(env, calls)


def test_an_unchanged_record_still_qualifies_and_drafts_once(env):
    _, preview, _ = stores(env)
    with outbound_blocked() as calls:
        client, csrf = taken_and_confirmed(env, RESTRICTED)
        write(folder(env), [RESTRICTED, OPEN])                         # another record added; this one unchanged
        assert LIST_CHANGED not in review_page(client)
        url = shown_url(client, "draft")
        assert client.post(url, data={"csrf": csrf}).status_code == 303
        assert client.post(url, data={"csrf": csrf}).status_code == 303           # a second press adds nothing
    [draft] = all_drafts(preview)
    assert draft["subject"] == RESTRICTED["subject"]["text"]
    nothing_sent(env, calls)


def test_start_over_and_take_the_updated_record_shows_its_new_context_unticked(env):
    client, csrf = taken_and_confirmed(env, RESTRICTED)
    old_draft = shown_url(client, "draft")                            # the form shown before the list changed
    updated = copy.deepcopy(RESTRICTED)
    updated["review_context"]["caveats"] = [{"applies_to": "solo", "note": "Individual eligibility is now unclear."}]
    write(folder(env), [updated])
    assert client.post(shown_url(client, "remove"), data={"csrf": csrf}).status_code == 303
    review = take(client, csrf, updated["key"])
    entry = stores(env)[2].get(OWNER)
    assert entry["confirmed"] == {} and entry["fields"]["discovery_version"] != ""
    assert re.findall(r'type="checkbox" name="(\w+)" value="yes" checked', review) == []
    assert LIST_CHANGED not in review
    assert "Individual eligibility is now unclear." in beside(review, "solo")
    for term in RESTRICTED["contract_terms"]:
        assert term["text"] in review
    assert client.post(old_draft, data={"csrf": csrf}).status_code == 409   # the old page's form is stale


def test_the_list_hold_is_scoped_to_the_owner_who_took_the_old_record(env):
    write(folder(env), [RESTRICTED])
    a, a_csrf = ready(env, "a@test.co")
    take(a, a_csrf, RESTRICTED["key"])
    changed = copy.deepcopy(RESTRICTED)
    changed["review_context"]["notes"] = [{"text": "A later note."}]
    write(folder(env), [changed])
    b, b_csrf = ready(env, "b@test.co")
    take(b, b_csrf, RESTRICTED["key"])
    assert LIST_CHANGED in review_page(a) and LIST_CHANGED not in review_page(b)


@pytest.mark.parametrize("identity", [
    {"discovery_key": "lighthouse-plan-2099"},                                   # half of it
    {"discovery_version": "abcdef012345"},
    {"discovery_key": "Not A Key!", "discovery_version": "abcdef012345"},
    {"discovery_key": "lighthouse-plan-2099", "discovery_version": "short"},
    {"discovery_key": ["lighthouse-plan-2099"], "discovery_version": None},
])
def test_malformed_saved_identity_is_held_safely(env, identity):
    write(folder(env), [RESTRICTED])
    client, csrf = ready(env)
    _, preview, manual = stores(env)
    assert manual.add(OWNER, {**OPEN["fields"], "added_from": "verified_list", **identity})
    confirm(client, csrf)
    held_by_the_list(env, client, csrf, preview)


def test_a_hand_entry_cannot_supply_list_identity_or_context(env):
    from test_proposal_manual_web import REQUEST
    client, csrf = ready(env)
    forged = {"discovery_key": RESTRICTED["key"], "discovery_version": "abcdef012345", "added_from": "verified_list",
              "review_context": '{"caveats": []}', "posting_evidence": '{"solo": "Individuals welcome."}'}
    assert client.post(MANUAL, data={"csrf": csrf, **REQUEST, **forged}).status_code == 303
    fields = stores(env)[2].get(OWNER)["fields"]
    assert not set(forged) & set(fields)                                # only the form's own fields were kept
    confirm(client, csrf)
    page = review_page(client)
    assert LIST_CHANGED not in page and ">Draft for review</button>" in page   # typed in by hand: unchanged behaviour


def test_a_request_saved_without_identity_never_reads_the_list(env):
    (folder(env) / "proposal_discovery.json").write_text("{not json", encoding="utf-8")   # even an unreadable list
    client, csrf = ready(env)
    _, preview, manual = stores(env)
    assert manual.add(OWNER, {**OPEN["fields"], "added_from": "verified_list", "subject": OPEN["subject"]["text"],
                              "subject_instruction": OPEN["subject"]["instruction"],
                              "subject_source": OPEN["subject"]["source"]})
    confirm(client, csrf)
    assert client.post(shown_url(client, "draft"), data={"csrf": csrf}).status_code == 303
    assert len(all_drafts(preview)) == 1

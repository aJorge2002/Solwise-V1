"""The proposal matches page says the answer first (owner, 2026-12-21, "whole site is a mess"): usable requests open,
everything else set aside on one line with one reason, and no warning shown twice."""

from __future__ import annotations

import re

import pytest

from gambit.outreach.match_page import arrange

from test_agency_web import text
from test_proposal_match_web import BUYER_URL, PAGE, env, page, search, signed  # noqa: F401  (env is a fixture)

NO_EMAIL = "No proposal email designated by the buyer was found."
URL = "https://board.test/jobs/1"
ELSEWHERE = f"(found elsewhere on {URL}, not clearly part of this posting: check it)"
# what the live page held for one UN posting, 2026-12-21
REVIEW = ["No deadline is listed, so it cannot be shown open.", "No deadline is listed.",
          "The posting does not show a proposal email designated by the buyer.",
          "The posting does not show a deadline with its time and time zone.",
          "The posting does not show whether responding requires a paid service.",
          f"The posting describes this in two ways: two different deadline dates (2026-12-24, 2026-12-29) {ELSEWHERE}",
          "The posting describes this in two ways: the page also shows a deadline (2026-12-29) that the posting text "
          f'used does not {ELSEWHERE}: "Closes 29 Dec 2026 · 8 days 23:59 EST (UTC-5)"']


def service(name, shared, status="blocked", blockers=(NO_EMAIL,), review=tuple(REVIEW)):
    return {"id": name, "name": name, "status": status, "shared": list(shared), "blockers": list(blockers),
            "review": list(review)}


def match(shared=(), status="blocked", blockers=(NO_EMAIL,), review=tuple(REVIEW), **more):
    return {"key": "f-1", "origin": "curated", "version": "0" * 12, "buyer": "UNODC", "scope": "Tax consultant",
            "source_url": URL, "deadline_text": "", "source_name": "UN Job Net", "status": status,
            "blockers": list(blockers), "review": list(review), "reasons": [], "service_terms": [], "support": [],
            "evidence": {}, "services": [service("Websites", ()), service("Reporting", shared, status, blockers, review)],
            **more}


def one(m):
    view = arrange({"matches": [m]})
    assert len(view["open"]) + len(view["aside"]) == 1
    return (view["open"] or view["aside"])[0], bool(view["open"])


@pytest.mark.parametrize("shared,why", [
    ((), "Not what you sell"),
    (("lead",), "Only “lead” matches what you sell"),
    (("improved (the posting writes improve)",), "Only “improved” matches what you sell"),
    (("analysis", "data", "reporting"), "Fits Reporting, but names no email for proposals. Open the posting to see how to apply."),
    (("data analysis",), "Fits Reporting, but names no email for proposals. Open the posting to see how to apply."),
])
def test_a_blocked_request_is_set_aside_with_one_reason(shared, why):
    m, opened = one(match(shared))
    assert not opened and m["why"] == why


@pytest.mark.parametrize("blocker,why", [
    ("The deadline has passed.", "Closed: the deadline has passed"),
    ("Responding requires paying for another service.", "You would have to pay to respond"),
    ("Unresolved caveat: the budget was withdrawn", "Unresolved caveat: the budget was withdrawn"),
])
def test_the_reason_that_matters_most_is_the_one_shown(blocker, why):
    assert one(match(("data analysis",), blockers=(NO_EMAIL, blocker)))[0]["why"] == why


def test_one_shared_word_is_set_aside_but_a_real_fit_or_a_qualifying_request_stays_open():
    assert one(match(("management",), "needs_review", ()))[1] is False
    assert one(match(("data", "reporting"), "needs_review", ()))[1] is True
    assert one(match(("management",), "qualifying", (), ()))[1] is True


def test_without_chosen_services_the_approved_facts_decide():
    def facts(shared, support=()):
        return match(status="needs_review", blockers=(), services=[], support=list(support),
                     reasons=[{"text": "Lead classroom of 20 students", "shared": list(shared), "source": "resume"}])
    m, opened = one(facts(["lead"]))
    assert not opened and m["why"] == "Only “lead” matches what you sell"
    assert one(facts(["strategic plan"]))[1] is True
    assert one(facts([], [{"text": "x", "similarity": 0.5}]))[1] is True   # kept by meaning alone


def test_each_warning_is_said_once_and_the_date_is_not_denied():
    m, _ = one(match(("data analysis",)))
    lines = m["lines"]
    assert len(lines) == len(set(lines))
    assert not any("No deadline is listed" in x or "found elsewhere on" in x for x in lines)
    [date] = [x for x in lines if "29 Dec 2026" in x]
    assert '"Closes 29 Dec 2026 · 8 days 23:59 EST (UTC-5)"' in date and "other closing dates" in date
    assert m["closes"] == "29 Dec 2026"
    assert sum("proposal email" in x for x in lines) == 0      # the blocker already says it
    assert m["blockers"] == [NO_EMAIL]
    assert any("paid service" in x for x in lines)


def test_a_posting_with_no_date_at_all_says_so_once():
    m, _ = one(match(("data analysis",), review=REVIEW[:5]))
    assert [x for x in m["lines"] if "deadline" in x] == ["No deadline is listed."] and m["closes"] == ""


def test_a_real_conflict_inside_the_posting_is_kept():
    clash = "The posting describes this in two ways: two different deadline dates (2027-01-18, 2027-02-02)"
    assert clash in one(match(("data analysis",), review=[clash]))[0]["lines"]


def test_a_service_lists_only_what_differs_from_the_request():
    m = match(("data analysis",))
    m["services"][0]["review"].append("The budget is under this service's minimum.")
    got = one(m)[0]["services"]
    assert got[0]["extra"] == ["The budget is under this service's minimum."] and got[1]["extra"] == []


def test_the_answer_comes_first():
    assert arrange({"matches": [match(), match()]})["answer"] == "None of these 2 requests fit yet."
    assert arrange({"matches": [match()]})["answer"] == "The 1 request found does not fit."
    fits = match(("data", "reporting"))
    assert arrange({"matches": [match(), fits]})["answer"] == "1 of these 2 requests fits, but nothing to email yet."
    assert arrange({"matches": [fits, fits]})["answer"] == "2 of these 2 requests fit, but nothing to email yet."
    assert arrange({"matches": [fits]})["answer"] == "The 1 request found fits, but nothing to email yet."
    good = match(("data", "reporting"), "qualifying", (), ())
    check = match(("data", "reporting"), "needs_review", ())
    assert arrange({"matches": [good, check, match()]})["answer"] == "1 request ready to reply to, 1 worth checking."
    assert arrange({"matches": [check, check]})["answer"] == "2 requests worth checking."
    assert arrange({"matches": []})["answer"] == "No matching requests found."


def test_an_older_or_damaged_saved_search_still_shows():
    assert arrange({"matches": [{"key": "f-1", "status": "blocked"}]})["aside"][0]["why"]
    assert arrange({})["open"] == []


# ------------------------------------------------------------------------------------------- the page
def test_the_page_opens_what_fits_and_folds_the_rest(env):   # noqa: F811
    client, csrf = signed(env)
    html_ = search(client, csrf)
    top = html_[html_.index('id="match-stages"'):html_.index('id="match-results"')]
    assert "ready to reply to" in top
    article = html_[html_.index("Lantern Test Fund") - 400:]
    assert "Take into review</button>" in article and f'href="{BUYER_URL}"' in article


def test_sources_and_search_notes_are_folded(env):   # noqa: F811
    client, csrf = signed(env)
    html_ = search(client, csrf)
    assert re.search(r'<details[^>]* id="match-sources">', html_) and '<details id="match-how">' in html_
    notes = html_[html_.index('id="match-how"'):html_.index('id="match-results"')]
    assert 'data-stage="curated"' in notes and 'id="match-ranking"' in notes


def test_the_request_form_has_no_line_break_between_a_label_and_its_box(env):   # noqa: F811
    client, _csrf = signed(env)
    form = text(client.get("/work/outreach/proposal-request"))
    form = form[form.index('id="manual-form"'):]
    assert "</label><br>" not in form[:form.index("</form>")]


def test_the_live_un_page_is_five_short_lines(env):   # noqa: F811
    from test_proposal_match_web import found_store
    client, _csrf = signed(env)
    found_store(env).remember("id-solo@test.co", {
        "checked_at": "2026-12-21 23:46 UTC", "target": 5, "qualifying": 0, "stages": [],
        "ranking": {"method": "words", "note": "Ranked by shared words only."},
        "matches": [match(("lead",) if i else (), key=f"f-{i:04x}") for i in range(5)]})
    html_ = page(client)
    assert "None of these 5 requests fit yet." in html_
    assert html_.count('class="match-aside"') == 5 and 'id="match-open"' not in html_
    assert html_.count("Blocked: " + NO_EMAIL) == 5                  # once per request, not once per service
    assert html_.count("No deadline is listed") == 0
    main = html_[html_.index('id="match-stages"'):]
    assert re.search(r'href="/work/outreach"[^>]*>Find buyers', main)   # what to do instead

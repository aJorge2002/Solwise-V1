"""Trafilatura, Sentence Transformers and RapidFuzz in proposal matching (2026-12-19), offline.

Fictional pages and records only. Semantic ranking uses an injected fake encoder (concept counts, unit length), so no
model, download or network is needed; the real model is checked separately by a smoke test outside this suite. Tests
that need Trafilatura or RapidFuzz themselves skip when the library is not installed; the fallbacks are tested by
switching each library off.
"""

from __future__ import annotations

import math
import re
from dataclasses import replace
from datetime import date

import pytest
from proposal_discovery_fixtures import CLOSED, OPEN, RESTRICTED
from test_proposal_match import cand, changed, sender, stage

from gambit.outreach import proposal_match, proposal_semantic, proposal_sources
from gambit.outreach.htmlparse import parse
from gambit.outreach.proposal_match import (Capabilities, canonical_url, eligibility, find_matches, fit, identity,
                                            possible_duplicate, same_posting)
from gambit.outreach.proposal_sources import extract_checked, main_text_view

ON = date(2098, 12, 20)
CHECKED = "2098-12-20 10:00 UTC"
URL = "https://lantern-fund.example/rfp/evaluation"

# --------------------------------------------------------------------------------------------- a fake encoder
CONCEPTS = [
    {"evaluate", "evaluated", "evaluation", "evaluations", "assessment", "assess", "assessed", "appraisal", "review"},
    {"mentoring", "mentorship", "coaching", "tutoring", "youth"},
    {"plan", "planning", "strategic", "strategy", "roadmap", "retreat", "retreats"},
    {"bookkeeping", "accounting", "ledger", "payroll", "audit", "invoices"},
    {"website", "web", "design", "redesign", "wordpress"},
]


class FakeEncoder:
    """Texts -> unit vectors of concept counts (plus a small constant), recording every text it is given."""

    def __init__(self, fail: bool = False):
        self.seen: list[str] = []
        self.calls = 0
        self.fail = fail

    def __call__(self, texts):
        self.calls += 1
        self.seen += texts
        if self.fail:
            raise RuntimeError("model broke")
        out = []
        for t in texts:
            words = re.findall(r"[a-z]+", t.lower())
            v = [sum(w in group for w in words) for group in CONCEPTS] + [0.05]
            n = math.sqrt(sum(x * x for x in v))
            out.append([x / n for x in v])
        return out


EVAL_FACT = "Assessed youth coaching initiatives for three grantmakers."      # no word shared with the requests below
BOOKS_FACT = "Kept the books and payroll for a small charity."


def req(key, scope, quote="", base=OPEN, **fields):
    """A fictional request built on a verified record, with its own key, title and quote."""
    fields.setdefault("source_url", f"https://{key}.example/rfp")    # each request its own posting
    c = changed(cand(base), key, scope=scope, quote=quote, **fields)
    return replace(c, evidence={k: v for k, v in c.evidence.items() if k != "project"})


def caps_of(*facts):
    return Capabilities.from_sender(sender(*facts, source="resume"))


# --------------------------------------------------------------------------------------------- Trafilatura
CLUTTERED = """<html><head><title>Request for proposals: youth mentoring evaluation</title></head><body>
<nav><a href="/login">Log in</a> <a href="/jobs">Jobs</a> Apply by 1 March 2099 for the Finance Officer post</nav>
<aside class="sidebar"><h3>Other listings</h3><p>Apply by 5 February 2099: Program Assistant at Other Test Org</p>
<p>Questions about membership: help@board.example</p></aside>
<main><article><h1>Request for proposals: youth mentoring evaluation</h1>
<p>Issued by: Lantern Test Fund</p>
<p>Lantern Test Fund invites individual consultants to submit proposals for an evaluation of our youth mentoring
program. The work can be done remotely.</p>
<p>Questions may be sent to <a href="mailto:questions@lantern-fund.example">questions@lantern-fund.example</a> by
10 January 2099.</p>
<p>Proposals must be emailed to <a href="mailto:proposals@lantern-fund.example">our proposals inbox</a>
(proposals@lantern-fund.example). Proposals are due 15 January 2099 at 5:00 PM PST.</p>
<p>The fee is up to $9,000. Responding is free of charge.</p>
</article></main>
<footer>Subscribe: newsletter@board.example | Value Membership $9.99 a month</footer></body></html>"""


def checked(raw, url=URL, **kw):
    return extract_checked(parse(url, raw), raw, url, CHECKED, origin="curated", source_name="Test Board", **kw)


def words_of(raw):
    return " ".join(re.sub(r"<[^>]+>", " ", raw).split())


def test_main_text_keeps_the_buyers_instruction_and_drops_the_clutter():
    pytest.importorskip("trafilatura")
    c = checked(CLUTTERED)
    assert c is not None and c.buyer == "Lantern Test Fund"
    assert c.fields["email"] == "proposals@lantern-fund.example"          # not the questions or newsletter inbox
    assert c.fields["deadline_date"] == "2099-01-15"                      # not another listing's "Apply by"
    assert "Proposals must be emailed" in c.fields["instruction"]
    assert c.fields["instruction"] in words_of(CLUTTERED)                 # the buyer's exact words, nothing joined
    assert c.fields["source_url"] == URL                                  # the original address is kept
    assert not any("whole page" in x for x in c.conflicts)
    view = main_text_view(parse(URL, CLUTTERED), CLUTTERED)
    text = " ".join(line for b in view.blocks for line in b.lines)
    assert "Finance Officer" not in text and "Value Membership" not in text and "Program Assistant" not in text
    assert "proposals@lantern-fund.example" in view.mail_context            # mailto destinations are kept


def test_an_instruction_only_outside_the_main_text_holds_the_request_for_review():
    pytest.importorskip("trafilatura")
    raw = CLUTTERED.replace('<p>Proposals must be emailed to <a href="mailto:proposals@lantern-fund.example">our '
                            'proposals inbox</a>\n(proposals@lantern-fund.example). Proposals are due 15 January 2099 at 5:00 PM PST.</p>',
                            "").replace("</aside>", "<p>Proposals must be emailed to proposals@lantern-fund.example by "
                                                    "15 January 2099 at 5:00 PM PST.</p></aside>")
    view = main_text_view(parse(URL, raw), raw)
    assert view is not None and "proposals@lantern-fund.example" not in " ".join(l for b in view.blocks for l in b.lines)
    c = checked(raw)
    assert c is not None
    assert any("page also shows a proposal email (proposals@lantern-fund.example)" in x for x in c.conflicts)
    assert eligibility(c, ON).status != "qualifying"                      # never silently dropped, never qualifying


@pytest.mark.parametrize("how", ["missing", "raises", "nothing"])
def test_without_a_usable_main_text_the_whole_page_is_read(monkeypatch, how):
    class Broken:
        @staticmethod
        def extract(*a, **k):
            if how == "raises":
                raise ValueError("bad page")
            return None
    monkeypatch.setattr(proposal_sources, "_trafilatura", None if how == "missing" else Broken)
    c = checked(CLUTTERED)
    assert c is not None and c.fields["email"] == "proposals@lantern-fund.example"
    assert main_text_view(parse(URL, CLUTTERED), CLUTTERED) is None


@pytest.mark.parametrize("raw", ["", "   ", "<<<>>>\x00 not html", "<html><body><p>Hi</p></body></html>",
                                 "<html><body>" + "<div>" * 5000 + "</body></html>"])
def test_empty_or_malformed_html_never_crashes(raw):
    assert checked(raw) is None
    assert main_text_view(parse(URL, raw), raw) is None


def test_a_mailto_link_alone_is_not_a_proposal_instruction():
    raw = CLUTTERED.replace("(proposals@lantern-fund.example). ", "")
    assert raw != CLUTTERED
    c = checked(raw)
    assert c is not None and c.fields["email"] == "" and "email" in c.missing
    assert eligibility(c, ON).status == "blocked"


def test_a_main_text_without_buyer_falls_back_to_the_whole_page(monkeypatch):
    class Thin:
        @staticmethod
        def extract(*a, **k):
            return "<html><body><p>" + "Program evaluation for a youth mentoring program, remote. " * 4 + "</p></body></html>"
    monkeypatch.setattr(proposal_sources, "_trafilatura", Thin)
    c = checked(CLUTTERED)
    assert c is not None and c.buyer == "Lantern Test Fund" and c.fields["email"] == "proposals@lantern-fund.example"


# --------------------------------------------------------------------------------------------- semantic ranking
def test_a_semantic_match_with_little_keyword_overlap_is_kept_and_explained():
    enc = FakeEncoder()
    hidden = req("eval-1", "Appraisal of a mentorship scheme", "We want an outside appraisal of our mentorship scheme.")
    caps = caps_of(EVAL_FACT)
    assert fit(hidden, caps)[0] == 0                                      # no shared words at all
    assert find_matches(caps, [stage("saved", [hidden])], on=ON).matches == []    # dropped without meaning
    out = find_matches(caps, [stage("saved", [hidden])], on=ON, encoder=enc)
    assert [m.candidate.key for m in out.matches] == ["eval-1"]
    m = out.matches[0]
    assert m.semantic is not None and m.semantic >= proposal_semantic.KEEP_SIMILARITY
    assert [(f.text, f.source, f.id) for f, _ in m.support] == [(EVAL_FACT, "resume", "S1")]   # exact, with provenance
    assert out.ranking.method == "semantic" and proposal_semantic.MODEL_REVISION[:7] in out.ranking.note
    payload = proposal_match.to_payload(out, CHECKED)
    assert payload["ranking"]["revision"] == proposal_semantic.MODEL_REVISION
    assert payload["matches"][0]["support"][0]["text"] == EVAL_FACT


def test_a_superficially_similar_request_ranks_lower():
    enc = FakeEncoder()
    caps = caps_of(EVAL_FACT)
    close = req("eval-close", "Assessment of a youth coaching programme")
    shallow = req("books-shallow", "Payroll audit and ledger review for the youth coaching office accounting team",
                  "Bookkeeping, invoices, payroll and audit support.")
    words = find_matches(caps, [stage("saved", [shallow, close])], on=ON)
    out = find_matches(caps, [stage("saved", [shallow, close])], on=ON, encoder=enc)
    assert [m.candidate.key for m in out.matches] == ["eval-close", "books-shallow"]
    assert out.matches[0].semantic > out.matches[1].semantic
    assert {m.eligibility for m in out.matches} == {m.eligibility for m in words.matches}


def test_a_semantically_strong_but_ineligible_request_stays_blocked():
    enc = FakeEncoder()
    caps = caps_of(EVAL_FACT)
    strong = req("closed-eval", "Evaluation and assessment of youth coaching and mentoring", base=CLOSED)
    weak = req("open-eval", "Review of the coaching page on our website", "Website design review.")
    out = find_matches(caps, [stage("saved", [strong, weak])], on=ON, encoder=enc)
    by_key = {m.candidate.key: m for m in out.matches}
    assert by_key["closed-eval"].semantic > by_key["open-eval"].semantic
    assert by_key["closed-eval"].eligibility.status == "blocked"
    assert by_key["closed-eval"].eligibility == eligibility(strong, ON)  # identical to the check without ranking
    assert out.matches[-1].candidate.key == "closed-eval"                 # status first, whatever the score


def test_ranking_never_changes_any_check():
    caps = caps_of(EVAL_FACT, "Facilitated a strategic plan retreat for a board.")
    items = [cand(OPEN), cand(RESTRICTED), cand(CLOSED)]
    with_words = find_matches(caps, [stage("saved", items)], on=ON)
    with_meaning = find_matches(caps, [stage("saved", items)], on=ON, encoder=FakeEncoder())
    words = {m.candidate.key: m.eligibility for m in with_words.matches}
    meaning = {m.candidate.key: m.eligibility for m in with_meaning.matches}
    assert set(words) <= set(meaning)                                     # meaning may keep more, never fewer
    assert all(meaning[k] == words[k] for k in words)
    assert all(m.eligibility == eligibility(m.candidate, ON) for m in with_meaning.matches)
    assert with_words.qualifying == with_meaning.qualifying


def test_ties_and_irrelevant_candidates():
    enc = FakeEncoder()
    caps = caps_of(EVAL_FACT)
    a = changed(req("tie-b", "Assessment of youth coaching"), "tie-b", buyer="Beta Test Trust")
    b = changed(req("tie-a", "Assessment of youth coaching"), "tie-a", buyer="Alpha Test Trust",
                source_url="https://alpha-test.example/rfp")
    junk = req("junk", "Catering for an annual gala dinner", "Menus and table linen.")
    out = find_matches(caps, [stage("saved", [a, junk, b])], on=ON, encoder=enc)
    assert [m.candidate.key for m in out.matches] == ["tie-a", "tie-b"]   # equal: by buyer, then key; junk dropped
    again = find_matches(caps, [stage("saved", [b, junk, a])], on=ON, encoder=enc)
    assert [m.candidate.key for m in again.matches] == ["tie-a", "tie-b"]


def test_only_this_owners_approved_facts_are_ever_encoded():
    enc = FakeEncoder()
    mine = sender((EVAL_FACT, True), ("PENDING résumé line about coaching", False), ("REJECTED line", None),
                  source="resume")
    mine["facts"].append({"id": "S9", "text": "RAW résumé text", "approved": "yes"})
    other = sender("OTHER OWNER fact about coaching assessment")
    caps = Capabilities.from_sender(mine)
    Capabilities.from_sender(other)                                       # another owner's record exists, unused
    find_matches(caps, [stage("saved", [req("e", "Assessment of youth coaching")])], on=ON, encoder=enc)
    joined = " ".join(enc.seen)
    assert EVAL_FACT in enc.seen
    for absent in ("PENDING", "REJECTED", "RAW résumé", "OTHER OWNER"):
        assert absent not in joined


def test_changed_or_removed_facts_count_at_once_with_no_cache():
    enc = FakeEncoder()
    item = req("e", "Assessment of youth coaching")
    first = find_matches(caps_of(EVAL_FACT), [stage("saved", [item])], on=ON, encoder=enc)
    assert [f.text for f, _ in first.matches[0].support] == [EVAL_FACT]
    edited = "Assessed adult literacy tutoring for a library."
    second = find_matches(caps_of(edited), [stage("saved", [item])], on=ON, encoder=enc)
    assert [f.text for f, _ in second.matches[0].support] == [edited]
    gone = find_matches(caps_of(BOOKS_FACT), [stage("saved", [item])], on=ON, encoder=enc)
    assert gone.matches == []                                             # the removed fact no longer keeps it
    assert enc.calls == 3 and not proposal_semantic._loaded               # encoded each time; nothing stored


def test_no_approved_facts_or_only_a_service():
    enc = FakeEncoder()
    none = find_matches(Capabilities.from_sender(sender()), [stage("saved", [cand(OPEN)])], on=ON, encoder=enc)
    assert none.no_capabilities and enc.calls == 0
    service_only = Capabilities.from_sender(sender(service="strategic plan facilitation"))
    out = find_matches(service_only, [stage("saved", [cand(OPEN)])], on=ON, encoder=enc)
    assert enc.calls == 0 and out.ranking.method == "words" and "only a confirmed service" in out.ranking.note
    assert out.matches and out.matches[0].semantic is None


def test_a_failing_encoder_falls_back_to_words_and_says_so():
    hidden = req("hidden", "Appraisal of a mentorship scheme")
    shared = req("shared", "Assessed youth coaching initiatives for a grantmaker")
    out = find_matches(caps_of(EVAL_FACT), [stage("saved", [hidden, shared])], on=ON, encoder=FakeEncoder(fail=True))
    assert [m.candidate.key for m in out.matches] == ["shared"]           # nothing kept by meaning alone
    assert all(m.semantic is None and m.support == () for m in out.matches)
    assert out.ranking.method == "words" and "failed while ranking (RuntimeError)" in out.ranking.note


def test_a_malformed_encoder_result_is_a_failure_not_a_ranking():
    for bad in (lambda t: [[1.0, 0.0]] * (len(t) - 1), lambda t: [[float("nan")]] * len(t), lambda t: [[]] * len(t)):
        with pytest.raises(ValueError):
            proposal_semantic.similarities(bad, ["a fact"], ["a request"])
        out = find_matches(caps_of(EVAL_FACT), [stage("saved", [req("s", "Assessed youth coaching")])], on=ON,
                           encoder=bad)
        assert out.ranking.method == "words"


def test_without_an_encoder_the_page_says_semantic_ranking_did_not_run():
    out = find_matches(caps_of(EVAL_FACT), [stage("saved", [req("s", "Assessed youth coaching")])], on=ON,
                       encoder_note="the semantic model is not set up on this computer")
    assert out.ranking.method == "words"
    assert out.ranking.note == "Ranked by shared words only: the semantic model is not set up on this computer."
    assert out.matches[0].semantic is None


def test_inputs_are_bounded(monkeypatch):
    enc = FakeEncoder()
    monkeypatch.setattr(proposal_semantic, "MAX_CANDIDATES", 2)
    items = [req(f"r{i}", f"Assessed youth coaching {i}", source_url=f"https://t{i}.example/r") for i in range(4)]
    long_fact = "Assessed youth coaching " + "and more " * 400
    out = find_matches(caps_of(long_fact), [stage("saved", items)], on=ON, encoder=enc)
    assert "2 requests beyond the first 2 were ranked by shared words only" in out.ranking.note
    assert max(len(t) for t in enc.seen) <= max(proposal_semantic.MAX_FACT_CHARS, proposal_semantic.MAX_REQUEST_CHARS)
    assert len([t for t in enc.seen if t.startswith("Assessed youth coaching ")]) == 2 + 1
    assert proposal_semantic.clip("one two three", 9) == "one two"     # cut at a word, the original unchanged


def test_the_local_model_is_never_downloaded_or_loaded_without_setup(tmp_path, monkeypatch):
    encoder, why = proposal_semantic.local_encoder(tmp_path / "nothing-here")
    assert encoder is None and "not set up" in why
    folder = tmp_path / "m"
    folder.mkdir()
    (folder / "model.safetensors").write_bytes(b"not the pinned weights")
    encoder, why = proposal_semantic.local_encoder(folder)
    assert encoder is None and "do not match the pinned revision" in why
    monkeypatch.setenv("GAMBIT_SEMANTIC", "off")
    assert "turned off" in proposal_semantic.local_encoder(folder)[1]
    assert proposal_semantic.model_dir(tmp_path).parts[-2:] == ("all-MiniLM-L6-v2", proposal_semantic.MODEL_REVISION)


# --------------------------------------------------------------------------------------------- RapidFuzz and identity
def test_canonical_addresses_keep_the_query_and_drop_tracking():
    assert canonical_url("https://www.Board.example/jobs/?job_id=7&utm_source=x#top") == "board.example/jobs?job_id=7"
    assert canonical_url("http://board.example/jobs?b=2&a=1") == canonical_url("https://board.example/jobs?a=1&b=2")
    assert canonical_url("mailto:x@y.example") == "" and canonical_url("") == ""


def test_postings_that_differ_only_by_their_query_stay_apart():
    one = req("p1", "Evaluate a mentoring programme", source_url="https://board.example/job?job_id=1")
    two = req("p2", "Evaluate a mentoring programme", source_url="https://board.example/job?job_id=2")
    assert identity(one) != identity(two) and not same_posting(one, two)
    out = find_matches(caps_of("Evaluated a mentoring programme."), [stage("saved", [one, two])], on=ON)
    assert len(out.matches) == 2


def test_a_buyer_spelled_slightly_differently_at_the_same_address_is_one_posting():
    pytest.importorskip("rapidfuzz")
    saved = replace(req("s", "Evaluate a mentoring programme"), origin="saved")
    fresh = replace(changed(saved, "f", buyer="Harbor Test Alliance, Inc."), origin="curated")
    other_buyer = replace(changed(saved, "o", buyer="Harbor Test Trust"), origin="curated")
    assert same_posting(saved, fresh) and not same_posting(saved, other_buyer)
    out = find_matches(caps_of("Evaluated a mentoring programme."),
                       [stage("saved", [saved]), stage("curated", [fresh, other_buyer])], on=ON, target=25)
    assert sorted(m.candidate.key for m in out.matches) == ["f", "o"]     # the fresh read replaced the saved copy


def test_without_rapidfuzz_names_are_compared_exactly(monkeypatch):
    monkeypatch.setattr(proposal_match, "_fuzz", None)
    saved = req("s", "Evaluate a mentoring programme")
    assert not same_posting(saved, changed(saved, "f", buyer="Harbor Test Alliance, Inc."))
    assert same_posting(saved, changed(saved, "g", buyer="Harbor  test alliance"))
    assert not possible_duplicate(saved, changed(saved, "h", source_url="https://elsewhere.example/r"))
    assert fit(req("x", "Facilitaton of a retreat"), caps_of("Facilitation of planning."))[0] == 0


def test_possible_duplicates_are_flagged_never_merged():
    pytest.importorskip("rapidfuzz")
    base = req("a", "Facilitate a five-year strategic plan with staff and board")
    copy = changed(base, "b", source_url="https://mirror-board.example/listing/99", buyer="Harbor Test Alliance Inc",
                   scope="Facilitate a 5-year strategic plan with staff and board.")
    distinct = changed(base, "c", source_url="https://harbor-test.example/rfp/fundraising",
                       scope="Facilitate a five-year fundraising plan with staff and board")
    other_day = changed(copy, "d", deadline_date="2099-02-18", source_url="https://third.example/r")
    assert possible_duplicate(base, copy) and possible_duplicate(copy, base)
    assert not possible_duplicate(base, distinct)                         # similar words, a different request
    assert not possible_duplicate(base, other_day)                        # a different deadline: not a duplicate
    out = find_matches(caps_of("Facilitated a strategic plan for a board."),
                       [stage("saved", [base, copy, distinct, other_day])], on=ON, target=25)
    assert len(out.matches) == 4                                          # all kept
    flagged = {m.candidate.key: m.duplicates for m in out.matches}
    assert flagged["a"] and flagged["b"] and not flagged["c"]
    assert proposal_match.to_payload(out, CHECKED)["matches"][0]["duplicates"] is not None


def test_spelling_variants_count_as_shared_words_but_short_or_different_words_do_not():
    pytest.importorskip("rapidfuzz")
    caps = caps_of("Facilitation of mentoring retreats.")
    score, reasons, _ = fit(req("x", "Facilitaton for a board retreat"), caps)
    assert score > 0 and any("facilitation (the posting writes facilitaton)" in s for r in reasons for s in r.shared)
    assert reasons[0].fact.text == "Facilitation of mentoring retreats."  # the approved words, unchanged
    assert fit(req("y", "Monitoring of a grant"), caps)[0] == 0           # mentoring vs monitoring: not the same word


def test_emails_deadlines_and_eligibility_are_never_compared_loosely():
    pytest.importorskip("rapidfuzz")
    near = changed(cand(OPEN), "near", email="proposal@harbor-test.example")   # one letter off the instruction
    exact = eligibility(near, ON)
    proposal_match_fuzz = proposal_match._fuzz
    try:
        proposal_match._fuzz = None
        assert eligibility(near, ON) == exact                             # the same with or without RapidFuzz
    finally:
        proposal_match._fuzz = proposal_match_fuzz
    assert exact.status != "qualifying"


def test_a_match_kept_by_meaning_cites_its_supporting_fact_for_review():
    caps = caps_of(EVAL_FACT, BOOKS_FACT)
    hidden = req("eval-1", "Appraisal of a mentorship scheme")
    out = find_matches(caps, [stage("saved", [hidden])], on=ON, encoder=FakeEncoder())
    last = proposal_match.to_payload(out, CHECKED)
    m = last["matches"][0]
    assert proposal_match.cited_facts([], last, m["key"], m["version"], caps) == [EVAL_FACT]
    assert proposal_match.cited_facts([], last, m["key"], "other-version", caps) == []      # another version: none
    assert proposal_match.cited_facts([], last, m["key"], m["version"], caps_of(BOOKS_FACT)) == []   # since removed
    fields = {proposal_match.MATCH_FACTS: [EVAL_FACT]}
    assert proposal_match.facts_no_longer_approved(fields, caps_of(BOOKS_FACT)) == [EVAL_FACT]


# --------------------------------------------------------------------------------------------- the whole page still counts
# 2026-12-19 (review): the main text may only add review. A fictional posting that qualifies on its own, with one
# posting-specific sentence placed outside its main text: the whole page's reading would block or hold it, and so must
# the main text's.
QUALIFYING = """<html><head><title>Request for proposals: youth mentoring evaluation</title></head><body>
<nav><a href="/">Home</a> <a href="/jobs">Jobs</a></nav>
<aside class="sidebar">{aside}</aside>
<main><article><h1>Request for proposals: youth mentoring evaluation</h1>
<p>Issued by: Lantern Test Fund</p>
<p>Lantern Test Fund invites individual consultants to submit proposals for a defined four-month evaluation project of
our youth mentoring program. The work can be done fully remotely from anywhere. Deliverables: an evaluation report
within four months.</p>
<p>Proposals must be emailed to proposals@lantern-fund.example. Proposals are due 15 January 2099 at 5:00 PM PST.</p>
<p>Responding is free of charge.</p>{article}
</article></main>
<footer>Copyright Test Board</footer></body></html>"""


def posting(aside="", article=""):
    return QUALIFYING.format(aside=aside, article=article)


def outside(c):
    return [x for x in c.conflicts if "read outside the posting text used, on " + URL in x]


def test_the_fixture_qualifies_with_nothing_outside_its_main_text():
    pytest.importorskip("trafilatura")
    c = checked(posting())
    assert eligibility(c, ON).status == "qualifying" and outside(c) == []


SIDEBAR = {
    "paid": "<p>Important: all bidders must register on our paid tender portal and pay a $50 registration fee to submit.</p>",
    "portal": "<p>All bidders must register on the supplier portal before responding.</p>",
    "second email": "<p>Proposals must be emailed to bids@lantern-fund.example.</p>",
    "on site": "<p>Note for this posting: the consultant must work on site in Testville three days a week.</p>",
    "travel": "<p>For this assignment, travel is required to Testville every month.</p>",
    "firms only": "<p>Eligibility: only registered firms may apply; individual consultants are not eligible.</p>",
    "location": "<p>Applicants must be based in Testland to apply for this request.</p>",
}


@pytest.mark.parametrize("name", list(SIDEBAR))
def test_main_text_never_erases_what_the_whole_page_would_block_or_hold(monkeypatch, name):
    pytest.importorskip("trafilatura")
    raw = posting(aside=SIDEBAR[name])
    view = main_text_view(parse(URL, raw), raw)
    assert view is not None and SIDEBAR[name][3:40] not in " ".join(l for b in view.blocks for l in b.lines)
    c = checked(raw)
    status = eligibility(c, ON).status
    with monkeypatch.context() as m:                                      # the whole page, read as before Trafilatura
        m.setattr(proposal_sources, "_trafilatura", None)
        before = eligibility(checked(raw), ON).status
    order = {"qualifying": 0, "needs_review": 1, "blocked": 2}
    assert status != "qualifying" and order[status] >= order[before] - (name == "second email")
    kept = outside(c)
    assert kept, c.conflicts                                              # the evidence, its page and its words
    words = re.sub(r"<[^>]+>", "", SIDEBAR[name]).split(";")[0][:60]
    assert any(words[:40] in x for x in kept)
    if name == "paid":
        assert status == "blocked" and "free" not in c.evidence           # "free to respond" no longer stands alone
        assert "Responding requires paying for another service." in eligibility(c, ON).blockers


def test_the_review_reproductions_paid_portal_and_second_email():
    """The two failures the review reproduced: Qualifies by main text, Blocked by the whole page."""
    pytest.importorskip("trafilatura")
    assert eligibility(checked(posting(aside=SIDEBAR["paid"])), ON).status == "blocked"
    c = checked(posting(aside=SIDEBAR["second email"]))
    assert eligibility(c, ON).status == "needs_review"
    assert any("bids@lantern-fund.example, proposals@lantern-fund.example" in x for x in outside(c))


def test_a_required_subject_only_outside_the_main_text_holds_drafting():
    pytest.importorskip("trafilatura")
    c = checked(posting(aside='<p>Use the subject line "Lantern Eval 2099" for every proposal.</p>'))
    assert c.fields["subject"] == "" and "Lantern Eval 2099" in c.fields["subject_instruction"]
    assert c.fields["subject_source"] == URL and eligibility(c, ON).status == "needs_review"


def test_a_subject_in_the_main_text_and_a_different_one_outside_is_held():
    pytest.importorskip("trafilatura")
    c = checked(posting(aside='<p>Use the subject line "Other Subject" for every proposal.</p>',
                        article='<p>Please use the subject line "Lantern Eval 2099".</p>'))
    assert c.fields["subject"] == "" and eligibility(c, ON).status == "needs_review"


# --------------------------------------------------------------------------------------------- required subjects
@pytest.mark.parametrize("clause, subject", [
    ('Please use the subject line "Lantern Eval 2099" when you send it.', "Lantern Eval 2099"),
    ("Include \u201cLantern\u00a0Eval   2099\u201d in the email subject.", "Lantern Eval 2099"),
    ("The email subject must read \u2018RFP 12: Youth Evaluation\u2019.", "RFP 12: Youth Evaluation"),
    ('Subject: "Lantern Eval 2099"', "Lantern Eval 2099"),
])
def test_an_exact_quoted_subject_is_read_as_written(clause, subject):
    read, conflicts = proposal_sources.required_subject([clause])
    assert read == (subject, clause) and conflicts == []


@pytest.mark.parametrize("clause", [
    "Please include Lantern Eval 2099 in the email subject line.",                   # no quotes: where does it end?
    'Use the subject line "Lantern Eval - [Your Name]".',                            # a pattern to fill in
    'Include "RFP 12" and your organization name in the subject line.',              # more than the quote
    'Use the subject line "RFP 12" or "Lantern RFP".',                               # two texts in one clause
    'Use the subject line "' + "x" * 220 + '".',                                     # too long to keep whole
])
def test_a_subject_that_cannot_be_read_exactly_is_held(clause):
    read, conflicts = proposal_sources.required_subject([clause])
    assert read == ("", clause) and conflicts and "could not be read exactly" in conflicts[0]


@pytest.mark.parametrize("clause", ["Awards are subject to board approval.",
                                    "The subject of the evaluation is our youth mentoring program.",
                                    "Proposals must be emailed to proposals@lantern-fund.example."])
def test_other_uses_of_the_word_are_not_a_subject_requirement(clause):
    assert proposal_sources.required_subject([clause]) == (None, [])


def test_two_different_subjects_are_a_conflict_and_the_same_one_twice_is_not():
    a, b = 'Use the subject line "Lantern Eval".', 'The email subject must read "Lantern Review".'
    read, conflicts = proposal_sources.required_subject([a, b])
    assert read == ("", a) and "more than one required email subject" in conflicts[0]
    assert proposal_sources.required_subject([a, a.replace("Use", "Please use")])[0] == ("Lantern Eval", a)


def test_a_found_subject_is_carried_into_review_exactly(monkeypatch):
    monkeypatch.setattr(proposal_sources, "_trafilatura", None)
    c = checked(posting(article='<p>Please use the subject line "Lantern Eval 2099".</p>'))
    assert c.fields["subject"] == "Lantern Eval 2099" and c.fields["subject_source"] == URL
    assert eligibility(c, ON).status == "qualifying"                      # an exact subject is no reason to hold
    handed = proposal_match.found_handoff(c, caps_of(EVAL_FACT))
    assert (handed["subject"], handed["subject_source"]) == ("Lantern Eval 2099", URL)
    assert handed["subject_instruction"] == 'Please use the subject line "Lantern Eval 2099".'
    unclear = checked(posting(article="<p>Please include Lantern Eval 2099 in the email subject line.</p>"))
    assert eligibility(unclear, ON).status == "needs_review"
    handed = proposal_match.found_handoff(unclear, caps_of(EVAL_FACT))
    assert handed["subject"] == "" and "Lantern Eval 2099" in handed["subject_instruction"]
    assert "subject" not in proposal_match.found_handoff(checked(posting()), caps_of(EVAL_FACT))


def test_firms_only_wording_is_never_read_as_individual_eligibility(monkeypatch):
    monkeypatch.setattr(proposal_sources, "_trafilatura", None)
    raw = posting().replace("invites individual consultants to submit", "invites submissions").replace(
        "<p>Responding is free", "<p>Individual consultants are not eligible; only registered firms may apply.</p><p>Responding is free")
    c = checked(raw)
    assert "solo" not in c.evidence and any(x.startswith("individual eligibility, but also") for x in c.conflicts)


# --------------------------------------------------------------------------------------------- structured postings
# 2026-12-19 (review): a schema.org JobPosting description is a narrower reading too. It qualifies on its own here;
# the rest of the page decides what it adds.
import json as _json

DESCRIPTION = ("<p>Lantern Test Fund invites individual consultants to submit proposals for a defined four-month "
               "evaluation project of our youth mentoring program. The work can be done fully remotely from anywhere. "
               "Deliverables: an evaluation report within four months.</p><p>Proposals must be emailed to "
               "proposals@lantern-fund.example. Proposals are due 15 January 2099 at 5:00 PM PST.</p>"
               "<p>Responding is free of charge.</p>")


def structured(body_extra="", nav="", footer=""):
    ld = {"@context": "https://schema.org", "@type": "JobPosting", "title": "Youth mentoring evaluation",
          "hiringOrganization": {"@type": "Organization", "name": "Lantern Test Fund"}, "description": DESCRIPTION}
    return (f'<html><head><title>Youth mentoring evaluation</title><script type="application/ld+json">{_json.dumps(ld)}'
            f'</script></head><body><nav><a href="/">Home</a> <a href="/login">Log in</a>{nav}</nav>'
            f"<main><h1>Youth mentoring evaluation</h1>{DESCRIPTION}{body_extra}</main>"
            f"<footer>Copyright Test Board{footer}</footer></body></html>")


def test_a_structured_description_qualifies_with_nothing_else_on_the_page():
    c = checked(structured())
    assert eligibility(c, ON).status == "qualifying", eligibility(c, ON)


@pytest.mark.parametrize("extra, status, words", [
    ("<p>All bidders must pay a $50 registration fee to submit a proposal.</p>", "blocked", "$50 registration fee"),
    ("<p>Proposals may also be emailed to bids@lantern-fund.example.</p>", "needs_review", "bids@lantern-fund.example"),
    ("<p>Eligibility: only registered firms may apply.</p>", "needs_review", "only registered firms"),
    ("<p>Applicants must be based in Testland.</p>", "needs_review", "based in Testland"),
    ("<p>Proposals are due 2 January 2099 at 5:00 PM PST.</p>", "needs_review", "2099-01-02"),
    ('<p>Proposals must use the subject line "Lantern Eval 2099".</p>', "needs_review", "Lantern Eval 2099"),
])
def test_posting_evidence_outside_a_structured_description_blocks_or_holds(extra, status, words):
    c = checked(structured(extra))
    e = eligibility(c, ON)
    assert e.status == status, e
    assert any(words in x and "read outside the posting text used, on " + URL in x for x in c.conflicts), c.conflicts
    if "subject" in extra:
        assert c.fields["subject"] == "" and "Lantern Eval 2099" in c.fields["subject_instruction"]


@pytest.mark.parametrize("nav, footer, extra", [
    ('<a href="/submit">Submit a proposal</a>', "", ""),                   # a menu link that names proposals
    ("", " | Value Membership $9.99 a month | Subscribe to our newsletter: news@board.example", ""),
    ("", "", "<p>Upgrade to premium for $9.99 a month to see similar listings.</p>"),
    ("", "", "<p>Other listings: Finance Officer at Other Test Org, apply by 1 February 2099.</p>"),
])
def test_navigation_and_unrelated_adverts_never_block_or_hold(nav, footer, extra):
    c = checked(structured(extra, nav=nav, footer=footer))
    e = eligibility(c, ON)
    if "Submit a proposal" in nav:                                        # named proposals inside navigation: uncertain
        assert e.status == "qualifying" or all("found elsewhere on" in x for x in c.conflicts)
    else:
        assert e.status == "qualifying", (e, c.conflicts)


def test_evidence_of_uncertain_attribution_is_an_explicit_review_reason_never_a_block():
    c = checked(structured("<p>A non-refundable fee of $50 applies.</p>"))
    e = eligibility(c, ON)
    assert e.status == "needs_review" and not c.fields.get("paid")
    assert "free" not in c.evidence                                       # "free to respond" no longer stands alone
    assert any("non-refundable fee of $50" in x and "not clearly part of this posting: check it" in x
               for x in e.review)


def test_attribution_of_sentences_outside_the_posting_text():
    chrome = {"home log in submit a proposal"}
    assert proposal_sources.attribute("Proposals must be emailed to x@y.example.", set(), "") == "posting"
    assert proposal_sources.attribute("Lantern Test Fund requires on-site work.", set(), "Lantern Test Fund") == "posting"
    assert proposal_sources.attribute("Submit a proposal", chrome, "") == "uncertain"
    assert proposal_sources.attribute("Log in", chrome, "") == "navigation"
    assert proposal_sources.attribute("Value Membership $9.99 a month", set(), "") == "advert"
    assert proposal_sources.attribute("A fee of $50 applies.", set(), "") == "uncertain"
    notice = ("No genuine employer charges a fee to apply, interview, or process an application - treat any request "
              "for payment as a scam.")                                   # a site-wide notice seen live, paraphrased
    assert proposal_sources.attribute(notice, set(), "Lantern Test Fund") == "advert"
    assert eligibility(checked(structured(f"<p>{notice}</p>")), ON).status == "qualifying"


def test_without_trafilatura_structured_and_whole_page_readings_still_check(monkeypatch):
    monkeypatch.setattr(proposal_sources, "_trafilatura", None)
    assert eligibility(checked(structured("<p>All bidders must pay a $50 registration fee to submit a proposal.</p>")),
                       ON).status == "blocked"


# --------------------------------------------------------------------------------------------- subject spacing
def test_a_found_subject_keeps_its_characters_and_says_its_spacing_is_as_displayed(monkeypatch):
    monkeypatch.setattr(proposal_sources, "_trafilatura", None)
    c = checked(posting(article="<p>Please use the subject line \u201cRFP\u00a0#12:\n  Youth &amp; Family \u2018Eval\u2019"
                                " (Phase\tII)\u201d.</p>"))
    assert c.fields["subject"] == "RFP #12: Youth & Family \u2018Eval\u2019 (Phase II)"   # spacing as displayed only
    assert c.fields["subject_spacing"] == proposal_sources.SUBJECT_SPACING == "as displayed"
    handed = proposal_match.found_handoff(c, caps_of(EVAL_FACT))
    assert handed["subject"] == c.fields["subject"] and handed["subject_spacing"] == "as displayed"
    assert "subject_spacing" not in proposal_match.found_handoff(
        checked(posting(article="<p>Please include Lantern Eval 2099 in the email subject line.</p>")), caps_of(EVAL_FACT))


# --------------------------------------------------------------------------------------------- deployment (2026-12-19)
def test_one_search_stops_reading_pages_at_its_time_limit():
    from gambit.research.safe_fetch import FetchBlocked
    now = [0.0]
    calls = []

    def fetch(url):
        calls.append(url)
        now[0] += 25.0                                                    # each page is slow
        return url

    timed = proposal_sources.within(fetch, seconds=60.0, clock=lambda: now[0])
    assert timed("a") == "a" and timed("b") == "b" and timed("c") == "c"  # started at 0, 25 and 50 s
    with pytest.raises(FetchBlocked) as refused:
        timed("d")                                                        # 75 s: past the limit, never fetched
    assert refused.value.code == "deadline" and calls == ["a", "b", "c"]
    assert proposal_sources.SEARCH_FETCH_SECONDS < 100                    # under the tunnel's limit


def test_the_safe_fetcher_is_never_given_more_time_than_is_left(monkeypatch):
    seen = []
    monkeypatch.setattr(proposal_sources, "SiteFetcher", lambda url, **kw: seen.append(kw) or type(
        "F", (), {"fetch_page": staticmethod(lambda u: u)})())
    now = [0.0]
    timed = proposal_sources.within(proposal_sources.site_fetch, seconds=60.0, clock=lambda: now[0])
    timed("https://a.example/")
    now[0] = 50.0
    timed("https://b.example/")
    assert [round(k["total_timeout"]) for k in seen] == [45, 10]


def test_the_model_folder_can_be_set_for_the_image(tmp_path, monkeypatch):
    monkeypatch.delenv(proposal_semantic.MODEL_ROOT_ENV, raising=False)
    assert proposal_semantic.app_model_dir(tmp_path) == proposal_semantic.model_dir(tmp_path)
    monkeypatch.setenv(proposal_semantic.MODEL_ROOT_ENV, str(tmp_path / "opt"))
    assert proposal_semantic.app_model_dir(tmp_path / "data") == proposal_semantic.model_dir(tmp_path / "opt")


# ---------------------------------------------------------------------- readiness check (2026-12-19, deployment)
def test_the_readiness_check_passes_only_when_the_model_ranks_by_meaning(monkeypatch, tmp_path):
    from gambit.outreach import proposal_semantic as ps
    meaning = {ps.CHECK_SENTENCES[0]: [1.0, 0.0], ps.CHECK_SENTENCES[1]: [0.9, 0.1], ps.CHECK_SENTENCES[2]: [0.0, 1.0]}
    monkeypatch.setattr(ps, "local_encoder", lambda folder: (lambda texts: [meaning[t] for t in texts], ""))
    ok, message = ps.readiness(tmp_path)
    assert ok and message.startswith("semantic ranking ready")
    backwards = {**meaning, ps.CHECK_SENTENCES[1]: [0.0, 1.0], ps.CHECK_SENTENCES[2]: [0.9, 0.1]}
    monkeypatch.setattr(ps, "local_encoder", lambda folder: (lambda texts: [backwards[t] for t in texts], ""))
    assert ps.readiness(tmp_path) == (False, "semantic ranking not ready: the model ranked by meaning wrongly "
                                             "(0.0 <= 0.9)")


def test_the_readiness_check_reports_why_and_exits_1_without_the_model(monkeypatch, tmp_path, capsys):
    from gambit.outreach import proposal_semantic as ps
    monkeypatch.delenv(ps.MODEL_ROOT_ENV, raising=False)
    monkeypatch.delenv("GAMBIT_SEMANTIC", raising=False)
    assert ps._main(["--check", "--data-dir", str(tmp_path)]) == 1
    assert capsys.readouterr().out.startswith("semantic ranking not ready: the semantic model is not set up")
    monkeypatch.setenv("GAMBIT_SEMANTIC", "off")
    assert ps._main(["--check", "--data-dir", str(tmp_path)]) == 1
    assert "turned off" in capsys.readouterr().out

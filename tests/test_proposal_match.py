"""Stage 1 of search and match (2026-12-19): saved requests matched to the owner's approved facts, offline.

Fictional facts and records only; stages are injected callables, so call counts, fallback, deduplication and failures
are checked without any network or AI call.
"""

from __future__ import annotations

import copy
from datetime import date

import pytest
from proposal_discovery_fixtures import CAVEATED, CLOSED, OPEN, RESTRICTED, record

from gambit.outreach import proposal_discovery
from gambit.outreach.proposal_match import (Capabilities, StageUnavailable, eligibility, find_matches, fit,
                                            from_verified, identity, saved_stage, target_count)

ON = date(2098, 12, 20)
PLAN_FACT = "Facilitated a five year strategic plan with the staff and board of a regional food bank."
HUB_FACT = "Designed and hosted virtual learning hub sessions for 40 grantee organizations."
GENERIC_FACT = "Experienced nonprofit consultant providing services and support to organizations."


def sender(*facts, service="", confirmed=True, **extra):
    """A fictional sender record: ``facts`` are (text, approved) or text (approved)."""
    rows = []
    for i, f in enumerate(facts):
        text, approved = (f, True) if isinstance(f, str) else f
        rows.append({"id": f"S{i + 1}", "text": text, "approved": approved, **extra})
    return {"facts": rows, "profile": {"service": service, "confirmed": confirmed}}


def cand(raw):
    parsed = proposal_discovery._parse(raw)
    assert parsed is not None
    return from_verified(parsed)


def changed(c, key, **fields):
    """A copy of candidate ``c`` under ``key`` with some fields changed."""
    from dataclasses import replace
    return replace(c, key=key, fields={**c.fields, **fields})


def stage(name, items, calls=None):
    def run(caps, on):
        if calls is not None:
            calls.append(name)
        return list(items)
    return (name, name.title(), run)


# ------------------------------------------------------------------------------------------- capabilities
def test_only_approved_facts_and_a_confirmed_service_count():
    caps = Capabilities.from_sender(sender((PLAN_FACT, True), (HUB_FACT, False), ("Rejected line", None),
                                           service="strategic planning", confirmed=False))
    assert [f.text for f in caps.facts] == [PLAN_FACT] and caps.service == ""
    assert Capabilities.from_sender(sender(service="strategic planning")).service == "strategic planning"
    assert not Capabilities.from_sender(None) and not Capabilities.from_sender({"facts": "garbage"})
    assert not Capabilities.from_sender(sender((PLAN_FACT, "yes")))      # only a real True counts as approved


def test_a_pending_or_removed_fact_never_changes_the_results():
    with_pending = Capabilities.from_sender(sender((HUB_FACT, True), (PLAN_FACT, False)))
    plan = cand(OPEN)
    assert fit(plan, with_pending)[0] == 0                                # the pending plan fact is not used
    assert fit(plan, Capabilities.from_sender(sender(PLAN_FACT)))[0] > 0  # the same fact, approved, would match
    removed = Capabilities.from_sender(sender())
    assert find_matches(removed, [stage("saved", [plan])], on=ON).no_capabilities


# ------------------------------------------------------------------------------------------- skill fit
def test_skills_and_deliverables_rank_above_generic_overlap():
    plan, hub = cand(OPEN), cand(CAVEATED)
    caps = Capabilities.from_sender(sender(GENERIC_FACT))
    assert fit(plan, caps)[0] == 0 and fit(hub, caps)[0] == 0           # generic words alone never match
    caps = Capabilities.from_sender(sender(PLAN_FACT, HUB_FACT))
    plan_score, reasons, _ = fit(plan, caps)
    assert plan_score > 0 and reasons[0].fact.text == PLAN_FACT           # the exact approved words
    assert "strategic plan" in reasons[0].shared                          # a shared phrase, listed first
    single = Capabilities.from_sender(sender("Wrote a strategy for a museum."))
    assert fit(plan, single)[0] < plan_score


def test_a_declared_service_adds_to_the_fit_but_is_kept_apart():
    caps = Capabilities.from_sender(sender(HUB_FACT, service="strategic plan facilitation"))
    score, reasons, service = fit(cand(OPEN), caps)
    assert score > 0 and reasons == [] and "strategic plan" in service


def test_queries_come_from_the_approved_capabilities_only():
    caps = Capabilities.from_sender(sender((PLAN_FACT, True), ("Secret pending skill in falconry", False)))
    assert caps.queries() and all("falconry" not in q for q in caps.queries())


# ------------------------------------------------------------------------------------------- eligibility
def test_relevance_never_overrides_eligibility():
    caps = Capabilities.from_sender(sender(PLAN_FACT, HUB_FACT))
    closed = changed(cand(OPEN), "closed", deadline_date="2001-01-18", source_url="https://harbor-test.example/old")
    no_email = changed(cand(OPEN), "no-email", instruction="Send proposals through the portal.",
                       source_url="https://harbor-test.example/portal")
    paid = changed(cand(OPEN), "paid", paid="A bid portal subscription is required.",
                   source_url="https://harbor-test.example/paid")
    out = find_matches(caps, [stage("saved", [closed, no_email, paid, cand(CAVEATED), cand(RESTRICTED), cand(OPEN)])],
                       on=ON, target=1)
    by = {m.candidate.key: m for m in out.matches}
    assert by[OPEN["key"]].eligibility.status == "qualifying"
    assert by[RESTRICTED["key"]].eligibility.status == "needs_review"
    assert any("Location restriction" in r for r in by[RESTRICTED["key"]].eligibility.review)
    assert by[CAVEATED["key"]].eligibility.status == "blocked"
    assert any("Unresolved caveat" in b for b in by[CAVEATED["key"]].eligibility.blockers)
    assert [m.eligibility.status for m in out.matches][0] == "qualifying"   # eligible first, whatever the score
    assert out.matches[-1].eligibility.status == "blocked"
    statuses = {m.candidate.fields.get("deadline_date"): m.eligibility for m in out.matches}
    assert "The deadline has passed." in statuses["2001-01-18"].blockers


def test_missing_evidence_is_shown_as_needs_review_not_invented():
    c = cand(OPEN)
    bare = c.__class__(c.key, "web", c.fields, {k: v for k, v in c.evidence.items() if k != "project"}, c.version,
                       missing=("free",))
    e = eligibility(bare, ON)
    assert e.status == "needs_review"
    assert "The posting does not show a defined project." in e.review
    assert "The posting does not show whether responding requires a paid service." in e.review


def test_a_due_recheck_needs_review():
    c = cand({**copy.deepcopy(OPEN), "review_context": {"recheck": {"on": "2098-12-01", "reason": "Bidder Q&A.",
                                                                    "source": "https://harbor-test.example/qa"}}})
    assert eligibility(c, ON).status == "needs_review"


# ------------------------------------------------------------------------------------------- the stages
def test_later_stages_run_only_while_qualifying_matches_are_below_the_target():
    caps = Capabilities.from_sender(sender(PLAN_FACT))
    calls: list[str] = []
    out = find_matches(caps, [stage("saved", [cand(OPEN)], calls), stage("curated", [], calls),
                              stage("web", [], calls)], on=ON, target=1)
    assert calls == ["saved"] and out.qualifying == 1
    assert [s.status for s in out.stages] == ["ran", "skipped", "skipped"]
    calls.clear()
    out = find_matches(caps, [stage("saved", [cand(OPEN)], calls), stage("curated", [], calls),
                              stage("web", [], calls)], on=ON, target=2)
    assert calls == ["saved", "curated", "web"] and out.qualifying == 1


def test_results_are_deduplicated_by_buyer_and_posting_across_stages():
    caps = Capabilities.from_sender(sender(PLAN_FACT))
    again = cand({**copy.deepcopy(OPEN), "key": "harbor-copy"})
    moved = cand(record({**copy.deepcopy(OPEN), "key": "harbor-www"},
                        source_url="https://www.harbor-test.example/rfp/strategic-plan.pdf/"))
    out = find_matches(caps, [stage("saved", [cand(OPEN)]), stage("curated", [again, moved])], on=ON, target=5)
    assert [m.candidate.key for m in out.matches] == [OPEN["key"]]
    assert out.stages[1].found == 2 and out.stages[1].new == 0
    assert identity(cand(OPEN)) == identity(moved)


def test_an_unavailable_or_failing_stage_keeps_earlier_results():
    caps = Capabilities.from_sender(sender(PLAN_FACT))

    def unavailable(caps, on):
        raise StageUnavailable("No web search provider is configured.")

    def broken(caps, on):
        raise ConnectionError("down")

    out = find_matches(caps, [stage("saved", [cand(OPEN)]), ("curated", "Curated", broken),
                              ("web", "Web", unavailable)], on=ON, target=5)
    assert [m.candidate.key for m in out.matches] == [OPEN["key"]]
    assert [(s.name, s.status) for s in out.stages] == [("saved", "ran"), ("curated", "failed"), ("web", "unavailable")]
    assert out.stages[2].note == "No web search provider is configured." and "ConnectionError" in out.stages[1].note


def test_zero_matches_is_a_plain_empty_result():
    caps = Capabilities.from_sender(sender("Restored antique pipe organs in three cathedrals."))
    out = find_matches(caps, [stage("saved", [cand(OPEN), cand(CAVEATED)])], on=ON, target=5)
    assert out.matches == [] and out.stages[0].found == 2


def test_the_saved_stage_reads_the_list_then_this_owners_saved_requests():
    catalog = proposal_discovery.Catalog((proposal_discovery._parse(OPEN), proposal_discovery._parse(CLOSED)))
    name, _, run = saved_stage(lambda: catalog, lambda: [cand(RESTRICTED)])
    assert name == "saved" and [c.key for c in run(None, ON)] == [OPEN["key"], CLOSED["key"], RESTRICTED["key"]]
    _, _, unreadable = saved_stage(lambda: proposal_discovery.Catalog((), unreadable=True), lambda: [])
    with pytest.raises(RuntimeError):
        unreadable(None, ON)


def test_per_fact_sources_are_kept_from_the_list():
    raw = {**copy.deepcopy(OPEN), "evidence_sources": {"solo": "https://harbor-test.example/faq"}}
    c = cand(raw)
    assert c.evidence["solo"].source == "https://harbor-test.example/faq"
    assert c.evidence["remote"].source == OPEN["fields"]["source_url"]
    assert c.fields["evidence_sources"] == {"solo": "https://harbor-test.example/faq"}
    for broken in ({"budget": "https://harbor-test.example/x"}, {"solo": "ftp://x.example"}, "nope"):
        assert proposal_discovery._parse({**copy.deepcopy(OPEN), "evidence_sources": broken}) is None


def test_the_target_is_configurable(monkeypatch):
    assert target_count() == 5
    monkeypatch.setenv("GAMBIT_PROPOSAL_MATCH_TARGET", "3")
    assert target_count() == 3
    for bad in ("0", "99", "x"):
        monkeypatch.setenv("GAMBIT_PROPOSAL_MATCH_TARGET", bad)
        assert target_count() == 5

"""Held-out evaluation of the claim checker, pinned as a characterization test.

Two fixed sets of fictional claims (see the fixtures' comments). The labels were written before the cases were
run and no rule was tuned against set 2. These tests do NOT claim the checker is accurate: they pin what it does
today, so that

* a change that causes a NEW incorrect acceptance (an unfaithful claim verified) fails here, and
* the known incorrect acceptances and rejections stay documented instead of being forgotten.

If a rule change fixes a known case, remove it from the known list; if it breaks a new one, fix the rule.
Offline: no model call, no network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gambit.research.deep_research import analysis, sources as src

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "deep_research"

# Unfaithful claims that are still (wrongly) verified, with why. These are accepted limitations, not goals.
KNOWN_INCORRECT_ACCEPTANCES = {
    "heldout_claims.json": set(),
    "heldout_claims_2.json": {
        "V21": "scrambled words: no relation verb is recognised, so no role order is compared",
        "V22": "role reversal around a verb that is not past tense, irregular or in the curated relation-verb list",
    },
}
# Faithful claims that are still (wrongly) not verified: the conservative cost, mostly synonyms and noun choice.
KNOWN_INCORRECT_REJECTIONS = {
    "heldout_claims.json": {"F03", "F06", "F09", "F14", "F17", "F18"},
    "heldout_claims_2.json": {"G01", "G03", "G04", "G15", "G17", "G18"},
}


def evaluate(name: str) -> tuple[set[str], set[str], int, int]:
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    wrong_accept, wrong_reject, faithful, unfaithful = set(), set(), 0, 0
    for case in data["cases"]:
        origin = "company_website" if case["origin"] == "company_website" else "groq_discovery"
        source = src.make_source("s1", "https://example.test/", origin, "\n".join(case["quotes"]), False, 1)
        evidence = [{"source_id": "s1", "quote": q} for q in case["quotes"]]
        body = {"answered": True, "gaps": [], "follow_up_query": "", "observations": [], "hypotheses": []}
        if case["kind"] == "obs":
            body["observations"] = [{"statement": case["statement"], "evidence": evidence}]
        else:
            body["hypotheses"] = [{"statement": case["statement"], "supporting": evidence, "contradicting": [], "what_would_confirm": "x"}]
        result = analysis.validate(body, [source], company_name=data["company"])
        item = (result["observations"] or result["hypotheses"] or result["rejected_items"])[0]
        accepted = item.get("classification") in ("verified_observation", "supported_hypothesis")
        if case["should_verify"]:
            faithful += 1
            if not accepted:
                wrong_reject.add(case["id"])
        else:
            unfaithful += 1
            if accepted:
                wrong_accept.add(case["id"])
    return wrong_accept, wrong_reject, faithful, unfaithful


@pytest.mark.parametrize("name", ["heldout_claims.json", "heldout_claims_2.json"])
def test_no_new_unfaithful_claim_is_verified(name):
    wrong_accept, _, _, unfaithful = evaluate(name)
    assert wrong_accept <= set(KNOWN_INCORRECT_ACCEPTANCES[name]), f"new incorrect acceptance(s): {wrong_accept - set(KNOWN_INCORRECT_ACCEPTANCES[name])}"
    assert unfaithful >= 20


@pytest.mark.parametrize("name", ["heldout_claims.json", "heldout_claims_2.json"])
def test_faithful_claims_are_not_newly_rejected(name):
    _, wrong_reject, faithful, _ = evaluate(name)
    assert wrong_reject <= KNOWN_INCORRECT_REJECTIONS[name], f"new incorrect rejection(s): {wrong_reject - KNOWN_INCORRECT_REJECTIONS[name]}"
    assert faithful >= 19


def test_the_known_failure_lists_are_exactly_what_the_checker_does_today():
    for name in KNOWN_INCORRECT_ACCEPTANCES:
        wrong_accept, wrong_reject, _, _ = evaluate(name)
        assert wrong_accept == set(KNOWN_INCORRECT_ACCEPTANCES[name]) and wrong_reject == KNOWN_INCORRECT_REJECTIONS[name]

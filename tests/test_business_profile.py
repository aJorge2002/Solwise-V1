"""Business profile store and rules (2026-12-19): saving, revisions and stale forms, owner isolation, deletion, the
settings a search uses (business defaults, service overrides, "use for this search"), the rules a posted request must
meet for each service, and the counterexamples. Fictional owners and records; a temporary database per test."""

from __future__ import annotations

from dataclasses import replace

import pytest
from proposal_discovery_fixtures import CLOSED, OPEN, record
from test_proposal_match import ON, PLAN_FACT, cand, sender

from gambit.outreach import business_profile as bp
from gambit.outreach.proposal_match import Capabilities, by_service, eligibility

A, B = "id-a@test.co", "id-b@test.co"


@pytest.fixture
def store(tmp_path):
    return bp.BusinessProfileStore(tmp_path / bp.DB_FILENAME)


def service(name="Strategic planning", **over):
    return bp.clean_service({"name": name, "description": "Facilitate strategic plans with staff and board",
                             "inherit_delivery": "1", "inherit_areas": "1", "inherit_sizes": "1", "inherit_value": "1", **over})


class Form(dict):
    def getlist(self, name):
        v = self.get(name)
        return list(v) if isinstance(v, (list, tuple)) else ([] if v is None else [v])


# ------------------------------------------------------------------------------------------- the store
def test_a_legacy_owner_has_no_profile_until_they_make_one(store):
    assert store.profile(A) is None and store.services(A) == [] and store.revision(A) == 0


def test_saves_bump_the_revision_and_an_older_form_is_refused(store):
    rev = store.save_profile(A, bp.blank_profile(), expected=None)
    assert rev == 1
    sid, rev = store.add_service(A, service(), expected=rev)
    assert (sid, rev) == ("V1", 2)
    with pytest.raises(bp.StaleProfile):
        store.save_profile(A, bp.blank_profile(), expected=1)            # opened before the service was added
    with pytest.raises(bp.StaleProfile):
        store.update_service(A, "V1", service("Renamed"), expected=1)
    assert store.service(A, "V1")["name"] == "Strategic planning"
    assert store.update_service(A, "V1", service("Renamed"), expected=2) == 3


def test_owners_never_see_or_change_each_others_profile(store):
    store.save_profile(A, {**bp.blank_profile(), "about": "A's business"}, expected=None)
    store.add_service(A, service(), expected=1)
    assert store.profile(B) is None and store.services(B) == [] and store.service(B, "V1") is None
    with pytest.raises(bp.ProfileError):
        store.update_service(B, "V1", service("Hijack"), expected=None)
    with pytest.raises(bp.ProfileError):
        store.set_status(B, "V1", "archived", expected=None)
    assert store.service(A, "V1")["status"] == "active" and store.service(A, "V1")["name"] == "Strategic planning"


def test_service_ids_stay_stable_and_archiving_keeps_them(store):
    rev = store.save_profile(A, bp.blank_profile(), expected=None)
    v1, rev = store.add_service(A, service("One"), expected=rev)
    v2, rev = store.add_service(A, service("Two"), expected=rev)
    rev = store.set_status(A, v1, "archived", expected=rev)
    v3, rev = store.add_service(A, service("Three"), expected=rev)
    assert (v1, v2, v3) == ("V1", "V2", "V3")
    assert [s["id"] for s in bp.selected(store.services(A), [])] == ["V2", "V3"]          # all active
    assert [s["id"] for s in bp.selected(store.services(A), ["V1", "V3"])] == ["V3"]     # archived never searched
    store.set_status(A, v1, "active", expected=rev)
    assert store.service(A, v1)["status"] == "active"


def test_a_profile_holds_a_bounded_number_of_services(store):
    rev = store.save_profile(A, bp.blank_profile(), expected=None)
    for i in range(bp.MAX_SERVICES):
        _, rev = store.add_service(A, service(f"S{i}"), expected=rev)
    with pytest.raises(bp.ProfileError):
        store.add_service(A, service("one too many"), expected=rev)


def test_decisions_accept_dismiss_restore_and_exclude(store):
    rev = store.save_profile(A, bp.blank_profile(), expected=None)
    _, rev = store.add_service(A, service(), expected=rev)
    rev = store.decide(A, "V1", "nonprofits", "accept", expected=rev)
    rev = store.decide(A, "V1", "schools", "dismiss", expected=rev)
    assert store.service(A, "V1")["categories"] == ["nonprofits"] and store.dismissed(A, "V1") == {"schools"}
    rev = store.decide(A, "V1", "schools", "restore", expected=rev)
    rev = store.decide(A, "V1", "nonprofits", "exclude", expected=rev)
    assert store.dismissed(A, "V1") == set() and store.service(A, "V1")["categories"] == []
    assert store.profile(A)["customers"]["exclude_categories"] == ["nonprofits"]
    store.decide(A, "V1", "nonprofits", "accept", expected=rev)    # accepting again lifts the exclusion
    assert store.profile(A)["customers"]["exclude_categories"] == []


def test_deleting_the_profile_keeps_search_history_and_deleting_the_owner_removes_everything(store):
    store.save_profile(A, bp.blank_profile(), expected=None)
    store.add_service(A, service(), expected=1)
    store.record_search(A, "posted", {"services": []})
    store.save_profile(B, bp.blank_profile(), expected=None)
    store.delete_profile(A)
    assert store.profile(A) is None and store.services(A) == [] and store.last_search(A, "posted") is not None
    store.delete_owner(A)
    assert store.last_search(A, "posted") is None and store.profile(B) is not None


def test_searches_keep_the_settings_they_used_and_only_the_newest_are_kept(store):
    store.save_profile(A, bp.blank_profile(), expected=None)
    for i in range(bp.MAX_SEARCHES_KEPT + 5):
        store.record_search(A, "prospects", {"n": i}, run_id=i)
    assert store.last_search(A, "prospects")["config"] == {"n": bp.MAX_SEARCHES_KEPT + 4}
    assert store.search_for_run(A, 0) is None and store.search_for_run(A, 54)["revision"] == 1
    store.attribute(A, 54, {"harbor clinic": ["medical_practices"]})
    store.attribute(A, 54, {"harbor clinic": ["dental_offices"]})
    assert store.search_for_run(A, 54)["attribution"] == {"harbor clinic": ["medical_practices", "dental_offices"]}
    assert store.search_for_run(B, 54) is None


# ------------------------------------------------------------------------------------------- cleaning forms
def test_only_sections_present_in_a_form_change():
    old = bp.clean_profile(Form(areas="Fresno", delivery_sent="1", delivery=["onsite"]))
    new = bp.clean_profile(Form(about="We fix rooftop units."), old)
    assert new["areas"] == ["Fresno"] and new["delivery"] == ["onsite"] and new["about"] == "We fix rooftop units."


@pytest.mark.parametrize("form, message", [
    (dict(value_min="5000", value_max="100"), "larger than the largest"),
    (dict(value_min="lots"), "whole number"),
    (dict(sizes_sent="1", size_rule="required_known"), "Pick at least one customer size"),
    (dict(available="date", available_on="soon"), "Choose the date"),
])
def test_bad_values_are_refused_with_a_plain_message(form, message):
    with pytest.raises(bp.ProfileError, match=message):
        bp.clean_profile(Form(form))


def test_unknown_choices_are_dropped_not_stored():
    p = bp.clean_profile(Form(provider_type="wizard", types_sent="1", customer_types=["business", "aliens"],
                              categories_sent="1", categories=["dental_offices", "made_up"]))
    assert p["provider_type"] == "" and p["customers"]["types"] == ["business"]
    assert p["customers"]["categories"] == ["dental_offices"]


def test_a_service_needs_a_name_and_unticked_overrides_mean_the_business_default():
    with pytest.raises(bp.ProfileError):
        bp.clean_service({"name": " "})
    s = bp.clean_service(Form(name="Audits", service_delivery=[], service_areas="", service_sizes=[]))
    assert s["delivery"] is None and s["areas"] is None and s["sizes"] is None


# ------------------------------------------------------------------------------------------- effective settings
def profile(**over):
    p = bp.blank_profile()
    p.update(delivery=["onsite"], areas=["Fresno", "Clovis"], area_rule="required", team_size="2-5")
    p["customers"].update(types=["business"], sizes=["11-50"], size_rule="preferred", categories=["office_buildings"],
                          exclude_categories=["homeowners"], exclude_words=["residential"], value_min=2000)
    for k, v in over.items():
        p[k] = v
    return p


def test_a_service_inherits_the_business_defaults_and_its_own_values_win():
    plain = {**service(), "id": "V1", "categories": ["property_managers", "homeowners"]}
    own = {**plain, "id": "V2", "areas": ["Visalia"], "delivery": ["remote"]}
    c1, c2 = bp.effective(profile(), plain), bp.effective(profile(), own)
    assert c1["areas"] == ["Fresno", "Clovis"] and c1["from"]["areas"] == "business"
    assert c2["areas"] == ["Visalia"] and c2["from"]["areas"] == "service" and c2["delivery"] == ["remote"]
    assert c1["categories"] == ["property_managers", "office_buildings"]        # an exclusion wins over a choice
    assert c1["exclude_words"] == ["residential"] and c1["value_min"] == 2000


def test_use_for_this_search_changes_a_copy_and_never_the_profile():
    p = profile()
    configs = bp.configs_for(p, [{**service(), "id": "V1"}], {"areas": "Visalia", "sizes": ["solo"], "size_rule": "none",
                                                               "categories": ["schools", "homeowners"]})
    c = configs[0]
    assert c["areas"] == ["Visalia"] and c["sizes"] == ["solo"] and c["categories"] == ["schools"]
    assert set(c["overrides"]) == {"areas", "sizes", "size_rule", "categories"}
    assert p["areas"] == ["Fresno", "Clovis"] and p["customers"]["sizes"] == ["11-50"]


def test_a_saved_search_keeps_targeting_only_never_facts_or_contact_details():
    snap = bp.snapshot(bp.configs_for(profile(), [{**service(), "id": "V1", "facts": ["S1"]}]), 4)
    flat = repr(snap)
    assert snap["revision"] == 4 and snap["services"][0]["service_id"] == "V1"
    assert "facts" not in snap["services"][0] and "text" not in snap["services"][0]
    assert "@" not in flat


def test_capabilities_use_only_approved_facts_and_each_services_rules():
    s = sender(PLAN_FACT, ("Licensed in every state.", False))
    caps = bp.capabilities_for(s, bp.configs_for(profile(), [{**service(), "id": "V1"}, {**service("Audits"), "id": "V2"}]))
    assert [f.text for f in caps.facts] == [PLAN_FACT]
    assert [r.service_id for r in caps.services] == ["V1", "V2"] and caps.services[0].onsite_only


def test_a_prospect_explanation_describes_the_category_and_never_a_need():
    configs = bp.configs_for(profile(), [{**service("HVAC"), "id": "V1", "categories": ["property_managers"]}])
    out = bp.explain_prospect(["property_managers"], configs, in_area=True)
    assert out["services"] == ["HVAC"]
    assert out["why"][0].startswith("Property management companies: a customer type you chose for HVAC")
    assert any("Size: unknown" in x and "not used to filter" in x for x in out["check"]) and any("not a request for contact" in x for x in out["check"])
    areas = ", ".join(configs[0]["areas"])
    assert out["why"][1] == f"Found by a search around {areas}."            # how it was found, not where it works
    assert not any("within your" in x for x in out["why"])


# ------------------------------------------------------------------------------------------- posted requests
def rules(**over):
    base = dict(service_id="V1", name="Strategic planning", text="strategic plan staff board facilitation")
    return bp.ServiceRules(**{**base, **over})


def test_a_request_that_fits_passes_and_an_unrelated_rule_never_applies():
    c = cand(OPEN)
    assert eligibility(c, ON, rules()).status == eligibility(c, ON).status


def test_counterexample_a_residential_request_is_excluded_for_a_commercial_only_service():
    c = cand(record(OPEN, scope="Facilitate a strategic plan for a residential housing cooperative"))
    e = eligibility(c, ON, rules(exclude_words=("residential",)))
    assert e.status == "blocked" and any('mentions "residential"' in b for b in e.blockers)


def test_counterexample_on_site_work_is_excluded_for_a_remote_only_service():
    c = cand(record(OPEN, scope="Facilitate on-site strategic planning retreats at our office"))
    assert eligibility(c, ON, rules(remote_only=True)).status == "blocked"
    on_site_ok = eligibility(c, ON, rules(onsite_only=True))
    assert not any("remotely only" in b for b in on_site_ok.blockers)


def test_counterexample_an_expired_request_is_blocked_whatever_the_profile_says():
    assert eligibility(cand(CLOSED), ON, rules()).status == "blocked"


def test_counterexample_a_required_area_not_named_is_held_for_review_never_passed():
    full = cand(OPEN)
    c = replace(full, evidence={k: v for k, v in full.evidence.items() if k != "remote"})
    e = eligibility(c, ON, rules(areas=("Fresno",), area_required=True))
    assert e.status != "qualifying" and any("required service area" in r for r in e.review)


def test_a_published_budget_below_the_minimum_blocks_when_required_and_is_reviewed_when_preferred():
    c = cand(OPEN)   # "Not to exceed USD 40,000"
    assert eligibility(c, ON, rules(value_min=50000, budget_required=True)).status == "blocked"
    preferred = eligibility(c, ON, rules(value_min=50000))
    assert preferred.status != "blocked" and any("below your minimum" in r for r in preferred.review)
    assert not any("below" in r for r in eligibility(c, ON, rules(value_min=10000)).review)


def test_a_request_in_another_currency_is_never_converted():
    c = cand(record(OPEN, budget="Not to exceed EUR 40,000"))
    e = eligibility(c, ON, rules(value_min=10000))
    assert any("another currency (EUR40,000)" in r for r in e.review) and e.status == "needs_review"
    from gambit.outreach.proposal_match import published_amounts
    assert published_amounts("Budget: $5k, or USD 40,000, up to 60,000 EUR; US$1,200") == [
        ("$", 5000), ("USD", 40000), ("US$", 1200), ("EUR", 60000)]


def test_each_service_is_checked_on_its_own_and_one_never_qualifies_a_request_for_another():
    c = cand(record(OPEN, scope="Facilitate on-site strategic planning retreats at our office"))
    plan = rules(remote_only=True)                                        # fits the words, but remote only: excluded
    audit = rules(service_id="V2", name="Audits", text="financial audit reconciliation", onsite_only=True)
    caps = Capabilities(Capabilities.from_sender(sender(PLAN_FACT)).facts, "", (plan, audit))
    best, per = by_service(c, ON, caps)
    assert best.status == "blocked"                                       # the audit service shares no words
    assert {p["id"]: p["status"] for p in per}["V1"] == "blocked"
    assert any("remotely only" in b for b in per[0]["blockers"])


def test_a_shared_generic_word_is_not_a_reason_a_service_matches():
    """2026-12-19 walkthrough: an energy audit service "matched" a strategic planning request because both said
    "written" (a written plan, a written savings report)."""
    c = cand(record(OPEN, scope="Facilitate a board retreat and deliver a written three-year plan"))
    audit = rules(service_id="V2", name="Energy audits", text="energy audits with a written savings report for local businesses")
    caps = Capabilities(Capabilities.from_sender(sender(PLAN_FACT)).facts, "", (audit,))
    _, per = by_service(c, ON, caps)
    assert per[0]["shared"] == []


def test_without_profile_services_matching_is_exactly_as_before():
    c = cand(OPEN)
    caps = Capabilities.from_sender(sender(PLAN_FACT))
    assert by_service(c, ON, caps) == (eligibility(c, ON), ())


def test_an_individual_only_matters_for_a_one_person_business():
    full = cand(OPEN)
    c = replace(full, evidence={k: v for k, v in full.evidence.items() if k != "solo"})
    team = eligibility(c, ON, rules(individual=False))
    solo = eligibility(c, ON, rules(individual=True))
    assert not any("individual" in r.lower() for r in team.review)
    assert any("individual" in r.lower() for r in solo.review)


def test_rules_come_only_from_what_the_owner_chose():
    r = bp.rules_for(bp.effective(profile(), {**service(), "id": "V1"}))
    assert r.onsite_only and not r.remote_only and r.area_required and r.areas == ("Fresno", "Clovis")
    assert not r.individual and r.value_min == 2000 and not r.budget_required
    blank = bp.rules_for(bp.effective(bp.blank_profile(), {**service(), "id": "V1"}))
    assert replace(blank, service_id="", name="", text="") == bp.ServiceRules()


# ------------------------------------------------------------------------------------------- review 2026-12-19
def test_a_customer_types_choice_for_one_search_never_gives_a_service_another_services_types():
    """Review finding 1: one "Search only some customer types" choice was copied onto every service."""
    a = {**service("Dental marketing"), "id": "V1", "categories": ["dental_offices"]}
    b = {**service("Restaurant marketing"), "id": "V2", "categories": ["restaurants"]}
    configs = bp.configs_for(profile(), [a, b], {"categories": ["dental_offices", "restaurants"]})
    assert [c["categories"] for c in configs] == [["dental_offices"], ["restaurants"]]
    narrowed = bp.configs_for(profile(), [a, b], {"categories": ["restaurants"]})
    assert [c["categories"] for c in narrowed] == [[], ["restaurants"]]
    shared = bp.configs_for(profile(), [a, b], {"categories": ["restaurants", "schools"]})   # schools: chosen by neither
    assert [c["categories"] for c in shared] == [["schools"], ["restaurants", "schools"]]


def test_only_a_stated_budget_counts_never_a_fee_and_millions_are_read():
    """Review finding 3: "$25 submission fee" was read as the budget and blocked a request; "$1.5 million" read as 1."""
    from gambit.outreach.proposal_match import budget_amounts, published_amounts
    fee = replace(cand(record(OPEN, budget="")), evidence={**cand(OPEN).evidence,
                              "free": "A $25 submission fee applies to every proposal."})
    e = eligibility(fee, ON, rules(value_min=3000, budget_required=True))
    assert not any("below your minimum" in b for b in e.blockers)
    assert any("No budget is stated" in r for r in e.review)
    assert published_amounts("A budget of $1.5 million, or $2M, or €40.000") == [("$", 1_500_000), ("$", 2_000_000), ("€", 40_000)]
    big = cand(record(OPEN, budget="Not to exceed $1.5 million"))
    assert budget_amounts(big) == ([("$", 1_500_000)], True)
    assert eligibility(big, ON, rules(value_min=3000, budget_required=True)).status != "blocked"


def test_a_service_with_chosen_facts_is_matched_with_those_facts_only():
    s = sender(PLAN_FACT, "Audited payroll for 40 restaurants.")
    ids = [f["id"] for f in s["facts"]]
    one = {**service(), "id": "V1", "facts": [ids[1]]}
    caps = bp.capabilities_for(s, bp.configs_for(profile(), [one]))
    assert [f.text for f in caps.facts] == ["Audited payroll for 40 restaurants."]
    caps_all = bp.capabilities_for(s, bp.configs_for(profile(), [{**service(), "id": "V1"}]))
    assert len(caps_all.facts) == 2                                        # none chosen: every approved fact, as before

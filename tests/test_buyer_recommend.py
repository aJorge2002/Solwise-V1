"""Customer suggestions for a service (2026-12-19): the vocabulary, reading a service by words, spelling and meaning,
customers the owner names, several offerings in one description, and the honest "tell us more" when nothing is clear.
Pure functions with fictional descriptions; meaning is tested with small fake encoders (no model, no network)."""

from __future__ import annotations

import difflib
import re

import pytest

from gambit.discovery.overpass import NAME_SEARCH_KEYS
from gambit.outreach import buyer_recommend as rec


def keys(found, n=6):
    return [s.category for s in found.items[:n]]


# ------------------------------------------------------------------------------------------- the vocabulary
def test_the_vocabulary_is_consistent_and_searchable_only_where_the_business_list_can_search():
    cats, fams = rec.categories(), rec.families()
    assert len(cats) >= 80 and len(fams) >= 50
    for c in cats.values():
        assert c.type in ("business", "nonprofit", "education", "government", "household")
        assert all(k in NAME_SEARCH_KEYS for k, _ in c.osm), c.key   # the business list keeps only these tag keys
        assert c.searchable == (bool(c.osm) and c.type != "household")
    for f in fams:
        assert f.words and f.about and f.buyers
        for key, strength, reason in f.buyers:
            assert key in cats and strength in rec.STRENGTHS
            assert reason.endswith(".") and "%" not in reason, reason   # category-level words, never about one business
            assert not re.search(r"\b(you need|they need you|missed calls|losing|miss calls)\b", reason, re.I), reason
    assert not cats["homeowners"].searchable and not cats["hotels"].searchable


def test_map_filters_come_only_from_searchable_categories_without_repeats():
    assert rec.osm_filters(["dental_offices", "hotels", "dental_offices"]) == (("amenity", "dentist"), ("healthcare", "dentist"))
    assert rec.osm_filters(["homeowners"]) == ()
    assert rec.categories_for_tags({"amenity": "dentist"}, ["dental_offices", "restaurants"]) == ["dental_offices"]


# ------------------------------------------------------------------------------------------- the five journeys
def test_a_commercial_hvac_service_suggests_buildings_and_keeps_households_marked_not_searchable():
    found = rec.suggest("Commercial HVAC", "Commercial HVAC maintenance and repair of rooftop units")
    assert keys(found, 3) == ["property_managers", "hotels", "office_buildings"] or "property_managers" in keys(found, 3)
    first = found.items[0]
    assert first.label_text == "Strong category fit" and "commonly" in first.reason
    home = next(s for s in found.items if s.category == "homeowners")
    assert not home.searchable and "households" in home.coverage.lower()
    assert found.families[0][0] == "commercial_hvac"


def test_an_exclusion_wins_and_a_customer_type_filter_narrows():
    found = rec.suggest("HVAC", "Commercial HVAC maintenance", excluded=["homeowners"], customer_types=["business"])
    assert "homeowners" not in keys(found, 99) and [s.category for s in found.excluded] == ["homeowners"]
    assert all(rec.categories()[k].type == "business" for k in keys(found, 99))


def test_a_web_designer_an_evaluator_and_a_drone_photographer_each_get_their_own_customers():
    web = rec.suggest("Websites", "Freelance website design and redesigns")
    assert {"builders", "beauty_salons", "fitness_studios"} & set(keys(web))
    evaluator = rec.suggest("Evaluation", "Program evaluation and impact measurement for grant-funded programs")
    assert keys(evaluator, 2)[0] == "nonprofits" and "government_offices" in keys(evaluator)
    drone = rec.suggest("Drone", "Commercial drone photography and aerial roof inspections")
    assert {"real_estate_agencies", "builders", "roofers"} & set(keys(drone))


def test_an_ai_agency_with_two_services_gets_different_customers_for_each():
    phone = rec.suggest("AI receptionist", "AI receptionist that answers calls and books appointments")
    books = rec.suggest("Workflow automation", "Workflow automation for invoices and client onboarding")
    assert "dental_offices" in keys(phone) and keys(phone) != keys(books)
    assert all("missed" not in s.reason.lower() for s in phone.items)   # never a claim that anyone misses calls


def test_several_offerings_in_one_description_are_each_read():
    found = rec.suggest("Growth", "Websites, SEO and Google Ads, plus monthly bookkeeping")
    read = {f[0] for f in found.families}
    assert {"website_design", "seo_marketing", "bookkeeping"} <= read
    assert rec.parts_of("Websites, SEO and Google Ads; bookkeeping")[1:] == ["Websites", "SEO", "Google Ads", "bookkeeping"]


# ------------------------------------------------------------------------------------------- the owner's own words
def test_customers_the_owner_names_come_first_including_singular_names():
    found = rec.suggest("Chatbot", "A chatbot for every clinic and pharmacy")
    assert keys(found, 2) == ["medical_practices", "pharmacies"]
    assert found.items[0].label_text == "You named this customer" and found.items[0].how == "named"
    assert rec.customer_phrases("Websites for the local breweries and senior living communities in Fresno") == [
        "breweries", "senior living communities"]


def test_a_customer_phrase_close_in_meaning_maps_to_a_category_and_says_how():
    def fake(texts):   # "retirement homes" and the care-homes category point the same way; everything else elsewhere
        return [[1.0, 0.0] if ("retirement homes" in t or t.startswith("Senior living")) else [0.0, 1.0] for t in texts]
    found = rec.suggest("Meals", "Meal planning for retirement homes", encoder=fake)
    s = next(s for s in found.items if s.category == "senior_living")
    assert s.how == "meaning" and s.label_text == "Worth exploring" and "retirement homes" in s.reason
    assert rec.match_custom("retirement homes", fake) == ("senior_living", "meaning")
    assert rec.match_custom("assisted living") == ("senior_living", "named")
    assert rec.match_custom("zeppelin hangars") is None   # nothing close: kept as the owner's own words


# ------------------------------------------------------------------------------------------- spelling and meaning
def test_without_rapidfuzz_words_are_compared_exactly(monkeypatch):
    monkeypatch.setattr(rec, "_fuzz", None)
    assert rec.suggest("Books", "bookeeping for cafes").families == []


def test_with_a_spelling_matcher_a_long_word_written_differently_counts_one_step_less_sure(monkeypatch):
    class Ratio:   # the RapidFuzz interface, worked out with the standard library
        @staticmethod
        def ratio(a, b):
            return difflib.SequenceMatcher(None, a, b).ratio() * 100
    monkeypatch.setattr(rec, "_fuzz", Ratio)
    found = rec.suggest("Books", "Monthly bookeeping for cafes")
    assert found.families[0][0] == "bookkeeping" and found.families[0][2] == "spelling"
    assert all(s.strength != "strong" for s in found.items)
    assert "similar wording" in found.note


def test_meaning_finds_an_unfamiliar_service_per_offering_and_is_labelled_less_sure():
    def fake(texts):   # reach truck words and the equipment repair kind agree; other kinds and other words do not
        return [[1.0, 0.0, 0.0] if ("reach trucks" in t.lower() or t.startswith("Equipment repair")) else
                [0.0, 1.0, 0.0] if ":" in t else [0.0, 0.0, 1.0] for t in texts]
    words_only = rec.suggest("Lift trucks", "We fix reach trucks and stackers on site")
    assert words_only.needs_input and "could not tell" in words_only.note
    found = rec.suggest("Lift trucks", "We fix reach trucks and stackers on site", encoder=fake)
    assert ("equipment_repair", "Equipment repair", "meaning") in found.families
    assert not found.needs_input and "warehouses" in keys(found, 99)
    assert all(s.strength in ("related", "explore") for s in found.items)
    assert found.items[0].informed_by[0] in ("We fix reach trucks", "We fix reach trucks and stackers on site")


def test_generic_or_nonsense_words_still_ask_for_more_even_with_a_model():
    def everything_close(texts):
        return [[1.0, 0.0] for _ in texts]
    for text in ("Services", "We do stuff", "Best quality, great prices", "Professional services for businesses"):
        found = rec.suggest(text, text, encoder=everything_close)
        assert found.needs_input and found.items == [], text


def test_a_broken_encoder_falls_back_to_words_and_is_never_half_applied():
    def broken(texts):
        raise RuntimeError("model gone")
    found = rec.suggest("HVAC", "Commercial HVAC maintenance", encoder=broken)
    assert found.families[0][2] == "words" and found.items
    assert rec.suggest("Lifts", "We fix reach trucks", encoder=broken).needs_input


def test_dismissed_and_chosen_categories_are_kept_apart():
    found = rec.suggest("HVAC", "Commercial HVAC maintenance", dismissed=["hotels"], chosen=["property_managers"])
    assert "hotels" not in keys(found, 99) and "property_managers" not in keys(found, 99)
    assert [s.category for s in found.dismissed] == ["hotels"]


@pytest.mark.parametrize("text", ["Commercial HVAC maintenance", "Website design", "Pest control", "Grant writing"])
def test_suggestions_never_show_numbers_as_confidence(text):
    for s in rec.suggest(text, text).items:
        assert s.label_text in ("Strong category fit", "Related customer category", "Worth exploring",
                                "You named this customer")
        assert not any(ch.isdigit() for ch in s.label_text)


def test_customers_named_for_a_service_show_whatever_types_the_profile_chose_and_others_are_counted_not_lost():
    """2026-12-19 walkthrough: a profile set to Businesses hid the schools and city buildings an energy auditor
    named for one service, without a word. Named customers now show; other types are counted with a way to see them."""
    text = "Energy audits and retro-commissioning studies for schools, city buildings and hospitals"
    s = rec.suggest("Building energy audits", text, customer_types=["business"])
    shown = {x.category: x.strength for x in s.items}
    assert shown["schools"] == shown["government_offices"] == shown["hospitals"] == "named"
    assert "Colleges and universities" in s.other_types and "colleges" not in shown
    assert [f[0] for f in s.families] == ["energy_efficiency"]


def test_a_customer_already_named_exactly_is_not_matched_again_by_meaning():
    """2026-12-19 walkthrough: "for schools and hospitals" offered Medical practices as the type "closest to
    hospitals", although Hospitals had matched by name. An encoder that finds every text identical would match any
    phrase that reached the meaning step."""
    same = lambda texts: [[1.0, 0.0, 0.0] for _ in texts]   # noqa: E731
    got = rec.named_customers("Energy audits for schools and hospitals", same)
    assert sorted((k, how) for k, _, how in got) == [("hospitals", "named"), ("schools", "named")]
    fresh = rec.named_customers("Energy audits for solar farm operators", same)
    assert [how for _, _, how in fresh] == ["meaning"]                        # an unmatched phrase still goes to meaning


def test_a_customer_the_description_rules_out_is_never_one_the_owner_named():
    """Review finding 4: "No residential work" was shown as "You named this customer" for households."""
    text = "We cool dental offices and restaurants. No residential work, and we do not serve hospitals."
    named = {k for k, _, _ in rec.named_customers(text)}
    assert {"dental_offices", "restaurants"} <= named and "homeowners" not in named and "hospitals" not in named
    s = rec.suggest("Commercial HVAC", text, customer_types=["business"])
    assert all(x.category != "homeowners" for x in s.items)


def test_no_family_lists_a_word_twice():
    for f in rec.families():
        assert len(f.words) == len(set(w.lower() for w in f.words)), f.key


def test_buyer_context_narrows_broad_services_and_blocks_negative_language():
    for text in ("Cleaning for clinics only", "Cleaning for clinics. No residential work or restaurants."):
        result = rec.suggest("Cleaning", text)
        assert keys(result, 6) == ["medical_practices"]
    result = rec.suggest("Maintenance", "HVAC. No residential work. No plumbing.")
    assert "homeowners" not in keys(result, 99)
    assert "plumbing" not in {f[0] for f in result.families}
    assert "homeowners" not in keys(rec.suggest("HVAC", "Commercial-only HVAC"), 99)


def test_equipment_context_and_weak_matches():
    refrigeration = rec.suggest("Repair", "Commercial refrigeration repair")
    assert {"restaurants", "grocery_stores"} <= set(keys(refrigeration, 3))
    assert "office_buildings" not in keys(refrigeration, 6)
    lifts = rec.suggest("Repair", "Forklift maintenance")
    assert "warehouses" in keys(lifts, 3)
    assert "restaurants" not in keys(lifts, 6)
    assert rec.suggest("Cleaning", "Cleaning").question
    fake = lambda texts: [[1., 0.] if t.startswith(("Equipment repair", "Fix hardware")) else [0., 1.] for t in texts]
    weak = rec.suggest("Repair", "Fix hardware", encoder=fake)
    assert 0 < len(weak.items) <= 3
    assert all(s.strength == "explore" for s in weak.items)


def test_disallowed_explicit_customer_cannot_be_replaced_with_generic_buyers():
    assert not rec.suggest("Cleaning", "Cleaning for clinics only", excluded=["medical_practices"]).items


def test_owner_avoidance_and_semantic_ranking_by_buyer_need():
    assert "homeowners" not in keys(rec.suggest("HVAC", "HVAC", avoid=["Residential work"]), 99)

    def encoder(texts):
        return [[1., 0.] if t.startswith(("Equipment repair", "Laundromats", "Laundries", "Fix hardware"))
                or "washers and dryers" in t else [0., 1.] for t in texts]

    found = rec.suggest("Repair", "Fix hardware", encoder=encoder)
    assert found.items[0].category == "laundries"
    assert found.items[0].strength == "explore"


def test_residential_only_and_contracted_negatives():
    assert keys(rec.suggest("Cleaning", "Residential only cleaning"), 99) == ["homeowners"]
    assert "homeowners" not in keys(rec.suggest("Cleaning", "Cleaning. We don’t clean residential properties."), 99)


def test_specific_need_keeps_unrelated_second_service():
    result = rec.suggest("Support", "Forklift maintenance and grant writing")
    assert {"warehouses", "nonprofits"} <= set(keys(result, 99))


def test_operating_context_narrows_general_words_across_services():
    for text, expected in [
        ("We service examination rooms and medical records systems", "medical_practices"),
        ("Scanning litigation exhibits", "law_firms"),
        ("Industrial loading dock repairs", "warehouses"),
        ("Exterior work for landlords", "property_managers"),
    ]:
        options = rec.suggest("Custom", text)
        assert expected in keys(options, 3)
        assert any(s.informed_by and s.reason for s in options.items if s.category == expected)


def test_buyer_context_is_not_a_claim_and_respects_filters():
    result = rec.suggest("Custom", "Pre-employment checks", excluded=["staffing_agencies"])
    assert "staffing_agencies" not in keys(result, 99)
    assert all(s.how != "named" and s.strength != "strong" for s in result.items)
    assert "law_firms" not in keys(rec.suggest("Custom", "No legal documents. Laundry pickup."), 99)


def test_narrower_named_category_wins_but_independent_offers_stay_available():
    options = rec.suggest("Scheduling", "Reminders for veterinary clinics")
    assert keys(options, 6) == ["veterinary_clinics"]
    choices = rec.suggest("Services", "Laundry pickup and access control")
    assert "hotels" in keys(choices, 99) and "office_buildings" in keys(choices, 99)


def test_nested_customer_names_can_also_occur_separately():
    found = rec.named_customers("IT support for clinics and veterinary clinics")
    assert {key for key, _, _ in found} == {"medical_practices", "veterinary_clinics"}


def test_operating_need_vocabulary_is_consistent():
    terms = set()
    for need in rec._vocab()[2]:
        for term in need["terms"]:
            assert term.strip() and term not in terms
            terms.add(term)
        for buyer, reason in need["buyers"].items():
            assert buyer in rec.categories() and reason.endswith(".")


@pytest.mark.parametrize(("phrase", "key"), [
    ("church", "places_of_worship"), ("cafe", "cafes"), ("caf\u00e9s", "cafes"),
    ("convenience store", "grocery_stores"), ("staffing agency", "staffing_agencies"),
    ("office building", "office_buildings"), ("warehouses", "warehouses"),
])
def test_standalone_audience_names(phrase, key):
    assert keys(rec.suggest("Cleaning", "Cleaning for " + phrase), 1) == [key]


def test_audience_modifiers_and_specialist_clinics():
    assert keys(rec.suggest("Cleaning", "Residential cleaning only"), 10) == ["homeowners"]
    assert "homeowners" not in keys(rec.suggest("Cleaning", "Commercial cleaning only"), 99)
    assert keys(rec.suggest("Booking", "Online booking for dental clinics"), 6) == ["dental_offices"]
    assert keys(rec.suggest("Photography", "Hotel photography"), 6) == ["hotels"]
    assert keys(rec.suggest("Cleaning", "Cleaning for small offices"), 1) == ["office_buildings"]


def test_providers_are_not_automatically_their_own_buyers():
    found = rec.suggest("Courier", "Courier for medical records")
    assert "medical_practices" in keys(found, 3)
    assert not any(s.how == "named" and s.category == "logistics_companies" for s in found.items)
    assert "logistics_companies" in keys(rec.suggest("Websites", "Websites for couriers"), 2)


def test_mixed_segments_and_explicit_contexts_can_coexist():
    results = rec.suggest("Cleaning", "Commercial and residential cleaning only")
    assert {"homeowners", "office_buildings"} <= set(keys(results, 99))
    mixed = rec.suggest("Repairs", "Repairs for offices and commercial kitchens")
    assert {"office_buildings", "restaurants"} <= set(keys(mixed, 6))


def test_negation_ends_when_an_owner_switches_to_an_included_buyer():
    for text in ("We do not serve homeowners, only restaurants",
                 "Cleaning. No homeowners but we serve restaurants",
                 "No homeowners or clinics, however we serve restaurants"):
        result = rec.suggest("Cleaning", text)
        assert "restaurants" in keys(result, 6)
        assert "homeowners" not in keys(result, 99)
    assert "medical_practices" in keys(rec.suggest("IT", "We serve not only hotels but also clinics"), 6)
    negative = rec.suggest("Cleaning", "Cleaning for cafes, not hotels or clinics")
    assert keys(negative, 6) == ["cafes"]

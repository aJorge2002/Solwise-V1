"""M1.4: deterministic ranking, provider-listing deduplication and practical no-result suggestions.

Ranking and deduplication work on normalized candidate records (name, position, source id), not on
OpenStreetMap specifics, so another provider can use them later. Providers here are fakes.
"""

from __future__ import annotations

import html as htmllib
import itertools
import random
import re
import urllib.error

import pytest
from test_service_categories import thing
from test_zip_radius_search import Env, FakeZipGeocoder, cafe, result_names

from gambit.discovery import business_types, overpass, ranking, suggestions

CENTER = (35.2689, -120.6637)


def record(ext_id, name, miles=None, **extra):
    """A normalized candidate record, as the provider layer produces it."""
    base = {"external_id": ext_id, "name": name, "industry": "Café", "source_url": f"https://example.test/{ext_id}"}
    return {**base, **extra}


def candidates(*items):
    return [ranking.Candidate(r, d) for r, d in items]


# ---------------------------------------------------------------- name tiers


@pytest.mark.parametrize("name, tier", [
    ("Harbor Yoga", 0), ("harbor   YOGA", 0), ("Harbor-Yoga!", 0),                 # the same words, whatever the case or punctuation
    ("Harbor Yoga Studio", 1), ("Harbor Yoga & Pilates", 1),                       # starts with the typed words
    ("The Harbor Yoga Room", 2), ("Downtown Harbor Yoga Studio", 2),               # contains them in order
    ("Yoga at the Harbor", 3), ("Yoga Harbor Loft", 3),                            # all the words, another order
    ("Harborview Yogashala", 4), ("Harbors", 4),                                   # only inside other words
])
def test_name_matches_fall_into_five_plain_tiers(name, tier):
    assert ranking.name_tier(overpass.fold_words("Harbor Yoga"), name) == tier


def test_accents_and_case_do_not_hide_an_exact_match():
    assert ranking.name_tier(overpass.fold_words("cafe pinata"), "Café Piñata") == 0


def test_every_tier_has_a_plain_language_label_and_there_are_no_scores():
    assert [ranking.MATCH_LABELS[i] for i in range(5)] == [
        "Exact name match", "Name starts with your words", "Name contains your words", "Your words appear in the name", "Partial name match"]
    assert not hasattr(ranking.Candidate(record("a", "A"), None), "score")  # no invented relevance number


# ---------------------------------------------------------------- ranking


def names(ranked):
    return [c.record["name"] for c in ranked]


def test_for_a_name_search_the_exact_match_comes_first_even_when_it_is_further_away():
    pool = candidates((record("1", "Harbor Yoga West Side"), 0.5), (record("2", "The Harbor Yoga Room"), 1.0),
                      (record("3", "Harbor Yoga"), 6.0), (record("4", "Yoga Harbor Loft"), 0.1))
    assert names(ranking.rank(pool, typed="harbor yoga")) == ["Harbor Yoga", "Harbor Yoga West Side", "The Harbor Yoga Room", "Yoga Harbor Loft"]


def test_within_a_tier_nearer_comes_first_and_unknown_distances_come_last():
    pool = candidates((record("1", "Harbor Yoga Alpha"), None), (record("2", "Harbor Yoga Beta"), 4.0), (record("3", "Harbor Yoga Gamma"), 1.0))
    assert names(ranking.rank(pool, typed="harbor yoga")) == ["Harbor Yoga Gamma", "Harbor Yoga Beta", "Harbor Yoga Alpha"]


def test_for_a_category_search_distance_decides_and_every_listing_is_an_equal_category_match():
    pool = candidates((record("1", "Zed Cafe"), 3.0), (record("2", "Alpha Cafe"), 9.0), (record("3", "Mid Cafe"), 3.5))
    assert names(ranking.rank(pool, typed="")) == ["Zed Cafe", "Mid Cafe", "Alpha Cafe"]


def test_without_any_distance_the_order_is_by_name_then_source_id():
    pool = candidates((record("9", "Same Name"), None), (record("2", "Same Name"), None), (record("5", "Alpha"), None))
    ranked = ranking.rank(pool, typed="")
    assert [(c.record["name"], c.record["external_id"]) for c in ranked] == [("Alpha", "5"), ("Same Name", "2"), ("Same Name", "9")]


def test_the_order_never_depends_on_the_order_the_provider_sent_things_in():
    base = candidates((record("1", "Harbor Yoga"), 2.0), (record("2", "Harbor Yoga Studio"), 2.0), (record("3", "Harbor Yoga Studio"), 2.0),
                      (record("4", "The Harbor Yoga Room"), 0.5), (record("5", "Yoga Harbor"), None), (record("6", "Harborview Yoga"), 1.0))
    expected = [c.record["external_id"] for c in ranking.rank(base, typed="harbor yoga")]
    rng = random.Random(7)
    for _ in range(25):
        shuffled = base[:]
        rng.shuffle(shuffled)
        assert [c.record["external_id"] for c in ranking.rank(shuffled, typed="harbor yoga")] == expected


def test_ranking_never_drops_or_adds_a_candidate():
    pool = candidates(*[(record(str(i), f"N{i}"), float(i)) for i in range(8)])
    assert sorted(c.record["external_id"] for c in ranking.rank(pool, typed="n")) == sorted(str(i) for i in range(8))


# ---------------------------------------------------------------- duplicates


def test_the_same_provider_listing_repeated_is_kept_once_with_its_source_ids():
    a = record("node/1", "Harbor Cafe", location="1 Main St")
    b = record("node/1", "Harbor Cafe", website="https://harbor.example", lat=35.2, lon=-120.6)
    unique, removed = ranking.dedupe([a, b])
    assert removed == 1 and len(unique) == 1
    assert unique[0]["external_id"] == "node/1" and unique[0]["source_url"] == "https://example.test/node/1"
    assert unique[0]["website"] == "https://harbor.example"  # the more complete copy is kept, nothing is merged or invented


def test_listings_that_only_share_a_name_are_never_merged():
    same_name = [record("node/1", "Corner Cafe", location="1 Main St"), record("node/2", "Corner Cafe", location="9 Oak Ave"),
                 record("node/3", "Corner Cafe", location="1 Main St")]  # even the same address: different source ids
    unique, removed = ranking.dedupe(same_name)
    assert removed == 0 and [r["external_id"] for r in unique] == ["node/1", "node/2", "node/3"]


def test_branches_with_different_positions_stay_separate():
    branches = [record("node/1", "Big Chain", lat=35.1, lon=-120.1), record("way/2", "Big Chain", lat=35.4, lon=-120.7)]
    assert ranking.dedupe(branches) == (branches, 0)


def test_records_without_a_source_id_are_never_merged_with_anything():
    unid = [{"name": "X"}, {"name": "X"}]
    assert ranking.dedupe(unid) == (unid, 0)


def test_dedupe_is_stable_when_nothing_repeats():
    items = [record("a", "A"), record("b", "B"), record("c", "C")]
    assert ranking.dedupe(items) == (items, 0)


# ---------------------------------------------------------------- suggestions


@pytest.mark.parametrize("typed, expected", [
    ("plumer", ["plumbing"]), ("electritian", ["electrical"]), ("dentst", ["dentist"]), ("accountent", ["accounting"]),
    ("roofr", ["roofing"]), ("landscapr", ["landscaping"]),
    ("painter", ["house_painting"]), ("painting", ["house_painting"]),            # ambiguous words point at the mapped service, they are not silently searched as it
    ("mechanic", ["auto_repair"]), ("vet", ["veterinary"]), ("attorney near me", ["law_office"]), ("emergency plumber", ["plumbing"]),
    ("dental", ["dentist"]),
])
def test_a_misspelled_or_ambiguous_word_suggests_only_mapped_categories(typed, expected):
    assert [key for key in business_types.similar_categories(typed)] == expected


@pytest.mark.parametrize("typed", ["", "ab", "zzzzzz", "bookkeeping", "locksmith", "service", "company", "repair", "contractor", "the", "123456", None])
def test_nothing_is_suggested_for_gibberish_generic_words_or_unmapped_trades(typed):
    assert business_types.similar_categories(typed) == []


def test_suggested_categories_are_few_ordered_and_always_real():
    found = business_types.similar_categories("plumber electrician roofer dentist lawyer")
    assert len(found) <= 3 and found == [k for k in overpass.CATEGORIES if k in found]
    assert all(key in overpass.CATEGORIES for key in found)


def test_the_suggestion_builder_lists_practical_next_steps_and_nothing_automatic():
    items = suggestions.for_empty_search(typed="plumer", name_search=True, zip_code="93401", radius=10, larger_radius=25, typed_location="")
    kinds = [s.kind for s in items]
    assert kinds == ["service", "spelling", "radius", "location", "coverage"]
    service = items[0]
    assert service.action == {"business_type": "Plumbing", "location": "", "zip": "93401", "radius": "10"} and "Plumbing" in service.text
    assert items[2].action["radius"] == "25" and all(s.action is None or set(s.action) == {"business_type", "location", "zip", "radius"} for s in items)
    assert all(s.text for s in items)


def test_no_radius_suggestion_at_the_largest_radius_and_a_city_search_is_pointed_at_zip():
    at_max = suggestions.for_empty_search(typed="x cafe", name_search=True, zip_code="93401", radius=50, larger_radius=None, typed_location="")
    assert "radius" not in [s.kind for s in at_max]
    city = suggestions.for_empty_search(typed="Plumbing", name_search=False, zip_code="", radius=None, larger_radius=None, typed_location="San Luis Obispo")
    assert [s.kind for s in city] == ["location", "coverage"] and "ZIP" in city[0].text


# ---------------------------------------------------------------- the Discover page


def explain(html):
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", html))



# ---------------------------------------------------------------- no-result suggestions



# ---------------------------------------------------------------- hand-off and the other searches




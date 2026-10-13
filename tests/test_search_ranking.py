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


def test_a_name_search_lists_the_exact_match_first_and_labels_why(tmp_path):
    els = [cafe(1, "Harbor Cafe West Side", 0.5), cafe(2, "The Harbor Cafe Room", 1.0), cafe(3, "Harbor Cafe", 6.0)]
    env = Env(tmp_path, els)
    _, html = env.search("Harbor Cafe", "93401", "10")
    assert result_names(html) == ["Harbor Cafe", "Harbor Cafe West Side", "The Harbor Cafe Room"]
    for label in ("Exact name match", "Name starts with your words", "Name contains your words"):
        assert label in html
    assert "ordered by how closely the name matches, then distance" in html


def test_a_city_name_search_is_ranked_too(tmp_path):
    els = [cafe(1, "Harbor Cafe West Side", 0.5), cafe(3, "Harbor Cafe", 6.0)]
    _, html = Env(tmp_path, els).search("Harbor Cafe", location="San Luis Obispo")
    assert result_names(html) == ["Harbor Cafe", "Harbor Cafe West Side"] and "then name" in html


def test_a_service_search_is_ordered_by_distance_with_no_match_labels(tmp_path):
    els = [thing(1, "Far Plumbing", 9.0, craft="plumber"), thing(2, "Near Pipes", 1.0, craft="plumber"), thing(3, "Mid Drains", 4.0, craft="plumber")]
    _, html = Env(tmp_path, els).search("plumber", "93401", "10")
    assert result_names(html) == ["Near Pipes", "Mid Drains", "Far Plumbing"] and "distance (nearest first)" in html
    assert "Exact name match" not in html  # a service search is about tags, not names


def test_a_service_search_never_ranks_an_unrelated_business_in(tmp_path):
    els = [thing(1, "Plumbing Depot", 0.1, shop="plumbing"), thing(2, "Pipes R Us", 3.0, craft="plumber"), cafe(3, "Plumber Cafe", 0.2)]
    _, html = Env(tmp_path, els).search("plumber", "93401", "10")
    assert result_names(html) == ["Pipes R Us"]  # closer, name-matching, but not tagged as plumbers: never listed


def test_the_same_provider_listing_sent_twice_appears_once_and_the_page_says_so(tmp_path):
    one = cafe(1, "Harbor Cafe", 1.0)
    env = Env(tmp_path, [one, dict(one), cafe(2, "Quiet Cup", 2.0)])
    _, html = env.search("Coffee shops", "93401", "10")
    assert result_names(html) == ["Harbor Cafe", "Quiet Cup"]
    assert "1 repeated provider listing was shown once" in explain(html)
    assert env.saved() == ["Harbor Cafe", "Quiet Cup"]


def test_same_name_listings_at_different_places_stay_separate_and_distinguishable(tmp_path):
    els = [cafe(1, "Corner Cafe", 1.0, **{"addr:street": "Higuera St"}), cafe(2, "Corner Cafe", 4.0, **{"addr:street": "Foothill Blvd"}),
           cafe(3, "Corner Cafe", 7.0)]  # no address at all
    env = Env(tmp_path, els)
    _, html = env.search("Corner Cafe", "93401", "10")
    assert result_names(html) == ["Corner Cafe"] * 3 and len(env.saved()) == 3
    text = explain(html)
    assert "Higuera St" in text and "Foothill Blvd" in text and "1.0 mi" in text and "4.0 mi" in text and "7.0 mi" in text
    assert re.search(r"Map position 35\.\d{4}, -120\.\d{4}", text)  # the one with no address still has something to choose by
    assert "node/1" in html and "node/2" in html and "node/3" in html  # each keeps its own source link


def test_a_city_search_shows_a_map_position_for_listings_with_no_address(tmp_path):
    env = Env(tmp_path, [cafe(1, "Corner Cafe", 1.0), cafe(2, "Corner Cafe", 4.0)])
    _, html = env.search("Corner Cafe", location="San Luis Obispo")
    positions = re.findall(r"Map position (35\.\d{4}, -120\.\d{4})", explain(html))
    assert len(positions) == 2 and positions[0] != positions[1]


def test_branches_of_the_same_business_are_all_shown(tmp_path):
    els = [cafe(i, "Big Chain Coffee", i * 2.0, **{"addr:street": f"{i} Branch Rd"}) for i in range(1, 4)]
    _, html = Env(tmp_path, els).search("Big Chain Coffee", "93401", "10")
    assert result_names(html) == ["Big Chain Coffee"] * 3 and all(f"{i} Branch Rd" in html for i in range(1, 4))


def test_a_full_provider_reply_warns_that_the_list_may_be_incomplete_in_every_kind_of_search(tmp_path):
    ten = [cafe(100 + i, f"Cafe {i:02d}", i * 0.3) for i in range(overpass.MAX_RESULTS)]
    _, html = Env(tmp_path, ten).search("Coffee shops", location="San Luis Obispo")
    assert "may be incomplete" in html and f"at most {overpass.MAX_RESULTS} listings" in html and "more specific name" in html
    _, partial = Env(tmp_path / "p", ten[:6]).search("Coffee shops", location="San Luis Obispo")
    assert "may be incomplete" not in partial  # fewer than the limit: the provider gave everything it had


def test_results_are_never_described_as_the_nearest_or_best_overall(tmp_path):
    els = [cafe(100 + i, f"Cafe {i:02d}", 0.5 + i * 0.3) for i in range(15)]
    _, html = Env(tmp_path, els).search("Coffee shops", "93401", "10")
    text = explain(html)
    assert "Showing 10 of the 15 listings the provider returned within 10 miles" in text
    assert "nearest 10 of" not in text and "best" not in text.lower().split("the page")[0].replace("best-effort", "")


# ---------------------------------------------------------------- no-result suggestions


def test_a_misspelled_service_offers_the_real_service_as_a_button_and_changes_nothing_by_itself(tmp_path):
    env = Env(tmp_path, [thing(1, "Pipes R Us", 1.0, craft="plumber")])
    _, html = env.search("plumer", location="San Luis Obispo")
    assert "No listing named" in html and "Did you mean the service" in html and "Plumbing" in html
    assert len(env.searched) == 1  # it did not search the corrected word on its own
    assert re.search(r'name="business_type" value="Plumbing"', html) and "Search Plumbing" in html
    # pressing the button is the user's own explicit search
    _, followed = env.search("Plumbing", location="San Luis Obispo")
    assert result_names(followed) == ["Pipes R Us"] and len(env.searched) == 2


def test_an_ambiguous_word_that_found_nothing_points_at_the_mapped_service(tmp_path):
    env = Env(tmp_path, [])
    _, html = env.search("painter", "93401", "10")
    assert "Did you mean the service" in html and "Painting contractors" in html
    assert "not one of Gambit's mapped services" in html or "No listings named" in html  # the original search is still described honestly


def test_a_name_with_no_close_service_gets_spelling_and_coverage_advice_only(tmp_path):
    _, html = Env(tmp_path, []).search("Zzyzx Roadside Diner", location="San Luis Obispo")
    text = explain(html)
    assert "Check the spelling" in text and "OpenStreetMap does not list every business" in text
    assert "Did you mean the service" not in text


def test_a_zip_search_that_found_nothing_offers_a_larger_radius_another_zip_and_the_coverage_caveat(tmp_path):
    env = Env(tmp_path, [])
    _, html = env.search("Coffee shops", "93401", "5")
    text = explain(html)
    assert "Try a larger radius (10 miles)" in text and "Try another ZIP code or a city" in text and "does not list every business" in text
    assert len(env.searched) == 1 and 'name="radius" value="10"' in html  # offered, not performed


def test_at_fifty_miles_no_larger_radius_is_offered(tmp_path):
    _, html = Env(tmp_path, []).search("Coffee shops", "93401", "50")
    assert "larger radius" not in explain(html) and "another ZIP code" in explain(html)


def test_a_city_search_that_found_nothing_suggests_a_zip_and_radius(tmp_path):
    _, html = Env(tmp_path, []).search("Coffee shops", location="San Luis Obispo")
    assert "ZIP code with a radius" in explain(html)


def test_a_mapped_service_that_found_nothing_does_not_invent_related_services(tmp_path):
    _, html = Env(tmp_path, []).search("plumber", "93401", "10")
    text = explain(html)
    assert "Did you mean the service" not in text and "related" not in text.lower()
    assert "without a name" in text  # trades are often unnamed in OpenStreetMap


def test_a_provider_outage_is_never_shown_as_an_empty_search_or_given_suggestions(tmp_path):
    env = Env(tmp_path, [])
    env.provider_error = urllib.error.HTTPError("https://x", 503, "busy", {}, None)
    _, html = env.search("plumer", "93401", "5")
    text = explain(html)
    assert "did not complete" in text and "No listing" not in text and "Did you mean" not in text and "larger radius" not in text


def test_an_invalid_location_gets_its_own_message_and_no_search_suggestions(tmp_path):
    _, html = Env(tmp_path, []).search("plumer", "9340", "5")
    text = explain(html)
    assert "Enter a five-digit U.S. ZIP code" in text and "Did you mean" not in text and "larger radius" not in text


def test_unsupported_text_is_refused_with_its_own_message_not_an_empty_result(tmp_path):
    _, html = Env(tmp_path, []).search("ab", location="San Luis Obispo")
    assert "Enter at least three letters or numbers" in html and "No listing" not in html


def test_suggestion_buttons_keep_the_search_the_person_had(tmp_path):
    _, html = Env(tmp_path, []).search("plumer", "93401", "25")
    forms = re.findall(r'<form class="retry-form"[^>]*>(.*?)</form>', html, re.S)
    service = next(f for f in forms if 'value="Plumbing"' in f)
    assert 'name="zip" value="93401"' in service and 'name="radius" value="25"' in service


# ---------------------------------------------------------------- hand-off and the other searches


def test_selecting_a_reordered_result_opens_that_business(tmp_path):
    els = [cafe(1, "Harbor Cafe West Side", 0.5), cafe(3, "Harbor Cafe", 6.0)]
    env = Env(tmp_path, els)
    _, html = env.search("Harbor Cafe", "93401", "10")
    rows = re.findall(r'<tr>.*?</tr>', html, re.S)
    exact = next(r for r in rows if "Exact name match" in r)
    link = re.search(r'href="(/research/biz_[a-f0-9]+)"', exact).group(1)
    page = htmllib.unescape(env.client.get(link).get_data(as_text=True))
    assert "<h1>Harbor Cafe</h1>" in page and "West Side" not in page.split("<h1>")[1].split("</h1>")[0]


def test_distance_filtering_from_the_radius_search_is_unchanged(tmp_path):
    els = [cafe(1, "Near Cafe", 1.0), cafe(2, "Edge Cafe", 4.9), cafe(3, "Outside Cafe", 5.2)]
    _, html = Env(tmp_path, els).search("Coffee shops", "93401", "5")
    assert result_names(html) == ["Near Cafe", "Edge Cafe"]


def test_a_search_with_no_ranking_inputs_still_works_in_sample_mode(tmp_path):
    _, html = Env(tmp_path, []).search("Harbor", location="San Luis Obispo", mode="demo")
    assert "Harbor Roasters" in html and "Exact name match" not in html

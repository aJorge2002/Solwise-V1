"""M1.3: search by service, such as "plumber", through verified OpenStreetMap tags.

A service word maps (by a fixed, allowlisted table) to OSM tags that the OSM wiki documents and mappers
use in volume (checked against Taginfo on 2026-10-11, counts in docs/brain/03 Status.md). The search then
finds listings by those tags, whatever their names say. Words that are not on the table are searched as
names, and the page says so. Providers are fakes; nothing touches a network.
"""

from __future__ import annotations

import html as htmllib
import re
import urllib.error

import pytest
from test_zip_radius_search import CENTER, MILE_IN_DEGREES, Env, FakeZipGeocoder, result_names

from gambit.discovery import business_types, overpass

ORIGINAL_FIVE = {
    "cafe": (("amenity", "cafe"),),
    "fitness": (("leisure", "fitness_centre"), ("amenity", "gym")),
    "restaurant": (("amenity", "restaurant"), ("amenity", "fast_food")),
    "retail": (("shop", "convenience"), ("shop", "supermarket"), ("shop", "clothes"), ("shop", "gift")),
    "beauty": (("shop", "hairdresser"), ("shop", "beauty"), ("leisure", "spa")),
}

# key -> (menu label, stored industry, exact OSM tags). Every tag has an English OSM wiki page and tens of
# thousands of uses; see the Taginfo table in docs/brain/03 Status.md.
SERVICES = {
    "plumbing": ("Plumbing", "Plumbing", (("craft", "plumber"),)),
    "electrical": ("Electrical services", "Electrical services", (("craft", "electrician"),)),
    "roofing": ("Roofing", "Roofing", (("craft", "roofer"),)),
    "hvac": ("HVAC", "HVAC", (("craft", "hvac"),)),
    "auto_repair": ("Auto repair", "Auto repair", (("shop", "car_repair"),)),
    "cleaning": ("Cleaning services", "Cleaning services", (("craft", "cleaning"),)),
    "landscaping": ("Landscaping", "Landscaping", (("craft", "gardener"),)),
    "accounting": ("Accounting services", "Accounting services", (("office", "accountant"),)),
    "house_painting": ("Painting contractors", "Painting contractors", (("craft", "painter"),)),
    "dentist": ("Dentists", "Dentists", (("amenity", "dentist"), ("healthcare", "dentist"))),
    "veterinary": ("Veterinarians", "Veterinarians", (("amenity", "veterinary"),)),
    "law_office": ("Law offices", "Law offices", (("office", "lawyer"),)),
}


def thing(osm_id, name, miles_north=0.0, **tags):
    return {"type": "node", "id": osm_id, "lat": CENTER[0] + miles_north * MILE_IN_DEGREES, "lon": CENTER[1],
            "tags": {"name": name, **tags}}


LISTINGS = [
    thing(1, "Atlas Pipe & Drain", 1.0, craft="plumber"),            # a plumber with no "plumb" in its name
    thing(2, "Joe's Plumbing", 6.0, craft="plumber"),
    thing(3, "Plumbing Depot", 2.0, shop="plumbing"),                # a supplies shop: NOT a plumber
    thing(4, "Bright Spark", 1.5, craft="electrician"),
    thing(5, "CoolAir Systems", 2.5, craft="hvac"),
    thing(6, "Topside Roofing Co", 3.0, craft="roofer"),
    thing(7, "Main Street Garage", 1.2, shop="car_repair"),
    thing(8, "Sparkle & Shine", 2.2, craft="cleaning"),
    thing(9, "Green Thumb", 2.4, craft="gardener"),
    thing(10, "Ledger & Co", 1.1, office="accountant"),
    thing(11, "Fresh Coat", 2.6, craft="painter"),
    thing(12, "Smile Dental", 1.3, amenity="dentist"),
    thing(13, "Tooth Fairy Family Care", 1.4, healthcare="dentist"),
    thing(14, "Paws Clinic", 1.6, amenity="veterinary"),
    thing(15, "Smith & Jones", 1.7, office="lawyer"),
    thing(16, "Harbor Roasters", 0.8, amenity="cafe"),
]
EXPECTED = {
    "plumbing": ["Atlas Pipe & Drain", "Joe's Plumbing"], "electrical": ["Bright Spark"], "roofing": ["Topside Roofing Co"],
    "hvac": ["CoolAir Systems"], "auto_repair": ["Main Street Garage"], "cleaning": ["Sparkle & Shine"],
    "landscaping": ["Green Thumb"], "accounting": ["Ledger & Co"], "house_painting": ["Fresh Coat"],
    "dentist": ["Smile Dental", "Tooth Fairy Family Care"], "veterinary": ["Paws Clinic"], "law_office": ["Smith & Jones"],
}
TYPED = {  # one ordinary way to type each service
    "plumbing": "plumber", "electrical": "electrician", "roofing": "roofer", "hvac": "HVAC", "auto_repair": "auto repair",
    "cleaning": "cleaning services", "landscaping": "landscaper", "accounting": "accountant", "house_painting": "painting contractor",
    "dentist": "dentist", "veterinary": "veterinarian", "law_office": "lawyer",
}


# ---------------------------------------------------------------- the mapping table


def test_the_five_original_categories_are_unchanged():
    for key, filters in ORIGINAL_FIVE.items():
        assert overpass.CATEGORIES[key].filters == filters
    assert list(overpass.CATEGORIES)[:5] == list(ORIGINAL_FIVE)


def test_the_added_services_map_to_exactly_these_openstreetmap_tags():
    assert [k for k in overpass.CATEGORIES if k not in ORIGINAL_FIVE] == list(SERVICES)
    for key, (label, industry, filters) in SERVICES.items():
        category = overpass.CATEGORIES[key]
        assert (category.label, category.industry, category.filters) == (label, industry, filters), key
        assert category.service is True and category.name_regex == ""


def test_the_original_five_are_not_marked_as_service_searches():
    assert all(overpass.CATEGORIES[key].service is False for key in ORIGINAL_FIVE)


def test_every_mapped_tag_is_plain_lowercase_text_so_no_query_syntax_can_come_from_the_table():
    for category in overpass.CATEGORIES.values():
        for key, value in category.filters:
            assert re.fullmatch(r"[a-z_]+", key) and re.fullmatch(r"[a-z_]+", value), (category.key, key, value)


def test_no_mapped_tag_is_one_that_means_something_else():
    all_tags = {tag for category in overpass.CATEGORIES.values() for tag in category.filters}
    for not_a_service in (("shop", "plumbing"), ("shop", "dry_cleaning"), ("shop", "laundry"), ("craft", "cleaner")):
        assert not_a_service not in all_tags  # supplies shops and dry cleaners are different businesses


@pytest.mark.parametrize("key", list(SERVICES))
def test_each_service_query_is_the_fixed_template_with_only_its_tags(key):
    area = overpass.AREAS["san-luis-obispo"]
    query = overpass.build_query(overpass.CATEGORIES[key], area)
    box = f"({area.south},{area.west},{area.north},{area.east})"
    lines = [line for line in query.splitlines() if line.startswith("  nwr[")]
    assert [l for l in lines] == [f'  nwr["{k}"="{v}"]["name"]{box};' for k, v in SERVICES[key][2]]
    assert "~" not in query and query.count(";") == len(lines) + 3  # settings line, closing `);` and `out ...;`


# ---------------------------------------------------------------- typed words


@pytest.mark.parametrize("typed, key", [
    ("plumber", "plumbing"), ("Plumbers", "plumbing"), ("plumbing", "plumbing"), ("Plumbing contractor", "plumbing"), ("plumbing services", "plumbing"),
    ("electrician", "electrical"), ("electricians", "electrical"), ("electrical", "electrical"), ("Electrical contractors", "electrical"),
    ("roofer", "roofing"), ("roofing", "roofing"), ("Roofing company", "roofing"),
    ("HVAC", "hvac"), ("hvac contractor", "hvac"), ("heating and cooling", "hvac"), ("Heating & Cooling", "hvac"), ("air conditioning", "hvac"),
    ("auto repair", "auto_repair"), ("Car repair", "auto_repair"), ("auto mechanic", "auto_repair"), ("auto repair shops", "auto_repair"),
    ("cleaning", "cleaning"), ("cleaning service", "cleaning"), ("Commercial cleaning", "cleaning"), ("janitorial", "cleaning"), ("window cleaning", "cleaning"),
    ("landscaper", "landscaping"), ("Landscaping", "landscaping"), ("gardener", "landscaping"), ("landscape gardeners", "landscaping"),
    ("accountant", "accounting"), ("accounting", "accounting"), ("Accounting firm", "accounting"), ("CPA", "accounting"),
    ("house painter", "house_painting"), ("painting contractor", "house_painting"), ("Painting companies", "house_painting"),
    ("dentist", "dentist"), ("Dentists", "dentist"), ("dental office", "dentist"), ("Dental clinic", "dentist"),
    ("veterinarian", "veterinary"), ("veterinary clinic", "veterinary"), ("Vet clinic", "veterinary"),
    ("lawyer", "law_office"), ("Attorneys", "law_office"), ("law firm", "law_office"), ("law office", "law_office"),
])
def test_common_synonyms_resolve_to_the_same_category(typed, key):
    assert business_types.resolve(typed) == key


@pytest.mark.parametrize("typed", [
    "cleaner", "cleaners", "dry cleaning", "laundromat",       # dry cleaners are a different tag and a different business
    "mechanic", "garage",                                       # could mean other things
    "painter", "painting",                                      # an artist, or a house painter
    "vet", "contractor", "handyman", "plumb", "pipes", "lawn care", "bookkeeper", "tax preparer", "locksmith", "pest control",
])
def test_ambiguous_or_unmapped_words_are_not_guessed_into_a_category(typed):
    assert business_types.resolve(typed) is None


def test_the_original_aliases_still_resolve():
    for typed, key in (("Coffee shops", "cafe"), ("Gyms", "fitness"), ("Restaurants", "restaurant"), ("Retail stores", "retail"),
                       ("Hair salons", "beauty"), ("salon", "beauty"), ("Spa", "beauty")):
        assert business_types.resolve(typed) == key


def test_no_word_points_at_two_categories():
    seen: dict[str, str] = {}
    for key, names in business_types._ALIASES.items():
        for name in (overpass.CATEGORIES[key].label, *names):
            normalized = business_types.normalize(name)
            assert seen.setdefault(normalized, key) == key, normalized


def test_every_offered_suggestion_and_label_resolves():
    for name in business_types.suggestions():
        assert business_types.resolve(name) in overpass.CATEGORIES, name
    assert [overpass.CATEGORIES[k].label for k in SERVICES] == [business_types.supported_labels()[5 + i] for i in range(len(SERVICES))]


# ---------------------------------------------------------------- results are checked against the real tags


@pytest.mark.parametrize("key", list(SERVICES))
def test_only_listings_that_carry_the_mapped_tag_count_whatever_the_provider_returns(key):
    records, skipped = overpass.elements_to_records(LISTINGS, overpass.CATEGORIES[key])
    assert [r["name"] for r in records] == EXPECTED[key] and skipped == 0
    assert all(r["industry"] == SERVICES[key][1] for r in records)
    assert all(r["osm_category"] in {f"{k}={v}" for k, v in SERVICES[key][2]} for r in records)


def test_a_plumber_is_found_by_its_tag_even_though_its_name_has_no_such_word():
    records, _ = overpass.elements_to_records(LISTINGS, overpass.CATEGORIES["plumbing"])
    assert "Atlas Pipe & Drain" in [r["name"] for r in records] and "Plumbing Depot" not in [r["name"] for r in records]


def test_the_original_categories_are_checked_against_their_tags_too():
    elements = [thing(1, "A Cafe", amenity="cafe"), thing(2, "Not A Cafe", shop="bakery"), thing(3, "No Tags At All")]
    assert [r["name"] for r in overpass.elements_to_records(elements, overpass.CATEGORIES["cafe"])[0]] == ["A Cafe"]


# ---------------------------------------------------------------- the Discover page


@pytest.mark.parametrize("key", list(SERVICES))
def test_a_service_is_found_by_its_tags_in_a_configured_city(tmp_path, key):
    env = Env(tmp_path, LISTINGS)
    status, html = env.search(TYPED[key], location="San Luis Obispo")
    assert status == 200 and sorted(result_names(html)) == sorted(EXPECTED[key])
    assert env.searched == [(key, None)]
    assert "This is a name search" not in html and "Plumbing Depot" not in html and "Harbor Roasters" not in html
    tags = ", ".join(f"{k}={v}" for k, v in SERVICES[key][2])
    assert f"Matched by the OpenStreetMap tag" in html and tags in html  # the basis is stated, not implied


def test_synonyms_run_the_same_search_and_find_the_same_businesses(tmp_path):
    env = Env(tmp_path, LISTINGS)
    outcomes = {}
    for typed in ("plumber", "Plumbers", "plumbing", "plumbing contractor"):
        names = sorted(result_names(env.search(typed, location="San Luis Obispo")[1]))
        outcomes[typed] = (tuple(names), env.searched[-1])
    assert len(set(outcomes.values())) == 1  # the same search ran, with the same category key, each time
    assert next(iter(outcomes.values()))[0] == tuple(sorted(EXPECTED["plumbing"])) and env.searched[-1] == ("plumbing", None)


def test_a_service_search_works_with_a_zip_code_and_radius(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("plumber", "93401", "5")
    assert result_names(html) == ["Atlas Pipe & Drain"]  # Joe's Plumbing is 6 miles away: outside the circle
    assert "Found 1 plumbing near ZIP 93401 (within 5 miles)" in html or "Found 1 plumbing" in html
    assert "1.0 mi" in html and "craft=plumber" in html and env.searched == [("plumbing", round(5 * 1609.344))]
    _, wider = env.search("plumber", "93401", "10")
    assert result_names(wider) == ["Atlas Pipe & Drain", "Joe's Plumbing"] and "6.0 mi" in wider
    assert env.geocoder.zip_calls == ["93401", "93401"]


def test_dentists_tagged_either_way_are_both_found(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("dental clinic", "93401", "10")
    assert sorted(result_names(html)) == ["Smile Dental", "Tooth Fairy Family Care"]


def test_a_word_that_is_not_a_mapped_service_is_searched_as_a_name_and_says_so_plainly(tmp_path):
    env = Env(tmp_path, [thing(1, "Prime Bookkeeping", 1.0, office="accountant"), thing(2, "Ledger & Co", 1.0, office="accountant")])
    _, html = env.search("bookkeeping", location="San Luis Obispo")
    assert result_names(html) == ["Prime Bookkeeping"]  # found by the word in its name, not by what it does
    assert env.searched[0][0] == "name"
    assert "This is a name search" in html and "not a service search" in html
    assert "is not one of Solwise's mapped services" in html
    assert "Matched by the OpenStreetMap tag" not in html  # a name search is never presented as a verified category


def test_a_mapped_service_is_never_presented_as_a_name_search(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("plumber", location="San Luis Obispo")
    assert "This is a name search" not in html and "listing named" not in html and "not one of Gambit's mapped services" not in html


@pytest.mark.parametrize("hostile", ['craft=plumber"];out;', 'plumber"]; node(1);', "plumber; DROP TABLE businesses", "../plumber", "pl‮umber"])
def test_text_built_from_a_mapped_word_cannot_change_the_query(tmp_path, hostile):
    env = Env(tmp_path, LISTINGS)
    env.search(hostile, location="San Luis Obispo")
    for query in env.queries:
        assert "node(1)" not in query and "DROP" not in query and '"];out' not in query
        assert query.count(";") == query.count("nwr[") + 3


def test_no_businesses_with_the_tag_in_the_area_is_a_calm_state_that_names_the_limit_of_the_data(tmp_path):
    env = Env(tmp_path, [thing(16, "Harbor Roasters", 0.8, amenity="cafe")])
    _, html = env.search("plumber", location="San Luis Obispo")
    assert "No plumbing found" in html and "does not mean" in html and "incomplete" in html
    assert "alert-error" not in html and "did not complete" not in html
    assert "without a name" in html  # businesses mapped without a name are not listed, and the page says so


def test_a_provider_outage_for_a_service_search_is_its_own_state(tmp_path):
    env = Env(tmp_path, LISTINGS)
    env.provider_error = urllib.error.HTTPError("https://x", 503, "busy", {}, None)
    _, html = env.search("plumber", location="San Luis Obispo")
    assert "did not complete" in html and "No plumbing found" not in html and env.saved() == []


def test_sample_mode_has_no_fictional_trades_and_says_so_instead_of_blaming_openstreetmap(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("plumber", location="San Luis Obispo", mode="demo")
    assert "sample data has no plumbing" in html.lower() and "OpenStreetMap lists no" not in html
    assert env.queries == [] and env.searched == []


def test_sample_mode_name_search_still_works_with_the_new_categories_present(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("Harbor", location="San Luis Obispo", mode="demo")
    assert "Harbor Roasters" in html


def test_a_found_business_continues_to_the_existing_research_workflow(tmp_path):
    env = Env(tmp_path, LISTINGS)
    _, html = env.search("plumber", location="San Luis Obispo")
    link = re.search(r'href="(/research/biz_[a-f0-9]+)"', html).group(1)
    page = htmllib.unescape(env.client.get(link).get_data(as_text=True))
    assert "Atlas Pipe &amp; Drain".replace("&amp;", "&") in page and "Not researched yet" in page
    assert env.saved()[0] in ("Atlas Pipe & Drain", "Joe's Plumbing")


def test_the_form_hint_and_error_list_offer_the_new_services(tmp_path):
    env = Env(tmp_path, LISTINGS)
    page = htmllib.unescape(env.client.get("/explore").get_data(as_text=True))
    for label in ("Plumbing", "Electrical services", "Roofing", "HVAC", "Auto repair", "Cleaning services", "Landscaping",
                  "Accounting services", "Dentists", "Veterinarians", "Law offices"):
        assert label in page
    _, refused = env.search("ab", location="San Luis Obispo")
    assert "Plumbing" in refused and "Law offices" in refused  # "Available categories" lists them


def test_the_owner_flow_offers_the_same_categories(tmp_path):
    env = Env(tmp_path, LISTINGS)
    page = htmllib.unescape(env.client.get("/owner/not-found?name=Acme&location=San+Luis+Obispo").get_data(as_text=True))
    assert "Plumbing" in page and "Cafés" in page


def test_the_search_pause_applies_to_service_searches_too(tmp_path):
    env = Env(tmp_path, LISTINGS)
    env.app.extensions["gambit"].clock = lambda: 100.0
    env.search("plumber", location="San Luis Obispo")
    _, html = env.search("electrician", location="San Luis Obispo")
    assert "Please wait" in html and len(env.searched) == 1

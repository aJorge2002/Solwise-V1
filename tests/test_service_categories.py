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




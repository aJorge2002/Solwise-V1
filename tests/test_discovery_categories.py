"""Stage 1 of business-search expansion: the three new industry categories.

Checks the OSM query mapping, record classification, and demo coverage for restaurants, retail and
beauty, and confirms the existing cafe and fitness categories are unchanged. No network is used.
"""

from __future__ import annotations

import pytest

from gambit.discovery import demo, overpass
from gambit.discovery.overpass import AREAS, CATEGORIES

SLO = AREAS["san-luis-obispo"]
NEW = ("restaurant", "retail", "beauty")
EXPECTED_FILTERS = {
    "restaurant": [("amenity", "restaurant"), ("amenity", "fast_food")],
    "retail": [("shop", "convenience"), ("shop", "supermarket"), ("shop", "clothes"), ("shop", "gift")],
    "beauty": [("shop", "hairdresser"), ("shop", "beauty"), ("leisure", "spa")],
}


def test_the_existing_two_categories_are_unchanged():
    assert CATEGORIES["cafe"].filters == (("amenity", "cafe"),)
    assert CATEGORIES["fitness"].filters == (("leisure", "fitness_centre"), ("amenity", "gym"))


def test_the_original_five_categories_exist_and_every_other_one_is_a_marked_service():
    assert {"cafe", "fitness", "restaurant", "retail", "beauty"} <= set(CATEGORIES)
    others = set(CATEGORIES) - {"cafe", "fitness", "restaurant", "retail", "beauty"}
    assert len(others) == 12 and all(CATEGORIES[key].service for key in others)


@pytest.mark.parametrize("key", NEW)
def test_new_categories_have_a_label_industry_and_the_approved_filters(key):
    category = CATEGORIES[key]
    assert category.key == key and category.label and category.industry
    assert list(category.filters) == EXPECTED_FILTERS[key]


@pytest.mark.parametrize("key", NEW)
def test_retail_uses_a_fixed_shop_allow_list_never_a_bare_shop_filter(key):
    for tag_key, tag_value in CATEGORIES[key].filters:
        assert tag_value and tag_value != "*"  # every filter is a specific key=value pair


@pytest.mark.parametrize("key", NEW)
def test_each_new_category_builds_one_bounded_query_line_per_filter(key):
    category = CATEGORIES[key]
    query = overpass.build_query(category, SLO)
    assert query.startswith("[out:json][timeout:25]") and query.endswith("out body center 10;")
    assert f"[maxsize:{overpass.MAX_QUERY_MAXSIZE}]" in query
    for tag_key, tag_value in category.filters:
        assert f'nwr["{tag_key}"="{tag_value}"]["name"](35.256,-120.693,35.31,-120.627);' in query
    assert query.count("nwr[") == len(category.filters)


def mixed_restaurant_payload():
    return [
        {"type": "node", "id": 1, "lat": 35.28, "lon": -120.66,
         "tags": {"amenity": "restaurant", "name": "Test Bistro", "website": "https://bistro.example",
                  "addr:housenumber": "10", "addr:street": "Main Street"}},
        {"type": "node", "id": 2, "lat": 35.281, "lon": -120.661,
         "tags": {"amenity": "fast_food", "name": "Test Quick Bite"}},
        {"type": "node", "id": 3, "tags": {"amenity": "restaurant"}},  # no name -> skipped
    ]


def test_restaurant_elements_become_records_with_the_right_industry_and_category():
    records, skipped = overpass.elements_to_records(mixed_restaurant_payload(), CATEGORIES["restaurant"])
    assert skipped == 1
    assert [r["name"] for r in records] == ["Test Bistro", "Test Quick Bite"]
    assert all(r["industry"] == "Restaurant" for r in records)
    assert records[0]["osm_category"] == "amenity=restaurant"
    assert records[1]["osm_category"] == "amenity=fast_food"
    assert records[0]["primary_domain"] == "bistro.example" and records[0]["location"] == "10 Main Street"
    assert "website" not in records[1] and "location" not in records[1]  # nothing invented
    assert all(r["attribution"] == overpass.ATTRIBUTION and r["license"] == overpass.LICENSE for r in records)


def test_retail_and_beauty_classify_their_shop_tags():
    retail = [{"type": "node", "id": 5, "tags": {"shop": "clothes", "name": "Test Threads"}}]
    (record,), _ = overpass.elements_to_records(retail, CATEGORIES["retail"])
    assert record["industry"] == "Retail" and record["osm_category"] == "shop=clothes"
    beauty = [{"type": "way", "id": 6, "center": {"lat": 35.28, "lon": -120.66},
               "tags": {"leisure": "spa", "name": "Test Spa"}}]
    (record,), _ = overpass.elements_to_records(beauty, CATEGORIES["beauty"])
    assert record["industry"] == "Beauty & personal care" and record["osm_category"] == "leisure=spa"


def test_phone_and_email_are_still_never_collected_for_new_categories():
    element = {"type": "node", "id": 7, "tags": {"amenity": "restaurant", "name": "Test Grill",
               "phone": "+1 555 010 0101", "email": "chef@grill.example"}}
    (record,), _ = overpass.elements_to_records([element], CATEGORIES["restaurant"])
    assert "phone" not in record and "email" not in record


@pytest.mark.parametrize("key", NEW)
def test_demo_mode_has_ten_fictional_records_for_each_new_category(key):
    records = demo.demo_records(CATEGORIES[key])
    assert len(records) == 10
    assert all(r["name"].endswith("(demo)") for r in records)
    assert all(r["industry"] == CATEGORIES[key].industry for r in records)
    assert all(r["external_id"].startswith(f"demo/{key}-") for r in records)
    for r in records:
        assert "primary_domain" not in r or r["primary_domain"].endswith(".example")
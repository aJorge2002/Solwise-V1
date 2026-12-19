"""Leads searches started from the business profile (2026-12-19): the run's saved inputs, the buyer kind built from the
chosen customer categories, the map searched for exactly those categories, excluded organizations left out, and which
category each business was found as. A small fictional business list in a temporary file; no network."""

from __future__ import annotations

import json

import pytest
from test_leads_map_paging import FRESNO, Geocoder

from gambit.discovery import local_places, places_build
from gambit.outreach import sources
from gambit.outreach.buyers import BUYER_KINDS, PROFILE_KIND, RunInputs, profile_kind


def place(n, name, **tags):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [FRESNO[1], FRESNO[0] + n * 0.0005]},
            "properties": {"@type": "node", "@id": 2000 + n, "name": name, "website": f"https://p{n}.example/", **tags}}


@pytest.fixture
def places(tmp_path, monkeypatch):
    rows = [place(1, "Harbor Smiles Dental", amenity="dentist"), place(2, "Valley Property Group", office="property_management"),
            place(3, "Oak Street Plumbing", craft="plumber"), place(4, "Rival Property Partners", office="property_management"),
            place(5, "Fig Garden Clinic", healthcare="clinic")]
    path = tmp_path / "places.sqlite"
    assert places_build.write(places_build.features(["\x1e" + json.dumps(r) for r in rows]), path,
                              meta={"extract_date": "2026-12-19"}) == 5
    monkeypatch.setenv(local_places.DB_VAR, str(path))
    return path


def inputs(**over):
    base = RunInputs("Commercial HVAC maintenance", ("Fresno, CA",), (), "other", (), "a short call", 5)
    from dataclasses import replace
    return replace(base, buyer_kind=PROFILE_KIND, **over)


def test_a_profile_run_saves_its_categories_and_older_runs_read_exactly_as_before():
    run = inputs(categories=("property_managers", "dental_offices"), exclude_orgs=("Rival Property Partners",))
    again = RunInputs.from_dict(json.loads(json.dumps(run.as_dict())))
    assert again == run and again.kind.osm_filters == (("office", "property_management"), ("amenity", "dentist"),
                                                       ("healthcare", "dentist"))
    old = RunInputs("Windows", ("Fresno",), (), "property_managers", (), "a call", 3)
    assert "categories" not in old.as_dict() and RunInputs.from_dict(old.as_dict()).kind == BUYER_KINDS["property_managers"]


def test_the_buyer_kind_comes_from_the_chosen_categories_only():
    kind = profile_kind(("property_managers", "hotels", "homeowners"))
    assert kind.key == PROFILE_KIND and kind.osm_filters == (("office", "property_management"),)   # hotels, households: none
    assert "property" in kind.page_words and kind.label.startswith("Property management companies")


def test_the_map_is_searched_for_the_chosen_categories_with_exclusions_left_out_and_each_found_as_its_category(places):
    found = sources.osm_candidates(inputs(categories=("property_managers", "dental_offices"),
                                          exclude_orgs=("rival property partners",)), geocoder=Geocoder())
    by_name = {c.name: c.categories for c in found}
    assert by_name == {"Harbor Smiles Dental": ("dental_offices",), "Valley Property Group": ("property_managers",)}
    assert "Oak Street Plumbing" not in by_name and "Fig Garden Clinic" not in by_name


def test_an_excluded_organization_matches_whole_words_only():
    assert sources.excluded_org("Rival Property Partners LLC", ("rival property partners",))
    assert not sources.excluded_org("Arrival Property", ("rival",))
    assert not sources.excluded_org("Anything", ("", " "))


def test_demo_fixtures_answer_a_profile_search_by_category(tmp_path):
    from pathlib import Path
    fixtures = Path(sources.__file__).with_name("fixtures")
    hits = sources.fixture_candidates(fixtures, inputs(categories=("property_managers",)))
    assert hits and all(c.categories == ("property_managers",) for c in hits)
    assert sources.fixture_candidates(fixtures, inputs(categories=("dental_offices",))) == []
    first = hits[0].name
    assert first not in [c.name for c in sources.fixture_candidates(fixtures, inputs(categories=("property_managers",),
                                                                                       exclude_orgs=(first,)))]

"""Solwise's own business list (2026-11-28): the weekly build, the search that replaces public Overpass, and the
messages a visitor sees when an area is outside the list. Every file is written under pytest's tmp_path."""

from __future__ import annotations

import json
import re
import sqlite3

import pytest
from test_agency_web import text
from test_outreach_web import OutEnv

from gambit.discovery import local_places, overpass, places_build
from gambit.leadreport import engine
from gambit.outreach import sources
from gambit.outreach.buyers import RunInputs

SLO = (35.2828, -120.6596)   # San Luis Obispo, CA
PORTLAND = (45.52, -122.68)


def node(osm_id, lat, lon, **tags):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"@type": "node", "@id": osm_id, **tags}}


def way(osm_id, south, west, north, east, **tags):
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {"@type": "way", "@id": osm_id, **tags}}


FEATURES = [
    node(1, SLO[0] + 0.001, SLO[1], name="Kreuzberg Coffee", amenity="cafe", website="https://kreuzberg.example",
         phone="+1 805 555 0101", **{"addr:city": "San Luis Obispo"}),
    node(2, SLO[0] + 0.02, SLO[1], name="Far Cafe", amenity="cafe"),
    node(3, SLO[0], SLO[1] + 0.003, name="Piñata Party Supplies", shop="party"),
    way(4, SLO[0] - 0.002, SLO[1] - 0.002, SLO[0] - 0.001, SLO[1] - 0.001, name="Ace Plumbing", craft="plumber"),
    node(5, SLO[0], SLO[1], amenity="cafe"),                                # no name: not a listing
    node(6, SLO[0], SLO[1], name="Main Street"),                            # no business key: not a listing
    node(7, SLO[0] + 0.004, SLO[1], name="Bean There", amenity="cafe"),
    node(8, PORTLAND[0], PORTLAND[1], name="Stumptown", amenity="cafe"),
    node(9, SLO[0] + 0.003, SLO[1], name="Healthy Smiles", healthcare="dentist"),
]


def lines(items):
    out = ["\x1e" + json.dumps(item) for item in items]   # osmium's record separator
    return [*out, "", "not json", "\x1e" + json.dumps(items[0])]   # blanks, a broken line and a repeat are ignored


@pytest.fixture
def places(tmp_path):
    path = tmp_path / "places.sqlite"
    count = places_build.write(places_build.features(lines(FEATURES)), path, meta={"extract_date": "2026-11-27"})
    assert count == 7
    return path


def around(lat_lon, miles=5):
    return overpass.area_around(*lat_lon, miles, key="t", label="t")


# ---------------------------------------------------------------- the build


def test_only_named_businesses_are_kept_and_shapes_sit_at_their_centre(places):
    conn = sqlite3.connect(places)
    rows = dict(conn.execute("SELECT name, osm_type || '/' || osm_id FROM place"))
    assert "Main Street" not in rows and len(rows) == 7 and rows["Ace Plumbing"] == "way/4"
    lat, lon = conn.execute("SELECT lat, lon FROM place WHERE name = 'Ace Plumbing'").fetchone()
    assert lat == pytest.approx(SLO[0] - 0.0015) and lon == pytest.approx(SLO[1] - 0.0015)
    meta = dict(conn.execute("SELECT key, value FROM meta"))
    assert meta["row_count"] == "7" and meta["schema_version"] == str(local_places.SCHEMA_VERSION)
    assert meta["extract_date"] == "2026-11-27"
    assert local_places.info(places)["row_count"] == "7"


def test_centre_refuses_shapes_without_a_usable_position():
    assert places_build.centre(None) is None
    assert places_build.centre({"type": "Point", "coordinates": []}) is None
    assert places_build.centre({"type": "Point", "coordinates": [500.0, 10.0]}) is None
    collection = {"type": "GeometryCollection", "geometries": [{"type": "Point", "coordinates": [1.0, 2.0]}]}
    assert places_build.centre(collection) == (2.0, 1.0)


def test_build_swaps_in_a_checked_file_and_keeps_the_old_one_on_failure(tmp_path):
    source = tmp_path / "in.geojsonseq"
    source.write_text("\n".join(lines(FEATURES)), encoding="utf-8")
    target = tmp_path / "places.sqlite"
    assert places_build.build(source, target, meta={}, min_rows=5, probes=[("cafe", *SLO)]) == 7

    source.write_text("\n".join(lines(FEATURES[:2])), encoding="utf-8")   # far fewer rows than last week
    with pytest.raises(places_build.BuildError, match="change"):
        places_build.build(source, target, meta={}, min_rows=1, probes=[])
    assert local_places.info(target)["row_count"] == "7" and not (tmp_path / "places.sqlite.new").exists()

    with pytest.raises(places_build.BuildError, match="at least"):
        places_build.build(source, tmp_path / "other.sqlite", meta={}, min_rows=5, probes=[])
    source.write_text("\n".join(lines(FEATURES)), encoding="utf-8")
    with pytest.raises(places_build.BuildError, match="probe"):
        places_build.build(source, tmp_path / "third.sqlite", meta={}, min_rows=1, probes=[("plumbing", *PORTLAND)])
    assert not (tmp_path / "third.sqlite").exists()


def test_the_command_says_ok_or_failed(tmp_path, capsys):
    source = tmp_path / "in.geojsonseq"
    source.write_text("\n".join(lines(FEATURES)), encoding="utf-8")
    target = tmp_path / "places.sqlite"
    assert places_build.main([str(source), str(target), "--min-rows", "1", "--probe", "cafe,35.2828,-120.6596"]) == 0
    assert "ok, 7 listings" in capsys.readouterr().out
    assert places_build.main([str(source), str(tmp_path / "x.sqlite"), "--min-rows", "100"]) == 1
    assert "FAILED, the old file was kept" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        places_build.main([str(source), str(target), "--probe", "nonsense,1,2"])


# ---------------------------------------------------------------- the search


def test_a_category_search_returns_overpass_shaped_elements_nearest_first(places):
    found = local_places.fetch_elements(overpass.CATEGORIES["cafe"], around(SLO), path=places)
    assert [e["tags"]["name"] for e in found] == ["Kreuzberg Coffee", "Bean There", "Far Cafe"]
    first = found[0]
    assert first["type"] == "node" and first["id"] == 1 and first["tags"]["phone"] == "+1 805 555 0101"
    records, skipped = overpass.elements_to_records(found, overpass.CATEGORIES["cafe"])
    assert skipped == 0 and records[0]["source_url"] == "https://www.openstreetmap.org/node/1"
    assert records[0]["primary_domain"] == "kreuzberg.example" and records[0]["osm_category"] == "amenity=cafe"
    assert sources.osm_phones(found) == {"node/1": "+1 805 555 0101"}


def test_a_category_matches_any_of_its_tags_and_a_way_is_found_by_its_centre(places):
    dentists = local_places.fetch_elements(overpass.CATEGORIES["dentist"], around(SLO), path=places)
    assert [e["tags"]["name"] for e in dentists] == ["Healthy Smiles"]
    plumbers = local_places.fetch_elements(overpass.CATEGORIES["plumbing"], around(SLO), path=places)
    assert plumbers[0]["type"] == "way" and "lat" in plumbers[0]
    assert overpass.nearest_within(plumbers, around(SLO), limit=5)[1] == 1


def test_a_small_box_leaves_out_what_lies_outside_it(places):
    tiny = overpass.Area("box", "box", SLO[0], SLO[1] - 0.01, SLO[0] + 0.005, SLO[1] + 0.01)
    names = [e["tags"]["name"] for e in local_places.fetch_elements(overpass.CATEGORIES["cafe"], tiny, path=places)]
    assert sorted(names) == ["Bean There", "Kreuzberg Coffee"]   # Far Cafe lies north of the box


def test_results_are_capped_like_overpass(places, monkeypatch):
    monkeypatch.setattr(overpass, "MAX_RESULTS", 1)
    tiny = overpass.Area("box", "box", SLO[0] - 0.1, SLO[1] - 0.1, SLO[0] + 0.1, SLO[1] + 0.1)
    assert len(local_places.fetch_elements(overpass.CATEGORIES["cafe"], tiny, path=places)) == 1


def test_a_name_search_uses_the_strict_pattern_and_matches_accents(places):
    found = local_places.fetch_elements(overpass.name_category("pinata party"), around(SLO), path=places)
    assert [e["tags"]["name"] for e in found] == ["Piñata Party Supplies"]
    assert local_places.fetch_elements(overpass.name_category("nothing like it"), around(SLO), path=places) == []
    assert local_places.fetch_elements(overpass.name_category("'; DROP TABLE place; --"), around(SLO), path=places) == []
    assert sqlite3.connect(places).execute("SELECT COUNT(*) FROM place").fetchone()[0] == 7


def test_an_area_outside_the_list_says_so(places):
    with pytest.raises(overpass.DiscoveryError) as caught:
        local_places.fetch_elements(overpass.CATEGORIES["cafe"], around((30.27, -97.74)), path=places)   # Austin, TX
    assert caught.value.code == "not_covered" and "western United States" in caught.value.message


def test_a_missing_old_or_broken_file_is_not_available(tmp_path, places):
    category, area = overpass.CATEGORIES["cafe"], around(SLO)
    broken = tmp_path / "broken.sqlite"
    broken.write_bytes(b"not a database at all" * 100)
    old = tmp_path / "old.sqlite"
    with sqlite3.connect(old) as conn:
        conn.execute("CREATE TABLE meta (key TEXT, value TEXT)")
        conn.execute("INSERT INTO meta VALUES ('schema_version', '0')")
    for path in (tmp_path / "missing.sqlite", broken, old):
        with pytest.raises(overpass.DiscoveryError) as caught:
            local_places.fetch_elements(category, area, path=path)
        assert caught.value.code == "places_unavailable"


# ---------------------------------------------------------------- the router and its callers


def test_fetch_elements_reads_the_file_when_the_server_names_one(places):
    def opener(*_args, **_kwargs):
        raise AssertionError("no public server may be asked")

    env = {"GAMBIT_PLACES_DB": str(places)}
    found = overpass.fetch_elements(overpass.CATEGORIES["cafe"], around(SLO), environ=env)
    assert found[0]["tags"]["name"] == "Kreuzberg Coffee"
    with pytest.raises(ValueError):   # the endpoint check still comes first
        overpass.fetch_elements(overpass.CATEGORIES["cafe"], around(SLO), endpoint="https://example.com", environ=env)
    assert local_places.configured_path({"GAMBIT_PLACES_DB": "  "}) is None


def test_a_test_opener_still_reaches_the_overpass_template(places):
    asked = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, _n):
            return b'{"elements": []}'

    def opener(request, timeout):
        asked.append(request.full_url)
        return Reply()

    env = {"GAMBIT_PLACES_DB": str(places)}
    assert overpass.fetch_elements(overpass.CATEGORIES["cafe"], around(SLO), opener=opener, environ=env) == []
    assert asked == [overpass.ENDPOINT]


class Geo:
    def __init__(self, lat_lon):
        self.lat_lon = lat_lon

    def resolve_zip(self, _zip):
        return type("P", (), {"lat": self.lat_lon[0], "lon": self.lat_lon[1]})()


def test_leads_find_businesses_from_the_file(places, monkeypatch):
    monkeypatch.setenv("GAMBIT_PLACES_DB", str(places))
    run = RunInputs("websites", (), ("93401",), "restaurants", (), "a call", 10)
    found = sources.osm_candidates(run, geocoder=Geo(SLO), endpoints=(overpass.MIRROR_ENDPOINT, overpass.ENDPOINT))
    assert not found.problems and not found.uncovered
    assert [c.name for c in found][:1] == ["Kreuzberg Coffee"] and found[0].phone == "+1 805 555 0101"


def test_a_place_outside_the_list_is_named_once_and_marked_uncovered(places, monkeypatch):
    monkeypatch.setenv("GAMBIT_PLACES_DB", str(places))
    run = RunInputs("websites", (), ("78701",), "restaurants", (), "a call", 10)
    found = sources.osm_candidates(run, geocoder=Geo((30.27, -97.74)), pause=lambda _s: pytest.fail("no retry"),
                                   endpoints=(overpass.MIRROR_ENDPOINT, overpass.ENDPOINT))
    assert list(found) == [] and found.uncovered == ["78701"] and len(found.problems) == 1
    assert "outside the area" in found.problems[0]
    market = engine.build_market(engine_inputs(), candidates=lambda _r: found, fetcher_factory=lambda _u: None)
    assert market["uncovered"] is True and engine.report_for(engine_inputs(), market)["uncovered"] is True


def engine_inputs():
    from gambit.leadreport import form

    inputs, errors = form.parse({"offer": "websites", "place": "Austin", "kind": "property_managers"})
    assert not errors
    return inputs


def test_the_report_page_says_the_area_is_not_covered_yet(tmp_path):
    env = OutEnv(tmp_path)
    client = env.app.test_client()
    page = text(client.get("/"))
    csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    client.post("/report", data={"csrf": csrf, "offer": "websites", "place": "Fresno", "kind": "property_managers"})
    store = env.app.extensions["report_store"]()
    token = client.get_cookie("solwise_report").value
    market = {"found": 0, "checked": 0, "businesses": [], "problems": ["x is outside the area"], "uncovered": True}
    store.finish(store.get(token).token_hash, engine.report_for(engine_inputs(), market))
    page = text(client.get("/report"))
    assert "We don't cover" in page and "western United States" in page and "The map is busy" not in page

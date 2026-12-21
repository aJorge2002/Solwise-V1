"""Solwise's list of US businesses by type, from Overture Maps places (2026-12-21). It holds only open businesses with a
real website of their own; one that already publishes an email comes first, a chain comes last. The website still decides
the email and the type, so a listing never makes a lead by itself."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from gambit.discovery import business_list as bl
from gambit.outreach import sources
from gambit.outreach.buyer_recommend import categories
from gambit.outreach.buyers import RunInputs


def place(n, kind="dental_clinic", path=("health_care", "dental_clinic"), site=None, email=None, lat=36.7, lon=-119.8, **more):
    return {"id": f"p{n}", "names": {"primary": f"Business {n}"}, "websites": [site or f"https://b{n}.example.com/"],
            "emails": [email] if email else None, "phones": [f"+1559555{n:04d}"], "confidence": 0.9, "operating_status": "open",
            "taxonomy": {"primary": kind, "hierarchy": list(path)}, "bbox": {"xmin": lon, "xmax": lon, "ymin": lat, "ymax": lat},
            "addresses": [{"freeform": f"{n} Main St", "locality": "Fresno", "region": "US-CA", "postcode": "93721-1234", "country": "US"}],
            **more}


@pytest.fixture
def db(tmp_path):
    rows = [place(1), place(2, email="hi@b2.example.com"), place(3, email="x@elsewhere.com"),
            place(4, lat=47.6, lon=-122.3, email="info@b4.example.com"),
            place(5, "roofing", ("services_and_business", "home_service", "ceiling_and_roofing_repair_and_service", "roofing")),
            place(6, operating_status="permanently_closed"), place(7, confidence=0.2), place(8, site="https://www.facebook.com/b8"),
            place(9, "park", ("sports_and_recreation", "park")), place(10, addresses=[{"country": "CA", "region": "CA-BC"}]),
            *[place(n, site=f"https://chain.example.com/{n}", email=f"s{n}@chain.example.com") for n in range(20, 30)]]
    path = tmp_path / "businesses.sqlite"
    assert bl.build(rows, path, meta={"release": "2026-12-16.0"}, min_rows=1) == 15
    return path


def names(rows):
    return [r["name"] for r in rows]


def test_only_open_us_businesses_with_their_own_site_are_kept(db):
    got = names(bl.find(db, ("dental_offices",), limit=100))
    assert not {"Business 6", "Business 7", "Business 8", "Business 9", "Business 10"} & set(got) and len(got) == 14
    assert names(bl.find(db, ("roofers",), limit=9)) == ["Business 5"]


def test_a_published_email_comes_first_and_a_chain_last(db):
    got = names(bl.find(db, ("dental_offices",), limit=100))
    assert set(got[:2]) == {"Business 2", "Business 4"} and set(got[2:4]) == {"Business 1", "Business 3"}
    assert got == names(bl.find(db, ("dental_offices",), limit=100))   # the same order every time: pages hold the one before


def test_near_a_place_only_that_place_is_searched(db):
    got = bl.find(db, ("dental_offices",), limit=100, near=(36.7, -119.8, 25))
    assert "Business 4" not in names(got) and got[0]["name"] == "Business 2"
    assert got[0] | {"id": 0} == {"id": 0, "name": "Business 2", "website": "https://b2.example.com/", "email": "hi@b2.example.com",
                                  "phone": "+15595550002", "address": "2 Main St, Fresno, CA 93721", "lat": 36.7, "lon": -119.8,
                                  "kind": "dental_offices"}


def test_two_kinds_of_buyer_share_the_page(db):
    assert "Business 5" in names(bl.find(db, ("dental_offices", "roofers"), limit=2))


def test_coverage_says_how_many_and_where(db):
    got = bl.coverage(db)
    assert got["places"] == 15 and got["states"] == ["CA"] and got["source"] == "Overture Maps"


def test_a_bad_build_keeps_the_old_file(db):
    before = db.read_bytes()
    with pytest.raises(bl.BuildError):
        bl.build([place(1)], db, meta={}, min_rows=100)
    assert db.read_bytes() == before and not db.with_name(db.name + ".new").exists()


def test_every_mapped_type_is_a_real_buyer_type_and_most_types_are_mapped():
    assert set(bl.KINDS) <= set(categories())
    missing = {k for k, c in categories().items() if c.type != "household"} - set(bl.KINDS)
    assert missing <= {"small_businesses", "startups", "office_buildings"}


def inputs(words="dentists", **more):
    from gambit.outreach import own_words
    return own_words.resolve(RunInputs.parse({"service": "bookkeeping", "scope": "nationwide", "buyer_kind": "other",
                                              "extra_words": words, "next_step": "a call", "count": "10", **more}))


def test_a_nationwide_search_uses_the_list(db):
    got = sources.listed_candidates(inputs(), geocoder=None, businesses=db)
    assert got[0].source == "overture" and got[0].categories[0] == "dental_offices" and got[0].phone
    assert len({sources.domain_of(c.website) for c in got}) == len(got)


def test_without_the_list_the_search_is_as_before(monkeypatch, tmp_path):
    monkeypatch.setattr(sources, "osm_candidates", lambda *a, **k: sources.Found([sources.Candidate("M", "https://m.example/", "openstreetmap")]))
    for missing in (None, tmp_path / "none.sqlite"):
        assert [c.name for c in sources.listed_candidates(inputs(), geocoder=None, businesses=missing)] == ["M"]


def test_types_the_map_never_had_can_be_searched(tmp_path):
    path = tmp_path / "b.sqlite"
    bl.build([place(1, "warehouse", ("services_and_business", "b2b_service", "b2b_storage", "warehouse"))], path, meta={}, min_rows=1)
    assert names(bl.find(path, ("warehouses",), limit=5)) == ["Business 1"]


# ---------------------------------------------------------------- building on the server
def test_the_command_builds_reports_and_keeps_the_old_file(tmp_path, capsys):
    source, target = tmp_path / "places.jsonl", tmp_path / "b.sqlite"
    source.write_text("\n".join([json.dumps(place(1)), "not json", json.dumps(place(2))]), encoding="utf-8")
    assert bl.main([str(source), str(target), "--release", "2026-12-16.0", "--min-rows", "2",
                    "--workers", "2"]) == 0
    assert "ok, 2 businesses" in capsys.readouterr().out and bl.coverage(target)["extract_date"] == "2026-12-16.0"
    assert bl.main([str(source), str(target), "--min-rows", "50"]) == 1
    assert "the old file was kept" in capsys.readouterr().err and bl.coverage(target)["places"] == 2


def test_a_damaged_file_falls_back_to_the_map(monkeypatch, tmp_path):
    broken = tmp_path / "b.sqlite"
    broken.write_bytes(b"not a database at all, only some text that is long enough to be read as a header" * 20)
    monkeypatch.setattr(sources, "osm_candidates", lambda *a, **k: sources.Found([sources.Candidate("M", "https://m.example/", "openstreetmap")]))
    assert [c.name for c in sources.listed_candidates(inputs(), geocoder=None, businesses=broken)] == ["M"]
    assert bl.coverage(broken) is None


def test_the_server_script_is_valid_shell_and_uses_the_right_paths():
    root = Path(__file__).resolve().parents[1]
    script = root / "deploy" / "build-businesses.sh"
    body = script.read_text(encoding="utf-8")
    assert "/data/businesses/businesses.sqlite" in body and "flock -n 9" in body and "--memory 900m" in body
    assert "build-businesses.sh" in (root / "deploy" / "solwise-businesses.cron").read_text(encoding="utf-8")
    assert f"{bl.DB_VAR}=" in (root / "deploy" / "env.example").read_text(encoding="utf-8")
    shell = shutil.which("sh")
    if shell:
        assert subprocess.run([shell, "-n", str(script)], capture_output=True).returncode == 0


def test_a_local_search_adds_the_maps_businesses_without_a_website(db, monkeypatch):
    class Geo:
        def candidates_for(self, place):
            return [SimpleNamespace(area=SimpleNamespace(south=36.6, north=36.8, west=-119.9, east=-119.7))]
    asked = []

    def osm(i, **k):
        asked.append(i)
        found = sources.Found([sources.Candidate("No Site Dental", "", "openstreetmap")], problems=["Fresno, CA is outside the area"])
        found.uncovered.append("Fresno, CA")
        return found
    monkeypatch.setattr(sources, "osm_candidates", osm)
    got = sources.listed_candidates(inputs(scope="", where="Fresno, CA"), geocoder=Geo(), businesses=db, radius=25)
    assert got[0].source == "overture" and got[-1].name == "No Site Dental" and asked
    assert not got.problems   # the map stops at the western states; the list does not

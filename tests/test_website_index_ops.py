"""Running the regional website index: configuration, building with the CLI, monthly refresh, and a missing or broken
file (2026-12-19, fictional places only, no network)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from test_website_discovery import FERN, features, place

from gambit.discovery import website_index
from gambit.outreach import website_discovery as wd

ROOT = Path(__file__).resolve().parents[1]


def lines(rows):
    for row in rows:
        yield json.dumps({"type": "Feature", "geometry": {"type": "Point", "coordinates": [-122.65, 45.52]},
                          "properties": {**{k: v for k, v in row.items() if k != "name"}, "names": {"primary": row["name"]}}})


def many(n, url="https://fernhillbakery.test/"):
    rows = [place(url=url)]
    rows += [place(f"Fictional Shop {i}", url=f"https://shop{i}.test/", phone=f"+1503556{i:04d}", id=f"s{i}",
                   street=f"{100 + i} SE Oak St") for i in range(n - 1)]
    return lines(rows)


# ---------------------------------------------------------------- configuration
@pytest.mark.parametrize("environ,expected", [({}, None), ({"GAMBIT_SITES_DB": "  "}, None),
                                              ({"GAMBIT_SITES_DB": "/data/sites/sites.sqlite"}, "/data/sites/sites.sqlite")])
def test_configured_path(environ, expected):
    got = website_index.configured_path(environ)
    assert (str(got).replace("\\", "/") if got else None) == expected


# ---------------------------------------------------------------- building and refreshing
def test_cli_builds_reports_and_keeps_the_old_file(tmp_path, capsys):
    source, target = tmp_path / "places.geojsonseq", tmp_path / "sites.sqlite"
    source.write_text("\n".join(features()), encoding="utf-8")
    assert website_index.main([str(source), str(target), "--release", "2026-12-17.0", "--bbox=-123,45,-122,46",
                               "--min-rows", "1"]) == 0
    assert "ok, 2 places" in capsys.readouterr().out
    meta = website_index.info(target)
    assert meta["release"] == "2026-12-17.0" and meta["bbox"] == "-123,45,-122,46" and "CDLA" in meta["license"]
    assert website_index.main([str(source), str(target), "--min-rows", "1000"]) == 1
    assert "FAILED, the old file was kept" in capsys.readouterr().err
    assert website_index.info(target)["release"] == "2026-12-17.0"
    assert website_index.main([str(tmp_path / "missing.geojsonseq"), str(target)]) == 1


def test_the_overturemaps_cli_output_shape_builds(tmp_path):
    """2026-12-19 end to end run: the CLI writes RFC 8142 GeoJSON sequences with the place id on the feature, beside
    properties (not inside). The first real download built 0 places because only properties.id was read."""
    feature = {"id": "0f-fictional-1", "type": "Feature", "geometry": {"type": "Point", "coordinates": [-122.65, 45.52]},
               "properties": {"confidence": 0.95, "websites": ["https://fernhillbakery.test/"],
                              "phones": ["+15035550142"], "names": {"primary": "Fernhill Bakery", "common": None},
                              "addresses": [{"freeform": "1200 SE Alder St", "locality": "Portland",
                                             "postcode": "97214-1200", "region": "US-OR", "country": "US"}],
                              "categories": {"primary": "bakery"},
                              "sources": [{"dataset": "fictional", "license": "CDLA-Permissive-2.0"}]}}
    source, target = tmp_path / "places.geojsonseq", tmp_path / "sites.sqlite"
    source.write_text("\x1e" + json.dumps(feature) + "\n", encoding="utf-8")
    assert website_index.main([str(source), str(target), "--min-rows", "1"]) == 0
    assert wd.lookup(target, FERN)["url"] == "https://fernhillbakery.test/"


def test_monthly_refresh_swaps_in_new_data_and_lookups_see_it(tmp_path):
    path = tmp_path / "sites.sqlite"
    assert website_index.build(many(10), path, meta={"release": "november"}) == 10
    assert wd.lookup(path, FERN)["url"] == "https://fernhillbakery.test/"
    # the business moved its website; the next month's file replaces the old one with one rename
    assert website_index.build(many(11, url="https://fernhill-bread.test/"), path, meta={"release": "december"}) == 11
    assert website_index.info(path)["release"] == "december"
    assert wd.lookup(path, FERN)["url"] == "https://fernhill-bread.test/"   # each lookup opens the file afresh
    assert not (tmp_path / "sites.sqlite.new").exists()


def test_refresh_refuses_a_suspicious_change_and_keeps_serving(tmp_path):
    path = tmp_path / "sites.sqlite"
    website_index.build(many(20), path, meta={"release": "november"})
    with pytest.raises(website_index.BuildError, match="change"):
        website_index.build(many(10), path, meta={"release": "half missing"})   # a truncated download
    assert website_index.info(path)["release"] == "november" and wd.lookup(path, FERN)["status"] == "likely"
    with pytest.raises(website_index.BuildError):
        website_index.build(["not json"] * 5, path, meta={"release": "empty"})
    assert website_index.info(path)["row_count"] == "20" and not (tmp_path / "sites.sqlite.new").exists()


def test_a_newer_schema_is_refused_until_rebuilt(tmp_path):
    import sqlite3
    path = tmp_path / "sites.sqlite"
    website_index.build(many(3), path, meta={})
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
    conn.close()
    assert wd.lookup(path, FERN)["status"] == "unavailable"
    website_index.build(many(3), path, meta={})
    assert wd.lookup(path, FERN)["status"] == "likely"


# ---------------------------------------------------------------- a missing or broken file
@pytest.mark.parametrize("state", ["missing", "corrupt", "directory"])
def test_search_runs_normally_when_the_index_is_missing_or_broken(tmp_path, state):
    from test_outreach_runs import LIMITS, SENDER
    from gambit.insights.ledger import AiLedger
    from gambit.outreach import runs
    from gambit.outreach.buyers import RunInputs
    from gambit.outreach.config import OutreachConfig
    from gambit.outreach.sources import Candidate
    from gambit.outreach.store import OutreachStore

    path = tmp_path / "sites.sqlite"
    if state == "corrupt":
        path.write_bytes(b"SQLite format 3\x00 truncated")
    elif state == "directory":
        path.mkdir()
    store = OutreachStore(tmp_path / "o.db")
    store.save_sender("alice", **SENDER)
    cand = Candidate("Fernhill Bakery", "", "openstreetmap", phone="(503) 555-0142",
                     address="1200 SE Alder St, Portland, OR 97214")
    deps = runs.RunDeps(config=OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo"}),
                        ledger=AiLedger(tmp_path / "ai.db"), limits=LIMITS, candidates=lambda inputs: [cand],
                        fetcher_factory=lambda url: pytest.fail("no fetch"), writer=None, sites_db=path)
    run = store.create_run("alice", RunInputs("website design", ("Portland",), (), "property_managers", (),
                                              "a short call", 5))
    runs.execute("alice", run, store=store, deps=deps)
    assert store.run("alice", run)["status"] != "running"
    (prospect,) = store.prospects("alice", run)
    assert "website_research" not in prospect["details"] and "possible website" not in prospect["reason"]


def test_find_says_lookup_is_not_set_up_when_the_configured_file_is_gone(tmp_path, monkeypatch):
    from test_outreach_web import OutEnv, text
    from test_website_discovery_web import lead
    from gambit.outreach.sources import FixtureFetcher
    env = OutEnv(tmp_path, {"GAMBIT_SITES_DB": str(tmp_path / "removed.sqlite")})
    alice = env.signed_in("alice@test.co")
    csrf, rid, store, owner, pid = lead(env, alice)
    monkeypatch.setattr(FixtureFetcher, "fetch_page", lambda self, url: pytest.fail("no fetch"))
    html = text(alice.post(f"/work/outreach/prospects/{pid}/website/find", data={"csrf": csrf}, follow_redirects=True))
    assert "Website lookup is not set up" in html and "enter the website yourself" in html
    assert "website_research" not in store.prospect(owner, pid)["details"]


# ---------------------------------------------------------------- the server files
def test_deploy_files_describe_the_same_setup():
    script = (ROOT / "deploy" / "build-sites.sh").read_text(encoding="utf-8")
    cron = (ROOT / "deploy" / "solwise-sites.cron").read_text(encoding="utf-8")
    env = (ROOT / "deploy" / "env.example").read_text(encoding="utf-8")
    assert "python -m gambit.discovery.website_index" in script and "/data/sites/sites.sqlite" in script
    assert "MemoryMax=900M" in script and "rm -rf \"$work\"" in script and "GAMBIT_SITES_DB" in script
    # an area starting with a minus sign must be passed as --bbox=..., or the CLI reads it as another option
    assert '--bbox="$bbox"' in script and '--bbox "$bbox"' not in script
    assert "overturemaps==" in script   # review (2026-12-19): the CLI version is pinned
    # one build at a time, locked before the cleanup trap; the download is time-bounded
    assert script.index("flock -n 9") < script.index("trap 'rm -rf")
    assert 'timeout --kill-after=60 "$download_timeout"' in script
    assert '/overturemaps" download' in script and "--type=place" in script and "-f geojsonseq" in script
    assert "/opt/solwise/deploy/build-sites.sh" in cron and cron.strip().splitlines()[-1].split()[:5] == ["30", "11", "2", "*", "*"]
    assert "\nGAMBIT_SITES_DB=\n" in env
    doc = (ROOT / "docs" / "website-index.md").read_text(encoding="utf-8")
    assert "GAMBIT_SITES_DB" in doc and "build-sites.sh" in doc


@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell here")
def test_build_script_parses():
    assert subprocess.run(["sh", "-n", str(ROOT / "deploy" / "build-sites.sh")], capture_output=True).returncode == 0


def test_a_second_build_of_the_same_file_is_refused_and_the_first_kept(tmp_path):
    """Review (2026-12-19): two simultaneous builds deleted each other's .new file."""
    path = tmp_path / "sites.sqlite"
    assert website_index.build(many(10), path, meta={"release": "november"}) == 10
    with website_index._one_build(path):   # a build is running
        with pytest.raises(website_index.BuildError, match="another build"):
            website_index.build(many(11), path, meta={"release": "december"})
        source = tmp_path / "places.geojsonseq"
        source.write_text("\n".join(many(11)), encoding="utf-8")
        assert website_index.main([str(source), str(path), "--min-rows", "1"]) == 1
    assert website_index.info(path)["release"] == "november"
    assert website_index.build(many(11), path, meta={"release": "december"}) == 11   # free again afterwards

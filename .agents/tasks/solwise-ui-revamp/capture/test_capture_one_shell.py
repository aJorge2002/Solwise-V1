"""One shell (2026-11-27): render the agency and owner pages and the home page with fakes and save the HTML (read only).

Runs only under pytest, with the repo's conftest guards. SHELL_REPO picks the checkout, SHELL_OUT the folder name:
    $env:SHELL_REPO="C:\\Users\\ajorg\\Solwise V4"; $env:SHELL_OUT="html-shell-before"; python -m pytest <this file> -q -p no:cacheprovider
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("SHELL_REPO", r"C:\Users\ajorg\Solwise V4\.worktrees\one-shell"))
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

import gambit  # noqa: E402

assert REPO in Path(gambit.__file__).resolve().parents, f"gambit is not the checkout's: {gambit.__file__}"

from conftest import (isolate_private_databases, isolate_private_databases_for_shared_fixtures,  # noqa: E402,F401
                      real_data_folder_unchanged)
from test_agency_web import AgencyEnv  # noqa: E402

OUT = HERE / os.environ.get("SHELL_OUT", "html-shell-after")
STATIC = (REPO / "src" / "gambit" / "web" / "static").as_uri() + "/"


def save(results: dict, name: str, client, url: str) -> None:
    response = client.get(url)
    html = response.get_data(as_text=True)
    assert response.status_code == 200, (name, url, response.status_code)
    html = html.replace('href="/static/', f'href="{STATIC}').replace('src="/static/', f'src="{STATIC}')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    results[name] = url


def test_capture_one_shell(tmp_path):
    env = AgencyEnv(tmp_path)
    env.svc.create_agency("Bright Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    env.owner_actor(owner, "owner@agency.com")
    solo = env.signed_in("solo@example.com")
    results: dict = {}
    save(results, "agency-today", owner, "/agency")
    save(results, "leads", owner, "/work/outreach")
    save(results, "your-results", owner, "/workspace")
    save(results, "reports", owner, "/financials")
    save(results, "explore", owner, "/dashboard")
    save(results, "assistant", owner, "/work/chat")
    save(results, "plans", owner, "/work/plans")
    save(results, "solo-results", solo, "/workspace")
    save(results, "home", env.app.test_client(), "/")
    print(f"Captured {len(results)} pages: {sorted(results)}")


def test_capture_client_report(tmp_path):
    import re
    from test_outreach_web import OutEnv
    from gambit.leadreport.store import ReportStore
    env = OutEnv(tmp_path)
    results: dict = {}
    anon = env.app.test_client()
    save(results, "home", anon, "/")
    save(results, "report-form", anon, "/report/new")
    csrf = re.search(r'name="csrf" value="([^"]+)"', anon.get("/").get_data(as_text=True)).group(1)
    anon.post("/report", data={"csrf": csrf, "offer": "everything", "place": "Fresno", "kind": "property_managers"})
    save(results, "report-locked", anon, "/report")
    with anon.session_transaction() as sess:
        csrf = sess["csrf"]
    anon.post("/signup", data={"csrf": csrf, "email": "new@agency.example", "password": "longenough"})
    env.holder["client"].confirm("new@agency.example")
    anon.post("/login", data={"csrf": csrf, "email": "new@agency.example", "password": "longenough"})
    save(results, "report-unlocked", anon, "/report")
    waiting = env.app.test_client()
    token = ReportStore().create({"offer": "websites", "place": "Fresno, CA", "kind": "trades"})
    waiting.set_cookie("solwise_report", token)
    save(results, "report-progress", waiting, "/report")
    print(sorted(results))


def test_live_client_report_smoke(tmp_path):
    """Live, by hand only (LIVE_REPORT=1): the real map and real websites, everything written under tmp_path."""
    import json
    import pytest
    if os.environ.get("LIVE_REPORT") != "1":
        pytest.skip("live check runs only with LIVE_REPORT=1")
    from gambit.discovery import geocoding
    from gambit.leadreport import engine, form
    from gambit.outreach import sources
    geo = geocoding.Geocoder(enabled=True, cache_dir=tmp_path / "geo")
    inputs = form.ReportInputs(os.environ.get("LIVE_OFFER", "answering"), os.environ.get("LIVE_PLACE", "Fresno, CA"),
                               os.environ.get("LIVE_KIND", "trades"))
    import time
    t0 = time.monotonic()
    market = engine.build_market(inputs, candidates=lambda ri: sources.osm_candidates(ri, geocoder=geo, endpoints=(__import__('gambit.discovery.overpass', fromlist=['x']).MIRROR_ENDPOINT, __import__('gambit.discovery.overpass', fromlist=['x']).ENDPOINT)),
                                 fetcher_factory=sources.live_fetcher(), progress=print)
    report = engine.report_for(inputs, market)
    print("seconds", round(time.monotonic() - t0, 1), "found", report["found"], "checked", report["checked"],
          "with gaps", report["with_gaps"], "problems", report["problems"])
    print(json.dumps(report["tallies"], indent=1))
    for lead in report["leads"][:6]:
        print(lead["name"], "|", lead["website"], "|", [g["key"] for g in lead["gaps"]])


def test_live_site_reads_on_real_businesses(tmp_path):
    """Live, by hand only (LIVE_JSON=<overpass json>): the engine's site reads on real businesses' websites."""
    import json
    import pytest
    path = os.environ.get("LIVE_JSON")
    if not path:
        pytest.skip("live check runs only with LIVE_JSON")
    from gambit.leadreport import engine, form
    from gambit.outreach import sources
    rows = json.load(open(path, encoding="utf-8"))["elements"]
    cands = [sources.Candidate(e["tags"]["name"], e["tags"]["website"], "openstreetmap") for e in rows]
    inputs = form.ReportInputs("answering", "Fresno, CA", "trades")
    market = engine.build_market(inputs, candidates=lambda ri: cands, fetcher_factory=sources.live_fetcher(), progress=print)
    report = engine.report_for(inputs, market)
    print("checked", report["checked"], "with gaps", report["with_gaps"], report["tallies"])
    for b in market["businesses"]:
        print(b["name"], "|", b["website"], "|", [n["key"] for n in b["needs"]])

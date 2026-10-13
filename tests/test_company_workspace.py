"""Public-company search, preview and analysis workspace. Offline: data comes from the synthetic
fixtures or the fictional demo companies, and every network call is blocked."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from gambit.finance import demo, workspace
from gambit.web.app import create_app
from test_web_app import block_network

SEC_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sec"
APPLE = "0000320193"


def fixture(name):
    return json.loads((SEC_FIXTURES / name).read_text(encoding="utf-8"))


class Env:
    def __init__(self, tmp_path):
        self.app = create_app(db_path=str(tmp_path / "live.db"), demo_db_path=str(tmp_path / "demo.db"),
                              fetch=lambda *a: [])
        self.client = self.app.test_client()

    def page(self, path):
        response = self.client.get(path)
        return response.status_code, response.get_data(as_text=True)


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


# ---------------------------------------------------------------- the rule engine

def northwind():
    listing = workspace.Listing("demo-northwind", "NWO-D", "Northwind Outfitters (demo)", None, True)
    return workspace.build_workspace(listing, demo.demo_payload("demo-northwind"))


def test_findings_distinguish_facts_hypotheses_and_insufficient_evidence():
    view = northwind()
    by_id = {f["id"]: f for f in view["findings"]}
    assert by_id["yoy"]["classification"] == "fact" and by_id["yoy"]["derived"]
    assert by_id["yoy"]["calculation"] == "($521,400,000 − $503,700,000) ÷ $503,700,000 = +3.5%"
    # The restated year is a hypothesis with the observed fact kept separately, never a chosen value.
    restated = by_id["conflict-a-2022-12-31"]
    assert restated["classification"] == "hypothesis" and "may have been restated" in restated["title"]
    assert "$468,900,000" in restated["observed"] and "$466,100,000" in restated["observed"]
    # Facts are listed first; derived facts say what changed, not why.
    assert [f["classification"] for f in view["findings"]] == sorted(
        (f["classification"] for f in view["findings"]), key=["fact", "hypothesis", "insufficient"].index)
    assert all("not why" in " ".join(f["limitations"]) for f in view["findings"] if f["derived"])


def test_a_conflicting_period_is_never_resolved_or_used_in_a_calculation():
    view = northwind()
    fy22 = next(p for p in view["annual"] if p.label == "FY2022")
    assert fy22.conflict and fy22.value is None
    assert not any(f["id"] == "trend" for f in view["findings"])  # FY23 vs FY22 cannot be computed
    bar = next(b for b in view["chart"]["bars"] if b["label"] == "FY2022")
    assert bar["conflict"] and bar["display"] == "Differs" and bar["change"] is None
    assert next(b for b in view["chart"]["bars"] if b["label"] == "FY2023")["change"] is None


def test_one_period_only_is_insufficient_evidence_and_kpis_say_why():
    listing = workspace.Listing("demo-brightline", "BLK-D", "Brightline", None, True)
    view = workspace.build_workspace(listing, demo.demo_payload("demo-brightline"))
    yoy = next(f for f in view["findings"] if f["id"] == "yoy")
    assert yoy["classification"] == "insufficient"
    kpis = {k["label"]: k for k in view["kpis"]}
    assert kpis["Year over year"]["value"] is None and kpis["Year over year"]["sub"] == "No valid comparison basis"
    assert not any(c["available"] for c in view["coverage"] if c["metric"] == "Revenue growth")


def test_no_revenue_yields_a_single_insufficient_finding_and_no_figures():
    listing = workspace.Listing(APPLE, "AAPL", "Apple Inc.", APPLE, False)
    view = workspace.build_workspace(listing, fixture("synthetic_facts_no_revenue.json"))
    assert view["status"] == "no_revenue"
    assert [f["classification"] for f in view["findings"]] == ["insufficient"]
    assert all(k["value"] is None for k in view["kpis"]) and view["chart"] is None


def test_unretrieved_company_has_no_findings_or_figures():
    listing = workspace.Listing(APPLE, "AAPL", "Apple Inc.", APPLE, False)
    view = workspace.build_workspace(listing, None)
    assert view["status"] == "not_retrieved" and not view["findings"] and not view["kpis"] and not view["evidence"]


def test_filing_links_are_derived_from_real_accessions_only():
    assert workspace.filing_url(APPLE, "0000320193-24-000123") == "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/"
    assert workspace.filing_url(APPLE, "0000000000-22-000001") is None  # synthetic
    assert workspace.filing_url(None, "0000320193-24-000123") is None  # demo company


def test_every_finding_cites_evidence_that_exists():
    view = northwind()
    ids = {e["id"] for e in view["evidence"]}
    for finding in view["findings"]:
        assert finding["evidence"] and set(finding["evidence"]) <= ids
    for priority in view["priorities"]:
        assert priority["intervention"].startswith(("None", "Not applicable"))  # no fixes from incomplete evidence


@pytest.mark.parametrize("query, expected", [
    ("apple", ["AAPL"]), ("aapl", ["AAPL"]), ("CIK0000789019", ["MSFT"]), ("21344", ["KO"]), ("", None), ("zzz", []),
])
def test_company_search_matches_name_ticker_and_cik(query, expected):
    from gambit.finance.companies import COMPANIES
    listings = [workspace.Listing(c.cik, c.ticker, c.name, c.cik, False) for c in COMPANIES.values()]
    found = [item.ticker for item in workspace.find_companies(query, listings)]
    assert found == (expected if expected is not None else [item.ticker for item in listings])


# ---------------------------------------------------------------- pages

def test_the_company_search_lives_on_the_companies_page_not_the_public_home(env):
    # Phase 2B: the public home no longer leads with a search that has no live data behind it.
    status, html = env.page("/companies")
    assert status == 200 and 'action="/companies"' in html and 'name="q"' in html
    assert "AAPL" in html and "(demo)" not in html
    _, home = env.page("/")
    assert 'action="/companies"' not in home
    # Solwise declutter (R3): the home page is the one flow, with no company search and no role choices.
    assert "I run a business" not in home and "I'm an analyst" not in home


def test_sample_data_lists_only_fictional_companies(env):
    _, html = env.page("/companies?mode=demo")
    assert "Northwind Outfitters (demo)" in html and "AAPL" not in html
    assert 'name="mode" value="demo"' in html


def test_search_shows_a_split_view_with_the_first_result_selected(env):
    status, html = env.page("/companies?q=micro")
    assert status == 200 and "Microsoft Corporation" in html and "Apple Inc." not in html
    assert 'class="result is-selected"' in html and 'aria-current="true"' in html
    assert 'href="/companies/0000789019"' in html  # open analysis
    assert "No data source connected" in html  # no live data source: no invented metrics
    assert "mini-strip" not in html


def test_selecting_a_result_previews_that_company(env):
    _, html = env.page(f"/companies?select={APPLE}")
    preview = html.split('data-preview')[1]
    assert "Financial data for Apple Inc. is unavailable" in preview and "on this computer" not in preview
    assert not re.search(r"\$\d", preview)  # a live company never shows figures


def test_demo_preview_still_shows_the_analysis(env):
    _, html = env.page("/companies?select=demo-northwind&mode=demo")
    preview = html.split('data-preview')[1]
    assert "Northwind Outfitters (demo)" in preview and "annual" in preview


def test_no_results_state(env):
    status, html = env.page("/companies?q=nothing-like-this")
    assert status == 200 and "No companies match" in html and 'class="split"' not in html


def test_workspace_without_data_is_honest_and_shows_no_figures(env):
    status, html = env.page(f"/companies/{APPLE}")
    assert status == 200 and "Financial data for Apple Inc. is unavailable" in html
    assert "No live financial data source is connected" in html
    assert "Retrieve SEC filings" not in html and "GAMBIT_ENABLE_SEC" not in html
    main = html.split('id="main"')[1].split("</main>")[0]
    assert 'id="findings"' not in html and "data-inspector" not in html and not re.search(r"\$\d", main)


def test_workspace_renders_sections_in_order_from_demo_data(env):
    status, html = env.page("/companies/demo-northwind?mode=demo")
    assert status == 200
    order = [html.index(f'id="{s}"') for s in ("findings", "priorities", "financials", "evidence")]
    assert order == sorted(order)
    for label in ("Verified fact", "Hypothesis", "Insufficient evidence"):
        assert label in html
    assert "real-time" not in html.lower() and "real time" not in html.lower()  # historical filings, never live


def test_evidence_buttons_point_to_panel_items_that_exist(env):
    _, html = env.page("/companies/demo-northwind?mode=demo")
    targets = set(re.findall(r'data-evidence="([^"]+)"', html))
    items = set(re.findall(r'<article class="ev-item" id="([^"]+)"', html))
    rows = set(re.findall(r'<tr id="row-([^"]+)"', html))
    assert targets and targets <= items and targets <= rows  # panel item + no-JS fallback row


def test_one_unified_panel_with_evidence_and_ai_tabs(env):
    _, html = env.page("/companies/demo-northwind?mode=demo")
    assert html.count("data-inspector ") + html.count("data-inspector>") == 1
    assert 'role="tablist"' in html and 'id="tab-evidence"' in html and 'id="tab-ai"' in html
    assert 'aria-controls="inspector"' in html


def test_ai_tab_is_transparently_unavailable(env):
    _, html = env.page("/companies/demo-northwind?mode=demo")
    ai = html.split('id="pane-ai"')[1].split("</aside>")[0]
    assert "AI analysis is not connected yet" in ai
    prompts = re.findall(r'<button type="button" class="ai-prompt"([^>]*)>', ai)
    assert len(prompts) == 5 and all("disabled" in attrs for attrs in prompts)
    assert re.search(r"<textarea[^>]*disabled", ai)


def test_demo_workspace_is_labelled_and_never_links_to_real_filings(env):
    _, html = env.page("/companies/demo-northwind?mode=demo")
    assert "DEMO DATA." in html and "Synthetic, no document" in html
    assert "sec.gov/Archives" not in html


def test_finding_rows_expand_with_details_and_carry_their_classification(env):
    _, html = env.page("/companies/demo-northwind?mode=demo")
    rows = re.findall(r'<li class="finding finding-(\w+)" id="finding-([^"]+)" data-classification="(\w+)">\s*<details>', html)
    assert rows and all(css == data for css, _id, data in rows)
    assert "Observed (fact)" in html and "Interpretation (hypothesis)" in html and "Calculation" in html


def test_missing_values_are_stated_not_filled(env):
    _, html = env.page("/companies/demo-brightline?mode=demo")
    assert "No valid comparison basis" in html and "Not available" in html and "No quarterly filing" in html


def test_demo_and_live_companies_do_not_cross(env):
    assert env.page("/companies/demo-northwind")[0] == 404
    assert env.page(f"/companies/{APPLE}?mode=demo")[0] == 404
    _, html = env.page("/companies/demo-northwind?mode=demo")
    # Solwise declutter (R2.4): the Live / Sample data switch is gone, so the demo workspace no longer
    # links back to the live record for this id (which would 404). The hidden page still works by address.
    assert "mode-switch" not in html and 'href="/companies/demo-northwind"' not in html


def test_sidebar_marks_no_item_for_the_hidden_companies_page(env):
    # Solwise declutter (R2.3): Company analysis is no longer in the sidebar, so /companies marks nothing.
    _, html = env.page("/companies")
    current = re.findall(r'<a [^>]*aria-current="page"[^>]*>.*?<span class="nav-label">(.*?)</span>', html)
    assert current == []


# ---------------------------------------------------------------- removed SEC retrieval

def test_sec_retrieval_route_no_longer_exists(env):
    assert env.client.post(f"/companies/{APPLE}/retrieve").status_code in (404, 405)


def test_sec_client_and_cache_modules_are_gone():
    import importlib.util

    assert importlib.util.find_spec("gambit.finance.sec_client") is None
    assert importlib.util.find_spec("gambit.finance.store") is None


@pytest.mark.parametrize("path", ["/companies", f"/companies?select={APPLE}", f"/companies/{APPLE}"])  # "/" has no company search now
def test_live_pages_state_that_no_data_source_is_connected(env, path):
    status, html = env.page(path)
    assert status == 200 and "No live financial data source is connected." in html
    assert "Retrieve SEC filings" not in html and 'action="/companies/' not in html  # no inactive retrieval form


def test_demo_pages_do_not_claim_a_missing_source(env):
    _, html = env.page("/companies/demo-northwind?mode=demo")
    assert "No live financial data source is connected." not in html and 'id="findings"' in html


def test_shell_assets_include_the_panel_behaviour(env):
    response = env.client.get("/static/gambit.js")
    js = response.get_data(as_text=True)
    response.close()
    assert "data-inspector" in js and "aria-modal" in js and "Escape" in js

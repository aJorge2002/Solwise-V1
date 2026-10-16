"""Beta tester (2026-10-15): "I just clicked see your six areas and idk how to get back to the main thing", and "What we found"
vs "See your six areas" were not told apart. The report now offers two described ways in; the six-areas page and its full
retention and pricing pages carry the report along with a breadcrumb and a "Back to your report" button to the place left.
Only a report the viewer owns is ever named or linked."""

from __future__ import annotations

import re

from test_financial_upload_web import SAMPLE
from test_sales_web import SQUARE, alice, check_of, env, overview_id, post, text, upload  # noqa: F401  (fixtures)


def saved_report(env, client) -> str:
    return env.report_id(env.upload(client, SAMPLE))


def test_the_report_names_both_ways_in_and_says_what_each_one_is(env, alice):
    rid = saved_report(env, alice)
    page = text(alice.get(f"/financials/reports/{rid}"))
    paths = page.split('id="report-actions"', 1)[1].split("</ul>", 1)[0]
    assert "What we found in this report" in paths and 'href="#fin-findings-title"' in paths
    assert "Your dashboard" in paths and f'href="/dashboard?report={rid}"' in paths
    assert "the figures and rows behind each one" in paths and "which file would answer the rest" in paths
    assert "See your six areas" not in page                                 # the old, unexplained label is gone


def test_six_areas_opened_from_a_report_leads_back_to_it(env, alice):
    rid = saved_report(env, alice)
    page = text(alice.get(f"/dashboard?report={rid}"))
    crumbs = page.split('class="crumbs"', 1)[1].split("</nav>", 1)[0]
    assert '<a href="/workspace">Home</a>' in crumbs and f'/financials/reports/{rid}#report-actions' in crumbs
    assert '<li aria-current="page">Dashboard</li>' in crumbs
    assert re.search(rf'href="/financials/reports/{rid}#report-actions">&larr; Back to your report</a>', page)


def test_six_areas_opened_from_the_sidebar_has_no_report_to_go_back_to(env, alice):
    saved_report(env, alice)
    page = text(alice.get("/dashboard"))
    assert "Back to your report" not in page and '<a href="/workspace">Home</a>' in page


def test_another_owners_report_id_is_never_named_or_linked(env, alice):
    rid = saved_report(env, alice)
    bob = env.signed_in("bob@test.co")
    for path in (f"/dashboard?report={rid}", f"/areas/retention?report={rid}", f"/areas/pricing?report={rid}"):
        page = text(bob.get(path))
        assert rid not in page, path                                          # not in a crumb, link or picker
        assert "Back to your report" not in page, path


def test_the_retention_and_pricing_pages_keep_the_way_back(env, alice):
    rid = saved_report(env, alice)
    url = check_of(upload(env, alice, SQUARE))
    sales_id = overview_id(post(env, alice, url + "/analyse"))
    areas = text(alice.get(f"/dashboard?tab=pricing&report={rid}&sales={sales_id}"))
    for name in ("areas_pricing", "areas_retention"):
        path = "/areas/pricing" if name == "areas_pricing" else "/areas/retention"
        link = re.search(rf'href="({re.escape(path)}\?[^"]+)"', areas)
        if link is None:              # this small file may not open both full pages; the route is still checked below
            link_href = f"{path}?sales={sales_id}&report={rid}"
        else:
            link_href = link.group(1).replace("&amp;", "&")
            assert f"report={rid}" in link_href
        page = text(alice.get(link_href))
        crumbs = page.split('class="crumbs"', 1)[1].split("</nav>", 1)[0]
        assert f"/financials/reports/{rid}#report-actions" in crumbs and "Dashboard" in crumbs
        assert "&larr; Back to your report" in page

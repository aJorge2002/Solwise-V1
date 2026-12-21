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
    paths = page.split('id="report-actions"', 1)[1].split("</p>", 1)[0]
    assert "Explore this report" in paths and f'href="/dashboard?report={rid}"' in paths     # 2026-10-18: one labelled way in
    assert "Ask about this report" in paths and 'id="fin-findings-title"' in page
    assert "See your six areas" not in page                                 # the old, unexplained label is gone


def trail(page: str) -> str:
    """2026-12-20: signed in, the frame's one breadcrumb (Home first) replaces the page's own crumbs."""
    assert page.count('aria-label="Breadcrumb"') == 1 and 'class="crumbs"' not in page
    return page.split('aria-label="Breadcrumb">', 1)[1].split("</nav>", 1)[0]


HOME = '<a href="/workspace" aria-label="Back to Home"><span>Home</span></a>'


def test_six_areas_opened_from_a_report_leads_back_to_it(env, alice):
    rid = saved_report(env, alice)
    page = text(alice.get(f"/dashboard?report={rid}"))
    crumbs = trail(page)
    assert HOME in crumbs and re.search(r'<li class="ui-trail-here" aria-current="page">\s*Explore', crumbs)
    # the way back to the report the page was opened from stays, and is the only link to it
    assert re.search(rf'href="/financials/reports/{rid}#report-actions">&larr; Back to your report</a>', page)


def test_six_areas_opened_from_the_sidebar_has_no_report_to_go_back_to(env, alice):
    saved_report(env, alice)
    page = text(alice.get("/dashboard"))
    assert "Back to your report" not in page and HOME in trail(page)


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
        crumbs = trail(page)
        # the trail's Explore keeps the chosen sales file and report; the report itself stays one button away
        explore = re.search(r'<a href="(/dashboard\?[^"]+)" aria-label="Back to Explore">', crumbs)
        assert explore and f"report={rid}" in explore.group(1) and f"sales={sales_id}" in explore.group(1)
        assert alice.get(explore.group(1).replace("&amp;", "&")).status_code == 200
        assert f'href="/financials/reports/{rid}#report-actions">&larr; Back to your report</a>' in page

"""Breadcrumbs on signed-in pages (2026-12-20): parents by endpoint (ui_nav.trail), links only from the member's own
menu (ui_trail.build), and a frame that never breaks when the trail cannot be built."""

from __future__ import annotations

import re

import pytest
from test_ui_frame import get, menv, world  # noqa: F401 - the agency world fixtures

from gambit.web import ui_nav, ui_trail

LINKS = {"agency_client": ("Valley Plumbing", "/agency/c/7"), "agency_contacts": ("Customers", "/agency/c/7/contacts"),
         "agency_client_more": ("More", "/agency/c/7/more"), "agency_automations": ("Automations", "/agency/c/7/automations")}


def trail_of(html: str) -> str:
    return html.split('aria-label="Breadcrumb">', 1)[1].split("</nav>", 1)[0]


def parents(html: str) -> list[tuple[str, str]]:
    return re.findall(r'<a href="([^"]+)"[^>]*><span>([^<]+)</span></a>', trail_of(html))


# ---------------------------------------------------------------- ui_nav.trail, pure


def test_a_detail_page_walks_up_to_home():
    assert ui_nav.trail("agency_contact", "/agency/c/7/contacts/3", LINKS, "/agency") == [
        ("Home", "/agency"), ("Valley Plumbing", "/agency/c/7"), ("Customers", "/agency/c/7/contacts")]
    assert ui_nav.trail("agency_automation", "/agency/c/7/automations/2", LINKS, "/agency") == [
        ("Home", "/agency"), ("Valley Plumbing", "/agency/c/7"), ("More", "/agency/c/7/more"),
        ("Automations", "/agency/c/7/automations")]


@pytest.mark.parametrize("endpoint", sorted(ui_nav.TRAIL_ROOTS | {"client_app_inbox", "client_app_jobs"}))
def test_root_pages_and_app_tabs_have_no_trail(endpoint):
    assert ui_nav.trail(endpoint, "/", LINKS, "/agency") == []


def test_a_parent_the_menu_does_not_link_is_skipped_never_guessed():
    locked = {k: v for k, v in LINKS.items() if k != "agency_automations"}   # no access, or a locked plan
    assert ui_nav.trail("agency_automation", "/x", locked, "/agency") == [
        ("Home", "/agency"), ("Valley Plumbing", "/agency/c/7"), ("More", "/agency/c/7/more")]
    assert ui_nav.trail("agency_contact", "/x", {}, "/agency") == [("Home", "/agency")]
    assert ui_nav.trail("agency_contact", "/x", {"agency_contacts": ("", "/c")}, "/agency") == [("Home", "/agency")]


def test_unknown_or_missing_endpoints_are_safe():
    assert ui_nav.trail("", "/x", LINKS, "/agency") == []
    assert ui_nav.trail("agency_contact", "/x", LINKS, None) == []
    assert ui_nav.trail("not_a_real_endpoint", "/x", LINKS, "/agency") == [("Home", "/agency")]
    assert ui_nav.trail_parent("not_a_real_endpoint") == ""


def test_cycles_stop(monkeypatch):
    monkeypatch.setitem(ui_nav.TRAIL_PARENT, "agency_contacts", "agency_contact")   # contact <-> contacts
    assert ui_nav.trail("agency_contact", "/x", LINKS, "/agency") == [("Home", "/agency"), ("Customers", "/agency/c/7/contacts")]


def test_the_current_page_is_never_its_own_parent():
    links = {**LINKS, "agency_contacts": ("Customers", "/agency/c/7/contacts#list")}
    assert ui_nav.trail("agency_contact", "/agency/c/7/contacts", links, "/agency")[-1] == ("Valley Plumbing", "/agency/c/7")


def test_prefixes_and_known_parents():
    assert ui_nav.trail_parent("work_outreach_profile_edit") == "work_outreach_profile"
    assert ui_nav.trail_parent("work_outreach_resume") == "work_outreach_profile"   # 2026-12-22: a tab of it
    assert ui_nav.trail_parent("work_outreach_proposal_request") == "work_outreach_proposal_match"   # 2026-12-22
    assert ui_nav.trail_parent("financial_report") == "financials"
    assert ui_nav.trail_parent("financials") == ""
    assert ui_nav.trail_parent("financial_check") == "" and ui_nav.trail_parent("financial_batch") == ""   # back to Home
    assert ui_nav.trail_parent("areas_pricing") == "dashboard"
    assert ui_nav.trail_parent("work_idea") == "work_ideas" and ui_nav.trail_parent("work_ideas") == "work_plans"
    assert ui_nav.trail_parent("client_app_conversation") == "client_app_inbox"


def test_every_endpoint_the_trail_names_is_a_real_route(menv):  # noqa: F811
    routes = set(menv.app.view_functions)
    named = set(ui_nav.TRAIL_PARENT) | {p for p in ui_nav.TRAIL_PARENT.values() if p} | set(ui_nav.TRAIL_ROOTS)
    named |= {parent for _, parent in ui_nav._TRAIL_PREFIX}
    assert named - routes - {"billing_home", "billing_return"} == set()   # those two exist only with the paywall on
    for endpoint in routes:   # every chain ends, and never at itself
        seen, parent = {endpoint}, ui_nav.trail_parent(endpoint)
        while parent and parent not in ui_nav.TRAIL_ROOTS:
            assert parent not in seen, (endpoint, parent)
            seen.add(parent)
            parent = ui_nav.trail_parent(parent)


# ---------------------------------------------------------------- ui_trail.build


def test_build_never_raises(menv, monkeypatch, caplog):  # noqa: F811
    def boom(*_a, **_k):
        raise RuntimeError("broken")

    monkeypatch.setattr(ui_nav, "trail", boom)
    with menv.app.test_request_context("/agency/c/1/contacts/1"):
        assert ui_trail.build([{"items": [{"endpoint": "agency"}]}], "/agency") == []
        assert ui_trail.build("not groups", 5, {"x": 1}) == []
    assert "Breadcrumb trail failed" in caplog.text


def test_build_reads_endpoints_not_labels(menv):  # noqa: F811
    groups = [{"word": "Valley Plumbing", "items": [{"endpoint": "agency_client", "word": "Home", "href": "/agency/c/1"},
                                                     {"endpoint": "agency_contacts", "word": "Clients list", "href": "/agency/c/1/contacts"}]},
              {"word": "More", "items": [{"word": "Tasks", "href": "/work/plans?tab=tasks"},   # no endpoint: never a parent
                                         {"endpoint": "", "word": "Locked", "href": "/billing"}]}]
    with menv.app.test_request_context("/agency/c/1/contacts/5"):   # the URL matches agency_contact
        assert ui_trail.build(groups, "/agency") == [("Home", "/agency"), ("Valley Plumbing", "/agency/c/1"),
                                                      ("Clients list", "/agency/c/1/contacts")]
        assert ui_trail.build(groups, "/agency", hrefs={"agency_contacts": "/agency/c/1/contacts?tag=2"})[-1] == (
            "Clients list", "/agency/c/1/contacts?tag=2")
        assert ui_trail.build(groups, "/agency", hrefs={"agency_billing": "/elsewhere"})[-1][1] == "/agency/c/1/contacts"


# ---------------------------------------------------------------- rendered pages


def test_a_broken_trail_never_breaks_the_page(menv, world, monkeypatch):  # noqa: F811
    owner, agency, actor, c, _ = world
    k = menv.svc.create_contact(actor, agency, c, first_name="Sky")

    def boom(*_a, **_k):
        raise RuntimeError("broken")

    monkeypatch.setattr(ui_nav, "trail", boom)
    for path in (f"/agency/c/{c}/contacts/{k}", "/work/outreach/resume", "/work/calendar"):
        response = owner.get(path)
        assert response.status_code == 200
        assert 'aria-label="Breadcrumb"' not in response.get_data(as_text=True)


@pytest.mark.parametrize("path, expected", [
    ("/agency/c/{c}", [("/agency", "Home")]),
    ("/agency/c/{c}/contacts/{k}", [("/agency", "Home"), ("/agency/c/{c}", "Valley Plumbing"), ("/agency/c/{c}/contacts", "Customers")]),
    ("/agency/c/{c}/settings", [("/agency", "Home"), ("/agency/c/{c}", "Valley Plumbing"), ("/agency/c/{c}/more", "More")]),
    ("/agency/templates", [("/agency", "Home"), ("/agency/more", "More")]),
    ("/work/outreach/resume", [("/agency", "Home"), ("/work/outreach", "Leads"), ("/work/outreach/profile", "Business profile")]),
    ("/work/outreach/proposal-request", [("/agency", "Home"), ("/work/outreach", "Leads"), ("/work/outreach/proposal-match", "Proposals")]),
    ("/work/outreach/profile", [("/agency", "Home"), ("/work/outreach", "Leads")]),
    ("/work/outreach/profile/edit", [("/agency", "Home"), ("/work/outreach", "Leads"), ("/work/outreach/profile", "Business profile")]),
    ("/work/calendar", [("/agency", "Home")]),
    ("/work/connections", [("/agency", "Home"), ("/work/calendar", "Calendar")]),
    ("/help", [("/agency", "Home")]),   # 2026-12-21: Help keeps the agency menu, as every signed in page does
])
def test_parents_per_page(menv, world, path, expected):  # noqa: F811
    owner, agency, actor, c, _ = world
    k = menv.svc.create_contact(actor, agency, c, first_name="Sky")
    html = get(owner, path.format(c=c, k=k))
    assert html.count('aria-label="Breadcrumb"') == 1
    assert parents(html) == [(href.format(c=c), word) for href, word in expected]
    here = re.search(r'<li class="ui-trail-here" aria-current="page">([^<]+)</li>', trail_of(html))
    assert here and here.group(1).strip()
    assert f'aria-label="Back to {expected[-1][1]}"' in trail_of(html)
    for href, _ in parents(html):
        assert owner.get(href).status_code == 200


def test_root_pages_have_no_trail(menv, world):  # noqa: F811
    owner = world[0]
    for path in ("/agency", "/workspace"):
        assert 'aria-label="Breadcrumb"' not in get(owner, path)


def test_staff_never_get_a_link_they_cannot_open(menv, world):  # noqa: F811
    owner, agency, actor, c, _ = world
    k = menv.svc.create_contact(actor, agency, c, first_name="Sky")
    menv.svc.add_member(agency, "sam@agency.com", "staff")
    staff = menv.signed_in("sam@agency.com")
    staff.get("/agency")
    for path in (f"/agency/c/{c}", f"/agency/c/{c}/contacts/{k}", "/work/outreach/resume", "/agency/templates"):
        response = staff.get(path)
        if response.status_code != 200:
            continue
        for href, _ in parents(response.get_data(as_text=True)):
            assert staff.get(href).status_code == 200, (path, href)


def test_a_workspace_member_gets_reports_above_a_report_and_no_second_trail(tmp_path):
    import io

    from insights_support import DECLINING
    from test_financial_upload_web import FinEnv
    env = FinEnv(tmp_path, extra_env={"GAMBIT_AUTO_SAVE": "on"})
    alice = env.signed_in("alice@test.co")
    alice.post("/financials/upload", data={"csrf": env.csrf(alice), "return_to": "overview", "business_label": "Harbor Cafe",
                                           "file": [(io.BytesIO(DECLINING), "pl.csv")]}, content_type="multipart/form-data")
    rid = re.search(r'/financials/reports/([\w-]+)', get(alice, "/financials")).group(1)
    html = get(alice, f"/financials/reports/{rid}")
    assert parents(html) == [("/workspace", "Home"), ("/financials", "Reports")]
    assert html.count('aria-label="Breadcrumb"') == 1 and 'class="crumbs"' not in html
    assert '<li class="ui-trail-here" aria-current="page">Profit and loss</li>' in html
    assert 'aria-label="Breadcrumb"' not in get(alice, "/workspace")


def test_the_event_page_goes_back_to_its_week(menv, world):  # noqa: F811
    owner = world[0]
    csrf = menv.csrf(owner)
    owner.post("/work/calendar/events/new", data={"csrf": csrf, "title": "Review", "date": "2026-12-01", "all_day": "1",
                                                   "request_key": "form-crumbreview000001"})
    week = get(owner, "/work/calendar?view=week&date=2026-12-01")
    eid = re.search(r'/work/calendar/events/(?!new")([\w-]+)"', week).group(1)
    html = get(owner, f"/work/calendar/events/{eid}")
    assert parents(html)[-1] == ("/work/calendar?view=week&amp;date=2026-12-01", "Calendar")
    assert "&larr; Calendar" not in html

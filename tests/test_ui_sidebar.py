"""One sidebar everywhere (owner, 2026-11-26): the same left menu on Today, the agency pages, Leads and the workspace
pages, so every main place is one press away. Phones keep the bottom tabs."""

from __future__ import annotations

import re

from gambit.crm.today import Features
from gambit.web import ui_nav
from test_agency_web import text
from test_ui_css import parse_rules, CSS_PATH, declarations
from test_ui_home import menv, world  # noqa: F401  (fixtures)

ALL = Features(messaging=True, capture=True, money=True, ai_replies=True, ai_agents=True)
OWNER = frozenset({"message.read", "billing.manage", "client.create"})


def words(groups):
    return [[g.word, [i.word for i in g.items]] for g in groups]


def test_owner_sees_every_place_in_one_order():
    assert words(ui_nav.sidebar(OWNER, ALL, None)) == [
        ["Your agency", ["Home", "Leads", "Inbox", "Calendar", "Customers", "Agents"]],
    ]


def test_places_follow_permissions_and_features():
    staff = ui_nav.sidebar(frozenset({"message.read"}), ALL, None)
    assert "Money" not in words(staff)[0][1] and "Agents" in words(staff)[0][1]
    off = Features(messaging=True, capture=True, money=False, ai_replies=False, ai_agents=False)
    first = words(ui_nav.sidebar(OWNER, off, None))[0][1]
    assert first == ["Home", "Leads", "Inbox", "Calendar", "Customers"]
    no_read = words(ui_nav.sidebar(frozenset(), ALL, None))[0][1]
    assert "Inbox" not in no_read


def test_inside_a_client_its_own_places_come_first():
    client = {"id": 7, "name": "Valley Plumbing"}
    can = OWNER | {"messaging.setup"}
    groups = ui_nav.sidebar(can, ALL, client, setup_left=True)
    assert words(groups) == [["Valley Plumbing", ["Home", "Leads", "Inbox", "Calendar", "Customers", "Agents", "Set up"]]]
    assert [i.endpoint for i in groups[0].items if i.values == {"client_id": 7}] == [
        "agency_client", "agency_inbox", "agency_appointments", "agency_contacts", "agency_setup"]
    assert "Set up" not in words(ui_nav.sidebar(can, ALL, client))[0][1]


def test_daily_sidebar_for_each_role():
    from gambit.crm.access import ROLE_ACTIONS
    for role in ("owner", "admin", "staff", "client"):
        can = ROLE_ACTIONS[role]
        labels = words(ui_nav.sidebar(can, ALL, {"id": 1, "name": "Oak"}, setup_left=True))[0][1]
        assert ("Agents" in labels) == ("Inbox" in labels) == ("message.read" in can)
        assert ("Set up" in labels) == ui_nav.can_set_up(can)
        assert {"Home", "Leads", "Calendar", "Customers"} <= set(labels)
        assert not {"Money", "Reports", "Business profile"} & set(labels)


def test_more_controls_and_motion(menv, world):
    owner = world[0]
    for path, expanded in [("/agency", "false"), ("/workspace", "true")]:
        html = text(owner.get(path))
        for mode in ("mobile", "desktop"):
            expected = expanded if mode == "desktop" else "false"
            assert f'aria-controls="places-{mode}" aria-expanded="{expected}"' in html
            assert html.count(f'id="places-{mode}"') == 1
        assert html.count('data-places open') == (1 if expanded == "true" else 0)
        side = side_of(html)
        assert side.count('href="/work/calendar"') == 1
        assert side.count('href="/agency/answer"') == 1
        assert 'href="#i-more"' in side
    css = CSS_PATH.with_name("theme.css").read_text(encoding="utf8")
    assert re.search(r"prefers-reduced-motion: reduce\)\s*\{\s*\.ui-places\{--places-duration:0ms", css)


def test_current_place_from_the_page():
    assert ui_nav.side_current("agency", {}, None) == "today"
    assert ui_nav.side_current("work_outreach_run", {}, None) == "leads"
    assert ui_nav.side_current("work_outreach_profile_find", {}, None) == "leads"   # 2026-12-22: the whole area is Leads
    assert ui_nav.side_current("work_plans", {"tab": "tasks"}, None) == "tasks"
    assert ui_nav.side_current("work_plans", {}, None) == "plans"
    assert ui_nav.side_current("financials", {}, None) == "reports"
    assert ui_nav.side_current("agency_client", {}, {"id": 7}) == "client_home"
    assert ui_nav.side_current("agency_money", {}, None) == "money"
    # review: connected calendars, area pages, single reports and the money pages mark their place
    assert ui_nav.side_current("work_connections", {}, None) == "calendar"
    assert ui_nav.side_current("work_connection_refresh", {}, None) == "calendar"
    assert ui_nav.side_current("areas_retention", {}, None) == "explore"
    assert ui_nav.side_current("financial_report", {}, None) == "reports"
    assert ui_nav.side_current("agency_rebilling", {}, None) == "money"
    assert ui_nav.side_current("agency_client_more", {}, {"id": 7}) == "client_more"
    assert ui_nav.side_current("agency_more", {}, None) == "more"
    assert ui_nav.side_current("work_chat", {}, None) == "assistant"
    assert ui_nav.side_current("login", {}, None) == ""


def side_of(html):
    found = re.search(r'<nav class="ui-side ui-frame" aria-label="Places">(.*?)</nav>', html, re.S)
    assert found, "no sidebar"
    return found.group(1)


def test_today_has_the_sidebar_with_today_marked(menv, world):
    owner, agency, actor, c, rt = world
    side = side_of(text(owner.get("/agency")))
    for href in ("/agency", "/work/outreach", "/agency/money", "/workspace", "/financials", "/work/chat", "/work/calendar"):
        assert f'href="{href}"' in side, href
    assert re.search(r'href="/agency" aria-current="page"', side)


def test_client_pages_and_leads_have_the_same_sidebar(menv, world):
    owner, agency, actor, c, rt = world
    side = side_of(text(owner.get(f"/agency/c/{c}")))
    assert "Valley Plumbing" in side and f'href="/agency/c/{c}" aria-current="page"' in side
    assert 'href="/financials"' in side


def test_workspace_pages_show_the_agency_places_for_a_member(menv, world):
    owner, agency, actor, c, rt = world
    html = text(owner.get("/workspace"))
    nav = re.search(r'<nav class="ui-side ui-frame".*?</nav>', html, re.S).group(0)   # 2026-11-27 one shell: the same sidebar
    for word in ("Home", "Leads", "Money", "Overview", "Assistant", "Calendar", "More"):
        assert f'<span>{word}</span>' in nav, word
    assert 'href="/workspace" aria-current="page"' in nav
    assert 'class="ui-topbar ui-frame"' in html and "data-find" in html and 'class="ui-picker"' in html


def test_sidebar_css_shows_on_wide_screens_only():
    rules = parse_rules(CSS_PATH.read_text(encoding="utf-8"))

    def at(selector, media_has):
        merged = {}
        for sel, body, media in rules:
            if selector in [s.strip() for s in sel.split(",")] and media_has in media:
                merged.update(declarations(body))
        return merged
    assert [declarations(b).get("display") for sel, b, m in rules if sel.strip() == ".ui-side" and not m] == ["none"]
    assert at(".ui-side", "min-width: 960px")["display"] == "block"
    assert at(".ui-shell", "min-width: 960px")["display"] == "grid"
    assert at(".ui-topbar .ui-tabbar", "min-width: 960px")["display"] == "none"
    assert ".ui-side" in [x.strip() for sel, _b, m in rules if "print" in m for x in sel.split(",")]


def test_a_broken_sidebar_never_breaks_the_page(menv, world, monkeypatch):
    owner, agency, actor, c, rt = world

    def broken(*_a, **_k):
        raise RuntimeError("boom")
    monkeypatch.setattr(ui_nav, "sidebar", broken)
    response = owner.get("/agency")
    assert response.status_code == 200 and 'class="ui-tabbar"' in text(response)
    assert 'class="ui-side ui-frame"' not in text(response)


def test_customer_chooser_uses_visible_clients(menv, world):
    owner, _, _, client_id, _ = world
    home = side_of(text(owner.get("/agency")))
    assert 'href="/agency?customers=1#today-clients"' in home
    chooser = text(owner.get("/agency?customers=1"))
    assert 'href="/agency?customers=1#today-clients" aria-current="page"' in side_of(chooser)
    assert f'href="/agency/c/{client_id}/contacts"' in chooser.split('<main')[1]


def test_agent_permission_labels_cover_every_choice():
    from gambit.crm.access import ACTIONS, AGENT_NEVER
    from gambit.web.owner_text import AGENT_PERMISSIONS

    assert AGENT_PERMISSIONS.keys() == ACTIONS - AGENT_NEVER
    assert all("." not in label for label in AGENT_PERMISSIONS.values())


# ---- owner, 2026-12-21, "whole site is a mess": More is a few group names, not one long scrolling list ----


def places_groups(side):
    found = re.findall(r'<details class="ui-places-group"([^>]*)>\s*<summary class="ui-side-link">\s*<span>([^<]+)</span>', side)
    return [(word, " open" in attrs) for attrs, word in found]


def test_more_shows_group_names_with_only_the_current_one_open(menv, world):
    owner, _agency, _actor, c, _rt = world
    home = places_groups(side_of(text(owner.get("/agency"))))
    assert [w for w, _ in home] == ["Clients", "Money", "Team", "Workspace", "You"]
    assert not any(is_open for _, is_open in home)
    assert [w for w, is_open in places_groups(side_of(text(owner.get("/workspace")))) if is_open] == ["Workspace"]
    inside = places_groups(side_of(text(owner.get(f"/agency/c/{c}/contacts"))))
    assert [w for w, _ in inside][:4] == ["Customers", "Messages", "This client", "Set up pages"]
    assert [w for w, _ in inside][4:] == ["Clients", "Money", "Team", "Workspace", "You"]


def test_only_one_group_is_open_at_a_time_in_each_menu(menv, world):
    html = text(world[0].get("/agency"))
    for mode in ("mobile", "desktop"):
        panel = html[html.index(f'id="places-{mode}"'):]
        names = re.findall(r'<details class="ui-places-group" name="([^"]+)"', panel)
        assert names[:5] == [f"places-{mode}"] * 5


def test_on_a_phone_the_daily_places_are_never_inside_a_fold(menv, world):
    html = text(world[0].get("/agency"))
    panel = html[html.index('id="places-mobile"'):]
    first = panel[:panel.index('<details class="ui-places-group"')]
    assert [w for w in ("Inbox", "Calendar", "Customers") if f"<span>{w}</span>" in first] == ["Inbox", "Calendar", "Customers"]


def test_every_menu_link_opens_a_page_with_the_same_menu(menv, world):
    """Account showed a different, shorter menu (live look, 2026-12-21): no page may swap the menu under the owner."""
    owner = world[0]
    side = side_of(text(owner.get("/agency")))
    places = re.findall(r'href="([^"#]+)', side)
    assert len(places) > 20
    lost = []
    for href in dict.fromkeys(places):
        html = text(owner.get(href, follow_redirects=True))
        found = re.search(r'<nav class="ui-side ui-frame" aria-label="Places">(.*?)</nav>', html, re.S)
        if not found or not set(places) <= set(re.findall(r'href="([^"#]+)', found.group(1))):
            lost.append(href)
    assert lost == []


def test_customers_opens_a_customers_page_not_today(menv, world):
    html = text(world[0].get("/agency?customers=1"))
    main = html.split("<main")[1]
    assert re.search(r"<h1[^>]*>\s*Customers\s*</h1>", main) and "<title>Customers" in html
    assert 'id="today-clients"' in main and 'id="today-find"' in main
    assert 'id="today-month"' not in main and 'id="today-needs"' not in main and "Get started" not in main


def test_opening_customers_does_not_use_up_the_since_you_last_looked_note(menv, world, monkeypatch):
    from gambit.crm import inbox
    asked = []
    monkeypatch.setattr(inbox, "digest", lambda *a, **k: asked.append(1) or [])
    world[0].get("/agency?customers=1")
    assert asked == []
    world[0].get("/agency")
    assert asked == [1]

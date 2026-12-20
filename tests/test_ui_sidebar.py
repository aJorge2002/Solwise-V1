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
        ["Your agency", ["Today", "Leads", "Business profile", "Résumé", "Clients", "Inbox", "Agents", "Money"]],   # Stage 5; 2026-11-27 labels; 2026-12-09: Inbox
        ["Your numbers", ["Your results", "Reports", "Explore"]],
        ["Plan and act", ["Assistant", "Plans", "Tasks", "Calendar"]],
        ["Help and account", ["Everything else", "Help", "Account"]],
    ]


def test_places_follow_permissions_and_features():
    staff = ui_nav.sidebar(frozenset({"message.read"}), ALL, None)
    assert "Money" not in words(staff)[0][1] and "Agents" in words(staff)[0][1]
    off = Features(messaging=True, capture=True, money=False, ai_replies=False, ai_agents=False)
    first = words(ui_nav.sidebar(OWNER, off, None))[0][1]
    assert first == ["Today", "Leads", "Business profile", "Résumé", "Clients", "Inbox"]   # Stage 5: the Inbox needs messaging only
    no_read = words(ui_nav.sidebar(frozenset(), ALL, None))[0][1]
    assert "Inbox" not in no_read


def test_inside_a_client_its_own_places_come_first():
    client = {"id": 7, "name": "Valley Plumbing"}
    groups = ui_nav.sidebar(OWNER | {"messaging.setup"}, ALL, client)
    assert groups[0].word == "Valley Plumbing"
    assert [(i.word, i.endpoint, dict(i.values)) for i in groups[0].items] == [
        ("Home", "agency_client", {"client_id": 7}), ("Set up", "agency_setup", {"client_id": 7}),
        ("More for this client", "agency_client_more", {"client_id": 7})]


def test_current_place_from_the_page():
    assert ui_nav.side_current("agency", {}, None) == "today"
    assert ui_nav.side_current("work_outreach_run", {}, None) == "leads"
    assert ui_nav.side_current("work_outreach_profile_find", {}, None) == "profile"   # 2026-12-19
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
    for word in ("Today", "Leads", "Money", "Your results", "Assistant", "Calendar", "Everything else"):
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

"""Résumé navigation (2026-12-19): the existing résumé page (/work/outreach/resume) is one press away in the desktop
sidebar, the phone tabs and the agency frame (sidebar and the More page), and it is marked current there."""
from __future__ import annotations

import re

import pytest
from test_agency_web import AgencyEnv
from test_outreach_web import OutEnv

from gambit.web import ui_nav

RESUME = "/work/outreach/resume"


def _link(html: str, nav_class: str) -> list[str]:
    nav = html.split(f'class="{nav_class}', 1)[1].split("</nav>", 1)[0]
    return re.findall(r'<a class="[^"]*" href="([^"]+)"([^>]*)>(?:(?!</a>).)*?<span>Résumé</span>', nav, re.S)


@pytest.fixture
def owner(tmp_path):
    return OutEnv(tmp_path).signed_in("alice@test.co")


def test_desktop_sidebar_and_phone_tabs_reach_the_resume_page(owner):
    html = owner.get("/work/outreach").get_data(as_text=True)
    assert [href for href, _ in _link(html, "ui-side ui-frame")] == [RESUME]    # desktop sidebar
    assert [href for href, _ in _link(html, "ui-tabbar")] == [RESUME]           # phone tabs
    page = owner.get(RESUME)
    assert page.status_code == 200
    current = page.get_data(as_text=True)
    assert all('aria-current="page"' in rest for _, rest in _link(current, "ui-side ui-frame") + _link(current, "ui-tabbar"))
    # Leads is not marked current on the résumé page any more (the résumé has its own place)
    nav = current.split('class="ui-side ui-frame"', 1)[1].split("</nav>", 1)[0]
    assert not re.search(r'href="/work/outreach" aria-current="page"', nav)


def test_agency_frame_reaches_the_resume_page(tmp_path):
    env = AgencyEnv(tmp_path)
    env.svc.create_agency("Fictional Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    html = client.get("/agency").get_data(as_text=True)
    assert [href for href, _ in _link(html, "ui-side ui-frame")] == [RESUME]    # agency sidebar
    more = client.get("/agency/more").get_data(as_text=True)                    # phones: the More page
    assert f'href="{RESUME}"' in more and "Résumé" in more
    assert client.get(RESUME).status_code == 200


def test_the_agency_menus_name_the_existing_route():
    features = ui_nav.Features(messaging=True, capture=True, money=True, ai_replies=True, ai_agents=True)
    side = [i for g in ui_nav.sidebar(frozenset(), features, None) for i in g.items if i.key == "resume"]
    assert [(i.word, i.endpoint, dict(i.values)) for i in side] == [("Résumé", "work_outreach_resume", {})]
    more = [i for g in ui_nav.more_groups(frozenset(), features, None, False) for i in g.items if i.word == "Résumé"]
    assert [i.endpoint for i in more] == ["work_outreach_resume"]
    for endpoint in ("work_outreach_resume", "work_outreach_resume_save", "work_outreach_resume_upload"):
        assert ui_nav.side_current(endpoint, {}, None) == "resume"
    assert ui_nav.side_current("work_outreach_profile", {}, None) == "profile"
    assert ui_nav.side_current("work_outreach", {}, None) == "leads"

"""The new logo mark, the NVIDIA Inception badge on the public pages and one Solwise in the agency top bar
(owner, 2026-12-06)."""

from __future__ import annotations

import re

import pytest
from test_agency_web import AgencyEnv


@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path)


def test_home_shows_the_inception_badge_and_the_logo_mark(env):
    page = env.app.test_client().get("/").get_data(as_text=True)
    hero = page.split('class="fx-hero"', 1)[1].split("</section>", 1)[0]   # 2026-12-09: the badge tops the hero
    assert "badges/nvidia-inception.svg" in hero
    assert "Member of NVIDIA Inception" in hero
    assert page.count("badges/nvidia-inception.svg") == 1   # the hero; the footer says it in words
    assert page.count("Member of NVIDIA Inception") == 2
    assert 'class="logo-mark"' in page


def test_badge_and_icon_are_served(env):
    client = env.app.test_client()
    for path in ("/static/badges/nvidia-inception.svg", "/static/app-icon.svg"):
        r = client.get(path)
        assert r.status_code == 200
        assert b"<svg" in r.data and b"<script" not in r.data


@pytest.mark.parametrize("name", ["Solwise", "solwise.", "  SOLWISE "])
def test_an_agency_named_solwise_does_not_repeat_the_logo(env, name):
    env.svc.create_agency(name, "owner@agency.com")
    page = env.signed_in("owner@agency.com").get("/agency").get_data(as_text=True)
    bar = page.split('class="ui-topbar', 1)[1].split("</header>", 1)[0]
    assert len(re.findall(r"(?i)solwise", re.sub(r"<[^>]+>", " ", bar.replace('aria-label="Solwise home"', "")))) == 1
    assert "<span>All clients</span>" in bar


def test_another_agency_name_still_shows(env):
    env.svc.create_agency("Valley Growth Co", "owner@agency.com")
    page = env.signed_in("owner@agency.com").get("/agency").get_data(as_text=True)
    assert "<summary><span>Valley Growth Co</span>" in page

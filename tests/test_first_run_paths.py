"""Stage 2 (2026-11-27): a new agency goes from sign up to its first email drafted in 6 presses or fewer, through the
Get started card. Demo Leads (fixture sites, no network), open agency sign up, fake auth."""

from __future__ import annotations

import pytest
from test_outreach_web import SENDER_FORM, OutEnv, draft_ids
from ui_helpers import ClickPath


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path, extra_env={"GAMBIT_AGENCY_SIGNUP": "open", "GAMBIT_CRM_DB_PATH": str(tmp_path / "crm.db")})


def test_sign_up_to_first_email_drafted_in_six_presses(env):
    client = env.app.test_client()
    walk = ClickPath(client).start("/signup")
    walk.submit("Create account", email="new@agency.example", password="longenough")
    env.holder["client"].confirm("new@agency.example")   # the email link, outside the app
    presses = walk.presses
    walk.start("/login")
    walk.submit("Sign in", email="new@agency.example", password="longenough")
    presses += walk.presses
    walk.start("/agency")
    walk.submit("Start", name="Valley Marketing")
    assert "Get started" in walk.html
    walk.link("Find leads")
    assert walk.url == "/work/outreach"
    walk.submit("Save", **{k: v for k, v in SENDER_FORM.items() if k != "reply_to"})
    walk.submit("Find buyers", where="Fresno, Clovis", service="commercial window cleaning",
                buyer_kind="property_managers", count="3")
    presses += walk.presses
    assert walk.url.startswith("/work/outreach/runs/")
    assert draft_ids(walk.html), "no draft on the run page"
    assert presses <= 6, presses

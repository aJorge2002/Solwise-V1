"""Event readiness (2026-12-09): honest terms with refunds, trial, liability and law; a contact on every public page
footer and on Help; homepage claims that match what is built. Fakes only."""

from __future__ import annotations

from test_agency_web import text
from test_outreach_web import OutEnv


def test_terms_state_refunds_trial_liability_law_and_contact(tmp_path):
    env = OutEnv(tmp_path, extra_env={"GAMBIT_PRIVACY_CONTACT": "help@solwise.example"})
    page = text(env.app.test_client().get("/terms"))
    for words in ("14-day free trial", "Refunds:", "within 14 days of a payment", "3 months before it",
                  "laws of the State of California", "mailto:help@solwise.example"):
        assert words in page, words


def test_footer_and_help_show_the_contact_only_when_set(tmp_path):
    env = OutEnv(tmp_path, extra_env={"GAMBIT_PRIVACY_CONTACT": "help@solwise.example"})
    client = env.app.test_client()
    assert 'href="mailto:help@solwise.example">Contact</a>' in text(client.get("/"))
    assert "Need a person? Write to" in text(client.get("/help"))
    bare = OutEnv(tmp_path / "bare").app.test_client()
    assert ">Contact</a>" not in text(bare.get("/")) and "Need a person?" not in text(bare.get("/help"))


def test_homepage_claims_match_what_is_built(tmp_path):
    home = text(OutEnv(tmp_path).app.test_client().get("/"))
    assert "An AI receptionist that answers calls" not in home and "Calls handed to your client" in home
    assert "Results emailed on the 1st" not in home and "sent when you press Send" in home

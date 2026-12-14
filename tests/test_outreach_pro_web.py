"""Outreach Pro (2026-11-26): the run page's lead cards, Add their email, Write it again, send checks for listing and
typed addresses. Demo mode plus a patched Claude writer; no network."""

from __future__ import annotations

import json
import sqlite3

import pytest

from gambit.outreach.claude_client import ClaudeClient
from gambit.outreach.qualify import Decision, EvidenceItem
from gambit.web.outreach_routes import ENDPOINTS
from test_outreach_claude_client import ENV
from test_outreach_web import OutEnv, setup_run, text

BRIEF = {"what": {"text": "Roofing in Palm Beach County", "source_url": "https://altec.example/"},
         "ratings": [{"stars": "4.6", "reviews": 212, "on": "Yelp", "source_url": "https://www.yelp.com/biz/altec"}],
         "signals": [{"text": "Calls go unanswered", "quote": "Called three times and never got a call back",
                      "source_url": "https://www.yelp.com/biz/altec"}],
         "owner": {"text": "Mike Alvarez", "source_url": "https://altec.example/"}, "fit": 9, "phones": [], "addresses": [],
         "email": {}, "hours": {}, "since": {}, "dropped": 0}


@pytest.fixture
def env(tmp_path):
    return OutEnv(tmp_path, extra_env={k: v for k, v in ENV.items()})


def owner_of(env, run_id):
    store = env.app.config["OUTREACH_STORE"]()
    with sqlite3.connect(store.path) as conn:
        return conn.execute("SELECT owner_id FROM runs WHERE id = ?", (run_id,)).fetchone()[0], store


def paid_search(store, run_id, budget=2_000_000):
    """2026-12-14 (owner): the run started with paid AI research and this budget approved, so writing again may pay."""
    with sqlite3.connect(store.path) as conn:
        inputs = json.loads(conn.execute("SELECT inputs FROM runs WHERE id = ?", (run_id,)).fetchone()[0])
        conn.execute("UPDATE runs SET inputs = ? WHERE id = ?", (json.dumps({**inputs, "research_budget": budget}), run_id))


def add_lead(store, owner, run_id, name="Altec Roofing", email=None, how="their website"):
    d = Decision(decision="qualified" if email else "held", reason="fit 9/10: Calls go unanswered",
                 next_action="a short call" if email else "Call them", contact_email=email,
                 email_status="published" if email else None, fit_score=9, site_city="West Palm Beach",
                 evidence=[EvidenceItem("R1", "signal", "https://www.yelp.com/biz/altec",
                                        "Called three times and never got a call back", "2026-11-26T00:00:00Z")])
    pid = store.add_prospect(owner, run_id, name, "altec.example", "https://altec.example/", "claude_search", d)
    details = {"phones": [{"value": "(561) 747-1990", "label": "Main", "source_url": "https://www.yelp.com/biz/altec",
                           "how": "web search"}], "addresses": [], "background": {"text": "", "sources": []}, "checked": [],
               "needs": [], "pitch": "", "lead": True, "brief": BRIEF, "distance": {"miles": 9.8, "from": "33418"}}
    if email:
        details["email_from"] = {"how": how, "source_url": "https://www.yelp.com/biz/altec"}
    store.set_prospect_details(owner, pid, json.dumps(details))
    did = store.add_draft(owner, run_id, pid, "Calls for Altec", "Mike, a body.", ["R1", "S1"], "proposed", [],
                          call_opener="Hi Mike, this is Sam.", text_message="Hi Mike, Sam here. Open to a call?")
    return pid, did


def test_new_endpoints_are_registered_and_private():
    assert {"work_outreach_recipient", "work_outreach_rewrite"} <= set(ENDPOINTS)


def test_lead_card_shows_brief_messages_and_add_email(env):
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id)
    html = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "Fit 9/10" in html and "4.6" in html and "212 reviews" in html and "9.8 miles from 33418" in html
    assert "Called three times and never got a call back" in html and "Mike Alvarez" in html
    assert "Hi Mike, this is Sam." in html and "Open to a call?" in html
    assert f"/work/outreach/prospects/{pid}/recipient" in html and "Add their email to write to them" in html
    assert "ui.css" in html


def test_add_their_email_checks_the_address(env):
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id)
    client.post(f"/work/outreach/prospects/{pid}/recipient", data={"csrf": csrf, "email": "careers@altec.example"})
    assert store.prospect(owner, pid)["contact_email"] is None
    client.post(f"/work/outreach/prospects/{pid}/recipient", data={"csrf": csrf, "email": "not an email"})
    assert store.prospect(owner, pid)["contact_email"] is None
    client.post(f"/work/outreach/drafts/{did}/accept", data={"csrf": csrf})
    assert store.draft(owner, did)["status"] == "proposed"          # no address yet: Accept waits
    client.post(f"/work/outreach/prospects/{pid}/recipient", data={"csrf": csrf, "email": "Mike@AltecRoofing.com"})
    p = store.prospect(owner, pid)
    assert p["contact_email"] == "mike@altecroofing.com" and p["decision"] == "approved"
    assert p["details"]["email_from"]["how"] == "typed"


def test_recipient_is_owner_scoped(env):
    alice = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, alice)
    owner, store = owner_of(env, run_id)
    pid, _ = add_lead(store, owner, run_id)
    bob = env.signed_in("b@example.com")
    bcsrf = env.csrf(bob)
    assert bob.post(f"/work/outreach/prospects/{pid}/recipient", data={"csrf": bcsrf, "email": "x@y.com"}).status_code == 404


def test_write_it_again_uses_the_instruction(env, monkeypatch):
    seen = {}

    def fake_write(self, packet, repair_notes=None, previous=None, instruction=""):
        seen["instruction"], seen["pro"] = instruction, packet.get("pro")
        body = ("Mike, one of your Yelp reviewers wrote that they called three times and never got a call back. "
                "We clean windows for 40 office buildings in the Central Valley, and we answer calls the same way "
                "for our own customers, so nobody waits on hold or reaches voicemail during the busy season again. "
                "It would take very little of your time to see how it could work for Altec Roofing and your crew. "
                "Would a short call next week work for you?")
        return {"subject": "Calls for Altec Roofing", "body": body, "facts_used": ["R2", "S1"],
                "call_opener": "Hi Mike, this is Sam from Clear View.", "text_message": "Hi Mike, Sam here. Open to a short call?"}, 900, 300
    monkeypatch.setattr(ClaudeClient, "write", fake_write)
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id, email="office@altec.example")
    paid_search(store, run_id)
    client.post(f"/work/outreach/drafts/{did}/rewrite", data={"csrf": csrf, "instruction": "  mention   the reviews  "})
    d = store.draft(owner, did)
    assert seen == {"instruction": "mention the reviews", "pro": True}
    assert d["call_opener"] == "Hi Mike, this is Sam from Clear View." and d["instruction"] == "mention the reviews"
    assert d["status"] in ("proposed", "held")


def test_send_checks_accept_listing_and_typed_addresses():
    from gambit.outreach.checks import send_problems
    from gambit.outreach.render import Rendered

    class S:
        def is_suppressed(self, *a):
            return False

        def contacted(self, *a):
            return False
    rendered = Rendered(subject="s", text="t", from_name="N", reply_to="", to="x")
    sender = {"business_name": "B", "sender_name": "N", "postal_address": "A"}
    base = {"contact_email": "hello@gmail.com", "decision": "qualified", "domain": "altec.example", "email_status": "published"}
    own = send_problems(S(), "o", {**base, "details": {}}, sender, rendered)
    assert any("own site" in p for p in own)
    for how in ("Yelp", "typed"):
        listed = send_problems(S(), "o", {**base, "details": {"email_from": {"how": how}}}, sender, rendered)
        assert not any("own site" in p for p in listed)


def test_live_claude_runs_take_the_pro_path_and_google_waits_for_a_key(tmp_path):
    live = OutEnv(tmp_path, extra_env={**ENV, "GAMBIT_OUTREACH_MODE": "live"})
    deps = live.app.config["OUTREACH_DEPS_FOR"]("owner-1")
    assert deps.researcher is not None and deps.places is None
    keyed = OutEnv(tmp_path / "k", extra_env={**ENV, "GAMBIT_OUTREACH_MODE": "live", "GAMBIT_GOOGLE_PLACES_KEY": "k"})
    assert keyed.app.config["OUTREACH_DEPS_FOR"]("owner-1").places is not None
    demo = OutEnv(tmp_path / "d", extra_env=dict(ENV))
    assert demo.app.config["OUTREACH_DEPS_FOR"]("owner-1").researcher is None


# ---- review fixes (2026-11-26)
def test_review_i2_edit_can_accept_a_pro_draft(env):
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id, email="office@altec.example")
    body = ("Mike, one of your Yelp reviewers wrote that they called three times and never got a call back. "
            "We clean windows for 40 office buildings in the Central Valley, and we answer calls the same way "
            "for our own customers, so nobody waits on hold or reaches voicemail during the busy season again. "
            "It would take very little of your time to see how it could work for Altec Roofing and your crew. "
            "Would a short call next week work for you?")
    client.post(f"/work/outreach/drafts/{did}/edit", data={"csrf": csrf, "subject": "Calls for Altec Roofing", "body": body})
    d = store.draft(owner, did)
    assert d["status"] == "accepted", d["problems"]


def test_review_i6_old_runs_without_briefs_use_the_same_card_page(tmp_path):
    """2026-12-13 (Leads first run): one results page for every search, with or without research briefs."""
    live = OutEnv(tmp_path, extra_env={**ENV, "GAMBIT_OUTREACH_MODE": "demo"})
    client = live.signed_in("a@example.com")
    csrf, run_id = setup_run(live, client)
    html = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "ui-leads-summary" in html and "Why they might fit" in html


def test_review_m8_recipient_only_for_leads(env):
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id)
    det = store.prospect(owner, pid)["details"]
    store.set_prospect_details(owner, pid, json.dumps({**det, "lead": False}))
    client.post(f"/work/outreach/prospects/{pid}/recipient", data={"csrf": csrf, "email": "mike@altecroofing.com"})
    assert store.prospect(owner, pid)["contact_email"] is None


def test_review_m14_since_and_hours_have_sources(env):
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id)
    det = store.prospect(owner, pid)["details"]
    det["brief"] = {**det["brief"], "since": {"text": "1997", "source_url": "https://since.example/"},
                    "hours": {"text": "8 to 5", "source_url": "https://hours.example/"}}
    store.set_prospect_details(owner, pid, json.dumps(det))
    html = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "https://since.example/" in html and "https://hours.example/" in html

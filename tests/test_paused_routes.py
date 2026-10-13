"""Launch gate task 7 (D4): while search is paused, website research, the website check, Deep Research and the
owner-flow map search are switched off. They show the paused page and make no website fetch, no Groq call, no
OpenStreetMap search, no ledger row and no new row in the shared gambit.db.

MOCKED: Groq, Supabase Auth, OpenStreetMap and websites are fakes, and real sockets are blocked."""

from __future__ import annotations

import sqlite3

from test_paid_endpoints_closed import ledger_rows
from test_security_access import Env, no_real_network  # noqa: F401  (autouse fixture re-used)

from gambit.web.app import SEARCH_PAUSED

PAUSED = "Business search is on the way"


def csrf(client):
    client.get("/workspace")
    with client.session_transaction() as sess:
        return sess["csrf"]


def businesses(env):
    with sqlite3.connect(env.tmp_path / "live.db") as conn:
        return conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]


def test_paid_and_network_routes_show_the_paused_page_and_spend_nothing(tmp_path):
    env = Env(tmp_path)
    business_id = env.saved()  # saved before the pause, so every route has a real business to act on
    env.app.extensions["gambit"].search_paused = True
    alice = env.signed_in("alice@test.co")
    token = csrf(alice)
    before, rows, ledger = env.spend(), businesses(env), len(ledger_rows())
    requests = [
        ("post", f"/research/{business_id}", {"csrf": token}),
        ("post", f"/website/{business_id}", {"csrf": token, "url": "https://harbor-yoga.example", "attest": "1"}),
        ("post", "/deep-research", {"csrf": token, "question": "How do I get more customers?", "business_id": business_id}),
        ("post", "/owner/find", {"csrf": token, "business_type": "cafe", "location": "San Luis Obispo, CA",
                                 "business_name": "Harbor Yoga Studio"}),
        ("get", "/deep-research", None),
    ]
    for method, path, data in requests:
        response = getattr(alice, method)(path, data=data, follow_redirects=True)
        assert response.status_code == 200, path
        assert PAUSED in response.get_data(as_text=True), path
    assert env.spend() == before
    assert businesses(env) == rows
    assert len(ledger_rows()) == ledger
    assert not list((tmp_path / "deep_research").rglob("*.json"))


def test_search_stays_paused_until_research_is_metered():
    assert SEARCH_PAUSED is True, "meter website research (M1.5B) before unpausing"

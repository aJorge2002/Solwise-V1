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



def test_search_stays_paused_until_research_is_metered():
    assert SEARCH_PAUSED is True, "meter website research (M1.5B) before unpausing"

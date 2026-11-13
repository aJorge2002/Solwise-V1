"""2026-10-12 (owner): a waitlist on the landing page. Email only, stored on its own, once per address, with CSRF,
a hidden spam trap and a per-visitor limit. Never shown to anyone else."""

from __future__ import annotations

import sqlite3

import pytest
from test_financial_upload_web import FinEnv, text


@pytest.fixture
def env(tmp_path):
    return FinEnv(tmp_path)


def join(client, email, **extra):
    page = text(client.get("/"))
    import re
    token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    return client.post("/waitlist", data={"csrf": token, "email": email, **extra})


def rows(env):
    path = env.tmp_path / "waitlist.db"
    if not path.exists():
        return []
    with sqlite3.connect(path) as conn:
        return [r[0] for r in conn.execute("SELECT email FROM waitlist")]



def test_the_privacy_page_mentions_the_waitlist(env):
    assert "waitlist" in text(env.app.test_client().get("/privacy")).lower()

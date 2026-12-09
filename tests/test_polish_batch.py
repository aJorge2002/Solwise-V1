"""Polish batch (2026-11-26, owner: footer links, Agents speed, copy and test polish from the phase reviews). Each test
names its review item. Fakes only."""

from __future__ import annotations

import re
from pathlib import Path

from test_agency_web import text
from test_agents_web import a_draft, env, world  # noqa: F401  (fixtures)

from gambit.automations import agents, hub

WEB = Path(__file__).parents[1] / "src" / "gambit" / "web"


def _css():
    from test_ui_css import spaced_css
    return spaced_css((WEB / "static" / "ui.css").read_text(encoding="utf-8"))


def test_public_footer_links_are_tap_size():
    rule = re.search(r"\.ui-public \.ui-foot a\s*\{([^}]*)\}", _css())
    assert rule and "min-height: var(--ui-touch)" in rule.group(1) and "inline-flex" in rule.group(1)


def test_agents_page_reads_only_businesses_that_have_agents(env, world, monkeypatch):
    client, agency, actor, c, rt = world
    for n in range(12):
        env.svc.create_client(actor, agency, name=f"Quiet {n}")
    agents.make_agent(env.svc, actor, agency, c, "missed_call", "", "", "text", True)
    asked = []
    real = agents.agents
    monkeypatch.setattr(agents, "agents", lambda crm, a, ag, cid: asked.append(cid) or real(crm, a, ag, cid))
    seen = hub.overview(env.svc, actor, agency)
    assert asked == [c]   # 13 businesses, one with an agent: one read
    assert [a["client_id"] for a in seen["agents"]] == [c] and [x["client_id"] for x in seen["costs"]] == [c]
    assert "Missed call follow up" in text(client.get("/agency/agents-hub"))


def test_phase2_m1_sales_steps_stay_open_after_a_tick(env, world):
    client, agency, actor, c, rt = world
    about = text(client.get(f"/agency/c/{c}/about"))
    assert f'name="back" value="/agency/c/{c}/about?steps=1#checklist"' in about
    assert "<details>\n      <summary>Show sales steps" in about   # closed on a plain visit
    again = text(client.get(f"/agency/c/{c}/about?steps=1"))
    assert "<details open>\n      <summary>Show sales steps" in again


def test_3a_m7_a_contact_with_nothing_to_name_still_reads_well(env, world):
    client, agency, actor, c, rt = world
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO contacts (agency_id, client_id, first_name, last_name, company, email, phone, created_by, created_at, "
                     "updated_at) VALUES (?, ?, '', '', '', '', '', 'test', 'now', 'now')", (agency, c))
        k = conn.execute("SELECT max(id) FROM contacts").fetchone()[0]
        conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, last_message_at, unread, "
                     "created_at) VALUES (?, ?, ?, 'tok-empty', 'now', 0, 'now')", (agency, c, k))
        conv = conn.execute("SELECT max(id) FROM conversations").fetchone()[0]
    page = text(client.get(f"/agency/c/{c}/inbox/{conv}"))
    assert '<h1 class="ui-h1">A customer' in page and "<span>Send to </span>" not in page
    source = (WEB / "templates" / "agency" / "conversation.html").read_text(encoding="utf-8")
    assert "{% set to = contact.first_name or named or 'them' %}" in source   # a button never reads "Send to "


def test_3a_m3_answer_says_when_more_are_waiting(env, world):
    client, agency, actor, c, rt = world
    with rt.crm.transaction() as conn:
        for n in range(22):
            conn.execute("INSERT INTO contacts (agency_id, client_id, first_name, last_name, company, email, phone, "
                         "created_by, created_at, updated_at) VALUES (?, ?, ?, 'Lee', '', '', '', 'test', 'now', 'now')", (agency, c, f"P{n}"))
            k = conn.execute("SELECT max(id) FROM contacts").fetchone()[0]
            conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, last_message_at, unread, "
                         "created_at) VALUES (?, ?, ?, ?, ?, 1, 'now')", (agency, c, k, f"tok{n}", f"2026-11-2{n % 9}T10:00:{n:02d}"))
    page = text(client.get(f"/agency/c/{c}/inbox"))
    assert "2 more waiting" in page and "Unread" in page


def test_3c_m12_notices_count_one_contact_in_the_singular():
    source = (WEB / "agency_routes.py").read_text(encoding="utf-8") + (WEB / "automation_pages.py").read_text(encoding="utf-8")
    assert 'notice(f"Updated {done} contacts.")' not in source
    assert "Sending to {got['can_email']} contacts." not in source
    from gambit.web.ui_words import contacts_word
    assert contacts_word(1) == "1 contact" and contacts_word(3) == "3 contacts"


def test_review_i1_the_waiting_count_reads_no_rows_and_is_exact(env, world, monkeypatch):
    from gambit.crm import today
    client, agency, actor, c, rt = world
    with rt.crm.transaction() as conn:
        for n in range(23):
            conn.execute("INSERT INTO contacts (agency_id, client_id, first_name, last_name, company, email, phone, "
                         "created_by, created_at, updated_at) VALUES (?, ?, ?, 'Lee', '', '', '', 'test', 'now', 'now')",
                         (agency, c, f"Q{n}"))
            k = conn.execute("SELECT max(id) FROM contacts").fetchone()[0]
            conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, last_message_at, unread, "
                         "created_at) VALUES (?, ?, ?, ?, 'now', 1, 'now')", (agency, c, k, f"tq{n}"))
    assert today.waiting_count(env.svc, actor, agency, c) == 23
    shown = []
    real = today._newest_from_customer
    monkeypatch.setattr(today, "_newest_from_customer", lambda conn, ids: shown.append(len(ids)) or real(conn, ids))
    page = text(client.get(f"/agency/c/{c}/inbox"))
    assert shown == [20] and "3 more waiting" in page and "AI agents</a> every draft" in page

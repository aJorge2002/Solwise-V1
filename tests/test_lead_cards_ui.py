"""Lead cards tidy up (owner, 2026-11-26: "the lead portion is clanky"). Same forms, fields and routes; the card reads
top to bottom as who, why, the messages in one box, then one footer of actions."""

from __future__ import annotations

import re

from test_outreach_pro_web import add_lead, env, owner_of  # noqa: F401  (fixture)
from test_outreach_web import setup_run, text
from test_ui_css import CSS_PATH, parse_rules, declarations


def run_page(env, **lead):
    client = env.signed_in("a@example.com")
    _csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id, **lead)
    return client, run_id, pid, did, text(client.get(f"/work/outreach/runs/{run_id}"))


def card_of(html, did):
    return re.search(rf'<article class="ui-card ui-lead" id="draft-{did}".*?</article>', html, re.S).group(0)


def test_messages_sit_in_one_box_and_actions_in_one_footer(env):
    _c, _r, pid, did, html = run_page(env, name="Sunrise Roofing", email="mike@sunrise.example")
    card = card_of(html, did)
    msgs = card[card.index('class="ui-lead-msgs"'):card.index('class="ui-lead-foot"')]
    assert "<summary>Email<span" in msgs and "<summary>Call opener</summary>" in msgs and "<summary>Text</summary>" in msgs
    foot = card[card.index('class="ui-lead-foot"'):]
    for words in (">Accept</button>", ">Reject</button>", "<summary>Edit</summary>", "<summary>Write it again</summary>"):
        assert words in foot, words
    assert card.index('class="ui-lead-why"') < card.index('class="ui-lead-msgs"')
    # same routes and fields
    assert f"/work/outreach/drafts/{did}/accept" in foot and 'name="subject"' in foot and 'name="body"' in foot


def test_copy_buttons_are_small_and_quiet(env):
    _c, _r, _pid, did, html = run_page(env, email="mike@altec.example")
    card = card_of(html, did)
    assert card.count('class="ui-button ui-button--soft ui-lead-copy"') == 3


def test_website_shows_as_a_short_link(env):
    client = env.signed_in("a@example.com")
    _csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id, email="x@altec.example")
    import json, sqlite3
    with sqlite3.connect(store.path) as conn:
        details = json.loads(conn.execute("SELECT details FROM prospects WHERE id = ?", (pid,)).fetchone()[0])
        details["brief"] = {k: v for k, v in details["brief"].items() if k != "what"}
        conn.execute("UPDATE prospects SET details = ?, website = ? WHERE id = ?",
                     (json.dumps(details), "https://altec.example/?utm_source=google&utm_medium=gmb", pid))
    card = card_of(text(client.get(f"/work/outreach/runs/{run_id}")), did)
    assert re.search(r'<a class="ui-lead-site" href="https://altec\.example/\?utm_source=google&amp;utm_medium=gmb"[^>]*>altec\.example</a>', card)
    assert ">https://altec.example/?utm" not in card


def test_past_search_delete_sits_beside_the_search(env):
    client = env.signed_in("a@example.com")
    setup_run(env, client)
    html = text(client.get("/work/outreach"))
    row = re.search(r'<ul class="ui-list or-runs">.*?</ul>', html, re.S).group(0)
    assert re.search(r'</div>\s*<form[^>]*class="ui-form ui-past-delete"', row)


def test_lead_card_rules_exist():
    rules = parse_rules(CSS_PATH.read_text(encoding="utf-8"))

    def rule(selector):
        merged = {}
        for sel, body, _m in rules:
            if selector in [s.strip() for s in sel.split(",")]:
                merged.update(declarations(body))
        assert merged, selector
        return merged
    assert "border" in rule(".ui-lead-msgs") and rule(".ui-lead-foot")["display"] == "flex"
    assert rule(".ui-lead-foot .ui-lead-more[open]")["flex-basis"] == "100%"
    assert rule(".ui-lead-copy")["min-height"] == "40px"



def test_card_at_rest_is_calm_and_every_fact_keeps_its_source(env):
    """Owner 2026-11-26: "it's just a lot". At rest: name, fit and status, one quiet line, why, call buttons, the email
    subject, actions. One tap deeper: message bodies and Details and sources (address, owner, phones, email)."""
    _c, _r, _pid, did, html = run_page(env, name="Sunrise Roofing", email="mike@sunrise.example")
    card = card_of(html, did)
    head = card[:card.index('class="ui-lead-meta"')]
    assert "Fit 9/10" in head and "To review" in head and "reviews" not in head
    meta = re.search(r'<p class="ui-lead-meta">.*?</p>', card, re.S).group(0)
    assert "4.6" in meta and "212 reviews on Yelp" in meta and "9.8 miles from 33418" in meta and "source" not in meta
    contact = re.search(r'<p class="ui-lead-contact">.*?</p>', card, re.S).group(0)
    assert ">Call (561) 747-1990</a>" in contact and "source" not in contact
    assert re.search(r'<details class="ui-lead-msg"><summary>Email<span class="ui-lead-peek">Calls for Altec</span></summary>', card)
    facts = card[card.index("<summary>Details and sources</summary>"):]
    for fact in ("Owner", "Mike Alvarez", "Rating", "Phone", "(561) 747-1990", "Email", "mike@sunrise.example"):
        assert fact in facts, fact
    assert facts.count('class="ui-lead-src"') >= 4

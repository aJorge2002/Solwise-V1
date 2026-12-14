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
    """2026-12-13 (Leads first run): cards are keyed by lead; the draft id is an anchor inside its card."""
    return re.search(rf'<article class="ui-card ui-lead ui-buyer" id="prospect-\d+"(?:(?!</article>).)*?id="draft-{did}".*?</article>',
                     html, re.S).group(0)


def test_one_primary_action_and_messages_behind_it(env):
    """2026-12-13 (Leads first run): one primary action per card. The email, its review actions, the call opener and the
    text sit behind the actions that need them; same routes and fields as before."""
    _c, _r, pid, did, html = run_page(env, name="Sunrise Roofing", email="mike@sunrise.example")
    card = card_of(html, did)
    assert card.count("ui-button--primary") == 1 + card.count('ui-button--primary" type="submit">Accept') \
        + card.count("Save and accept") + card.count("Yes, make the client")
    review = card[card.index('<summary class="ui-button ui-button--primary ui-buyer-sum">Review email</summary>'):card.index("ui-buyer-more")]
    for words in (">Accept</button>", ">Not a fit</button>", "<summary>Edit</summary>", "<summary>Write it again</summary>",
                  "Reviewing sends nothing"):
        assert words in review, words
    assert f"/work/outreach/drafts/{did}/accept" in review and 'name="subject"' in review and 'name="body"' in review
    more = card[card.index("ui-buyer-more"):]
    assert "<summary>What to say on a call</summary>" in more and "<summary>Text message</summary>" in more
    assert card.index('class="ui-buyer-why"') < card.index("Review email")


def test_copy_buttons_are_small_and_quiet(env):
    _c, _r, _pid, did, html = run_page(env, email="mike@altec.example")
    card = card_of(html, did)
    # 2026-12-13 (Part 4): message only and full email (lighter), then the call opener and the text
    assert card.count('class="ui-button ui-button--soft ui-lead-copy ui-buyer-light"') == 2
    assert card.count('class="ui-button ui-button--soft ui-lead-copy"') == 2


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
    """Owner 2026-11-26: "it's just a lot". 2026-12-13: at rest a card shows who, one reason with its source, where the
    email came from and one action. One tap deeper: messages, and Details and sources (owner, phones, email)."""
    _c, _r, _pid, did, html = run_page(env, name="Sunrise Roofing", email="mike@sunrise.example")
    card = card_of(html, did)
    head = card[:card.index('class="ui-lead-meta"')]
    assert "Fit 9/10" in head and "reviews" not in head
    meta = re.search(r'<p class="ui-lead-meta">.*?</p>', card, re.S).group(0)
    assert "4.6" in meta and "212 reviews on Yelp" in meta and "9.8 miles from 33418" in meta and "source" not in meta
    why = re.search(r'<p class="ui-buyer-why">.*?</p>', card, re.S).group(0)
    # 2026-12-13 (owner): the reason says how it connects to the offer; the quote and its source sit under it
    assert "Calls go unanswered." in why
    seen = re.search(r'<p class="ui-note ui-buyer-seen">.*?</p>', card, re.S).group(0)
    assert "reading:" in seen and "Called three times and never got a call back" in seen
    assert 'class="ui-lead-src"' in seen
    contact = re.search(r'<p class="ui-note ui-buyer-contact">.*?</p>', card, re.S).group(0)
    assert "mike@sunrise.example" in contact and "Published on yelp.com, not their own site" in contact
    facts = card[card.index("<summary>Details and sources</summary>"):]
    for fact in ("Owner", "Mike Alvarez", "Phone", "(561) 747-1990", "Email", "mike@sunrise.example"):
        assert fact in facts, fact
    assert facts.count('class="ui-lead-src"') >= 3

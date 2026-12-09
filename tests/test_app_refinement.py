"""App refinement (2026-12-09, docs/design/app-refinement): one product with solwise.org.

Dates in words for stored time stamps, the activity log in plain words with who acted (person, agent or automatic,
read from the stored actor only), the dark theme on the public site's palette, the motion timings, and the CRM pages
keeping every form while the list, board and record read faster.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from gambit.automations import pipelines
from gambit.web.owner_text import action_words, actor_kind, day_words
from test_agency_web import AgencyEnv, text
from test_ui_css import CSS_PATH, _rule_with, dark_tokens, declarations, light_tokens, parse_rules

FLAGSHIP = Path(__file__).parents[1] / "src" / "gambit" / "web" / "static" / "flagship.css"


def test_a_stored_time_stamp_reads_as_its_day():
    assert day_words("2026-12-09T21:12:19+00:00") == "9 Dec 2026"
    assert day_words("2026-12-09T21:12:19.123456Z") == "9 Dec 2026"
    assert day_words("2026-12-09 21:12") == "9 Dec 2026"
    assert day_words("2026-12-09") == "9 Dec 2026"
    assert day_words("2026-12-09 to 2026-12-10") == "2026-12-09 to 2026-12-10"   # not a single stamp: as written
    assert day_words("soon") == "soon" and day_words(None) == ""


def test_actions_and_actors_in_plain_words_never_guessed():
    assert action_words("billing.manage") == "Billing" and action_words("contact.create") == "Customer added"
    assert action_words("something.new") == "something.new"
    assert actor_kind("user:abc") == ("Person", "person")
    assert actor_kind("agent:3") == ("Agent", "agent")
    assert actor_kind("system:reminders") == ("Automatic", "auto")
    assert actor_kind("admin:cli") == ("Solwise admin", "auto")
    assert actor_kind("") == ("", "") and actor_kind("mystery") == ("", "")


def _flagship_tokens() -> dict[str, str]:
    css = FLAGSHIP.read_text(encoding="utf-8")
    body = re.search(r"\.fx-page\s*\{([^}]*)\}", css).group(1)
    return {k.strip(): v.strip().lower() for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", body)}


def test_the_dark_app_uses_the_public_site_palette():
    site, dark = _flagship_tokens(), dark_tokens()
    assert dark["--ui-bg"] == site["--bg"] and dark["--ui-card"] == site["--surface"]
    assert dark["--ui-ink"] == site["--text"] and dark["--ui-muted"] == site["--text-2"]
    assert dark["--ui-brand"] == site["--cta"] and dark["--ui-good"] == site["--good"] and dark["--ui-warn"] == site["--warn"]
    assert light_tokens()["--ui-radius"] == "12px" and light_tokens()["--ui-radius-button"] == "10px"


def test_motion_timings_sit_in_the_ranges_and_reduced_motion_stops_them():
    root = light_tokens()
    assert root["--ui-ease"] == "cubic-bezier(.16, 1, .3, 1)"
    assert 100 <= int(root["--ui-t-hover"].rstrip("ms")) <= 150
    assert 140 <= int(root["--ui-t-menu"].rstrip("ms")) <= 220
    assert 180 <= int(root["--ui-t-dialog"].rstrip("ms")) <= 280
    reduced = [(s, b) for s, b, m in parse_rules(CSS_PATH.read_text(encoding="utf-8")) if "prefers-reduced-motion" in m]
    assert reduced and all(declarations(b).get("animation") == "none !important"
                           and declarations(b).get("transition") == "none !important" for _s, b in reduced)
    assert "var(--ui-t-hover)" in _rule_with(".ui-button")["transition"]


@pytest.fixture
def crm(tmp_path):
    env = AgencyEnv(tmp_path)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example",
                                 company="Lee Rentals")
    pipelines.add_deal(env.svc, actor, agency, c, contact_id=ann, title="Water heater", value="1250")
    env.svc.add_note(actor, agency, c, ann, "Wants a quote by Friday.")
    return env, client, c, ann


def test_activity_names_the_action_and_who_acted_with_days_not_stamps(crm):
    _env, client, _c, _ann = crm
    page = text(client.get("/agency/activity"))
    assert "Deal Water heater in New lead" in page and "Deal: Deal" not in page
    assert '<span class="ui-kind ui-kind--person">Person</span>' in page
    assert not re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:", page), "a raw time stamp is on the page"
    assert '<option value="pipeline.update">Deal</option>' in page   # the filter value stays the stored key


def test_customers_list_comes_first_and_is_dense(crm):
    _env, client, c, _ann = crm
    page = text(client.get(f"/agency/c/{c}/contacts"))
    assert page.index('id="list"') < page.index('id="add"')
    assert 'class="ui-list ui-list--dense"' in page and "<span>Lee Rentals</span><span>ann@x.example</span>" in page
    assert '<a class="ui-shortcut" href="#add">Add a customer</a>' in page


def test_deals_board_keeps_move_with_a_label_for_each_deal(crm):
    _env, client, c, _ann = crm
    page = text(client.get(f"/agency/c/{c}/pipeline"))
    assert 'class="ui-page ui-page--wide"' in page and 'class="ui-board-cols"' in page
    assert re.search(r'<label class="ui-sr" for="move\d+">Move Water heater to</label>', page)
    assert '<span class="ui-deal-value">$1,250</span>' in page


def test_customer_record_shows_its_facts_and_a_dated_history(crm):
    _env, client, c, ann = crm
    page = text(client.get(f"/agency/c/{c}/contacts/{ann}"))
    assert '<section aria-label="About Ann Lee"><dl class="ui-record">' in page
    assert "1, $1,250 open" in page   # review: the dollar figure counts open deals only
    assert 'href="mailto:ann@x.example"' in page and "Lee Rentals" in page
    assert "Wants a quote by Friday." in page and '<ul class="ui-timeline">' in page
    assert '<span class="ui-kind ui-kind--person">Person</span>' in page
    assert not re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:", page)

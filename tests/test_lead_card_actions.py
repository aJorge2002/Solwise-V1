"""Lead cards and the call list (2026-12-13, Part 3 of the owner's screenshot fixes).

Each card has one primary action for its channel; a lead to call keeps a direct Add to call list and a Pick box; picking
shows how many are picked and the button that adds them (shown without scripts too). Move stage, Make client with its
price, and the full research sit under More. Fictional businesses only."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from test_nationwide_search import FORM, SharedFetcher, places, sited, unsited  # noqa: F401  (places: fixture)
from test_outreach_web import OutEnv, text
from ui_helpers import main_choices

from gambit.discovery import local_places
from gambit.outreach import runs
from gambit.outreach.sources import Found

STATIC = Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static"


def searched(tmp_path, places, monkeypatch):  # noqa: F811
    """A Nationwide search for 3 on the free path: 1 ready to email, 2 to call. Returns (client, csrf, run_id, html)."""
    real = runs.execute

    def execute(owner, run_id, store, deps):
        pool = unsited(1, 2) + sited(2)
        real(owner, run_id, store=store, deps=replace(deps, candidates=lambda inputs: Found(list(pool)),
                                                       fetcher_factory=SharedFetcher,
                                                       more_candidates=lambda inputs, n, only: Found()))
    monkeypatch.setattr(runs, "execute", execute)
    monkeypatch.setenv(local_places.DB_VAR, str(places))
    env = OutEnv(tmp_path)
    client = env.signed_in("alice@example.com")
    csrf = OutEnv.csrf(client)
    client.post("/work/outreach/sender", data={"csrf": csrf, "business_name": "Clearline Answering", "sender_name": "Sam Lee",
                                               "postal_address": "1 Main Street, Fresno, CA 93721", "reply_to": "",
                                               "facts": "We answer calls for trade businesses."})
    response = client.post("/work/outreach/runs", data={"csrf": csrf, **FORM, "scope": "nationwide", "count": "3"})
    run_id = int(re.search(r"/runs/(\d+)", response.headers["Location"]).group(1))
    return client, csrf, run_id, text(client.get(f"/work/outreach/runs/{run_id}"))


def card(html, name):
    return re.search(rf'<article class="ui-card ui-lead ui-buyer"[^>]*>(?:(?!</article>).)*?>{name}</a></h3>.*?</article>',
                     html, re.S).group(0)


def test_each_card_has_one_primary_action_for_its_channel(tmp_path, places, monkeypatch):  # noqa: F811
    _, _, _, html = searched(tmp_path, places, monkeypatch)
    assert "1 ready to email" in html and "2 to call" in html
    call = card(html, "Handyman 01")
    act = call.split('class="ui-buyer-act"', 1)[1].split('class="ui-lead-more ui-buyer-more"', 1)[0]
    assert act.count("ui-button--primary") == 1 and 'href="tel:5595550101"' in act
    assert re.search(r'<button class="ui-button ui-button--soft ui-buyer-light" type="submit">Add to call list</button>', act)
    assert 'form="or-calls-pick"' in act and "> Pick</label>" in act
    mail = card(html, "Plumber 02")
    act = mail.split('class="ui-buyer-act"', 1)[1].split('class="ui-lead-more ui-buyer-more"', 1)[0]
    shown = re.sub(r'<div class="ui-buyer-panel">.*</div>\s*</details>', "", act, flags=re.S)   # the review panel opens on click
    assert shown.count("ui-button--primary") == 1 and ">Review email</summary>" in shown and "Add to call list" not in shown
    assert 'form="or-bulk"' in shown and "> Pick</label>" in shown


def test_move_make_client_pricing_and_research_sit_under_more(tmp_path, places, monkeypatch):  # noqa: F811
    _, _, _, html = searched(tmp_path, places, monkeypatch)
    for name in ("Handyman 01", "Plumber 02"):
        c = card(html, name)
        head, more = c.split('<details class="ui-lead-more ui-buyer-more"><summary>More</summary>', 1)
        assert "/stage" not in head and "Details and sources" not in head and "/won" not in head
        assert "/stage" in more and "Details and sources" in more


def test_picking_shows_a_count_and_the_button_that_adds_the_picked(tmp_path, places, monkeypatch):  # noqa: F811
    _, _, _, html = searched(tmp_path, places, monkeypatch)
    bar = re.search(r'<form class="ui-form ui-buyer-bar-row" id="or-calls-pick".*?</form>', html, re.S).group(0)
    assert "data-picks>" in bar or "data-picks " in bar
    assert '<strong data-picks-count>0</strong> picked' in bar
    assert re.search(r'<button class="ui-button ui-button--primary" type="submit" data-picks-some>Add picked to call list', bar)
    assert 'name="all" value="1">Add all 2 to call' in bar
    assert " hidden" not in bar   # without scripts the button stays shown; the script hides it until a lead is picked
    js = (STATIC / "outreach.js").read_text(encoding="utf-8")
    assert "data-picks-some" in js and "data-picks-count" in js and "data-picks-hide" in js
    assert main_choices(html) <= 5, main_choices(html)


def test_add_one_and_several_picked_leads_to_the_call_list(tmp_path, places, monkeypatch):  # noqa: F811
    client, csrf, run_id, html = searched(tmp_path, places, monkeypatch)
    ids = [int(x) for x in re.findall(r'name="prospect_id" value="(\d+)" form="or-calls-pick"', html)]
    assert len(ids) == 2
    one = client.post("/work/outreach/calls/add", data={"csrf": csrf, "prospect_id": ids[0], "run_id": run_id, "from": "run"},
                      follow_redirects=True)
    assert "1 added to your call list" in text(one)
    both = client.post("/work/outreach/calls/add", data={"csrf": csrf, "prospect_id": ids, "run_id": run_id, "from": "run"},
                       follow_redirects=True)
    page = text(client.get("/work/outreach/calls"))
    assert "Handyman 01" in page and "Handyman 02" in page and "2 to call" in page
    assert "added to your call list" in text(both) or "already" in text(both)

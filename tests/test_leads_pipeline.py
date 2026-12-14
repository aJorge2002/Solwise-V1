"""Stage 4 (2026-11-27): leads that work like a pipeline. Stages and the board, bulk actions, the keyboard and Run again.
Plan: docs/superpowers/plans/2026-11-27-leads-pipeline.md. Fakes only (demo mode, fixture businesses)."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from test_outreach_pro_web import add_lead, env, owner_of, paid_search  # noqa: F401  (fixture)
from test_outreach_web import OutEnv, setup_run, text
from ui_helpers import main_choices

from gambit.outreach import pipeline
from gambit.outreach.claude_client import ClaudeClient
from gambit.outreach.store import SCHEMA_VERSION, OutreachStore
from gambit.web.outreach_routes import ENDPOINTS

STATIC = Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static"


def a_run(env, n=1, **lead):
    client = env.signed_in("a@example.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    made = [add_lead(store, owner, run_id, name=f"Biz {i}", email=f"m{i}@biz{i}.example", **lead) for i in range(n)]
    return client, csrf, run_id, owner, store, made


# ---------------------------------------------------------------- store and stages

def test_outreach_db_is_v6_with_a_stage_and_again_of(tmp_path):
    store = OutreachStore(tmp_path / "o.db")
    assert SCHEMA_VERSION == 7   # 2026-12-13: version 7 adds the call list
    with sqlite3.connect(store.path) as conn:
        assert "stage" in {r[1] for r in conn.execute("PRAGMA table_info(prospects)")}
        assert "again_of" in {r[1] for r in conn.execute("PRAGMA table_info(runs)")}


def test_a_v5_store_gains_the_columns(tmp_path):
    path = tmp_path / "o.db"
    OutreachStore(path)
    with sqlite3.connect(path) as conn:   # back to v5: drop the two columns
        conn.execute("ALTER TABLE prospects DROP COLUMN stage")
        conn.execute("ALTER TABLE runs DROP COLUMN again_of")
        for table in ("call_queue", "call_events", "do_not_call"):   # 2026-12-13: and version 7's call list
            conn.execute(f"DROP TABLE {table}")
        conn.execute("PRAGMA user_version = 5")
    OutreachStore(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 7
        assert "stage" in {r[1] for r in conn.execute("PRAGMA table_info(prospects)")}


def test_stage_of_works_it_out_unless_chosen():
    assert [k for k, _ in pipeline.STAGES] == ["new", "emailed", "replied", "call_booked", "won", "not_a_fit"]
    assert pipeline.stage_of({"stage": "", "details": {}}, None) == "new"
    assert pipeline.stage_of({"stage": "", "details": {}}, {"status": "sent"}) == "emailed"
    assert pipeline.stage_of({"stage": "", "details": {}}, {"status": "rejected"}) == "not_a_fit"
    assert pipeline.stage_of({"stage": "", "details": {"client_id": 4}}, {"status": "sent"}) == "won"
    assert pipeline.stage_of({"stage": "replied", "details": {}}, {"status": "sent"}) == "replied"


def test_set_stage_keeps_to_the_owner_and_the_list(tmp_path):
    env = OutEnv(tmp_path)
    _client, _csrf, run_id, owner, store, [(pid, _did)] = a_run(env)
    assert store.set_stage(owner, pid, "call_booked") is True
    assert store.prospect(owner, pid)["stage"] == "call_booked"
    assert store.set_stage("someone-else", pid, "won") is False
    assert store.prospect(owner, pid)["stage"] == "call_booked"
    try:
        store.set_stage(owner, pid, "maybe")
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown stage is refused")


# ---------------------------------------------------------------- moving and the board

def test_moving_a_lead_is_a_form_post(env):
    client, csrf, run_id, owner, store, [(pid, _did)] = a_run(env)
    response = client.post(f"/work/outreach/prospects/{pid}/stage", data={"csrf": csrf, "stage": "replied", "view": "board"})
    assert response.status_code == 302 and response.headers["Location"].endswith(f"/work/outreach/runs/{run_id}?view=board")
    assert store.prospect(owner, pid)["stage"] == "replied"
    client.post(f"/work/outreach/prospects/{pid}/stage", data={"csrf": csrf, "stage": "nonsense"})
    assert store.prospect(owner, pid)["stage"] == "replied"
    assert client.post(f"/work/outreach/prospects/{pid}/stage", data={"stage": "won"}).status_code in (400, 403)


def test_another_member_cannot_move_my_lead(env):
    _client, _csrf, _run_id, owner, store, [(pid, _did)] = a_run(env)
    other = env.signed_in("b@example.com")
    csrf_b = env.csrf(other)
    assert other.post(f"/work/outreach/prospects/{pid}/stage", data={"csrf": csrf_b, "stage": "won"}).status_code == 404
    assert store.prospect(owner, pid)["stage"] == ""


def test_the_board_shows_each_stage_with_counts(env):
    client, csrf, run_id, owner, store, made = a_run(env, n=3)
    store.set_stage(owner, made[0][0], "call_booked")
    store.set_draft(owner, made[1][1], status="rejected")
    html = text(client.get(f"/work/outreach/runs/{run_id}?view=board"))
    board = html.split('<div class="ui-list ui-board">', 1)[1].split('id="or-feed', 1)[0]
    # 2026-12-13 (Leads first run): every lead of the search is on the board, the demo leads as well as these three
    for label in ("Emailed (0)", "Replied (0)", "Call booked (1)", "Won (0)", "Not a fit (1)"):
        assert label in board, label
    # 2026-12-13: count leads, not prospect forms (a free search's card may also offer Write email)
    cards = len(set(re.findall(r'action="/work/outreach/prospects/(\d+)/stage"', board)))
    assert cards >= 3 and f"New ({cards - 2})" in board and 'name="stage"' in board
    assert 'aria-current="page">Board<' in html
    assert main_choices(html) <= 5


def test_the_list_stays_the_default_and_shows_the_stage(env):
    client, _csrf, run_id, owner, store, [(pid, did)] = a_run(env)
    store.set_stage(owner, pid, "replied")
    html = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert 'aria-current="page">List<' in html and "ui-board" not in html
    card = re.search(rf'<article class="ui-card ui-lead ui-buyer" id="prospect-{pid}".*?</article>', html, re.S).group(0)
    assert ">Replied<" in card and f"/work/outreach/prospects/{pid}/stage" in card
    assert "Replied 1" in html


def test_the_lead_page_keeps_to_5_main_choices_with_everything_showing(env):
    client, _csrf, run_id, owner, store, _made = a_run(env, n=4)
    from gambit.outreach.qualify import Decision
    for i, decision in enumerate(("held", "skipped")):
        store.add_prospect(owner, run_id, f"Other {i}", f"other{i}.example", f"https://other{i}.example/", "fixture",
                           Decision(decision=decision, reason="not near enough"))
    html = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "Held for you" in html and "Checked and skipped" in html
    assert main_choices(html) <= 5, main_choices(html)


# ---------------------------------------------------------------- bulk

def test_bulk_accept_follows_the_one_at_a_time_rules(env):
    client, csrf, run_id, owner, store, made = a_run(env, n=3)
    (p0, d0), (p1, d1), (p2, d2) = made
    store.set_draft(owner, d1, status="held", problems=["Too long"])
    response = client.post(f"/work/outreach/runs/{run_id}/bulk", data={"csrf": csrf, "op": "accept", "draft": [d0, d1]})
    assert response.status_code == 302
    assert store.draft(owner, d0)["status"] == "accepted"
    assert store.draft(owner, d1)["status"] == "held"      # problems keep it back, as on its own card
    assert store.draft(owner, d2)["status"] == "proposed"  # not ticked
    page = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "Accepted 1." in page and "1 need" in page


def test_bulk_reject_and_no_ticks(env):
    client, csrf, run_id, owner, store, made = a_run(env, n=2)
    client.post(f"/work/outreach/runs/{run_id}/bulk", data={"csrf": csrf, "op": "reject", "draft": [d for _, d in made]})
    assert {store.draft(owner, d)["status"] for _, d in made} == {"rejected"}
    client.post(f"/work/outreach/runs/{run_id}/bulk", data={"csrf": csrf, "op": "accept"})
    assert "Tick one or more leads first." in text(client.get(f"/work/outreach/runs/{run_id}"))


def test_bulk_ignores_drafts_from_another_search_or_member(env):
    client, csrf, run_id, owner, store, [(_p, did)] = a_run(env)
    other = env.signed_in("b@example.com")
    csrf_b, run_b = setup_run(env, other)
    assert other.post(f"/work/outreach/runs/{run_b}/bulk", data={"csrf": csrf_b, "op": "reject", "draft": [did]}).status_code == 302
    assert store.draft(owner, did)["status"] == "proposed"
    assert client.post(f"/work/outreach/runs/{run_b}/bulk", data={"csrf": csrf, "op": "reject", "draft": [did]}).status_code == 404


def test_bulk_write_again_uses_one_instruction_and_a_limit(env, monkeypatch):
    calls = []

    def fake_write(self, packet, repair_notes=None, previous=None, instruction=""):
        calls.append(instruction)
        body = ("Mike, one of your Yelp reviewers wrote that they called three times and never got a call back. "
                "We clean windows for 40 office buildings in the Central Valley, and we answer calls the same way "
                "for our own customers, so nobody waits on hold or reaches voicemail during the busy season again. "
                "Would a short call next week work for you?")
        return {"subject": "Calls for you", "body": body, "facts_used": ["R1", "S1"], "call_opener": "Hi, Sam here.",
                "text_message": "Hi, Sam here. Open to a short call?"}, 900, 300
    monkeypatch.setattr(ClaudeClient, "write", fake_write)
    client, csrf, run_id, owner, store, made = a_run(env, n=2)
    paid_search(store, run_id)   # 2026-12-14: writing again pays only on a search with paid research approved
    client.post(f"/work/outreach/runs/{run_id}/bulk",
                data={"csrf": csrf, "op": "rewrite", "instruction": " shorter ", "draft": [d for _, d in made]})
    assert calls == ["shorter", "shorter"]
    assert all(store.draft(owner, d)["instruction"] == "shorter" for _, d in made)
    assert pipeline.MAX_BULK_REWRITE == 5


def test_the_bulk_form_sits_inside_the_list(env):
    client, _csrf, run_id, _owner, _store, [(_p, did)] = a_run(env)
    html = text(client.get(f"/work/outreach/runs/{run_id}"))
    # 2026-12-13 (Part 3): the group form sits at the top of the list, shown once an email is picked (data-picks-hide);
    # each card's Pick box beside Review email points to it by form id
    section = re.search(r'<section id="drafts" class="ui-list ui-leads-list".*?</section>', html, re.S).group(0)
    bulk = re.search(r'<form id="or-bulk".*?</form>', section, re.S).group(0)
    assert f'action="/work/outreach/runs/{run_id}/bulk"' in bulk and "data-picks data-picks-hide" in bulk
    assert f'name="draft" value="{did}" form="or-bulk"' in section
    assert section.index('id="or-bulk"') < section.index('<article')
    for op in ("accept", "reject", "rewrite"):
        assert f'name="op" value="{op}"' in bulk


# ---------------------------------------------------------------- keyboard

def test_the_keyboard_help_line_and_script():
    js = (STATIC / "outreach.js").read_text(encoding="utf-8")
    for key in ('"j"', '"k"', '"a"', '"r"', '"e"'):
        assert key in js, key
    assert "data-keys" in js and "isComposing" in js


def test_the_list_carries_the_keyboard_hook(env):
    client, _csrf, run_id, *_rest = a_run(env)
    html = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "data-keys" in html
    assert "Keyboard: j and k move between leads, a accepts, r rejects, e opens the email." in html


# ---------------------------------------------------------------- run again

def test_run_again_repeats_the_search_and_skips_known_businesses(env):
    client = env.signed_in("a@example.com")
    csrf, first = setup_run(env, client)
    owner, store = owner_of(env, first)
    before = {p["domain"] or p["organization"] for p in store.prospects(owner, first)}
    assert before
    response = client.post(f"/work/outreach/runs/{first}/again", data={"csrf": csrf})
    assert response.status_code == 302
    again = int(re.search(r"/work/outreach/runs/(\d+)", response.headers["Location"]).group(1))
    assert again != first and store.run(owner, again)["again_of"] == first
    assert store.run(owner, again)["inputs"] == store.run(owner, first)["inputs"]
    assert not before & {p["domain"] or p["organization"] for p in store.prospects(owner, again)}
    page = text(client.get(f"/work/outreach/runs/{again}"))
    assert "Run again: businesses your earlier searches found are left out." in page


def test_run_again_keeps_the_one_running_search_rule(env):
    client = env.signed_in("a@example.com")
    csrf, first = setup_run(env, client)
    owner, store = owner_of(env, first)
    with sqlite3.connect(store.path) as conn:
        conn.execute("INSERT INTO runs (owner_id, inputs, created_at) SELECT owner_id, inputs, 'x' FROM runs WHERE id = ?",
                     (first,))
    client.post(f"/work/outreach/runs/{first}/again", data={"csrf": csrf})
    assert "A run is already in progress" in text(client.get("/work/outreach"))
    other = env.signed_in("b@example.com")
    assert other.post(f"/work/outreach/runs/{first}/again", data={"csrf": env.csrf(other)}).status_code == 404


def test_past_searches_offer_run_again(env):
    client = env.signed_in("a@example.com")
    _csrf, run_id = setup_run(env, client)
    html = text(client.get("/work/outreach"))
    row = re.search(r'<ul class="ui-list or-runs">.*?</ul>', html, re.S).group(0)
    assert f'action="/work/outreach/runs/{run_id}/again"' in row and ">Run again<" in row


# ---------------------------------------------------------------- wiring

def test_new_endpoints_are_registered_and_follow_the_leads_plan():
    from gambit.billing import agency_tiers
    for endpoint in ("work_outreach_stage", "work_outreach_bulk", "work_outreach_again"):
        assert endpoint in ENDPOINTS
        assert agency_tiers.FEATURE_OF.get(endpoint, "leads") == "leads"


# ---------------------------------------------------------------- review fixes (2026-11-27)

def test_review_i1_run_again_names_come_from_the_same_search_only(tmp_path):
    """I1 and M4: the "already found" names are this search's own (same inputs); websites stay excluded everywhere, so a
    common name in another city is not dropped and the search's exclude list is not filled with other places."""
    from gambit.outreach.buyers import RunInputs
    from gambit.outreach.qualify import Decision
    store = OutreachStore(tmp_path / "o.db")
    here = RunInputs.parse({"service": "window cleaning", "cities": "Fresno", "zips": "", "buyer_kind": "property_managers",
                            "extra_words": "", "next_step": "a call", "count": "3"})
    there = RunInputs.parse({"service": "window cleaning", "cities": "Tulare", "zips": "", "buyer_kind": "property_managers",
                             "extra_words": "", "next_step": "a call", "count": "3"})
    r1 = store.create_run("o", there)
    store.update_run("o", r1, status="done")
    store.add_prospect("o", r1, "Joe's Plumbing", "", "", "fixture", Decision(decision="held", reason="x"))
    store.add_prospect("o", r1, "Acme Glass", "acme.example", "https://acme.example/", "fixture",
                       Decision(decision="held", reason="x"))
    r2 = store.create_run("o", here)
    store.update_run("o", r2, status="done")
    store.add_prospect("o", r2, "Fresno Towers", "", "", "fixture", Decision(decision="held", reason="x"))
    r3 = store.create_run("o", here, again_of=r2)
    names, domains = store.known_businesses("o", r3)
    assert names == {"fresno towers"} and domains == {"acme.example"}


def test_review_i2_keys_act_on_the_focused_card():
    js = (STATIC / "outreach.js").read_text(encoding="utf-8")
    assert "document.activeElement" in js and "closest('.ui-lead')" in js
    assert "SUMMARY" in js


def test_review_m3_events_move_a_chosen_stage_forward():
    assert pipeline.stage_of({"stage": "new", "details": {}}, {"status": "sent"}) == "emailed"
    assert pipeline.stage_of({"stage": "call_booked", "details": {"client_id": 3}}, None) == "won"
    assert pipeline.stage_of({"stage": "not_a_fit", "details": {}}, {"status": "sent"}) == "not_a_fit"


def test_review_m5_m6_bulk_message_and_move_anchor(env):
    client, csrf, run_id, owner, store, made = a_run(env, n=2)
    (p0, d0), (p1, d1) = made
    store.set_draft(owner, d1, status="accepted")
    client.post(f"/work/outreach/runs/{run_id}/bulk", data={"csrf": csrf, "op": "accept", "draft": [d0, d1]})
    page = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "Accepted 1. 1 already accepted or sent." in page
    response = client.post(f"/work/outreach/prospects/{p0}/stage", data={"csrf": csrf, "stage": "replied"})
    assert response.headers["Location"].endswith(f"#draft-{d0}")


def test_run_again_needs_no_sender_details_and_drafts_nothing_without_them(env):
    """Review M7 asked Run again to check the sender first; 2026-12-13 (Leads first run) a search, and so Run again,
    needs no sender details. Without them it finds businesses and writes no email."""
    client = env.signed_in("a@example.com")
    csrf, first = setup_run(env, client)
    owner, store = owner_of(env, first)
    with sqlite3.connect(store.path) as conn:
        conn.execute("UPDATE sender_profiles SET business_name = '' WHERE owner_id = ?", (owner,))
    response = client.post(f"/work/outreach/runs/{first}/again", data={"csrf": csrf})
    again = int(response.headers["Location"].rsplit("/", 1)[-1])
    assert len(store.runs(owner)) == 2 and store.drafts(owner, again) == []


def test_review_m9_m10_pick_names_its_lead_and_a_smaller_cap(env):
    client, _csrf, run_id, _owner, _store, [(_p, did)] = a_run(env)
    assert 'aria-label="Pick the email to Biz 0"' in text(client.get(f"/work/outreach/runs/{run_id}"))
    assert pipeline.MAX_BULK_REWRITE == 5

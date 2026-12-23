"""Stage 6 (2026-11-27): polish. Undo instead of confirm for rejecting leads, phone widths and tap sizes in ui.css.
Fakes only."""

from __future__ import annotations

import re

from test_leads_pipeline import a_run
from test_outreach_pro_web import env  # noqa: F401  (fixture)
from test_outreach_web import text
from test_ui_css import CSS_PATH, declarations, parse_rules


def rule(selector):
    merged = {}
    for sel, body, _m in parse_rules(CSS_PATH.read_text(encoding="utf-8")):
        if selector in [s.strip() for s in sel.split(",")]:
            merged.update(declarations(body))
    return merged


# ---------------------------------------------------------------- Undo instead of confirm

def undo_form(html):
    found = re.search(r'<div class="ui-notice" role="status"[^>]*>.*?</div>', html, re.S)
    return found.group(0) if found else ""


def test_reject_acts_at_once_and_offers_undo(env):
    client, csrf, run_id, owner, store, [(_p, did)] = a_run(env)
    store.set_draft(owner, did, status="accepted")
    client.post(f"/work/outreach/drafts/{did}/reject", data={"csrf": csrf})
    assert store.draft(owner, did)["status"] == "rejected"
    page = text(client.get(f"/work/outreach/runs/{run_id}"))
    notice = page.split(f'id="draft-{did}"', 1)[1].split("</article>", 1)[0]   # 2026-12-22: Undo is on the card itself
    assert "Rejected Biz 0." in page and f'action="/work/outreach/runs/{run_id}/undo"' in notice and ">Undo<" in notice
    assert "data-undo" in notice
    client.post(f"/work/outreach/runs/{run_id}/undo", data={"csrf": csrf})
    assert store.draft(owner, did)["status"] == "accepted"   # back where it was
    client.post(f"/work/outreach/runs/{run_id}/undo", data={"csrf": csrf})   # a second press changes nothing
    assert store.draft(owner, did)["status"] == "accepted"


def test_undo_brings_back_every_lead_a_bulk_reject_took(env):
    client, csrf, run_id, owner, store, made = a_run(env, n=3)
    client.post(f"/work/outreach/runs/{run_id}/bulk", data={"csrf": csrf, "op": "reject", "draft": [d for _, d in made]})
    assert "Rejected 3." in undo_form(text(client.get(f"/work/outreach/runs/{run_id}")))
    client.post(f"/work/outreach/runs/{run_id}/undo", data={"csrf": csrf})
    assert {store.draft(owner, d)["status"] for _, d in made} == {"proposed"}


def test_undo_is_short_lived_and_kept_to_the_page_it_was_for(env, monkeypatch):
    client, csrf, run_id, owner, store, [(_p, did)] = a_run(env)
    client.post(f"/work/outreach/drafts/{did}/reject", data={"csrf": csrf})
    import gambit.web.outreach_routes as routes
    real = routes.time.time
    monkeypatch.setattr(routes.time, "time", lambda: real() + 120)
    client.post(f"/work/outreach/runs/{run_id}/undo", data={"csrf": csrf})
    assert store.draft(owner, did)["status"] == "rejected"
    assert "too late to undo" in text(client.get(f"/work/outreach/runs/{run_id}"))


def test_undo_needs_csrf(env):
    client, csrf, run_id, owner, store, [(_p, did)] = a_run(env)
    client.post(f"/work/outreach/drafts/{did}/reject", data={"csrf": csrf})
    assert client.post(f"/work/outreach/runs/{run_id}/undo", data={}).status_code in (400, 403)
    assert store.draft(owner, did)["status"] == "rejected"


def test_the_undo_button_leaves_after_10_seconds():
    js = (CSS_PATH.parent / "outreach.js").read_text(encoding="utf-8")
    assert "data-undo" in js and "10000" in js


def test_new_endpoint_is_registered():
    from gambit.web.outreach_routes import ENDPOINTS
    assert "work_outreach_undo" in ENDPOINTS


# ---------------------------------------------------------------- phones

def test_fields_never_push_a_card_wider_than_the_phone():
    field = rule(".ui-field")
    assert field["max-width"] == "100%" and field["box-sizing"] == "border-box"
    assert rule(".ui-fields")["min-width"] == "0"   # a fieldset otherwise keeps its content's width


def test_lead_card_controls_are_touch_size():
    assert rule(".ui-lead-call")["min-height"] == "48px"
    assert rule(".ui-lead-msgs .ui-lead-msg > summary")["min-height"] == "48px"
    assert rule(".ui-lead-foot .ui-lead-more > summary")["min-height"] == "48px"


def test_long_addresses_and_code_wrap_inside_pages():
    assert rule(".ui-page p")["overflow-wrap"] == "anywhere"   # review M4: text, not button links
    assert rule(".ui-field")["min-width"] == "0"   # a file picker shrinks with its card



# ---------------------------------------------------------------- review fixes (2026-11-27)

def test_review_i1_undo_shows_only_beside_its_own_reject(env):
    client, csrf, run_id, owner, store, made = a_run(env, n=2)
    (pa, da), (pb, _db) = made
    client.post(f"/work/outreach/drafts/{da}/reject", data={"csrf": csrf})
    client.post(f"/work/outreach/prospects/{pb}/stage", data={"csrf": csrf, "stage": "replied"})
    notice = undo_form(text(client.get(f"/work/outreach/runs/{run_id}")))
    assert "Moved Biz 1" in notice and ">Undo<" not in notice


def test_review_m2_m3_clear_words_when_there_is_nothing_to_put_back(env):
    client, csrf, run_id, owner, store, [(_p, did)] = a_run(env)
    client.post(f"/work/outreach/drafts/{did}/reject", data={"csrf": csrf})
    store.set_draft(owner, did, status="accepted")
    client.post(f"/work/outreach/runs/{run_id}/undo", data={"csrf": csrf})
    assert "Nothing to put back. That lead changed since." in text(client.get(f"/work/outreach/runs/{run_id}"))
    client.post(f"/work/outreach/runs/{run_id}/undo", data={"csrf": csrf})   # pressed again: nothing stored now
    assert "Nothing to put back." in text(client.get(f"/work/outreach/runs/{run_id}"))
    client.post(f"/work/outreach/runs/{run_id}/bulk", data={"csrf": csrf, "op": "reject", "draft": [did]})
    client.post(f"/work/outreach/runs/{run_id}/bulk", data={"csrf": csrf, "op": "reject", "draft": [did]})   # 0 eligible
    assert ">Undo<" not in undo_form(text(client.get(f"/work/outreach/runs/{run_id}")))

"""Stage 5 (2026-11-27): one inbox for the whole agency. Answer across every business, Assign, and the Today digest.
Plan: docs/superpowers/plans/2026-11-27-one-inbox.md. Fakes only (demo messaging)."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing

import pytest
import ui_support as ui
from test_ui_home import menv, world  # noqa: F401  (fixtures)
from ui_helpers import main_choices

from gambit.crm import store as store_mod
from gambit.crm.store import CrmStore


def text(response):
    return response.get_data(as_text=True)


def csrf_of(env, client):
    return env.csrf(client)


@pytest.fixture
def two(menv, world):
    """Two businesses, each with a customer who texted (unread), and one read conversation at Bright."""
    client, agency, actor, valley, rt = world
    bright = menv.svc.create_client(actor, agency, name="Bright Dental")
    ann = menv.svc.create_contact(actor, agency, valley, first_name="Ann", last_name="Lee", phone="+15595550101")
    bo = menv.svc.create_contact(actor, agency, bright, first_name="Bo", last_name="Day", phone="+15595550102")
    cy = menv.svc.create_contact(actor, agency, bright, first_name="Cy", last_name="Ray", phone="+15595550103")
    a_conv = ui.unread_text(rt.crm, rt.msg, agency, valley, ann, "Can you fix a leak?", at="2026-11-27T10:00:00")
    b_conv = ui.unread_text(rt.crm, rt.msg, agency, bright, bo, "Need a cleaning", at="2026-11-27T11:00:00")
    c_conv = ui.unread_text(rt.crm, rt.msg, agency, bright, cy, "Thanks!", at="2026-11-27T09:00:00")
    with closing(rt.crm.store.connect()) as conn:
        conn.execute("UPDATE conversations SET unread = 0 WHERE id = ?", (c_conv,))
        conn.commit()
    return {"client": client, "agency": agency, "actor": actor, "valley": valley, "bright": bright, "rt": rt,
            "a_conv": a_conv, "b_conv": b_conv, "c_conv": c_conv}


def limited_staff(menv, t, email="sam@agency.com", clients=()):
    menv.svc.add_member(t["agency"], email, "staff")
    staff = menv.signed_in(email)
    staff.get("/agency")
    with closing(t["rt"].crm.store.connect()) as conn:
        member = conn.execute("SELECT id FROM members WHERE email = ?", (email,)).fetchone()[0]
        conn.execute("UPDATE members SET all_clients = 0 WHERE id = ?", (member,))
        for c in clients:
            conn.execute("INSERT INTO member_clients (member_id, client_id) VALUES (?, ?)", (member, c))
        conn.commit()
        user_id = conn.execute("SELECT user_id FROM members WHERE id = ?", (member,)).fetchone()[0]
    return staff, user_id


# ---------------------------------------------------------------- migration, both ways

def test_a_new_store_is_v15_with_assignment_and_seen(tmp_path):
    store = CrmStore(tmp_path / "crm.db")
    assert store_mod.SCHEMA_VERSION == 21
    with closing(store.connect()) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 21
        assert "assigned_to" in {r[1] for r in conn.execute("PRAGMA table_info(conversations)")}
        assert "today_seen_at" in {r[1] for r in conn.execute("PRAGMA table_info(members)")}


def test_a_v14_store_upgrades_and_keeps_its_rows(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("ALTER TABLE conversations DROP COLUMN assigned_to")
        conn.execute("ALTER TABLE members DROP COLUMN today_seen_at")
        conn.execute("DROP TABLE results_drafts")
        conn.execute("PRAGMA user_version = 14")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 21
        assert "assigned_to" in {r[1] for r in conn.execute("PRAGMA table_info(conversations)")}


def test_the_upgrade_keeps_conversations(menv, two):
    path = two["rt"].crm.store.path
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("ALTER TABLE conversations DROP COLUMN assigned_to")
        conn.execute("ALTER TABLE members DROP COLUMN today_seen_at")
        conn.execute("DROP TABLE results_drafts")
        conn.execute("PRAGMA user_version = 14")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 3
        assert {r[0] for r in conn.execute("SELECT assigned_to FROM conversations")} == {""}


# ---------------------------------------------------------------- Answer across every business

def test_answer_lists_who_is_waiting_across_businesses_newest_first(menv, two):
    html = text(two["client"].get("/agency/answer"))
    assert html.index("Bo Day") < html.index("Ann Lee")          # newest first
    assert "Cy Ray" not in html                                    # read: not waiting
    assert "Bright Dental" in html and "Valley Plumbing" in html   # each row names its business
    assert f'href="/agency/c/{two["valley"]}/inbox/{two["a_conv"]}"' in html
    assert main_choices(html) <= 5


def test_answer_filters_by_business_channel_and_everyone(menv, two):
    c = two["client"]
    only = text(c.get(f"/agency/answer?client={two['valley']}"))
    assert "Ann Lee" in only and "Bo Day" not in only
    assert "Cy Ray" in text(c.get("/agency/answer?show=all"))
    assert "Ann Lee" not in text(c.get("/agency/answer?channel=email"))
    assert "Ann Lee" in text(c.get("/agency/answer?channel=sms"))


def test_staff_limited_to_one_business_only_see_it(menv, two):
    staff, _uid = limited_staff(menv, two, clients=[two["valley"]])
    html = text(staff.get("/agency/answer"))
    assert "Ann Lee" in html and "Bo Day" not in html and "Bright Dental" not in html
    sneaky = text(staff.get(f"/agency/answer?client={two['bright']}&show=all"))
    assert "Bo Day" not in sneaky and "Cy Ray" not in sneaky


def test_answer_needs_message_read(menv, two):
    two["rt"].crm.invite_client_user(two["actor"], two["agency"], two["valley"], "boss@valley.example")
    boss = menv.signed_in("boss@valley.example")
    boss.get("/app")
    response = boss.get("/agency/answer")
    assert response.status_code != 200 or "Ann Lee" not in text(response)


def test_sidebar_has_inbox_after_leads(menv, two):
    html = text(two["client"].get("/agency"))
    nav = html.split('aria-label="Places"', 1)[1].split("</nav>", 1)[0]
    assert 'href="/agency/answer"' in nav
    assert nav.index(">Leads<") < nav.index(">Inbox<") < nav.index(">Calendar<")   # 2026-12-09: the place is named Inbox


# ---------------------------------------------------------------- assign

def assign(env, client, t, conv_client, conv, to):
    return client.post(f"/agency/c/{conv_client}/inbox/{conv}/assign", data={"csrf": env.csrf(client), "to": to})


def assigned(t, conv):
    with closing(t["rt"].crm.store.connect()) as conn:
        return conn.execute("SELECT assigned_to FROM conversations WHERE id = ?", (conv,)).fetchone()[0]


def test_assign_to_me_and_the_mine_filter(menv, two):
    c = two["client"]
    response = assign(menv, c, two, two["valley"], two["a_conv"], "me")
    assert response.status_code == 302
    assert assigned(two, two["a_conv"]) == str(two["actor"].id)
    mine = text(c.get("/agency/answer?show=mine"))
    assert "Ann Lee" in mine and "Bo Day" not in mine
    page = text(c.get(f"/agency/c/{two['valley']}/inbox/{two['a_conv']}"))
    assert "Assigned to you" in page
    assign(menv, c, two, two["valley"], two["a_conv"], "")
    assert assigned(two, two["a_conv"]) == ""


def test_assign_to_a_member_who_can_see_the_business_only(menv, two):
    _staff, uid = limited_staff(menv, two, clients=[two["valley"]])
    c = two["client"]
    assign(menv, c, two, two["bright"], two["b_conv"], uid)          # cannot see Bright
    assert assigned(two, two["b_conv"]) == ""
    assign(menv, c, two, two["valley"], two["a_conv"], uid)          # can see Valley
    assert assigned(two, two["a_conv"]) == uid
    assign(menv, c, two, two["valley"], two["a_conv"], "nobody-real")
    assert assigned(two, two["a_conv"]) == uid


def test_a_limited_member_cannot_assign_a_hidden_conversation(menv, two):
    staff, _uid = limited_staff(menv, two, clients=[two["valley"]])
    response = assign(menv, staff, two, two["bright"], two["b_conv"], "me")
    assert response.status_code == 404 and assigned(two, two["b_conv"]) == ""


def test_assign_needs_csrf(menv, two):
    response = two["client"].post(f"/agency/c/{two['valley']}/inbox/{two['a_conv']}/assign", data={"to": "me"})
    assert response.status_code in (400, 403) and assigned(two, two["a_conv"]) == ""


def test_assign_list_names_only_members_who_can_see_it(menv, two):
    limited_staff(menv, two, email="sam@agency.com", clients=[two["valley"]])
    page = text(two["client"].get(f"/agency/c/{two['bright']}/inbox/{two['b_conv']}"))
    form = re.search(r'<form[^>]*action="[^"]*/assign".*?</form>', page, re.S).group(0)
    assert "sam@agency.com" not in form and 'value="me"' in form


# ---------------------------------------------------------------- Today digest

def seen_long_ago(t, email="owner@agency.com"):
    with closing(t["rt"].crm.store.connect()) as conn:
        conn.execute("UPDATE members SET today_seen_at = '2026-01-01T00:00:00+00:00' WHERE email = ?", (email,))
        conn.commit()


def test_today_digest_shows_what_happened_since_the_last_look(menv, two):
    c = two["client"]
    first = text(c.get("/agency"))
    assert "Since you last looked" not in first        # the first visit only remembers the time
    seen_long_ago(two)
    crm = two["rt"].crm
    contact = menv.svc.create_contact(two["actor"], two["agency"], two["valley"], first_name="Di", phone="+15595550104")
    ui.appointment(crm, two["agency"], two["valley"], contact, "2026-12-01T18:00:00+00:00")
    ui.payment(crm, two["agency"], two["valley"], 12000)
    html = text(c.get("/agency"))
    digest = re.search(r'<div class="ui-notice" role="status" id="today-digest">.*?</div>', html, re.S).group(0)
    assert "Since you last looked" in digest
    assert re.search(r'<a href="/agency/answer">\d+ new repl(y|ies)</a>', digest)
    assert "1 booking" in digest and "1 payment" in digest
    assert main_choices(html) <= 5
    assert "Since you last looked" not in text(c.get("/agency"))   # looked again: nothing new


def test_the_digest_only_counts_what_the_member_may_see(menv, two):
    staff, _uid = limited_staff(menv, two, clients=[two["valley"]])
    seen_long_ago(two, "sam@agency.com")
    html = text(staff.get("/agency"))
    digest = re.search(r'<div class="ui-notice" role="status" id="today-digest">.*?</div>', html, re.S).group(0)
    assert "1 new reply" in digest      # Ann at Valley only; Bo at Bright is hidden
    assert "payment" not in digest      # staff cannot manage money


# ---------------------------------------------------------------- wiring

def test_new_endpoints_follow_the_clients_plan():
    from gambit.billing import agency_tiers
    from gambit.web.messaging_routes import ENDPOINTS
    for endpoint in ("agency_answer", "agency_conversation_assign"):
        assert endpoint in ENDPOINTS
        assert agency_tiers.FEATURE_OF[endpoint] == "clients"


# ---------------------------------------------------------------- review fixes (2026-11-27)

def test_review_i1_today_still_opens_when_the_seen_time_cannot_be_saved(menv, two, monkeypatch):
    from gambit.crm import inbox

    def locked(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(inbox, "_remember", locked)
    seen_long_ago(two)
    response = two["client"].get("/agency")
    assert response.status_code == 200 and "Since you last looked" in text(response)


def test_review_i2_assigned_to_someone_gone_keeps_them_unless_changed(menv, two):
    with closing(two["rt"].crm.store.connect()) as conn:
        conn.execute("UPDATE conversations SET assigned_to = 'gone-user' WHERE id = ?", (two["a_conv"],))
        conn.commit()
    page = text(two["client"].get(f"/agency/c/{two['valley']}/inbox/{two['a_conv']}"))
    form = re.search(r'<form[^>]*action="[^"]*/assign".*?</form>', page, re.S).group(0)
    assert re.search(r'<option value="keep" selected>', form) and 'value="me" selected' not in form
    assign(menv, two["client"], two, two["valley"], two["a_conv"], "keep")
    assert assigned(two, two["a_conv"]) == "gone-user"


def test_review_m4_the_sample_business_stays_out_of_answer(menv, two):
    c = two["client"]
    c.post("/agency/sample", data={"csrf": menv.csrf(c)})
    html = text(c.get("/agency/answer?show=all"))
    rows = html.split('id="answer-rows"', 1)[1].split("</section>", 1)[0]
    assert "(Sample)" not in rows and "Ann Lee" in rows
    assert "(Sample)" not in html.split('id="an-client"', 1)[1].split("</select>", 1)[0]   # nor in the business filter


def test_review_m7_an_archived_business_cannot_be_assigned(menv, two):
    menv.svc.archive_client(two["actor"], two["agency"], two["valley"])
    response = assign(menv, two["client"], two, two["valley"], two["a_conv"], "me")
    assert response.status_code == 404 and assigned(two, two["a_conv"]) == ""


def test_review_m9_phones_reach_answer_through_more(menv, two):
    html = text(two["client"].get("/agency/more"))
    assert 'href="/agency/answer"' in html.split('id="places-mobile"')[1].split("</details>")[0]

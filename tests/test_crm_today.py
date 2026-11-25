"""crm/today.py: the client's local day and the counts on the Home tiles (spec section 7). Fakes only."""

from __future__ import annotations

from contextlib import closing
from datetime import date

import pytest
import ui_support as ui
from agency_support import member
from messaging_support import World

from gambit.automations import agents
from gambit.crm import today
from gambit.crm.access import ROLE_ACTIONS
from gambit.crm.errors import NotFound
from gambit.crm.today import Features
from gambit.web import ui_nav

ON = Features(messaging=True, capture=True, money=True, ai_replies=True, ai_agents=True)


def test_today_for_uses_the_given_clock_and_the_clients_zone():
    now = "2026-11-23T07:30:00+00:00"
    assert today.today_for({"timezone": "America/Los_Angeles"}, now) == date(2026, 11, 22)
    assert today.today_for({"timezone": "America/New_York"}, now) == date(2026, 11, 23)
    assert today.today_for({"timezone": ""}, now) == date(2026, 11, 22)
    assert today.today_for({}, now) == date(2026, 11, 22)


def tiles(w, actor=None, client=None, features=ON):
    client = client or w.client
    local = today.today_for(w.crm.get_client(w.owner, w.a, client), w.crm._now())
    return today.tiles(w.crm, actor or w.owner, w.a, client, features, local)


def contact(w, n, client=None, **fields):
    fields = {"first_name": f"Person{n}", "email": f"p{n}@x.example"} | fields
    return w.crm.create_contact(w.owner, w.a, client or w.client, **fields)


def test_tiles_count_what_each_tile_says(tmp_path, monkeypatch):
    w = World(tmp_path)   # 10:00 on 2026-11-23 in Los Angeles
    c1, c2, c3, c4, c5 = (contact(w, n) for n in range(1, 6))
    ui.unread_text(w.crm, w.msg, w.a, w.client, c1)                       # unread
    conv2 = ui.unread_text(w.crm, w.msg, w.a, w.client, c2)               # a Sol suggestion, already read
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE conversations SET unread = 0 WHERE id = ?", (conv2,))
    ui.sol_suggestion(w.crm, w.a, w.client, conv2)
    ui.agent_draft(w.crm, w.msg, w.owner, w.a, w.client, c3, monkeypatch)   # a draft, no conversation
    assert ui.conversation_of(w.crm, w.client, c3) is None
    conv4 = ui.unread_text(w.crm, w.msg, w.a, w.client, c4)               # unread and a suggestion: counted once
    ui.sol_suggestion(w.crm, w.a, w.client, conv4)
    conv5 = ui.unread_text(w.crm, w.msg, w.a, w.client, c5)               # read, and its suggestion was already sent
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE conversations SET unread = 0 WHERE id = ?", (conv5,))
    ui.sol_suggestion(w.crm, w.a, w.client, conv5)
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE ai_reply_jobs SET status = 'sent' WHERE conversation_id = ?", (conv5,))
    # calendar: Los Angeles is UTC-8 on 2026-11-23, so the local day runs from 08:00 UTC to 08:00 UTC the next day
    ui.appointment(w.crm, w.a, w.client, c1, "2026-11-23T20:00:00", "requested")
    ui.appointment(w.crm, w.a, w.client, c1, "2026-11-24T05:00:00", "booked")      # 9 pm local, still today
    ui.appointment(w.crm, w.a, w.client, c1, "2026-11-24T09:00:00", "booked")      # 1 am tomorrow
    ui.appointment(w.crm, w.a, w.client, c1, "2026-11-23T07:00:00", "booked")      # 11 pm yesterday
    ui.appointment(w.crm, w.a, w.client, c1, "2026-11-23T21:00:00", "cancelled")
    ui.appointment(w.crm, w.a, w.client, c1, "2026-11-23T22:00:00", "completed")
    # money: two sent invoices of $249, one due yesterday and one undated; paid, draft and void ones do not count
    ui.invoice(w.crm, w.a, w.client, 1001, 24900, "sent", "2026-11-22")
    ui.invoice(w.crm, w.a, w.client, 1002, 24900, "sent", "")
    ui.invoice(w.crm, w.a, w.client, 1003, 5000, "paid", "2026-11-01")
    ui.invoice(w.crm, w.a, w.client, 1004, 5000, "draft", "2026-11-01")
    ui.invoice(w.crm, w.a, w.client, 1005, 5000, "void", "2026-11-01")
    ui.invoice(w.crm, w.a, w.client, 1006, 7700, "sent", "2026-11-23")             # due today is not late yet
    assert tiles(w) == {"answer": 4, "calendar": 2, "customers": 5, "money_owed_cents": 24900 * 2 + 7700, "late": 1}
    # customers: 3 active and 1 archived is 3; the same two invoices give 49800 owed and 1 late (R26)
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    for n in range(3):
        contact(w, 10 + n, client=other)
    gone = contact(w, 20, client=other)
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE contacts SET archived_at = 'now' WHERE id = ?", (gone,))
    ui.invoice(w.crm, w.a, other, 2001, 24900, "sent", "2026-11-22")
    ui.invoice(w.crm, w.a, other, 2002, 24900, "sent", "")
    assert tiles(w, client=other) == {"answer": 0, "calendar": 0, "customers": 3, "money_owed_cents": 49800, "late": 1}
    assert tiles(w)["answer"] == 4   # the other client's rows never leak in


def test_tiles_use_each_clients_own_local_day(tmp_path):
    w = World(tmp_path, now="2026-11-23T07:30:00+00:00")   # 2026-11-22 in Los Angeles, 2026-11-23 in New York
    ny = w.crm.create_client(w.owner, w.a, name="East Co", timezone="America/New_York")
    c = contact(w, 1, client=ny)
    ui.appointment(w.crm, w.a, ny, c, "2026-11-23T15:00:00", "booked")
    ui.appointment(w.crm, w.a, ny, c, "2026-11-22T15:00:00", "booked")
    la = contact(w, 2)
    ui.appointment(w.crm, w.a, w.client, la, "2026-11-23T15:00:00", "booked")
    ui.appointment(w.crm, w.a, w.client, la, "2026-11-22T15:00:00", "booked")
    ui.invoice(w.crm, w.a, w.client, 1, 100, "sent", "2026-11-22")   # due the client's local today: not late
    assert tiles(w, client=ny)["calendar"] == 1
    assert tiles(w)["calendar"] == 1
    assert tiles(w)["late"] == 0


def test_tiles_hide_what_the_member_cannot_use(tmp_path):
    w = World(tmp_path)
    staff = w.staff()
    got = tiles(w, actor=staff)
    assert got["money_owed_cents"] is None and got["late"] is None
    assert got["answer"] == 0 and got["calendar"] == 0 and got["customers"] == 0
    assert tiles(w, features=Features(False, True, True, True, True))["answer"] is None
    assert tiles(w, features=Features(True, False, True, True, True))["calendar"] is None
    off = tiles(w, features=Features(True, True, False, True, True))
    assert off["money_owed_cents"] is None and off["late"] is None
    assert tiles(w)["money_owed_cents"] == 0 and tiles(w)["late"] == 0


def test_sol_and_agent_counts_need_messaging_on(tmp_path, monkeypatch):
    w = World(tmp_path)
    c = contact(w, 1)
    ui.sol_suggestion(w.crm, w.a, w.client, ui.unread_text(w.crm, w.msg, w.a, w.client, c))
    ui.agent_draft(w.crm, w.msg, w.owner, w.a, w.client, contact(w, 2), monkeypatch)
    assert tiles(w)["answer"] == 2
    assert tiles(w, features=Features(False, True, True, True, True))["answer"] is None


@pytest.mark.parametrize("role", ["owner", "admin", "staff"])
@pytest.mark.parametrize("features", [ON, Features(False, True, True, True, True), Features(True, False, True, True, True),
                                      Features(True, True, False, True, True)])
def test_every_tile_shown_has_a_count(tmp_path, role, features):
    w = World(tmp_path)
    actor = w.owner if role == "owner" else member(w.crm, w.a, f"{role}@a.com", role)
    got = tiles(w, actor=actor, features=features)
    keys = {"answer": "answer", "calendar": "calendar", "customers": "customers", "money": "money_owed_cents"}
    shown = [t.key for t in ui_nav.tiles_shown(ROLE_ACTIONS[role], features)]
    for key in shown:
        assert got[keys[key]] is not None
    for key, count_key in keys.items():   # and nothing is counted that is not shown
        if key not in shown:
            assert got[count_key] is None
    assert (got["late"] is None) == (got["money_owed_cents"] is None)


def test_tiles_of_a_hidden_client_are_not_found(tmp_path):
    w = World(tmp_path)
    theirs = w.crm.create_client(w.owner_b, w.b, name="Their Co")
    local = date(2026, 11, 23)
    with pytest.raises(NotFound):
        today.tiles(w.crm, w.owner, w.a, theirs, ON, local)
    other = w.crm.create_client(w.owner, w.a, name="Hidden Co")
    sam = w.staff("sam@a.com")
    w.crm.limit_member(w.a, "sam@a.com", [w.client])
    assert today.tiles(w.crm, sam, w.a, w.client, ON, local)["customers"] == 0
    with pytest.raises(NotFound):
        today.tiles(w.crm, sam, w.a, other, ON, local)


# ---- needs_you (spec sections 4.2, 7 and 8.2; R27) ----

def needs(w, actor=None, ids=None, features=ON, limit=5, setup_row=None):
    return today.needs_you(w.crm, actor or w.owner, w.a, ids if ids is not None else [w.client], features,
                           w.crm._now(), limit=limit, setup_row=setup_row)


def named(w, first, last, n, client=None):
    return contact(w, n, client=client, first_name=first, last_name=last, email=f"{first.lower()}{n}@x.example")


def read(w, conversation_id):
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE conversations SET unread = 0 WHERE id = ?", (conversation_id,))


def out_message(w, conversation_id, actor, at, client=None, status="sent"):
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, status, actor, "
                     "at) VALUES (?, ?, ?, 'sms', 'out', 'Hi', ?, ?, ?)",
                     (w.a, client or w.client, conversation_id, status, actor, at))


def kinds(got):
    return [r["kind"] for r in got["rows"]]


def test_needs_you_new_message_kind(tmp_path, monkeypatch):
    w = World(tmp_path)
    ann = named(w, "Ann", "Lee", 1)
    bob = named(w, "Bob", "Ray", 2)
    cy = named(w, "Cy", "Dunn", 3)
    conv_a = ui.unread_text(w.crm, w.msg, w.a, w.client, ann, "Do you do drains? " + "x" * 100, at="2026-11-23T16:00:00+00:00")
    conv_b = ui.unread_text(w.crm, w.msg, w.a, w.client, bob, "Need a quote", at="2026-11-23T15:00:00+00:00")
    ui.sol_suggestion(w.crm, w.a, w.client, conv_b)
    ui.unread_text(w.crm, w.msg, w.a, w.client, cy, "Hello", at="2026-11-23T14:00:00+00:00")
    ui.agent_draft(w.crm, w.msg, w.owner, w.a, w.client, cy, monkeypatch)
    got = needs(w)
    assert kinds(got) == ["new_message", "sol_reply", "agent_draft"]
    row = got["rows"][0]
    assert row["title"] == "Ann Lee" and row["client_id"] == w.client and row["client_name"] == "Valley Plumbing"
    assert row["detail"] == ("Do you do drains? " + "x" * 100)[:80]
    assert (row["button"], row["endpoint"], row["anchor"]) == ("Answer", "agency_conversation", "#reply")
    assert row["values"] == {"client_id": w.client, "conversation_id": conv_a}
    assert row["icon"]
    assert [r["title"] for r in got["rows"][1:]] == ["Bob Ray", "Cy Dunn"]
    # the oldest message comes first among New message rows
    dan = named(w, "Dan", "Poe", 4)
    ui.unread_text(w.crm, w.msg, w.a, w.client, dan, "Early bird", at="2026-11-23T01:00:00+00:00")
    assert [r["title"] for r in needs(w)["rows"] if r["kind"] == "new_message"] == ["Dan Poe", "Ann Lee"]
    w.msg.get_conversation(w.owner, w.a, w.client, conv_a, mark_read=True)
    assert [r["title"] for r in needs(w)["rows"] if r["kind"] == "new_message"] == ["Dan Poe"]


def test_needs_you_new_message_detail_lines(tmp_path):
    w = World(tmp_path, now="2026-11-23T23:00:00+00:00")   # 3:00 pm in Los Angeles
    texts, missed, answered, online = (named(w, n, "Lee", i) for i, n in enumerate(["Tex", "Mia", "Ana", "Web"], 1))
    ui.unread_text(w.crm, w.msg, w.a, w.client, texts, "z" * 100, at="2026-11-23T21:00:00+00:00")
    conv_m = ui.unread_text(w.crm, w.msg, w.a, w.client, missed, "Call me", at="2026-11-23T21:00:00+00:00")
    ui.missed_call(w.crm, w.a, w.client, conv_m, "missed", at="2026-11-23T22:10:00+00:00")
    conv_a = ui.unread_text(w.crm, w.msg, w.a, w.client, answered, "Call me", at="2026-11-23T21:00:00+00:00")
    ui.missed_call(w.crm, w.a, w.client, conv_a, "answered", at="2026-11-23T22:10:00+00:00")
    with w.crm.transaction() as conn:   # a form or a booking: an unread conversation with no text and no call
        conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, reply_token, last_message_at, unread, "
                     "created_at) VALUES (?, ?, ?, 'tok-web', '2026-11-23T20:00:00+00:00', 1, 'now')",
                     (w.a, w.client, online))
    by = {r["title"]: r["detail"] for r in needs(w)["rows"]}
    assert by["Tex Lee"] == "z" * 80
    assert by["Mia Lee"] == "Missed call at 2:10 pm"
    assert by["Ana Lee"] == "Called at 2:10 pm"
    assert by["Web Lee"] == "Reached out online"


def test_needs_you_draft_rows_open_the_draft(tmp_path, monkeypatch):
    w = World(tmp_path)
    bob = named(w, "Bob", "Ray", 1)
    cy = named(w, "Cy", "Dunn", 2)
    conv_b = ui.unread_text(w.crm, w.msg, w.a, w.client, bob, "Need a quote")
    ui.sol_suggestion(w.crm, w.a, w.client, conv_b)
    ui.agent_draft(w.crm, w.msg, w.owner, w.a, w.client, cy, monkeypatch)
    assert ui.conversation_of(w.crm, w.client, cy) is None
    sol, agent = needs(w)["rows"]
    assert (sol["kind"], sol["button"], sol["endpoint"], sol["anchor"]) == ("sol_reply", "Check and send",
                                                                           "agency_conversation", "#draft")
    assert sol["values"] == {"client_id": w.client, "conversation_id": conv_b} and sol["detail"] == "Need a quote"
    assert (agent["kind"], agent["button"], agent["endpoint"], agent["anchor"]) == ("agent_draft", "Check and send",
                                                                                   "agency_ai_agents", "")
    assert agent["values"] == {"client_id": w.client} and agent["detail"].startswith("Agent draft: ")
    conv_c = ui.unread_text(w.crm, w.msg, w.a, w.client, cy, "Hi")   # now the contact has a conversation
    agent = [r for r in needs(w)["rows"] if r["kind"] == "agent_draft"][0]
    assert (agent["endpoint"], agent["anchor"], agent["values"]) == ("agency_conversation", "#draft",
                                                                    {"client_id": w.client, "conversation_id": conv_c})


def test_needs_you_follows_permissions_and_visibility(tmp_path):
    w = World(tmp_path)
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    ann = named(w, "Ann", "Lee", 1)
    zed = named(w, "Zed", "Fox", 2, client=other)
    ui.unread_text(w.crm, w.msg, w.a, w.client, ann)
    ui.unread_text(w.crm, w.msg, w.a, other, zed)
    assert {r["client_id"] for r in needs(w, ids=[w.client, other])["rows"]} == {w.client, other}
    sam = w.staff("sam@a.com")
    w.crm.limit_member(w.a, "sam@a.com", [w.client])
    assert {r["client_id"] for r in needs(w, actor=sam, ids=[w.client, other])["rows"]} == {w.client}
    assert needs(w, ids=[])["rows"] == []
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE client_accounts SET archived_at = 'now' WHERE id = ?", (other,))
    assert {r["client_id"] for r in needs(w, ids=[w.client, other])["rows"]} == {w.client}
    assert needs(w, features=Features(False, True, True, True, True)) == {"rows": [], "more": 0}
    assert kinds(needs(w, actor=w.agent(["message.read"]))) == ["new_message"]


def test_needs_you_never_lists_other_agencies(tmp_path):
    w = World(tmp_path)
    theirs = w.crm.create_client(w.owner_b, w.b, name="Their Co")
    zed = w.crm.create_contact(w.owner_b, w.b, theirs, first_name="Zed", email="z@x.example")
    ui.unread_text(w.crm, w.msg, w.b, theirs, zed)
    assert needs(w, ids=[theirs])["rows"] == []


def test_needs_you_missed_call_rule(tmp_path):
    w = World(tmp_path)   # 2026-11-23 18:00 UTC
    people = [named(w, n, "Lee", i) for i, n in enumerate(["Amy", "Ben", "Cat", "Dee", "Eve", "Fay"], 1)]
    convs = [ui.unread_text(w.crm, w.msg, w.a, w.client, p, "Hi", at="2026-11-23T10:00:00+00:00") for p in people]
    for conv in convs[:5]:
        read(w, conv)
    amy, ben, cat, dee, eve, fay = convs
    for conv in (amy, ben, cat, dee, fay):
        ui.missed_call(w.crm, w.a, w.client, conv, "missed", at="2026-11-23T17:00:00+00:00")
    ui.missed_call(w.crm, w.a, w.client, eve, "missed", at="2026-11-21T16:00:00+00:00")   # 50 hours ago
    out_message(w, ben, "user:u-sam", "2026-11-23T17:30:00+00:00")       # a member's text answers it
    out_message(w, cat, "system:textback", "2026-11-23T17:00:05+00:00")  # the automatic text back does not
    out_message(w, amy, "system:ai", "2026-11-23T17:20:00+00:00")        # nor does Sol
    out_message(w, cat, "user:u-sam", "2026-11-23T17:45:00+00:00", status="failed")      # a text that never went out
    out_message(w, cat, "user:u-sam", "2026-11-23T17:46:00+00:00", status="cancelled")   # or was stopped
    ui.missed_call(w.crm, w.a, w.client, dee, "answered", at="2026-11-23T17:40:00+00:00", direction="out")   # a call back
    got = needs(w)
    assert kinds(got) == ["new_message", "missed_call", "missed_call"]   # Fay is unread: only a New message row
    assert [r["title"] for r in got["rows"]] == ["Fay Lee", "Amy Lee", "Cat Lee"]
    missed = got["rows"][2]
    assert missed["detail"] == "Missed call at 9:00 am"
    assert (missed["button"], missed["endpoint"], missed["values"]) == (
        "Call back or text", "agency_conversation", {"client_id": w.client, "conversation_id": cat})
    # a voicemail counts like a missed call
    ui.missed_call(w.crm, w.a, w.client, ben, "voicemail", at="2026-11-23T17:50:00+00:00")
    assert sorted(r["title"] for r in needs(w)["rows"] if r["kind"] == "missed_call") == ["Amy Lee", "Ben Lee", "Cat Lee"]


def test_needs_you_undelivered_member_text_does_not_answer_a_missed_call(tmp_path):
    w = World(tmp_path)   # 2026-11-23 18:00 UTC
    amy = named(w, "Amy", "Lee", 1)
    conv = ui.unread_text(w.crm, w.msg, w.a, w.client, amy, "Hi", at="2026-11-23T10:00:00+00:00")
    read(w, conv)
    ui.missed_call(w.crm, w.a, w.client, conv, "missed", at="2026-11-23T17:00:00+00:00")
    out_message(w, conv, "user:u-sam", "2026-11-23T17:30:00+00:00", status="undelivered")   # the carrier gave up
    assert kinds(needs(w)) == ["missed_call"]
    out_message(w, conv, "user:u-sam", "2026-11-23T17:40:00+00:00")   # a text that went out does
    assert kinds(needs(w)) == []


def test_needs_you_late_invoices_and_approvals(tmp_path):
    w = World(tmp_path)   # local today is 2026-11-23
    named(w, "Ann", "Lee", 1)
    inv = ui.invoice(w.crm, w.a, w.client, 1001, 24900, "sent", "2026-11-14")
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE invoices SET to_email = 'ann1@x.example' WHERE id = ?", (inv,))
    ui.invoice(w.crm, w.a, w.client, 1002, 5000, "sent", "")             # no due date: never late
    ui.invoice(w.crm, w.a, w.client, 1003, 5000, "sent", "2026-11-23")   # due today
    ui.invoice(w.crm, w.a, w.client, 1004, 5000, "paid", "2026-11-01")
    ui.invoice(w.crm, w.a, w.client, 1005, 5000, "draft", "2026-11-01")
    ui.invoice(w.crm, w.a, w.client, 1006, 5000, "sent", "2026-11-22")   # one day late, no matching contact
    got = needs(w)
    assert kinds(got) == ["late_invoice", "late_invoice"]
    first, second = got["rows"]
    assert first["title"] == "Invoice 1001" and first["detail"] == "$249.00 for Ann Lee, 9 days late"
    assert (first["button"], first["endpoint"], first["values"]) == (
        "Remind", "agency_invoice", {"client_id": w.client, "invoice_id": inv})
    # no matching contact: never name the business as the one who owes; fall back to the address, or say nothing
    assert second["title"] == "Invoice 1006" and second["detail"] == "$50.00, 1 day late"
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE invoices SET to_email = 'who@x.example' WHERE number = 1006")
    assert needs(w)["rows"][1]["detail"] == "$50.00 for who@x.example, 1 day late"
    # approvals: 6 days old shows, 8 days old does not and is left pending, an agency wide one shows
    with w.crm.transaction() as conn:
        for client_id, created in ((w.client, "2026-11-17T18:00:00+00:00"), (w.client, "2026-11-15T18:00:00+00:00"),
                                   (None, "2026-11-20T18:00:00+00:00")):
            conn.execute("INSERT INTO approvals (agency_id, client_id, actor, action, payload, created_at) "
                         "VALUES (?, ?, 'agent:1', 'contact.import', '{}', ?)", (w.a, client_id, created))
    approvals = [r for r in needs(w, limit=100)["rows"] if r["kind"] == "approval"]
    assert [r["client_id"] for r in approvals] == [w.client, None]
    assert (approvals[0]["detail"], approvals[0]["button"], approvals[0]["endpoint"]) == (
        "Waiting for you to decide", "Decide", "agency_approvals")
    assert [r["status"] for r in w.rows("SELECT status FROM approvals ORDER BY id")] == ["pending"] * 3
    # staff get neither kind, and money off gives no invoice rows
    staff_kinds = kinds(needs(w, actor=w.staff(), limit=100))
    assert "late_invoice" not in staff_kinds and "approval" not in staff_kinds
    off = kinds(needs(w, features=Features(True, True, False, True, True), limit=100))
    assert "late_invoice" not in off and "approval" in off


def test_needs_you_order_limit_and_more(tmp_path, monkeypatch):
    w = World(tmp_path)
    ann, bob, cy, dee, gus = (named(w, n, "Lee", i) for i, n in enumerate(["Ann", "Bob", "Cy", "Dee", "Gus"], 1))
    ui.unread_text(w.crm, w.msg, w.a, w.client, ann, "New", at="2026-11-23T10:00:00+00:00")
    ui.unread_text(w.crm, w.msg, w.a, w.client, gus, "New too", at="2026-11-23T11:00:00+00:00")
    ui.sol_suggestion(w.crm, w.a, w.client, ui.unread_text(w.crm, w.msg, w.a, w.client, bob, "Sol"))
    ui.agent_draft(w.crm, w.msg, w.owner, w.a, w.client, cy, monkeypatch)
    conv = ui.unread_text(w.crm, w.msg, w.a, w.client, dee, "Call")
    read(w, conv)
    ui.missed_call(w.crm, w.a, w.client, conv, "missed", at="2026-11-23T17:00:00+00:00")
    ui.invoice(w.crm, w.a, w.client, 1001, 24900, "sent", "2026-11-14")
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO approvals (agency_id, client_id, actor, action, payload, created_at) "
                     "VALUES (?, ?, 'agent:1', 'contact.import', '{}', '2026-11-22T18:00:00+00:00')", (w.a, w.client))
    # owner's Direction A ruling (P4): late invoices come before approvals
    full = ["new_message", "new_message", "sol_reply", "agent_draft", "missed_call", "late_invoice", "approval"]
    assert kinds(needs(w, limit=100)) == full and needs(w, limit=100)["more"] == 0
    five = needs(w, limit=5)
    assert kinds(five) == full[:5] and five["more"] == 2
    four = needs(w, limit=4)
    assert kinds(four) == full[:4] and four["more"] == 3
    # the Set up row takes one of the limit places (finding 12): 5 rows in all at limit 5; `more` still counts every kind
    # row not shown
    setup = {"kind": "setup", "title": "Set up"}
    with_setup = needs(w, setup_row=setup, limit=5)
    assert kinds(with_setup) == full[:4] + ["setup"] and with_setup["more"] == 3
    assert len(needs(w, setup_row=setup, limit=100)["rows"]) == 8
    empty = World(tmp_path / "empty")
    assert needs(empty, setup_row=setup, limit=5) == {"rows": [setup], "more": 0}


def test_needs_you_one_row_per_conversation_for_a_missed_call(tmp_path, monkeypatch):
    """Phase 1 review, Important 2: a missed call never repeats a Sol reply or agent draft row of the same conversation."""
    w = World(tmp_path)   # 2026-11-23 18:00 UTC
    amy = named(w, "Amy", "Lee", 1)
    conv = ui.unread_text(w.crm, w.msg, w.a, w.client, amy, "Call me back", at="2026-11-23T16:00:00+00:00")
    ui.missed_call(w.crm, w.a, w.client, conv, "missed", at="2026-11-23T17:00:00+00:00")   # 1 hour ago
    ui.sol_suggestion(w.crm, w.a, w.client, conv)
    assert kinds(needs(w)) == ["sol_reply"]
    # an agent draft for a customer who has a conversation: one Agent draft row, no Missed call row
    w2 = World(tmp_path / "agent")
    cy = named(w2, "Cy", "Dunn", 2)
    conv2 = ui.unread_text(w2.crm, w2.msg, w2.a, w2.client, cy, "Hi", at="2026-11-23T16:00:00+00:00")
    read(w2, conv2)
    ui.missed_call(w2.crm, w2.a, w2.client, conv2, "missed", at="2026-11-23T17:00:00+00:00")
    ui.agent_draft(w2.crm, w2.msg, w2.owner, w2.a, w2.client, cy, monkeypatch)
    got = needs(w2)
    assert kinds(got) == ["agent_draft"] and got["rows"][0]["values"]["conversation_id"] == conv2


def counted(w, monkeypatch, **kwargs):
    """``needs`` with every statement and the rows it returned recorded: ``(result, [[sql, rows], ...])``."""
    return ui.count_statements(w.crm.store, monkeypatch, lambda: needs(w, **kwargs))


def rows_from(log, table):
    return sum(n for sql, n in log if f"FROM {table} " in sql + " ")


def test_needs_you_reads_stay_bounded_by_what_is_shown(tmp_path, monkeypatch):
    """Phase 1 review, Important 1: the Home reads what it shows, not the whole history."""
    w = World(tmp_path)   # 2026-11-23 18:00 UTC
    people = [named(w, f"P{n}", "Lee", n) for n in range(1, 13)]
    convs = [ui.unread_text(w.crm, w.msg, w.a, w.client, p, f"First {n}", at=f"2026-11-23T0{n % 10}:00:00+00:00")
             for n, p in enumerate(people[:10])]
    with w.crm.transaction() as conn:   # one long thread: 60 texts, the newest in the middle of the inserts
        for n in range(60):
            minute = 30 if n == 25 else n % 30
            body = "The newest words" if n == 25 else f"Old words {n}"
            conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, status, at) "
                         "VALUES (?, ?, ?, 'sms', 'in', ?, 'received', ?)",
                         (w.a, w.client, convs[0], body, f"2026-11-22T12:{minute:02d}:00+00:00"))
            conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, status, at) "
                         "VALUES (?, ?, ?, 'sms', 'in', ?, 'received', ?)",
                         (w.a, w.client, convs[1], f"More words {n}", f"2026-11-22T11:{n % 60:02d}:00+00:00"))
    with closing(w.crm.store.connect()) as conn:   # the long thread now reads as the oldest unread one
        conn.execute("UPDATE conversations SET last_message_at = '2026-11-20T00:00:00+00:00' WHERE id = ?", (convs[0],))
        conn.execute("UPDATE messages SET at = '2026-11-20T00:00:00+00:00' WHERE conversation_id = ? AND body = 'First 0'",
                     (convs[0],))
    # 40 missed calls from months ago on a read conversation: older than the 48 hour window
    quiet = ui.unread_text(w.crm, w.msg, w.a, w.client, people[10], "Old", at="2026-09-01T10:00:00+00:00")
    read(w, quiet)
    for n in range(40):
        ui.missed_call(w.crm, w.a, w.client, quiet, "missed", at=f"2026-09-{1 + n % 28:02d}T10:00:00+00:00")
    got, log = counted(w, monkeypatch, limit=2)
    assert kinds(got) == ["new_message", "new_message"] and got["more"] == 8
    assert got["rows"][0]["detail"] == "The newest words"   # many messages: still the newest one
    # details are worked out only for the 2 rows shown, one item each, and old missed calls are never read
    assert rows_from(log, "messages") <= 2, log
    assert rows_from(log, "chat_messages") <= 2 and rows_from(log, "calls") <= 2, log
    # late invoices: the contact is joined in the same query, so 1 or 6 late invoices cost the same statements
    one = World(tmp_path / "one")
    named(one, "Ann", "Lee", 1)
    ui.invoice(one.crm, one.a, one.client, 1001, 5000, "sent", "2026-11-14")
    with closing(one.crm.store.connect()) as conn:
        conn.execute("UPDATE invoices SET to_email = 'ann1@x.example'")
    got1, log1 = counted(one, monkeypatch)
    for n in range(5):
        ui.invoice(one.crm, one.a, one.client, 1002 + n, 5000, "sent", "2026-11-15")
    with closing(one.crm.store.connect()) as conn:
        conn.execute("UPDATE invoices SET to_email = 'ann1@x.example'")
    got6, log6 = counted(one, monkeypatch, limit=100)
    assert kinds(got1) == ["late_invoice"] and kinds(got6) == ["late_invoice"] * 6
    assert all(r["detail"].startswith("$50.00 for Ann Lee") for r in got6["rows"])
    assert len(log6) == len(log1), [sql for sql, _n in log6]


# ---- month (spec sections 7 and 8.2; R11; ruling P5) ----

def month(w, actor=None, client=None, features=ON):
    from gambit.results import report
    start, end = report.preset("month", today.today_for(w.crm.get_client(w.owner, w.a, client or w.client), w.crm._now()))
    return today.month(w.crm, actor or w.owner, w.a, client or w.client, features, start, end)


def test_month_numbers(tmp_path):
    from gambit.results import report
    w = World(tmp_path)   # 2026-11-23, November
    c = contact(w, 1)
    contact(w, 2)
    old = contact(w, 3)
    with closing(w.crm.store.connect()) as conn:
        conn.execute("UPDATE contacts SET created_at = '2026-10-30T12:00:00+00:00' WHERE id = ?", (old,))
    mid = "2026-11-10T12:00:00"
    for status in ("booked", "completed", "no_show", "requested", "cancelled"):
        ui.appointment(w.crm, w.a, w.client, c, "2026-12-05T10:00:00", status, created_at=mid, source="manual")
    ui.appointment(w.crm, w.a, w.client, c, "2026-12-05T10:00:00", "booked", created_at="2026-10-31T12:00:00")   # last month
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    ui.appointment(w.crm, w.a, other, contact(w, 9, client=other), "2026-12-05T10:00:00", "booked", created_at=mid)
    ui.payment(w.crm, w.a, w.client, 24900, at="2026-11-12T12:00:00")
    ui.payment(w.crm, w.a, w.client, 5000, at="2026-11-20T12:00:00")
    ui.payment(w.crm, w.a, w.client, 7000, at="2026-10-20T12:00:00")
    ui.payment(w.crm, w.a, other, 9900, at="2026-11-12T12:00:00")
    conv = ui.unread_text(w.crm, w.msg, w.a, w.client, c)
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO review_settings (client_id, agency_id, review_link, message, updated_at) VALUES "
                     "(?, ?, 'https://g.example/r', 'm', 'now')", (w.client, w.a))
        for at in ("2026-11-05T12:00:00", "2026-10-05T12:00:00"):
            conn.execute("INSERT INTO messages (agency_id, client_id, conversation_id, channel, direction, body, status, actor, "
                         "at) VALUES (?, ?, ?, 'sms', 'out', 'Review us https://g.example/r', 'sent', 'user:u', ?)",
                         (w.a, w.client, conv, at))
    got = month(w)
    assert got == {"leads": 2, "booked": 3, "paid_cents": 29900, "reviews_asked": 1}
    start, end = report.preset("month", date(2026, 11, 23))   # the band and Results read the same window (P5)
    numbers = report.build(w.crm, w.owner, w.a, w.client, start=start, end=end)["numbers"]
    assert got["leads"] == numbers["new_contacts"] and got["reviews_asked"] == numbers["reviews_asked"]


def test_month_paid_needs_billing_and_money(tmp_path):
    w = World(tmp_path)
    ui.payment(w.crm, w.a, w.client, 24900, at="2026-11-12T12:00:00")
    assert month(w)["paid_cents"] == 24900
    staff = w.staff()
    assert month(w, actor=staff)["paid_cents"] is None
    assert month(w, features=Features(True, True, False, True, True))["paid_cents"] is None
    assert month(w, actor=staff)["leads"] == 0   # the rest still shows


def test_month_of_a_hidden_client_is_not_found(tmp_path):
    from gambit.results import report
    w = World(tmp_path)
    theirs = w.crm.create_client(w.owner_b, w.b, name="Their Co")
    start, end = report.preset("month", date(2026, 11, 23))
    with pytest.raises(NotFound):
        today.month(w.crm, w.owner, w.a, theirs, ON, start, end)


# ---- setup_steps (spec sections 4.4, 8.3; ruling P9: Features fields passed directly) ----

def steps(w, actor=None, features=ON, rt=None, client=None):
    return today.setup_steps(w.crm, rt, actor or w.owner, w.a, client or w.client, features)


def by_key(found):
    return {s["key"]: s for s in found}


def insert(w, sql, *args):
    with w.crm.transaction() as conn:
        conn.execute(sql, args)


def test_setup_steps_done_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")   # only so the test can make an agent; the steps read Features
    w = World(tmp_path)
    got = steps(w)
    assert [s["key"] for s in got] == ["phone", "email", "booking", "chat", "sol", "agents", "brand"]
    assert [s["word"] for s in got] == ["Phone number", "Email from your domain", "Online booking", "Website chat",
                                        "Sol answers texts and chats", "AI agents", "Your brand"]
    assert not any(s["done"] for s in got)
    # phone: an active number
    insert(w, "INSERT INTO phone_numbers (agency_id, client_id, number, status, created_at) VALUES (?, ?, '+15595550001', "
              "'released', 'now')", w.a, w.client)
    assert not by_key(steps(w))["phone"]["done"]
    w.ready_sms()
    assert by_key(steps(w))["phone"]["done"]
    # email: a verified domain, not a pending one
    insert(w, "INSERT INTO email_domains (agency_id, client_id, domain, status, created_at) VALUES (?, ?, 'a.example', "
              "'pending', 'now')", w.a, w.client)
    assert not by_key(steps(w))["email"]["done"]
    w.ready_email()
    assert by_key(steps(w))["email"]["done"]
    # booking: a slug, plus an active type with an active person of the same client
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    person = ("INSERT INTO calendar_people (agency_id, client_id, name, connect_token, active, created_at) VALUES "
              "(?, ?, ?, ?, ?, 'now')")
    insert(w, person, w.a, w.client, "Sam", "t1", 1)
    insert(w, person, w.a, w.client, "Pat", "t2", 0)
    insert(w, person, w.a, other, "Zed", "t3", 1)
    ids = {r["name"]: r["id"] for r in w.rows("SELECT id, name FROM calendar_people")}
    booking_type = ("INSERT INTO booking_types (agency_id, client_id, slug, name, people, active, created_at) VALUES "
                    "(?, ?, ?, 'Visit', ?, ?, 'now')")
    insert(w, booking_type, w.a, w.client, "off", f"[{ids['Pat']}, {ids['Zed']}]", 1)   # inactive person, other client's person
    insert(w, "UPDATE client_accounts SET slug = 'valley' WHERE id = ?", w.client)
    insert(w, booking_type, w.a, w.client, "gone", f"[{ids['Sam']}]", 0)               # inactive type
    assert not by_key(steps(w))["booking"]["done"]
    insert(w, booking_type, w.a, w.client, "ok", f"[{ids['Sam']}]", 1)
    assert by_key(steps(w))["booking"]["done"]
    insert(w, "UPDATE client_accounts SET slug = '' WHERE id = ?", w.client)
    assert not by_key(steps(w))["booking"]["done"]   # no slug
    # chat
    insert(w, "INSERT INTO capture_settings (client_id, agency_id, chat_on, updated_at) VALUES (?, ?, 0, 'now')", w.client, w.a)
    assert not by_key(steps(w))["chat"]["done"]
    insert(w, "UPDATE capture_settings SET chat_on = 1 WHERE client_id = ?", w.client)
    assert by_key(steps(w))["chat"]["done"]
    # Sol: suggest or answer
    insert(w, "INSERT INTO ai_reply_settings (client_id, agency_id, mode, updated_at) VALUES (?, ?, 'off', 'now')", w.client, w.a)
    assert not by_key(steps(w))["sol"]["done"]
    insert(w, "UPDATE ai_reply_settings SET mode = 'suggest' WHERE client_id = ?", w.client)
    assert by_key(steps(w))["sol"]["done"]
    insert(w, "UPDATE ai_reply_settings SET mode = 'answer' WHERE client_id = ?", w.client)
    assert by_key(steps(w))["sol"]["done"]
    # Agents: an active automation with an AI step
    wf = agents.make_agent(w.crm, w.owner, w.a, w.client, "win_back", "Win back", "Warm and short.", "email", True)
    insert(w, "UPDATE workflows SET active = 0 WHERE id = ?", wf)
    assert not by_key(steps(w))["agents"]["done"]
    insert(w, "UPDATE workflows SET active = 1 WHERE id = ?", wf)
    assert by_key(steps(w))["agents"]["done"]
    # Brand: agency wide, the same for every client
    assert not by_key(steps(w))["brand"]["done"]
    insert(w, "INSERT INTO agency_brand (agency_id, display_name, updated_at) VALUES (?, '', 'now')", w.a)
    assert not by_key(steps(w))["brand"]["done"]
    insert(w, "UPDATE agency_brand SET display_name = 'Acme Marketing' WHERE agency_id = ?", w.a)
    assert by_key(steps(w))["brand"]["done"] and by_key(steps(w, client=other))["brand"]["done"]
    assert not by_key(steps(w, client=other))["phone"]["done"]   # the other client's steps are their own


def test_setup_steps_shown_rules(tmp_path):
    w = World(tmp_path)

    def keys(**kw):
        return [s["key"] for s in steps(w, **kw)]
    every = ["phone", "email", "booking", "chat", "sol", "agents", "brand"]
    assert keys() == every
    assert keys(features=Features(False, True, True, True, True)) == ["booking", "brand"]
    assert keys(features=Features(True, False, True, True, True)) == ["phone", "email", "sol", "agents", "brand"]
    assert keys(features=Features(True, True, True, False, True)) == [k for k in every if k != "sol"]
    assert keys(features=Features(True, True, True, True, False)) == [k for k in every if k != "agents"]
    assert keys(features=Features(True, True, False, True, True)) == every   # money off hides nothing here
    assert keys(actor=w.staff()) == []
    assert keys(actor=member(w.crm, w.a, "admin@a.com", "admin")) == every
    got = by_key(steps(w))
    assert [(k, got[k]["endpoint"], got[k]["anchor"]) for k in every] == [
        ("phone", "agency_messaging", ""), ("email", "agency_messaging", "#m-mail"), ("booking", "agency_booking", ""),
        ("chat", "agency_chat", ""), ("sol", "agency_sol_replies", ""), ("agents", "agency_ai_agents", ""),
        ("brand", "agency_brand", "")]
    assert all({"key", "word", "done", "detail", "endpoint", "anchor"} <= set(s) for s in steps(w))


def test_setup_steps_phone_detail_needs_rt_and_setup_permission(tmp_path, caplog):
    from types import SimpleNamespace
    w = World(tmp_path)
    rt = SimpleNamespace(crm=w.crm, sealer=None)
    assert by_key(steps(w))["phone"]["detail"] == ""   # Home passes rt=None
    insert(w, "INSERT INTO messaging_accounts (client_id, agency_id, subaccount_sid, messaging_service_sid, a2p_status, "
              "updated_at) VALUES (?, ?, 'ACsub', 'MGsvc', 'in_review', 'now')", w.client, w.a)
    assert by_key(steps(w, rt=rt))["phone"]["detail"] == "Texting registration: In review"
    assert steps(w, rt=rt, actor=w.staff()) == []   # no permission, no step, no detail

    def down(*args, **kwargs):
        raise RuntimeError("down")
    bad = SimpleNamespace(crm=SimpleNamespace(_read=down), sealer=None)
    caplog.set_level("WARNING")
    assert by_key(steps(w, rt=bad))["phone"]["detail"] == ""
    assert "Texting status unavailable" in caplog.text


# ---- client_counts, find, the parked Set up words (task 2.3; spec 7) ----

MESSAGING_OFF = Features(False, True, True, True, True)
PER_CLIENT = 12   # measured in task 2.3: 2003 statements for 200 clients (10.0 each); the margin is 2 each


def test_client_counts_waiting_and_setup_left(tmp_path, monkeypatch):
    w = World(tmp_path)
    a_client, b_client = w.client, w.crm.create_client(w.owner, w.a, name="Bright Co")
    people = [w.crm.create_contact(w.owner, w.a, a_client, first_name=f"P{n}", last_name="Lee", email=f"p{n}@x.example")
              for n in range(1, 5)]
    ui.unread_text(w.crm, w.msg, w.a, a_client, people[0])                      # one unread conversation
    sol = ui.unread_text(w.crm, w.msg, w.a, a_client, people[1])                # a Sol suggestion on a second
    ui.sol_suggestion(w.crm, w.a, a_client, sol)
    ui.agent_draft(w.crm, w.msg, w.owner, w.a, a_client, people[2], monkeypatch)   # a draft, no conversation
    read_one = ui.unread_text(w.crm, w.msg, w.a, a_client, people[3])           # read: not counted
    read(w, read_one)
    got = today.client_counts(w.crm, None, w.owner, w.a, [a_client, b_client], ON)
    assert got[a_client]["waiting"] == 3 and got[b_client]["waiting"] == 0
    left = [s for s in today.setup_steps(w.crm, None, w.owner, w.a, a_client, ON) if not s["done"]]
    assert got[a_client]["setup_left"] == len(left) > 0
    staff = today.client_counts(w.crm, None, w.staff(), w.a, [a_client, b_client], ON)
    assert all(v["setup_left"] is None for v in staff.values()) and staff[a_client]["waiting"] == 3
    assert today.client_counts(w.crm, None, w.owner, w.a, [a_client], MESSAGING_OFF)[a_client]["waiting"] is None
    limited = w.staff("lim@a.com")
    w.crm.limit_member(w.a, "lim@a.com", [a_client])
    assert set(today.client_counts(w.crm, None, limited, w.a, [a_client, b_client], ON)) == {a_client}   # B left out
    theirs = w.crm.create_client(w.owner_b, w.b, name="Their Co")
    assert today.client_counts(w.crm, None, w.owner, w.a, [theirs], ON) == {}   # another agency: left out, no error
    assert today.client_counts(w.crm, None, w.owner, w.a, [], ON) == {}
    no_read = w.agent(["contact.create"])
    assert today.client_counts(w.crm, None, no_read, w.a, [a_client], ON)[a_client]["waiting"] is None


def test_client_counts_rt_only_adds_the_phone_line(tmp_path):
    from types import SimpleNamespace
    w = World(tmp_path)
    with w.crm.transaction() as conn:
        conn.execute("INSERT INTO messaging_accounts (client_id, agency_id, subaccount_sid, messaging_service_sid, "
                     "a2p_status, updated_at) VALUES (?, ?, 'ACsub', 'MGsvc', 'in_review', 'now')", (w.client, w.a))
    rt = SimpleNamespace(crm=w.crm, sealer=None)
    assert (today.client_counts(w.crm, rt, w.owner, w.a, [w.client], ON)
            == today.client_counts(w.crm, None, w.owner, w.a, [w.client], ON))


def test_client_counts_reads_stay_bounded(tmp_path, monkeypatch):
    """Spec 17: 200 clients. A fixed number of statements per client that does not grow with conversations or
    workflows (PER_CLIENT was measured in task 2.3)."""
    w = World(tmp_path)
    ids = [w.client] + [w.crm.create_client(w.owner, w.a, name=f"Client {n:03d}") for n in range(199)]
    assert len(ids) == 200
    got, log = ui.count_statements(w.crm.store, monkeypatch, lambda: today.client_counts(w.crm, None, w.owner, w.a, ids, ON))
    assert set(got) == set(ids)
    waiting_reads = [sql for sql, _n in log if "GROUP BY" in sql]
    assert len(waiting_reads) == 1, waiting_reads   # one read for every client's waiting count
    assert len(log) <= PER_CLIENT * 200 + 10, len(log)
    with w.crm.transaction() as conn:   # 20 more conversations and 2 more agents per client
        for cid in ids:
            for _n in range(20):
                contact = conn.execute(
                    "INSERT INTO contacts (agency_id, client_id, first_name, created_by, created_at, updated_at) VALUES (?, ?, 'X', 'u', 'now', "
                    "'now')", (w.a, cid)).lastrowid
                conn.execute("INSERT INTO conversations (agency_id, client_id, contact_id, unread, last_message_at, reply_token, created_at) "
                             "VALUES (?, ?, ?, 1, 'now', ?, 'now')", (w.a, cid, contact, f"t{contact}"))
            for _n in range(2):
                conn.execute("INSERT INTO workflows (agency_id, client_id, name, trigger, steps, active, created_at, "
                             "updated_at) VALUES (?, ?, 'A', 'form', ?, 1, 'now', 'now')",
                             (w.a, cid, '[{"type": "ai_text", "prompt": "x"}]'))
    more, log2 = ui.count_statements(w.crm.store, monkeypatch,
                                     lambda: today.client_counts(w.crm, None, w.owner, w.a, ids, ON))
    assert all(v["waiting"] == 20 for v in more.values())
    assert len(log2) == len(log), (len(log), len(log2))


def test_find_searches_every_visible_client(tmp_path):
    w = World(tmp_path)
    bright = w.crm.create_client(w.owner, w.a, name="Bright Co")
    old = w.crm.create_client(w.owner, w.a, name="Old Co")
    other = w.crm.create_client(w.owner_b, w.b, name="Other Co")
    w.crm.create_contact(w.owner, w.a, w.client, first_name="Ann", last_name="Lee")
    w.crm.create_contact(w.owner, w.a, bright, first_name="Ann", last_name="Ray")
    w.crm.create_contact(w.owner, w.a, old, first_name="Ann", last_name="Old")
    w.crm.create_contact(w.owner_b, w.b, other, first_name="Ann", last_name="Zed")
    w.crm.archive_client(w.owner, w.a, old)
    got = today.find(w.crm, w.owner, w.a, "Ann")
    assert [(r["client_name"], r["contact"]["first_name"] + " " + r["contact"]["last_name"]) for r in got] == [
        ("Bright Co", "Ann Ray"), ("Valley Plumbing", "Ann Lee")]
    assert [r["client_id"] for r in got] == [bright, w.client]
    limited = w.staff("lim@a.com")
    w.crm.limit_member(w.a, "lim@a.com", [w.client])
    assert {r["client_id"] for r in today.find(w.crm, limited, w.a, "Ann")} == {w.client}
    assert today.find(w.crm, w.owner, w.a, "Nobody") == []
    for n in range(25):
        w.crm.create_contact(w.owner, w.a, w.client, first_name="Bea", last_name=f"Cole{n:02d}")
    many = today.find(w.crm, w.owner, w.a, "Bea")
    assert len(many) == 20 and {r["client_name"] for r in many} == {"Valley Plumbing"}
    assert len(today.find(w.crm, w.owner, w.a, "Bea", limit=3)) == 3


def test_texting_words_match_the_messaging_page():
    from gambit.web.messaging_routes import A2P_LABELS
    assert today.TEXTING_WORDS == A2P_LABELS
    assert today.TEXTING_WORDS["waiting_for_code"] == "Waiting for the code" and today.TEXTING_WORDS["rejected"] == "Rejected"


def test_booking_detail_names_what_is_missing(tmp_path):
    w = World(tmp_path)
    insert(w, "INSERT INTO calendar_people (agency_id, client_id, name, connect_token, active, created_at) VALUES "
              "(?, ?, 'Sam', 't1', 1, 'now')", w.a, w.client)
    person = w.rows("SELECT id FROM calendar_people")[0]["id"]

    def booking():
        return by_key(steps(w))["booking"]
    insert(w, "UPDATE client_accounts SET slug = '' WHERE id = ?", w.client)
    assert booking()["detail"] == "Add a person and a booking type" and not booking()["done"]   # nothing yet
    insert(w, "INSERT INTO booking_types (agency_id, client_id, slug, name, people, active, created_at) VALUES "
              "(?, ?, 'visit', 'Visit', ?, 1, 'now')", w.a, w.client, f"[{person}]")
    assert booking()["detail"] == "Choose a web address for booking" and not booking()["done"]   # person and type, no slug
    insert(w, "UPDATE client_accounts SET slug = 'valley' WHERE id = ?", w.client)
    assert booking()["detail"] == "" and booking()["done"]
    insert(w, "UPDATE booking_types SET active = 0")
    assert booking()["detail"] == "Add a person and a booking type" and not booking()["done"]   # slug, no active type


def test_agents_step_is_decided_inside_the_one_read(tmp_path, monkeypatch):
    """Preflight F4: no `agents.agents` call; an active automation with an AI step makes the step done."""
    w = World(tmp_path)

    def boom(*args, **kwargs):
        raise AssertionError("agents.agents called")
    monkeypatch.setattr(agents, "agents", boom)
    assert not by_key(steps(w))["agents"]["done"]
    insert(w, "INSERT INTO workflows (agency_id, client_id, name, trigger, steps, active, created_at, updated_at) VALUES "
              "(?, ?, 'Plain', 'form', '[{\"type\": \"send_email\"}]', 1, 'now', 'now')", w.a, w.client)
    assert not by_key(steps(w))["agents"]["done"]   # active, but no AI step
    insert(w, "INSERT INTO workflows (agency_id, client_id, name, trigger, steps, active, created_at, updated_at) VALUES "
              "(?, ?, 'Ai', 'form', '[{\"type\": \"ai_email\", \"prompt\": \"x\"}]', 0, 'now', 'now')", w.a, w.client)
    assert not by_key(steps(w))["agents"]["done"]   # an AI step, but not active
    insert(w, "UPDATE workflows SET active = 1 WHERE name = 'Ai'")
    assert by_key(steps(w))["agents"]["done"]


# ---------------------------------------------------------------- phase 3a: the Answer page's "Waiting for you" list


def test_waiting_lists_who_waits_with_flags(tmp_path, monkeypatch):
    w = World(tmp_path)
    ann, bob, cy, dee = (named(w, f, "Lee", n) for n, f in enumerate(("Ann", "Bob", "Cy", "Dee"), 1))
    conv_a = ui.unread_text(w.crm, w.msg, w.a, w.client, ann, "Need a plumber")
    conv_b = ui.unread_text(w.crm, w.msg, w.a, w.client, bob, "Can you come?")
    read(w, conv_b)
    ui.sol_suggestion(w.crm, w.a, w.client, conv_b)
    ui.agent_draft(w.crm, w.msg, w.owner, w.a, w.client, cy, monkeypatch)   # no conversation yet
    conv_d = ui.unread_text(w.crm, w.msg, w.a, w.client, dee, "Thanks")
    read(w, conv_d)                                                             # read, nothing waiting: not listed
    got = today.waiting(w.crm, w.owner, w.a, w.client)
    by_name = {r["name"]: r for r in got}
    assert set(by_name) == {"Ann Lee", "Bob Lee", "Cy Lee"}
    assert (by_name["Ann Lee"]["unread"], by_name["Ann Lee"]["sol"], by_name["Ann Lee"]["agent"]) == (True, False, False)
    assert by_name["Ann Lee"]["conversation_id"] == conv_a and by_name["Ann Lee"]["preview"] == "Need a plumber"
    assert (by_name["Bob Lee"]["sol"], by_name["Bob Lee"]["unread"]) == (True, False)
    assert by_name["Cy Lee"]["agent"] is True and by_name["Cy Lee"]["conversation_id"] is None
    assert len(got) == 3


def test_waiting_needs_message_read_and_stays_in_the_client(tmp_path):
    w = World(tmp_path)
    ann = named(w, "Ann", "Lee", 1)
    ui.unread_text(w.crm, w.msg, w.a, w.client, ann, "Hi")
    other = w.crm.create_client(w.owner, w.a, name="Westside Dental")
    assert today.waiting(w.crm, w.owner, w.a, other) == []
    with pytest.raises(NotFound):
        today.waiting(w.crm, w.owner, w.a, 999999)

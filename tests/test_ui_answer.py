"""The Answer page, the conversation and Stop it (UI revamp phase 3a; spec 8.6, 10, R24, R25)."""

from __future__ import annotations

import logging
from contextlib import closing

import pytest
from test_messaging_web import approved_number, env, staff_client, texted_in, world  # noqa: F401 - fixtures

from gambit.crm.service import Actor, Invalid, NotFound

FAR = "2099-01-01T16:00:00"   # 8:00 am in Fresno (UTC-8 in January); any far time works for "waiting" (review M11)


def rows(rt, sql, *args):
    with closing(rt.crm.store.connect()) as conn:
        return [tuple(r) for r in conn.execute(sql, args).fetchall()]


def held_text(world, body="We can come Tuesday.", send_after=FAR):
    """An automatic text held for the morning: queued, its outbox row waiting until send_after."""
    _client, agency, actor, c, rt = world
    approved_number(world)
    conv = texted_in(world)
    contact = rows(rt, "SELECT contact_id FROM conversations WHERE id = ?", conv)[0][0]
    outbox = rt.msg.queue(actor, agency, c, contact, channel="sms", body=body, automatic=True)
    with rt.crm.transaction() as conn:
        conn.execute("UPDATE outbox SET send_after = ? WHERE id = ?", (send_after, outbox))
    message = rows(rt, "SELECT message_id FROM outbox WHERE id = ?", outbox)[0][0]
    return conv, message, outbox


# ---------------------------------------------------------------- 3a.1 stop_waiting


def test_stop_waiting_cancels_the_held_text(env, world):
    _client, agency, actor, c, rt = world
    _conv, message, outbox = held_text(world)
    rt.msg.stop_waiting(actor, agency, c, message)
    assert rows(rt, "SELECT status, error FROM outbox WHERE id = ?", outbox) == [("cancelled", "stopped by a member")]
    assert rows(rt, "SELECT status FROM messages WHERE id = ?", message) == [("cancelled",)]
    assert ("Text stopped",) in rows(rt, "SELECT summary FROM activity WHERE client_id = ?", c)


def test_stop_waiting_too_late_and_scope(env, world):
    _client, agency, actor, c, rt = world
    _conv, message, outbox = held_text(world)
    with rt.crm.transaction() as conn:
        conn.execute("UPDATE outbox SET status = 'sent' WHERE id = ?", (outbox,))
    with pytest.raises(Invalid, match="Too late. It already went out."):
        rt.msg.stop_waiting(actor, agency, c, message)
    with rt.crm.transaction() as conn:
        conn.execute("UPDATE outbox SET status = 'cancelled' WHERE id = ?", (outbox,))
    with pytest.raises(Invalid, match="Already stopped. It will not go."):
        rt.msg.stop_waiting(actor, agency, c, message)
    other = env.svc.create_client(actor, agency, name="Westside Dental")
    with pytest.raises(NotFound):
        rt.msg.stop_waiting(actor, agency, other, message)
    with pytest.raises(NotFound):
        rt.msg.stop_waiting(actor, agency, c, 999999)


def test_staff_may_stop(env, world):
    _client, agency, _actor, c, rt = world
    _conv, message, outbox = held_text(world)
    staff_client(env, agency)
    user = rows(rt, "SELECT user_id FROM members WHERE email = 'sam@agency.com'")[0][0]
    rt.msg.stop_waiting(Actor.user(user), agency, c, message)
    assert rows(rt, "SELECT status FROM outbox WHERE id = ?", outbox) == [("cancelled",)]


# ---------------------------------------------------------------- 3a.2 the route


def stop_url(c, conv, message):
    return f"/agency/c/{c}/inbox/{conv}/messages/{message}/stop"


def test_stop_route_notices_and_refusals(env, world, caplog):
    owner, agency, actor, c, rt = world
    conv, message, outbox = held_text(world)
    got = owner.post(stop_url(c, conv, message), data={"csrf": env.csrf(owner)})
    assert got.status_code == 302 and got.headers["Location"].endswith(f"/agency/c/{c}/inbox/{conv}")
    with owner.session_transaction() as s:
        assert s["agency_notice"] == "Stopped. It will not go."
    with caplog.at_level(logging.INFO):
        owner.post(stop_url(c, conv, message), data={"csrf": env.csrf(owner)})
    with owner.session_transaction() as s:
        assert s["agency_notice"] == "Already stopped. It will not go."   # review I1: never "it went out"
    assert any(r.getMessage() == f"Stop refused for message {message}" for r in caplog.records)
    # a message of another conversation (one that exists: review M9), and another agency: 404
    other_contact = env.svc.create_contact(actor, agency, c, first_name="Bo", phone="+15595550199")
    with rt.crm.transaction() as conn:
        other_conv = rt.msg.conversation_for(conn, agency, c, other_contact)
    assert owner.post(stop_url(c, other_conv, message), data={"csrf": env.csrf(owner)}).status_code == 404
    env.svc.create_agency("Other Agency", "boss@other.com")
    boss = env.signed_in("boss@other.com")
    boss.get("/agency")
    assert boss.post(stop_url(c, conv, message), data={"csrf": env.csrf(boss)}).status_code == 404
    assert owner.post(stop_url(c, conv, message)).status_code in (400, 403)   # no csrf


# ---------------------------------------------------------------- 3a.3 the Answer page


from ui_helpers import card_of, find_card, find_main, hrefs, main_choices, parse, plain_text, rows_in, text_links  # noqa: E402


def answer_page(client, c, query=""):
    got = client.get(f"/agency/c/{c}/inbox{query}")
    assert got.status_code == 200
    return got.get_data(as_text=True)


def filters(html):
    nav = next(n for n in find_main(parse(html)).descendants() if "ui-filters" in n.classes)
    return [(plain_text(a), a.attrs["href"], a.attrs.get("aria-current")) for a in nav.descendants() if a.tag == "a"]


def test_answer_page_filters_and_cards(env, world, monkeypatch):
    import ui_support as ui
    owner, agency, actor, c, rt = world
    approved_number(world)
    conv = texted_in(world, body="Need a plumber")
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    ui.agent_draft(env.svc, rt.msg, actor, agency, c, ann, monkeypatch)
    html = answer_page(owner, c)
    h1 = next(n for n in find_main(parse(html)).descendants() if n.tag == "h1")
    assert plain_text(h1) == "Inbox"   # 2026-12-09: the place is the Inbox
    base = f"/agency/c/{c}/inbox"
    assert filters(html) == [("All", base, "page"), ("Unread", f"{base}?unread=1", None),
                             ("Texts", f"{base}?channel=sms", None), ("Emails", f"{base}?channel=email", None),
                             ("Calls", f"{base}?channel=call", None)]
    waiting = rows_in(card_of(html, "Waiting for you"))
    words = [plain_text(r) for r in waiting]
    assert len(waiting) == 2 and any("New" in w and "Need a plumber" in w for w in words)
    assert any("Agent draft" in w and "Ann Lee" in w for w in words)
    links = hrefs(str(html), within="body")
    assert f"/agency/c/{c}/inbox/{conv}#reply" in links
    assert any(h.startswith(f"/agency/c/{c}/ai-agents") for h in links)   # Ann has no conversation yet
    assert rows_in(card_of(html, "Everyone"))
    assert main_choices(html) <= 3 and len(text_links(html)) <= 2
    assert filters(answer_page(owner, c, "?channel=call"))[4][2] == "page"
    assert find_card(answer_page(owner, c, "?unread=1"), "Waiting for you") is None   # a filter shows Everyone only


def test_answer_page_with_a_sol_draft_opens_the_draft(env, world):
    import ui_support as ui
    owner, agency, _actor, c, rt = world
    approved_number(world)
    conv = texted_in(world)
    ui.sol_suggestion(env.svc, agency, c, conv)
    html = answer_page(owner, c)
    [row] = rows_in(card_of(html, "Waiting for you"))
    assert "Sol wrote" in plain_text(row)
    assert f"/agency/c/{c}/inbox/{conv}#draft" in hrefs(html, within="body")


def test_answer_page_empty_lines(env, world):
    owner, _agency, _actor, c, _rt = world
    html = answer_page(owner, c)
    assert "Nobody is waiting." in plain_text(card_of(html, "Waiting for you"))
    assert "No conversations yet. Texts, emails and calls from customers land here." in plain_text(card_of(html, "Everyone"))


# ---------------------------------------------------------------- 3a.4 the conversation


from ui_helpers import ClickPath, forms  # noqa: E402


def named_texter(env, world):
    """Zed texts in; his contact gets a name and an email, so every channel is open."""
    _owner, agency, actor, c, rt = world
    approved_number(world)
    conv = texted_in(world, body="Need a plumber")
    zed = rows(rt, "SELECT contact_id FROM conversations WHERE id = ?", conv)[0][0]
    env.svc.update_contact(actor, agency, c, zed, first_name="Zed", last_name="Quimby", email="zed@x.example")
    import ui_support as ui
    ui.verified_domain(env.svc, agency, c)
    return conv, zed


def conv_page(client, c, conv):
    got = client.get(f"/agency/c/{c}/inbox/{conv}")
    assert got.status_code == 200
    return got.get_data(as_text=True)


def test_waiting_message_shows_stop_it_in_its_row(env, world):
    owner, _agency, _actor, c, rt = world
    conv, message, _outbox = held_text(world)
    html = conv_page(owner, c, conv)
    thread = next(n for n in find_main(parse(html)).descendants() if n.attrs.get("id") == "thread")
    [row] = [li for li in thread.descendants() if li.tag == "li" and "We can come Tuesday." in plain_text(li)]
    assert "Waiting to send until" in plain_text(row)
    [stop] = [f for f in forms(str(html), f"/agency/c/{c}/inbox/{conv}") if f.action.endswith("/stop")]
    assert stop.action == stop_url(c, conv, message) and [b.words for b in stop.buttons] == ["Stop it"]
    assert any(n.tag == "form" for n in row.descendants())   # the button sits inside the row
    walk = ClickPath(owner).start(f"/agency/c/{c}/inbox/{conv}").submit("Stop it")
    assert walk.presses == 1 and "Stopped. It will not go." in walk.html
    assert "Waiting to send until" not in plain_text(find_main(parse(walk.html)))
    assert rows(rt, "SELECT status FROM outbox WHERE message_id = ?", message) == [("cancelled",)]


def test_one_draft_card_sol_first_then_the_agent(env, world, monkeypatch):
    import ui_support as ui
    owner, agency, actor, c, rt = world
    conv, zed = named_texter(env, world)
    ui.sol_suggestion(env.svc, agency, c, conv, draft="Yes, we do drains.")
    ui.agent_draft(env.svc, rt.msg, actor, agency, c, zed, monkeypatch)
    html = conv_page(owner, c, conv)
    cards = [n for n in find_main(parse(html)).descendants() if n.attrs.get("id") == "draft"]
    assert len(cards) == 1 and "Sol wrote this reply" in plain_text(cards[0])
    assert "1 more draft after this one" in plain_text(cards[0])
    assert "Your agent wrote this" not in html
    [sol] = [f for f in forms(html, "x") if "/sol/" in f.action]
    assert [b.words for b in sol.buttons] == ["Send to Zed", "Skip"]
    walk = ClickPath(owner).start(f"/agency/c/{c}/inbox/{conv}").submit("Skip")
    card = next(n for n in find_main(parse(walk.html)).descendants() if n.attrs.get("id") == "draft")
    assert "Your agent wrote this" in plain_text(card) and "more draft" not in plain_text(card)
    [agent] = [f for f in forms(walk.html, "x") if f.action.endswith("/ai-agents")]
    assert [b.words for b in agent.buttons] == ["Send to Zed", "Skip"]
    assert agent.fields["conversation"] == [str(conv)]


def test_one_reply_form_with_a_channel_choice(env, world):
    owner, _agency, _actor, c, rt = world
    conv, _zed = named_texter(env, world)
    html = conv_page(owner, c, conv)
    reply = next(n for n in find_main(parse(html)).descendants() if n.attrs.get("id") == "reply")
    [form] = [f for f in forms(html, f"/agency/c/{c}/inbox/{conv}") if "body" in f.names and "channel" in f.names]
    radios = [n for n in reply.descendants() if n.tag == "input" and n.attrs.get("type") == "radio"]
    assert [r.attrs["value"] for r in radios] == ["sms", "email"] and "checked" in radios[0].attrs
    words = plain_text(reply)
    assert "Write to Zed" in words and "Subject (for email)" in words and "Text" in words and "Email" in words
    assert [b.words for b in form.buttons] == ["Send to Zed"]
    walk = ClickPath(owner).start(f"/agency/c/{c}/inbox/{conv}").submit("Send to Zed", body="On our way")
    assert walk.presses == 1
    assert ("On our way",) in rows(rt, "SELECT body FROM messages WHERE direction = 'out'")
    got = ClickPath(owner).start(f"/agency/c/{c}/inbox/{conv}").submit("Send to Zed", channel="email", body="Hi")
    assert "An email needs a subject." in got.html
    assert main_choices(html) <= 4 and len(text_links(html)) <= 2


def test_reply_lines_for_closed_channels(env, world):
    owner, _agency, _actor, c, _rt = world
    approved_number(world)
    conv = texted_in(world)   # no email on file
    reply = next(n for n in find_main(parse(conv_page(owner, c, conv))).descendants() if n.attrs.get("id") == "reply")
    assert "Email: not available" in plain_text(reply)
    radios = [n.attrs["value"] for n in reply.descendants() if n.tag == "input" and n.attrs.get("type") == "radio"]
    assert radios == ["sms"]


# ---------------------------------------------------------------- 3a.5 the Calls page


def test_calls_page_filters_and_rows(env, world):
    owner, agency, _actor, c, rt = world
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO calls (agency_id, client_id, twilio_sid, from_number, outcome, recording_sid, at) VALUES "
                     "(?, ?, 'CA1', '+15595550101', 'answered', 'RE1', '2026-11-22T10:00:00'), "
                     "(?, ?, 'CA2', '+15595550102', 'voicemail', '', '2026-11-22T11:00:00')", (agency, c, agency, c))
    html = owner.get(f"/agency/c/{c}/calls").get_data(as_text=True)
    base = f"/agency/c/{c}/calls"
    assert filters(html) == [("All", base, "page"), ("Missed", f"{base}?show=missed", None),
                             ("Answered", f"{base}?show=answered", None), ("Recorded", f"{base}?show=recorded", None)]
    calls = rows_in(find_main(parse(html)))
    assert len(calls) == 2 and "(559) 555-0101" in plain_text(calls[1])
    assert f"/agency/c/{c}/calls/1/recording" in hrefs(html, within="body")
    assert not [n for n in parse(html).descendants() if n.tag == "table"]
    assert main_choices(html) <= 5 and len(text_links(html)) <= 2
    missed = owner.get(f"{base}?show=missed").get_data(as_text=True)
    assert filters(missed)[1][2] == "page" and len(rows_in(find_main(parse(missed)))) == 1
    empty = owner.get(f"{base}?show=answered&page=9").get_data(as_text=True)
    # R20 (review minors 3a M5): old words "No calls yet.", new "No answered calls." (a filter with no calls)
    assert "No answered calls." in plain_text(find_main(parse(empty)))


# ---------------------------------------------------------------- review fixes (3a)


def test_waiting_preview_is_what_the_customer_did(env, world):
    """Review I2 and the screens: the row shows the customer's own last words or call, never our queued reply, and
    never claims an agent wrote something when none did."""
    import ui_support as ui
    owner, agency, actor, c, rt = world
    conv, _message, _outbox = held_text(world, body="Reminder: we come tomorrow.")
    bo = env.svc.create_contact(actor, agency, c, first_name="Bo", last_name="Ray", phone="+15595550199")
    with rt.crm.transaction() as conn:
        bo_conv = rt.msg.conversation_for(conn, agency, c, bo)
        conn.execute("UPDATE conversations SET unread = 1 WHERE id = ?", (bo_conv,))
    ui.missed_call(env.svc, agency, c, bo_conv)
    waiting = {plain_text(r).split(" ")[0]: plain_text(r) for r in rows_in(card_of(answer_page(owner, c), "Waiting for you"))}
    zed = next(v for v in waiting.values() if "Need a plumber" in v or "Reminder" in v)
    assert "Need a plumber" in zed and "Reminder" not in zed
    assert "Missed call" in waiting["Bo"] and "agent" not in waiting["Bo"]


def test_email_without_a_subject_keeps_what_was_typed(env, world):
    """Review I4: the refusal comes back on the page with the words kept, not a redirect that loses them."""
    owner, _agency, _actor, c, _rt = world
    conv, _zed = named_texter(env, world)
    got = owner.post(f"/agency/c/{c}/inbox/{conv}", data={"csrf": env.csrf(owner), "channel": "email", "subject": "",
                                                        "body": "Hi Zed, here is the quote."}, follow_redirects=True)
    assert [r.status_code for r in got.history] == [302] and got.status_code == 200   # the refusal still redirects
    html = got.get_data(as_text=True)
    assert "An email needs a subject." in plain_text(parse(html))
    reply = next(n for n in find_main(parse(html)).descendants() if n.attrs.get("id") == "reply")
    [body] = [n for n in reply.descendants() if n.tag == "textarea"]
    assert plain_text(body) == "Hi Zed, here is the quote."
    [email] = [n for n in reply.descendants() if n.tag == "input" and n.attrs.get("value") == "email"]
    assert "checked" in email.attrs
    again = owner.get(f"/agency/c/{c}/inbox/{conv}").get_data(as_text=True)   # kept for the next page only
    assert "Hi Zed, here is the quote." not in again

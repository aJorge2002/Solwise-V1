"""Customers (UI revamp phase 3c; spec 8.8, 8.12, 10). Fakes only."""

from __future__ import annotations

from contextlib import closing

import pytest
from test_email_list import people, w  # noqa: F401 - fixture (Friday 10:00 in Los Angeles, email ready)

from gambit.automations import campaigns, engine, workflows
from gambit.crm.errors import Forbidden, NotFound

# ---------------------------------------------------------------- 3c.1 campaigns.stop and the send state


def q(w, sql, *args):
    return [tuple(r.values()) for r in w.rows(sql, *args)]


def run(w, sql, *args):
    with closing(w.crm.store.connect()) as conn:
        conn.execute(sql, args)
        conn.commit()


def sent_to_tag(w, tag, subject="Spring sale"):
    return campaigns.send(w.crm, w.owner, w.a, w.client, subject=subject, body="Hi {first_name}.", tag_id=tag)["workflow_id"]


def more_people(w, tag, n):
    for i in range(n):
        contact = w.contact(first_name=f"P{i}", email=f"p{i}@x.example")
        w.crm.set_contact_tags(w.owner, w.a, w.client, contact, [tag])


def test_stop_before_the_engine_ran_stops_every_run(w):
    tag, _ann, _bob = people(w)
    wf = sent_to_tag(w, tag)
    assert campaigns.stop(w.crm, w.owner, w.a, w.client, wf) == {"stopped": 4, "gone": 0}   # all 4 tagged entered (spec 10)
    assert workflows.get_workflow(w.crm, w.owner, w.a, w.client, wf)["active"] == 0
    engine.run_due(w.msg)
    assert q(w, "SELECT COUNT(*) FROM outbox WHERE channel = 'email'") == [(0,)]


def test_stop_cancels_queued_emails_and_counts_the_ones_gone(w):
    tag, _ann, _bob = people(w)
    more_people(w, tag, 2)
    wf = sent_to_tag(w, tag)
    engine.run_due(w.msg)
    rows = [r[0] for r in q(w, "SELECT id FROM outbox WHERE channel = 'email' ORDER BY id")]
    assert len(rows) == 3
    run(w, "UPDATE outbox SET status = 'sent' WHERE id = ?", rows[0])
    assert campaigns.stop(w.crm, w.owner, w.a, w.client, wf) == {"stopped": 2, "gone": 1}
    assert q(w, "SELECT status FROM outbox WHERE channel = 'email' ORDER BY id") == [("sent",), ("cancelled",),
                                                                                       ("cancelled",)]
    assert campaigns.stop(w.crm, w.owner, w.a, w.client, wf) == {"stopped": 0, "gone": 1}


def test_stop_refuses_other_automations_other_clients_and_staff(w):
    tag, _ann, _bob = people(w)
    wf = sent_to_tag(w, tag)
    plain = workflows.add_workflow(w.crm, w.owner, w.a, w.client, name="Email: looks like one", trigger="list",
                                   steps=[{"type": "email", "subject": "a", "body": "b"}, {"type": "wait", "amount": 1,
                                                                                            "unit": "days"}], active=True)
    with pytest.raises(NotFound):
        campaigns.stop(w.crm, w.owner, w.a, w.client, plain)
    other = w.crm.create_client(w.owner, w.a, name="Other Co")
    with pytest.raises(NotFound):
        campaigns.stop(w.crm, w.owner, w.a, other, wf)
    with pytest.raises(Forbidden):
        campaigns.stop(w.crm, w.staff(), w.a, w.client, wf)


def test_past_sends_say_sending_waiting_or_done(w):
    tag, _ann, _bob = people(w)
    wf = sent_to_tag(w, tag)
    [send] = campaigns.past_sends(w.crm, w.owner, w.a, w.client)
    assert (send["state"], send["waiting"]) == ("Sending", True)
    engine.run_due(w.msg)
    run(w, "UPDATE outbox SET send_after = '2099-01-01T16:00:00' WHERE channel = 'email'")
    [send] = campaigns.past_sends(w.crm, w.owner, w.a, w.client)
    assert (send["state"], send["waiting"]) == ("Waiting for the morning", True)
    campaigns.stop(w.crm, w.owner, w.a, w.client, wf)
    [send] = campaigns.past_sends(w.crm, w.owner, w.a, w.client)
    assert (send["state"], send["waiting"]) == ("Done", False)


# ---------------------------------------------------------------- 3c.2 Email a list page (spec 8.12, 10)

from test_email_list import env, post, site  # noqa: E402,F401 - fixtures (Ann can get email, Bob opted out)
from test_agency_web import text  # noqa: E402
from ui_helpers import card_of, forms, main_choices, parse, plain_text  # noqa: E402


def test_email_a_list_tags_are_links_and_the_send_asks_with_the_count(env, site):
    client, _agency, _actor, c, tag = site
    page = text(client.get(f"/agency/c/{c}/email-list"))
    filters = [n for n in parse(page).descendants() if "ui-filters" in (n.attrs.get("class") or "").split()]
    assert filters and f'href="/agency/c/{c}/email-list?tag={tag}"' in page
    assert "Yes, send to" not in page and "Pick a tag to see who gets it." in plain_text(card_of(page, "Email a list"))
    picked = text(client.get(f"/agency/c/{c}/email-list?tag={tag}"))
    assert 'aria-current="page"' in picked
    words = plain_text(card_of(picked, "Email a list"))
    assert "Email 1 person with the tag Past customers now?" in words
    [form] = [f for f in forms(picked, f"/agency/c/{c}/email-list") if f.method == "post" and "subject" in f.fields]
    assert form.fields["tag_id"] == [str(tag)] and [b.words for b in form.buttons] == ["Yes, send to 1"]
    assert main_choices(picked) <= 5


def test_stop_sending_from_the_page(env, site):
    client, agency, _actor, c, tag = site
    post(env, client, f"/agency/c/{c}/email-list", subject="Spring sale", body="Hi {first_name}", tag_id=str(tag))
    wf = env.svc.store.connect().execute("SELECT id FROM workflows").fetchone()[0]
    page = text(client.get(f"/agency/c/{c}/email-list"))
    past = plain_text(card_of(page, "Past sends"))
    assert "Spring sale" in past and "Sending" in past and "Stop sending" in past
    got = post(env, client, f"/agency/c/{c}/email-list", op="stop", workflow=str(wf))
    assert got.status_code == 302
    page = text(client.get(f"/agency/c/{c}/email-list"))
    assert "Stopped. 2 emails did not go." in page
    assert "Stop sending" not in plain_text(card_of(page, "Past sends")) and "Done" in plain_text(card_of(page, "Past sends"))
    post(env, client, f"/agency/c/{c}/email-list", op="stop", workflow=str(wf))
    assert "Nothing was waiting. All of it had gone." in text(client.get(f"/agency/c/{c}/email-list"))
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert post(env, staff, f"/agency/c/{c}/email-list", op="stop", workflow=str(wf)).status_code == 404


# ---------------------------------------------------------------- 3c.3 Customers page (spec 8.8)

from test_ui_home import menv, world  # noqa: E402,F401 - fixtures (demo messaging; capture on)
from ui_helpers import find_main  # noqa: E402


def details_named(html, summary):
    for n in find_main(parse(html)).descendants():
        if n.tag == "details":
            s = next((k for k in n.descendants() if k.tag == "summary"), None)
            if s is not None and plain_text(s) == summary:
                return n
    raise AssertionError(f"no <details> {summary!r}")


def test_customers_page_parts_copy_and_ops(menv, world):
    owner, agency, actor, c, _rt = world
    menv.svc.create_tag(actor, agency, c, name="Past customers")
    for first in ("Ann", "Bo"):
        menv.svc.create_contact(actor, agency, c, first_name=first, last_name="Lee", email=f"{first.lower()}@x.example")
    html = owner.get(f"/agency/c/{c}/contacts").get_data(as_text=True)
    h1 = next(n for n in find_main(parse(html)).descendants() if n.tag == "h1")
    assert plain_text(h1) == "Customers"
    add = card_of(html, "Add a customer")
    [new] = [f for f in forms(html, f"/agency/c/{c}/contacts") if f.action.endswith("/contacts/new")]
    assert {"first_name", "last_name", "phone", "email", "company"} <= set(new.fields) and [b.words for b in new.buttons] == ["Add"]
    assert plain_text(add)
    [find] = [f for f in forms(html, f"/agency/c/{c}/contacts") if f.fields.get("op") == ["search"]]
    assert {"q", "tag", "consent"} <= set(find.fields) and [b.words for b in find.buttons] == ["Find", "Filter"]
    more_ways = plain_text(details_named(html, "More ways to find"))
    assert "Tag" in more_ways and "Consent" in more_ways and "Archived too" in more_ways
    assert "2 people" in plain_text(find_main(parse(html)))
    [bulk] = [f for f in forms(html, f"/agency/c/{c}/contacts") if "add_tag" in f.fields]
    assert {"add_tag", "remove_tag", "back"} <= set(bulk.fields) and [b.words for b in bulk.buttons] == ["Apply to ticked"]
    assert "Archive them" in plain_text(details_named(html, "Change the ticked ones"))
    more = plain_text(details_named(html, "More"))
    assert "Export CSV" in more and "Bring in a list" in more and "Tags and fields" in more
    assert "Ann Lee" in plain_text(find_main(parse(html))) and "ann@x.example" in html
    assert "Show everyone" not in html
    assert main_choices(html) <= 4


def test_customers_empty_and_show_everyone(menv, world):
    owner, agency, actor, c, _rt = world
    html = owner.get(f"/agency/c/{c}/contacts").get_data(as_text=True)
    assert "No one yet. The customers you add or import show here." in plain_text(find_main(parse(html)))
    owner.post(f"/agency/c/{c}/contacts", data={"csrf": menv.csrf(owner), "op": "search", "q": "zed"})
    html = owner.get(f"/agency/c/{c}/contacts").get_data(as_text=True)
    assert "Show everyone" in html and "No one matches." in plain_text(find_main(parse(html)))


# ---------------------------------------------------------------- 3c.4 contact page (spec 8.8, 10)


def test_contact_page_has_five_cards_and_every_action(menv, world):
    owner, agency, actor, c, _rt = world
    from test_ui_calendar import bookable
    bookable(menv, world)   # 3c review I3: the Book a time card needs an active booking type
    menv.svc.create_tag(actor, agency, c, name="VIP")
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    html = owner.get(f"/agency/c/{c}/contacts/{ann}").get_data(as_text=True)
    main = find_main(parse(html))
    cards = [plain_text(next(k for k in n.descendants() if k.tag == "h2")) for n in main.descendants()
             if "ui-card" in (n.attrs.get("class") or "").split()]
    assert cards == ["Book a time", "Write to them", "Notes", "Details"], cards   # 2026-12-09: recent activity first
    assert "VIP" in plain_text(details_named(html, "Tags and more"))
    base = f"/agency/c/{c}/contacts/{ann}"
    actions = {f.action: f for f in forms(html, base)}
    assert [b.words for b in actions[base].buttons] == ["Save"] and "first_name" in actions[base].fields
    assert f"{base}/note" in actions and f"{base}/consent" in actions
    assert f"/agency/c/{c}/pipeline" in actions and actions[f"/agency/c/{c}/pipeline"].fields["op"] == ["add"]
    assert actions[f"{base}/archive"].fields["archived"] == ["1"] and f"{base}/delete" in actions
    assert f'href="/agency/c/{c}/book?contact={ann}"' in html
    more = plain_text(details_named(html, "More"))
    for word in ("Consent", "Deals", "History", "Archive", "Delete for good"):
        assert word in more, word
    assert main_choices(html) <= 6


def test_archiving_a_contact_confirms_then_offers_undo(menv, world):
    owner, agency, actor, c, _rt = world
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee")
    html = owner.get(f"/agency/c/{c}/contacts/{ann}").get_data(as_text=True)
    assert "Archive Ann Lee? You can bring them back later." in plain_text(details_named(html, "Archive"))
    owner.post(f"/agency/c/{c}/contacts/{ann}/archive", data={"csrf": menv.csrf(owner), "archived": "1"})
    page = owner.get(f"/agency/c/{c}/contacts/{ann}").get_data(as_text=True)
    assert "Archived." in page and ">Undo<" in page.replace("<span>", "").replace("</span>", "")


# ---------------------------------------------------------------- 3c.5 Bring in a list, Tags and fields, Deals


def h1_of(html):
    return plain_text(next(n for n in find_main(parse(html)).descendants() if n.tag == "h1"))


def test_bring_in_a_list_keeps_its_two_steps(menv, world):
    import io
    owner, agency, actor, c, _rt = world
    html = owner.get(f"/agency/c/{c}/import").get_data(as_text=True)
    assert h1_of(html) == "Bring in a list"
    [up] = [f for f in forms(html, f"/agency/c/{c}/import") if f.method == "post"]
    assert "file" in up.names and [b.words for b in up.buttons] == ["Check the file"]
    assert 'enctype="multipart/form-data"' in html
    got = owner.post(f"/agency/c/{c}/import", data={"csrf": menv.csrf(owner), "file": (io.BytesIO(
        b"Name,Email\r\nAnn Lee,ann@x.com\r\n"), "list.csv")}, content_type="multipart/form-data")
    page = got.get_data(as_text=True)
    [confirm] = [f for f in forms(page, f"/agency/c/{c}/import") if f.action.endswith("/import/confirm")]
    assert {"token", "map_0", "map_1"} <= set(confirm.fields) and [b.words for b in confirm.buttons] == ["Import"]
    assert "Choose another file" in plain_text(find_main(parse(page))) and "1 new" in page


def test_tags_and_fields_confirm_deletes(menv, world):
    owner, agency, actor, c, _rt = world
    menv.svc.create_tag(actor, agency, c, name="VIP")
    menv.svc.create_field(actor, agency, c, key="size", label="Size", type="text")
    html = owner.get(f"/agency/c/{c}/settings").get_data(as_text=True)
    assert h1_of(html) == "Tags and fields"
    ops = sorted(f.fields["op"][0] for f in forms(html, f"/agency/c/{c}/settings") if "op" in f.fields)
    assert ops == ["field_create", "field_delete", "tag_create", "tag_delete"]
    assert "Delete the tag VIP? It comes off 0 customers." in plain_text(details_named(html, "Delete VIP"))
    assert "Delete the field Size? Its values come off every customer." in plain_text(details_named(html, "Delete Size"))


def test_deals_page_keeps_add_move_and_stages(menv, world):
    owner, agency, actor, c, _rt = world
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee")
    owner.post(f"/agency/c/{c}/pipeline", data={"csrf": menv.csrf(owner), "op": "add", "contact_id": str(ann),
                                               "title": "Water heater", "value": "1250"})
    html = owner.get(f"/agency/c/{c}/pipeline").get_data(as_text=True)
    assert h1_of(html) == "Deals"
    ops = sorted({f.fields["op"][0] for f in forms(html, f"/agency/c/{c}/pipeline") if "op" in f.fields})
    assert ops == ["add", "move", "stages"]
    text_ = plain_text(find_main(parse(html)))
    assert "Water heater" in text_ and "$1,250" in text_ and "Ann Lee" in text_ and "Change the stages" in text_


def test_the_send_confirm_uses_the_go_style(env, site):
    client, _agency, _actor, c, tag = site
    page = text(client.get(f"/agency/c/{c}/email-list?tag={tag}"))
    assert '<details class="ui-confirm ui-confirm--go">' in page


# ---------------------------------------------------------------- 3c review fixes (I1 to I4)


def test_review_i1_enter_in_the_subject_sends_nothing(env, site):
    client, _agency, _actor, c, tag = site
    root = parse(text(client.get(f"/agency/c/{c}/email-list?tag={tag}")))
    [form] = [n for n in root.descendants() if n.tag == "form" and any(
        k.attrs.get("name") == "subject" for k in n.descendants())]
    first = next(n for n in form.descendants() if n.tag == "button")
    assert "disabled" in first.attrs and first.attrs.get("name") is None


def test_review_i2_stop_sending_sits_in_its_own_row(env, site):
    client, _agency, _actor, c, tag = site
    for subject in ("Spring sale", "Fall sale"):
        post(env, client, f"/agency/c/{c}/email-list", subject=subject, body="Hi {first_name}", tag_id=str(tag))
    root = parse(text(client.get(f"/agency/c/{c}/email-list")))
    rows = [n for n in root.descendants() if n.tag == "li" and "ui-row" in (n.attrs.get("class") or "").split()]
    for subject in ("Spring sale", "Fall sale"):
        [row] = [r for r in rows if subject in plain_text(r)]
        assert "Stop sending" in plain_text(row)
        assert any(k.tag == "a" and "/automations/" in (k.attrs.get("href") or "") for k in row.descendants())


def test_review_i3_no_book_a_time_card_without_a_booking_type(menv, world):
    owner, agency, actor, c, _rt = world
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee")
    html = owner.get(f"/agency/c/{c}/contacts/{ann}").get_data(as_text=True)
    assert "/book?contact=" not in html
    cap = menv.app.config["CAPTURE"]
    pat = cap.add_person(actor, agency, c, name="Pat Plumber", email="pat@valley.example",
                         hours={"mon": [["09:00", "17:00"]]})
    cap.add_type(actor, agency, c, name="Free estimate", minutes=60, people=[pat])
    html = owner.get(f"/agency/c/{c}/contacts/{ann}").get_data(as_text=True)
    assert f"/book?contact={ann}" in html


def test_review_i4_run_key_lookups_use_the_outbox_key_index(w):
    from gambit.automations import engine
    with closing(w.crm.store.connect()) as conn:
        for sql in (campaigns.RUN_ROWS_SQL, engine.QUEUED_FOR_RUN_SQL):
            plan = " ".join(str(tuple(r)) for r in conn.execute("EXPLAIN QUERY PLAN " + sql, ("wf:1:", "wf:1;")))
            assert "outbox_key" in plan, (sql, plan)

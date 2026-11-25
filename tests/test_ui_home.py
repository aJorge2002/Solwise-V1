"""ui.css loads last on agency pages and the old frame is marked (UI revamp phase 1, task 1.5); the About page (1.13);
the client Home (1.14)."""

from __future__ import annotations

import os
import re
from contextlib import closing
from datetime import UTC, datetime

import pytest
import ui_support as ui
from flask import url_for
from test_agency_web import AgencyEnv
from test_messaging_web import approved_number, staff_client, texted_in
from ui_helpers import ClickPath, _links, forms, hrefs, main_choices, parse, plain_text, text_links, visible_text

from gambit.crm import today
from gambit.crm.today import Features


@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path)


@pytest.fixture
def owner(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    return client, agency, actor


def head_of(html: str) -> str:
    return html.split("</head>")[0]


def test_agency_pages_load_ui_css_last(owner):
    client, _agency, _actor = owner
    head = head_of(client.get("/agency").get_data(as_text=True))
    assert "/static/ui.css" in head
    assert head.index("/static/product.css") < head.index("/static/ui.css")
    assert head.count("/static/ui.css") == 1
    sheets = [n.attrs["href"] for n in parse(head).descendants() if n.tag == "link" and n.attrs.get("rel") == "stylesheet"]
    assert sheets[-1].split("?")[0].endswith("/static/ui.css")


def test_old_agency_frame_is_marked(env, owner):
    client, agency, actor = owner
    made = env.svc.create_client(actor, agency, name="Acme")
    html = client.get(f"/agency/c/{made}/about").get_data(as_text=True)
    nodes = list(parse(html).descendants())
    header = [n for n in nodes if n.tag == "header" and "wk-head" in n.classes]
    menu = [n for n in nodes if n.tag == "nav" and "ag-tabs" in n.classes]
    assert header and "ui-frame" in header[0].classes
    assert menu and "ui-frame" in menu[0].classes
    menu_links = {n.attrs["href"] for n in menu[0].descendants() if n.tag == "a"}
    assert menu_links
    assert not menu_links & set(text_links(html))


def test_workspace_pages_do_not_load_ui_css(owner):
    client, _agency, _actor = owner
    html = client.get("/workspace").get_data(as_text=True)
    assert "/static/ui.css" not in html


# ---------------------------------------------------------------- task 1.13: the About page and the old menu


def about_of(env, owner, name="Acme"):
    client, agency, actor = owner
    made = env.svc.create_client(actor, agency, name=name)
    return client, agency, actor, made


def test_about_page_keeps_every_overview_form(env, owner):
    client, agency, actor, made = about_of(env, owner)
    env.svc.add_checklist_item(actor, agency, made, phase="free_week", title="Call them")
    about = f"/agency/c/{made}/about"
    html = client.get(about).get_data(as_text=True)
    found = forms(html, about)
    base = f"/agency/c/{made}"

    def has(action, **fields):
        return any(f.action == action and all(v in f.fields.get(k, []) for k, v in fields.items()) for f in found)

    def has_name(action, name):
        return any(f.action == action and name in f.names for f in found)

    assert any(f.action == base and {"name", "website", "phone", "address", "timezone"} <= f.names
               and f.fields.get("op") is None for f in found)
    assert has(base, op="invite_app")
    assert has_name(f"{base}/phase", "phase")
    assert any(f.action.startswith(f"{base}/checklist/") for f in found)
    assert any(f.action == f"{base}/checklist" and "title" in f.names for f in found)
    assert has("/agency/templates", op="apply")
    assert has("/agency/templates", op="create")
    assert any(f.action == f"{base}/archive" and f.fields.get("archived") != ["0"] for f in found)
    assert has_name(f"{base}/delete", "confirm_name")
    assert not any(f.fields.get("archived") == ["0"] for f in found)
    env.svc.archive_client(actor, agency, made, archived=True)
    found = forms(client.get(about).get_data(as_text=True), about)
    assert any(f.action == f"{base}/archive" and f.fields.get("archived") == ["0"] for f in found)


def test_about_forms_come_back_to_about(env, owner):
    client, agency, actor, made = about_of(env, owner)
    env.svc.add_checklist_item(actor, agency, made, phase="free_week", title="Call them")
    about = f"/agency/c/{made}/about"
    base = f"/agency/c/{made}"
    found = forms(client.get(about).get_data(as_text=True), about)
    details = next(f for f in found if f.action == base and "website" in f.names and "op" not in f.names)
    tick = next(f for f in found if f.action.startswith(f"{base}/checklist/"))
    assert details.fields["back"] == [about]
    assert tick.fields["back"] == [about + "#checklist"]

    def where(response):
        """The redirect's path plus fragment, without the scheme and host."""
        from urllib.parse import urlsplit
        parts = urlsplit(response.headers["Location"])
        return parts.path + (f"#{parts.fragment}" if parts.fragment else "")

    response = client.post(base, data={k: v[0] for k, v in details.fields.items()})
    assert response.status_code == 302 and where(response) == about
    assert "Saved." in client.get(about).get_data(as_text=True)
    response = client.post(tick.action, data={k: v[0] for k, v in tick.fields.items()})
    assert where(response) == about + "#checklist"
    # without back they land where they land today
    plain = {k: v[0] for k, v in details.fields.items() if k != "back"}
    assert where(client.post(base, data=plain)) == base
    plain = {k: v[0] for k, v in tick.fields.items() if k != "back"}
    assert where(client.post(tick.action, data=plain)) == base + "#checklist"


def test_about_is_private_and_scoped(env, owner):
    client, agency, actor, made = about_of(env, owner)
    about = f"/agency/c/{made}/about"
    assert env.app.test_client().get(about).status_code == 302
    assert "/login" in env.app.test_client().get(about).headers["Location"]
    other = env.svc.create_agency("Other", "boss@other.com")
    boss_client = env.signed_in("boss@other.com")
    boss = env.owner_actor(boss_client, "boss@other.com")
    foreign = env.svc.create_client(boss, other, name="Secret Co")
    response = client.get(f"/agency/c/{foreign}/about")
    assert response.status_code == 404 and "Secret Co" not in response.get_data(as_text=True)
    response = client.get(about)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert "About Acme" in response.get_data(as_text=True)
    env.svc.invite_client_user(actor, agency, made, "pat@valley.example")
    pat = env.signed_in("pat@valley.example")
    sent = pat.get(about)
    assert sent.status_code == 302 and sent.headers["Location"].endswith("/app")
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    page = staff.get(about)
    html = page.get_data(as_text=True)
    assert page.status_code == 200
    assert "Copy in a template" in html and "Save this setup as a template" not in html


def test_old_menu_says_home_and_about(env, owner):
    client, _agency, _actor, made = about_of(env, owner)
    for url in (f"/agency/c/{made}", f"/agency/c/{made}/about"):
        html = client.get(url).get_data(as_text=True)
        menu = next(n for n in parse(html).descendants() if n.tag == "nav" and "ag-tabs" in n.classes)
        links = [(" ".join("".join(x for x in a.children if isinstance(x, str)).split()), a.attrs["href"], a.attrs.get("aria-current"))
                 for a in menu.descendants() if a.tag == "a"]
        words = [w for w, _h, _c in links]
        assert "Overview" not in words
        assert words[:2] == ["Home", "About"]
        assert links[0][1] == f"/agency/c/{made}" and links[1][1] == f"/agency/c/{made}/about"
        current = [w for w, _h, c in links if c == "page"]
        assert current == (["Home"] if url.endswith(str(made)) else ["About"])


# ---------------------------------------------------------------- task 1.14: the client Home


@pytest.fixture
def menv(tmp_path):
    """Demo messaging: messaging, capture (fake Google) and money (fake Stripe) are all on."""
    from cryptography.fernet import Fernet
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(menv):
    agency = menv.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = menv.signed_in("owner@agency.com")
    actor = menv.owner_actor(client, "owner@agency.com")
    c = menv.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    return client, agency, actor, c, menv.app.config["MESSAGING_RUNTIME"]


def urls(env, endpoint, **values):
    with env.app.test_request_context():
        return url_for(endpoint, **values)


def nodes_of(html):
    return list(parse(html).descendants())


def card(html, heading):
    """The ui-card whose h2 reads heading, or None."""
    for node in nodes_of(html):
        if "ui-card" in node.classes and any(h.tag == "h2" and plain_text(h) == heading for h in node.descendants()):
            return node
    return None


def tiles_of(html):
    """(word, count, href) of each tile."""
    out = []
    for node in nodes_of(html):
        if "ui-tile" in node.classes:
            word = next(plain_text(n) for n in node.descendants() if "ui-tile-word" in n.classes)
            count = next(plain_text(n) for n in node.descendants() if "ui-pill" in n.classes)
            out.append((word, count, node.attrs["href"]))
    return out


def rows_of(html):
    """(title, sub, button words, button href) of each Needs you row."""
    found = card(html, "Needs you")
    if found is None:
        return []
    out = []
    for row in found.descendants():
        if "ui-row" in row.classes:
            title = next((plain_text(n) for n in row.descendants() if "ui-row-title" in n.classes), "")
            sub = next((plain_text(n) for n in row.descendants() if "ui-row-sub" in n.classes), "")
            button = next(n for n in row.descendants() if "ui-button" in n.classes)
            out.append((title, sub, plain_text(button), button.attrs.get("href")))
    return out


def link_of(html, words):
    return [href for text, href in _links(html, "body") if text == words]


def has_meter(html):
    return any(n.tag == "meter" for n in nodes_of(html))


def now_utc_naive():
    return datetime.now(UTC).replace(tzinfo=None).isoformat(timespec="seconds")


def test_home_shows_tiles_needs_you_this_month_and_set_up(menv, world):
    client, agency, actor, c, _rt = world
    approved_number(world)
    texted_in(world)   # one unread conversation and one contact
    other = menv.svc.create_contact(actor, agency, c, first_name="Bo", last_name="Ray", email="bo@x.example")
    ui.appointment(menv.svc, agency, c, other, now_utc_naive())
    ui.invoice(menv.svc, agency, c, 1001, 49800, "sent", "2026-01-02")
    response = client.get(f"/agency/c/{c}")
    html = response.get_data(as_text=True)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    words = visible_text(html)
    assert tiles_of(html) == [
        ("Answer", "1 waiting", urls(menv, "agency_inbox", client_id=c)),
        ("Calendar", "1 today", urls(menv, "agency_appointments", client_id=c)),
        ("Customers", "2 people", urls(menv, "agency_contacts", client_id=c)),
        ("Money", "$498 owed, 1 late", urls(menv, "agency_billing", client_id=c)),
    ]
    assert card(html, "Needs you") is not None
    month = card(html, "This month")
    assert month is not None
    for word in ("Leads", "Booked", "Paid", "Reviews asked"):
        assert word in plain_text(month)
    assert link_of(html, "See all results") == [urls(menv, "agency_report", client_id=c)]
    features = Features(messaging=True, capture=True, money=True, ai_replies=False, ai_agents=False)
    steps = today.setup_steps(menv.svc, None, actor, agency, c, features)
    done = sum(s["done"] for s in steps)
    first_left = next(s for s in steps if not s["done"])
    assert 0 < done < len(steps)
    assert f"{done} of {len(steps)} done" in words and has_meter(html)
    setup = rows_of(html)[-1]
    assert setup[0] == "Set up" and setup[2] == f"Next: {first_left['word']}"
    assert "Nothing needs you right now." not in words
    # staff: no Money tile, no Set up row, no Paid; every shown tile has a count (P13)
    staff = staff_client(menv, agency)
    html = staff.get(f"/agency/c/{c}").get_data(as_text=True)
    assert [w for w, _n, _h in tiles_of(html)] == ["Answer", "Calendar", "Customers"]
    assert all(n for _w, n, _h in tiles_of(html))
    assert "Paid" not in plain_text(card(html, "This month"))
    assert "Set up" not in [r[0] for r in rows_of(html)] and not has_meter(html)


def test_home_empty_words_and_zero_counts(menv, world):
    client, agency, _actor, c, _rt = world
    staff = staff_client(menv, agency)
    html = staff.get(f"/agency/c/{c}").get_data(as_text=True)
    assert [n for _w, n, _h in tiles_of(html)] == ["All answered", "None today", "No one yet"]
    assert "Nothing needs you right now." in visible_text(html)
    html = client.get(f"/agency/c/{c}").get_data(as_text=True)
    assert tiles_of(html)[-1][1] == "All paid"


def test_home_new_message_row_comes_first_and_opens_the_conversation(menv, world):
    client, agency, _actor, c, _rt = world
    approved_number(world)
    invoice = ui.invoice(menv.svc, agency, c, 1001, 24900, "sent", "2026-01-02")   # an older late invoice row
    conv = texted_in(world, body="Need a plumber today")
    html = client.get(f"/agency/c/{c}").get_data(as_text=True)
    rows = rows_of(html)
    answer = urls(menv, "agency_conversation", client_id=c, conversation_id=conv) + "#reply"
    assert rows[0][1:] == ("Need a plumber today", "Answer", answer)
    assert rows[1][0] == "Invoice 1001" and rows[1][2] == "Remind"
    assert rows[1][3] == urls(menv, "agency_invoice", client_id=c, invoice_id=invoice)   # P20: a plain link
    page = client.get(answer.split("#")[0]).get_data(as_text=True)
    assert 'id="reply"' in page and 'id="draft"' not in page
    ui.sol_suggestion(menv.svc, agency, c, conv)
    page = client.get(answer.split("#")[0]).get_data(as_text=True)
    assert 'id="reply"' in page and page.count('id="draft"') == 1   # P11
    html = client.get(f"/agency/c/{c}").get_data(as_text=True)
    assert rows_of(html)[0][2:] == ("Check and send", answer.replace("#reply", "#draft"))


def test_home_needs_all_shows_every_row(menv, world):
    client, agency, _actor, c, _rt = world
    for n in range(7):
        ui.invoice(menv.svc, agency, c, 1001 + n, 10000, "sent", f"2026-01-0{n + 1}")
    html = client.get(f"/agency/c/{c}").get_data(as_text=True)
    rows = rows_of(html)
    assert [r[0] for r in rows] == ["Invoice 1001", "Invoice 1002", "Invoice 1003", "Invoice 1004", "Set up"]
    assert link_of(html, "3 more need you") == [f"/agency/c/{c}?needs=all"]
    html = client.get(f"/agency/c/{c}?needs=all").get_data(as_text=True)
    assert [r[0] for r in rows_of(html) if r[0].startswith("Invoice")] == [f"Invoice {1001 + n}" for n in range(7)]
    assert "more need you" not in visible_text(html)


def test_home_set_up_next_opens_the_first_left_steps_page(menv, world):
    client, _agency, _actor, c, _rt = world
    html = client.get(f"/agency/c/{c}").get_data(as_text=True)
    setup = rows_of(html)[-1]
    assert setup[2] == "Next: Phone number" and setup[3] == urls(menv, "agency_messaging", client_id=c)
    approved_number(world)
    html = client.get(f"/agency/c/{c}").get_data(as_text=True)
    setup = rows_of(html)[-1]
    assert setup[2] == "Next: Email from your domain"
    assert setup[3] == urls(menv, "agency_messaging", client_id=c) + "#m-mail"
    assert "/setup" not in setup[3]
    assert client.get(setup[3].split("#")[0]).status_code == 200


def test_home_archived_client(menv, world):
    client, agency, actor, c, _rt = world
    approved_number(world)
    texted_in(world)
    menv.svc.archive_client(actor, agency, c, archived=True)
    home = f"/agency/c/{c}"
    html = client.get(home).get_data(as_text=True)
    words = visible_text(html)
    assert "This client is archived." in words
    assert card(html, "Needs you") is None and "Needs you" not in words and not has_meter(html)
    restore = [f for f in forms(html, home) if f.fields.get("archived") == ["0"]]
    assert len(restore) == 1 and restore[0].action == urls(menv, "agency_client_archive", client_id=c)
    tiles = tiles_of(html)
    assert [w for w, _n, _h in tiles] == ["Answer", "Calendar", "Customers", "Money"]
    for _w, _n, href in tiles:
        assert client.get(href).status_code == 200
    staff = staff_client(menv, agency)
    html = staff.get(home).get_data(as_text=True)
    assert "Ask an owner to bring it back." in visible_text(html)
    assert not [f for f in forms(html, home) if f.fields.get("archived") == ["0"]]
    walk = ClickPath(client).start(home).submit("Restore")
    assert walk.url == home and "Client restored." in walk.html
    assert card(walk.html, "Needs you") is not None


def test_home_posts_unchanged(menv, world):
    client, agency, actor, c, _rt = world
    csrf = menv.csrf(client)
    home = f"/agency/c/{c}"
    response = client.post(home, data={"csrf": csrf, "name": "Valley Plumbing Co", "website": "https://valley.example",
                                       "phone": "559-555-1000", "address": "2 Main St", "timezone": "America/Chicago"})
    assert response.status_code == 302 and response.headers["Location"].endswith(home)
    saved = menv.svc.get_client(actor, agency, c)
    assert saved["name"] == "Valley Plumbing Co" and saved["timezone"] == "America/Chicago"
    assert "Saved." in client.get(home).get_data(as_text=True)
    response = client.post(home, data={"csrf": csrf, "op": "invite_app", "email": "pat@valley.example"})
    assert response.status_code == 302 and response.headers["Location"].endswith(home)
    assert "They sign in on their phone" in client.get(home).get_data(as_text=True)
    with closing(menv.svc.store.connect()) as conn:
        assert conn.execute("SELECT 1 FROM members WHERE email = 'pat@valley.example'").fetchone() is not None
    # the Home is a new page; About keeps the old overview
    assert "About Valley Plumbing Co" not in client.get(home).get_data(as_text=True)
    assert "About Valley Plumbing Co" in client.get(f"{home}/about").get_data(as_text=True)


# ---------------------------------------------------------------- task 1.15: Home per role, links, choices, accessibility


def test_a_shown_tile_with_no_count_fails_loudly_not_as_all_done():
    """1.14 review: a None count for a shown tile used to read as zero ("All answered", "All paid")."""
    from gambit.web.agency_routes import tile_count
    counts = {"answer": None, "calendar": None, "customers": 0, "money_owed_cents": None, "late": None}
    for key in ("answer", "calendar", "money"):
        with pytest.raises((ValueError, AssertionError)):
            tile_count(key, counts)
    assert tile_count("customers", counts) == "No one yet"
    counts.update(answer=0, calendar=0, money_owed_cents=0, late=0)
    assert [tile_count(k, counts) for k in ("answer", "calendar", "money")] == ["All answered", "None today", "All paid"]
    with pytest.raises((ValueError, AssertionError)):
        tile_count("money", {**counts, "late": None})


def test_new_message_row_title_is_the_customers_name(menv, world):
    client, agency, actor, c, _rt = world
    approved_number(world)
    menv.svc.create_contact(actor, agency, c, first_name="Zed", last_name="Quimby", phone="+15595550101")
    texted_in(world, body="Is anyone there?")
    rows = rows_of(client.get(f"/agency/c/{c}").get_data(as_text=True))
    assert rows[0][:3] == ("Zed Quimby", "Is anyone there?", "Answer")


def test_admin_sees_restore_on_an_archived_client(menv, world):
    client, agency, actor, c, _rt = world
    menv.svc.archive_client(actor, agency, c, archived=True)
    menv.svc.add_member(agency, "ada@agency.com", "admin")
    admin = menv.signed_in("ada@agency.com")
    admin.get("/agency")
    home = f"/agency/c/{c}"
    html = admin.get(home).get_data(as_text=True)
    restore = [f for f in forms(html, home) if f.fields.get("archived") == ["0"]]
    assert len(restore) == 1 and restore[0].action == urls(menv, "agency_client_archive", client_id=c)
    assert "Ask an owner to bring it back." not in visible_text(html)
    walk = ClickPath(admin).start(home).submit("Restore")
    assert walk.url == home and "Client restored." in walk.html


def _approval(crm, agency_id, client_id):
    with crm.transaction() as conn:
        conn.execute("INSERT INTO approvals (agency_id, client_id, actor, action, payload, created_at) "
                     "VALUES (?, ?, 'agent:1', 'contact.import', '{}', ?)", (agency_id, client_id, crm._now()))


def _members(env, agency, owner_client):
    """owner, admin and staff, each signed in."""
    env.svc.add_member(agency, "ada@agency.com", "admin")
    env.svc.add_member(agency, "sam@agency.com", "staff")
    out = {"owner": owner_client}
    for role, email in (("admin", "ada@agency.com"), ("staff", "sam@agency.com")):
        out[role] = env.signed_in(email)
        out[role].get("/agency")
    return out


def _ok(client, href):
    return client.get(href.split("#")[0]).status_code in (200, 302)


FEATURE_SETS = ["all on", "messaging off", "capture off", "money off", "agents off", "replies off"]


@pytest.mark.parametrize("which", FEATURE_SETS)
def test_home_per_role_and_feature_set(tmp_path, monkeypatch, which):
    from cryptography.fernet import Fernet

    from gambit.crm.access import ROLE_ACTIONS
    from gambit.web import ui_nav
    messaging = which != "messaging off"
    extra = {"GAMBIT_MESSAGING_MODE": "demo", "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()} if messaging else None
    env = AgencyEnv(tmp_path, extra_env=extra)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner_client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner_client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    draft = None
    if messaging:
        world = (owner_client, agency, actor, c, env.app.config["MESSAGING_RUNTIME"])
        approved_number(world)
        env.svc.create_contact(actor, agency, c, first_name="Zed", last_name="Quimby", phone="+15595550101")
        texted_in(world, body="Need a plumber")
        ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
        draft = ui.agent_draft(env.svc, world[4].msg, actor, agency, c, ann, monkeypatch)   # sets GAMBIT_AI_AGENTS on
    else:
        monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
        env.svc.create_contact(actor, agency, c, first_name="Zed", last_name="Quimby", phone="+15595550101")
    ui.invoice(env.svc, agency, c, 1001, 24900, "sent", "2026-01-02")
    _approval(env.svc, agency, c)
    if which == "capture off":
        env.app.config["CAPTURE"] = None
    if which == "money off":
        env.app.config["MONEY"] = None
    if which == "agents off":
        monkeypatch.delenv("GAMBIT_AI_AGENTS")
    if which == "replies off":
        monkeypatch.delenv("GAMBIT_AI_REPLIES")
    features = ui_nav.features_from(env.app.config, ai_replies="GAMBIT_AI_REPLIES" in os.environ,
                                    ai_agents="GAMBIT_AI_AGENTS" in os.environ)
    home = f"/agency/c/{c}"
    for role, member in _members(env, agency, owner_client).items():
        where = f"{which} / {role}"
        with env.svc.transaction() as conn:   # opening a conversation (below, for the member before) marks it read
            conn.execute("UPDATE conversations SET unread = 1")
        html = member.get(home).get_data(as_text=True)
        can = ROLE_ACTIONS[role]
        shown = [t.word for t in ui_nav.tiles_shown(can, features)]
        assert [w for w, _n, _h in tiles_of(html)] == shown, where
        assert all(n for _w, n, _h in tiles_of(html)), where
        who = env.owner_actor(member, {"owner": "owner", "admin": "ada", "staff": "sam"}[role] + "@agency.com")
        counts = today.tiles(env.svc, who, agency, c, features, today.today_for({"timezone": ""}, env.svc._now()))
        for key, word in (("answer", "Answer"), ("calendar", "Calendar")):
            assert (counts[key] is not None) == (word in shown), where
        assert (counts["money_owed_cents"] is not None) == ("Money" in shown), where
        titles = [r[0] for r in rows_of(html)]
        details = [r[1] for r in rows_of(html)]
        if role == "staff":
            assert "Money" not in shown and "Paid" not in plain_text(card(html, "This month")), where
            assert "Set up" not in titles and not has_meter(html), where
            assert "Approval needed" not in titles and not any(t.startswith("Invoice") for t in titles), where
        else:
            assert "Set up" in titles and has_meter(html), where
            assert ("Approval needed" in titles) is True, where
            assert any(t == "Invoice 1001" for t in titles) is features.money, where
            steps = today.setup_steps(env.svc, None, actor, agency, c, features)
            assert f"of {len(steps)} done" in visible_text(html), where
        assert ("Zed Quimby" in titles) is features.messaging, where
        assert any(d.startswith("Agent draft") for d in details) is (features.messaging and draft is not None), where
        bad = [h for h in hrefs(html, within="body") if not _ok(member, h)]
        assert not bad, f"{where}: {bad}"
        if draft is not None and features.messaging:
            walk = ClickPath(member).start(home).link("Check and send")
            assert walk.url == urls(env, "agency_ai_agents", client_id=c), where
            found = forms(walk.html, walk.url)
            sends = [f for f in found if any(b.words == "Send" for b in f.buttons) and f.fields.get("job") == [str(draft["id"])]]
            skips = [f for f in found if any(b.words == "Skip" for b in f.buttons) and f.fields.get("job") == [str(draft["id"])]]
            assert sends and skips, where


def test_home_sends_a_client_login_to_the_app(menv, world):
    _client, agency, actor, c, _rt = world
    menv.svc.invite_client_user(actor, agency, c, "pat@valley.example")
    pat = menv.signed_in("pat@valley.example")
    sent = pat.get(f"/agency/c/{c}")
    assert sent.status_code == 302 and sent.headers["Location"].endswith("/app")


def test_home_is_private_scoped_and_calls_nothing_outside(menv, world, monkeypatch, caplog):
    import logging

    from test_agents import FakeSdk

    from gambit.web.app import PRIVATE_ENDPOINTS
    client, agency, actor, c, rt = world
    assert {"agency_client", "agency_client_about"} <= PRIVATE_ENDPOINTS
    home = f"/agency/c/{c}"
    signed_out = menv.app.test_client().get(home)
    assert signed_out.status_code == 302 and "/login" in signed_out.headers["Location"]
    other = menv.svc.create_agency("Other", "boss@other.com")
    boss_client = menv.signed_in("boss@other.com")
    boss = menv.owner_actor(boss_client, "boss@other.com")
    foreign = menv.svc.create_client(boss, other, name="Secret Co")
    seen = client.get(f"/agency/c/{foreign}")
    assert seen.status_code == 404 and "Secret Co" not in seen.get_data(as_text=True)
    # a world with a customer, a text, a draft and a late invoice, so the page has something to leak
    approved_number(world)
    menv.svc.create_contact(actor, agency, c, first_name="Zed", last_name="Quimby", phone="+15595550101",
                            email="zed@quimby.example")
    texted_in(world, body="Need a plumber")
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@lee.example")
    sdk = FakeSdk()
    ui.agent_draft(menv.svc, rt.msg, actor, agency, c, ann, monkeypatch, sdk=sdk)
    ui.invoice(menv.svc, agency, c, 1001, 24900, "sent", "2026-01-02")
    stripe = menv.app.config["MONEY"]["stripe"]
    before = (len(rt.fake_twilio.calls), len(rt.fake_aws.calls), len(sdk.calls), len(stripe.sessions), len(stripe.refunded),
              len(stripe.cancelled))
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    response = client.get(home)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert "Zed Quimby" in response.get_data(as_text=True)
    after = (len(rt.fake_twilio.calls), len(rt.fake_aws.calls), len(sdk.calls), len(stripe.sessions), len(stripe.refunded),
             len(stripe.cancelled))
    assert after == before
    logged = caplog.text
    for private in ("Zed", "Quimby", "Ann", "Lee", "+15595550101", "5595550101", "zed@quimby", "ann@lee", "Need a plumber"):
        assert private not in logged, private


def test_home_has_at_most_5_main_choices_and_2_text_links(menv, world):
    client, agency, actor, c, _rt = world
    home = f"/agency/c/{c}"

    def check(html, where):
        assert main_choices(html) <= 5, f"{where}: {main_choices(html)} main choices"
        assert len(text_links(html)) <= 2, f"{where}: {text_links(html)}"

    html = client.get(home).get_data(as_text=True)   # the Set up row is the only row
    check(html, "owner, steps left")
    for n in range(7):
        ui.invoice(menv.svc, agency, c, 1001 + n, 10000, "sent", f"2026-01-0{n + 1}")
    html = client.get(home).get_data(as_text=True)
    assert len(rows_of(html)) == 5 and "3 more need you" in visible_text(html)
    check(html, "owner, 7 rows and steps left")
    check(client.get(home + "?needs=all").get_data(as_text=True), "owner, needs=all")
    staff = staff_client(menv, agency)
    check(staff.get(home).get_data(as_text=True), "staff, empty Needs you")
    assert "Nothing needs you right now." in visible_text(staff.get(home).get_data(as_text=True))
    menv.svc.archive_client(actor, agency, c, archived=True)
    check(client.get(home).get_data(as_text=True), "owner, archived")
    check(staff.get(home).get_data(as_text=True), "staff, archived")


def test_home_reads_well_without_sight_or_a_mouse(menv, world):
    client, agency, actor, c, _rt = world
    approved_number(world)
    texted_in(world)
    home = f"/agency/c/{c}"
    staff = staff_client(menv, agency)
    pages = {"owner": client.get(home).get_data(as_text=True), "staff": staff.get(home).get_data(as_text=True)}
    menv.svc.archive_client(actor, agency, c, archived=True)
    pages["archived"] = client.get(home).get_data(as_text=True)
    for where, html in pages.items():
        nodes = nodes_of(html)
        assert len([n for n in nodes if n.tag == "h1"]) == 1, where
        labelled = {n.attrs.get("for") for n in nodes if n.tag == "label"}
        for node in nodes:
            if node.tag in ("input", "select", "textarea") and (node.attrs.get("type") or "").lower() not in (
                    "hidden", "submit", "button", "image", "reset"):
                parents, up = [], node.parent
                while up is not None:
                    parents.append(up.tag)
                    up = up.parent
                assert (node.attrs.get("aria-label") or node.attrs.get("id") in labelled or "label" in parents), \
                    f"{where}: a field with no label: {node.attrs}"
        tiles = [n for n in nodes if "ui-tile" in n.classes]
        assert tiles, where
        for tile in tiles:
            count = next(plain_text(n) for n in tile.descendants() if "ui-pill" in n.classes)
            assert count and count in tile.attrs.get("aria-label", ""), f"{where}: {tile.attrs}"
        body = next(n for n in nodes if n.tag == "body")
        for svg in (n for n in body.descendants() if n.tag == "svg"):
            chain, up = [svg], svg.parent   # hidden itself or inside a hidden parent (the upload panel's drop icon)
            while up is not None:
                chain.append(up)
                up = up.parent
            assert any(n.attrs.get("aria-hidden") == "true" for n in chain), f"{where}: {svg.attrs}"
        skip = [n for n in nodes if n.tag == "a" and n.attrs.get("href") == "#main"]
        assert skip, where
        assert any(n.attrs.get("id") == "main" for n in nodes), where


def test_home_keeps_the_csp_and_runs_no_inline_script(menv, world):
    client, agency, _actor, c, _rt = world
    approved_number(world)
    texted_in(world)
    for member in (client, staff_client(menv, agency)):
        response = member.get(f"/agency/c/{c}")
        csp = response.headers["Content-Security-Policy"]
        assert "default-src 'self'" in csp and "object-src 'none'" in csp and "frame-ancestors 'none'" in csp
        assert "form-action 'self'" in csp and "base-uri 'self'" in csp
        scripts = re.search(r"script-src ([^;]+)", csp).group(1).split()
        assert scripts[0] == "'self'" and scripts[1].startswith("'nonce-")
        assert scripts[2:] == ["https://static.cloudflareinsights.com"]
        assert "'unsafe-inline'" not in scripts and "'unsafe-eval'" not in scripts and "*" not in csp
        nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
        html = response.get_data(as_text=True)
        assert all(f'nonce="{nonce}"' in attrs for attrs in re.findall(r"<script(?![^>]*\bsrc=)([^>]*)>", html))
        body = next(n for n in nodes_of(html) if n.tag == "body")
        for node in [body, *body.descendants()]:
            assert not [a for a in node.attrs if a.lower().startswith("on")], (node.tag, node.attrs)
            assert "style" not in node.attrs, (node.tag, node.attrs)


def test_home_keeps_the_solwise_look_with_an_agency_brand(menv, world):
    from gambit.crm import brand
    client, agency, actor, c, _rt = world
    before = client.get(f"/agency/c/{c}").get_data(as_text=True)
    brand.save(menv.svc, actor, agency, display_name="Bright Agency", accent="#0f766e", support_email="hi@bright.example",
               show_powered=True)
    html = client.get(f"/agency/c/{c}").get_data(as_text=True)
    assert "--ui-brand" not in html and "#0f766e" not in html.lower()
    body = next(n for n in nodes_of(html) if n.tag == "body")
    assert "style" not in body.attrs

    def sheets(page):
        return [n.attrs["href"] for n in nodes_of(page) if n.tag == "link" and n.attrs.get("rel") == "stylesheet"]
    assert sheets(html) == sheets(before)


# ---------------------------------------------------------------- end of phase 1 review fixes


def _title_of(html):
    return plain_text(next(n for n in nodes_of(html) if n.tag == "title"))


def test_home_more_link_reads_well_for_one(menv, world):
    """Phase 1 review, Minor 1: "1 more needs you"; the plural stays "N more need you"."""
    client, agency, _actor, c, _rt = world
    for n in range(5):
        ui.invoice(menv.svc, agency, c, 1001 + n, 10000, "sent", f"2026-01-0{n + 1}")
    html = client.get(f"/agency/c/{c}").get_data(as_text=True)
    assert link_of(html, "1 more needs you") == [f"/agency/c/{c}?needs=all"]
    assert "more need you" not in visible_text(html)
    ui.invoice(menv.svc, agency, c, 1006, 10000, "sent", "2026-01-06")
    assert link_of(client.get(f"/agency/c/{c}").get_data(as_text=True), "2 more need you") == [f"/agency/c/{c}?needs=all"]


def test_home_and_about_tab_titles_name_the_client(menv, world):
    """Phase 1 review, Minor 2: with several clients open, the browser tabs can be told apart."""
    client, _agency, _actor, c, _rt = world
    assert _title_of(client.get(f"/agency/c/{c}").get_data(as_text=True)) == "Valley Plumbing · Solwise"
    assert _title_of(client.get(f"/agency/c/{c}/about").get_data(as_text=True)) == "About Valley Plumbing · Solwise"


def test_home_needs_all_hides_the_more_link(menv, world):
    """Phase 1 review, Minor 7: with needs=all and more than 100 rows, no link back to the same page."""
    client, agency, _actor, c, _rt = world
    with menv.svc.transaction() as conn:
        for n in range(102):
            conn.execute("INSERT INTO invoices (agency_id, client_id, number, title, due_date, status, total_cents, "
                         "pay_token, created_at, updated_at) VALUES (?, ?, ?, 'Job', '2026-01-02', 'sent', 1000, ?, 'now', "
                         "'now')", (agency, c, 2001 + n, f"tok{n}"))
    html = client.get(f"/agency/c/{c}?needs=all").get_data(as_text=True)
    assert len([r for r in rows_of(html) if r[0].startswith("Invoice")]) == 99   # 100 places, one is the Set up row
    assert "more need" not in visible_text(html) and not link_of(html, "3 more need you")
    # the plain Home still offers the link
    assert link_of(client.get(f"/agency/c/{c}").get_data(as_text=True), "98 more need you") == [f"/agency/c/{c}?needs=all"]


def test_home_words_made_in_python_have_no_dashes(menv, world, monkeypatch):
    """Phase 1 review, Minor 5: every row kind, the tiles and the band, with customer data taken out, have no dashes."""
    client, agency, actor, c, rt = world
    approved_number(world)
    menv.svc.create_contact(actor, agency, c, first_name="Zed", last_name="Quimby", phone="+15595550101")
    texted_in(world, body="Need a plumber today")                                      # New message
    bo = menv.svc.create_contact(actor, agency, c, first_name="Bo", last_name="Ray", email="bo@ray.example")
    ui.sol_suggestion(menv.svc, agency, c, ui.unread_text(menv.svc, rt.msg, agency, c, bo, "Quote please"))   # Sol reply
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@lee.example")
    ui.agent_draft(menv.svc, rt.msg, actor, agency, c, ann, monkeypatch)              # Agent draft
    cy = menv.svc.create_contact(actor, agency, c, first_name="Cy", last_name="Dunn", email="cy@dunn.example")
    conv = ui.unread_text(menv.svc, rt.msg, agency, c, cy, "Call me")
    with menv.svc.transaction() as conn:
        conn.execute("UPDATE conversations SET unread = 0 WHERE id = ?", (conv,))
    ui.missed_call(menv.svc, agency, c, conv)                                          # Missed call, just now
    _approval(menv.svc, agency, c)                                                     # Approval
    late = ui.invoice(menv.svc, agency, c, 1001, 24900, "sent", "2026-01-02")          # Late invoice
    with menv.svc.transaction() as conn:
        conn.execute("UPDATE invoices SET to_email = 'ann@lee.example' WHERE id = ?", (late,))
    ui.appointment(menv.svc, agency, c, cy, now_utc_naive())
    html = client.get(f"/agency/c/{c}?needs=all").get_data(as_text=True)
    titles = [r[0] for r in rows_of(html)]
    details = [r[1] for r in rows_of(html)]
    assert {"Zed Quimby", "Bo Ray", "Ann Lee", "Cy Dunn", "Approval needed", "Invoice 1001", "Set up"} <= set(titles)
    assert any(d.startswith("Agent draft") for d in details) and any(d.startswith("Missed call at") for d in details)
    assert [w for w, _n, _h in tiles_of(html)] == ["Answer", "Calendar", "Customers", "Money"]
    assert card(html, "This month") is not None
    words = visible_text(html)
    for private in ("Zed Quimby", "Bo Ray", "Ann Lee", "Cy Dunn", "Need a plumber today", "Quote please", "Call me",
                    "ann@lee.example", "Valley Plumbing", "1 Main St, Fresno, CA 93721"):
        words = words.replace(private, " ")
    assert not re.search("[-–—]", words), re.findall(".{20}[-–—].{20}", words)

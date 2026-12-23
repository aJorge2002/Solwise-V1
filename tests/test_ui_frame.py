"""The new agency frame (UI revamp phase 2, task 2.7; spec 4.1): the top bar with the client picker and the Home,
Set up and More tabs, the alert and notice lines, and the footer. agency/_layout.html no longer extends base.html."""

from __future__ import annotations

import logging
import re
from contextlib import closing

import pytest
from flask import url_for
from test_agency_web import AgencyEnv
from test_messaging_web import approved_number, staff_client, texted_in
from ui_helpers import ClickPath, Node, form_of, forms, frame_links, parse, plain_text, text_links

from gambit.crm import today
from gambit.crm.service import SUSPENDED_NOTICE


@pytest.fixture
def menv(tmp_path):
    """Demo messaging: messaging, capture and money are all on."""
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


def u(env, endpoint, **values):
    with env.app.test_request_context():
        return url_for(endpoint, **values)


def get(client, url: str) -> str:
    got = client.get(url)
    assert got.status_code == 200, (url, got.status_code)
    return got.get_data(as_text=True)


def head_of(html: str) -> str:
    return html.split("</head>")[0]


def sheets(head: str) -> list[str]:
    return [n.attrs["href"].split("?")[0].rsplit("/", 1)[-1] for n in parse(head).descendants()
            if n.tag == "link" and n.attrs.get("rel") == "stylesheet"]


def count_h1(html: str) -> int:
    return sum(1 for n in parse(html).descendants() if n.tag == "h1")


def tabs(html: str) -> list[Node]:
    return [n for n in parse(html).descendants() if n.tag in ("a", "summary") and "ui-tab" in n.classes]


def tab_word(tab: Node) -> str:
    return plain_text(next(c for c in tab.elements() if c.tag == "span"))


def frame_tabs(html: str) -> list[tuple[str, str | None]]:
    return [(tab_word(t), t.attrs.get("href")) for t in tabs(html)]


def tab_name(html: str, word: str) -> str:
    tab = next(t for t in tabs(html) if tab_word(t) == word)
    return tab.attrs.get("aria-label") or plain_text(tab)


def current_tabs(html: str) -> list[str]:
    return [tab_word(t) for t in tabs(html) if t.attrs.get("aria-current") == "page"]


def picker_of(html: str) -> Node:
    [picker] = [n for n in parse(html).descendants() if n.tag == "details" and "ui-picker" in n.classes]
    return picker


def picker_word(html: str) -> str:
    summary = next(c for c in picker_of(html).elements() if c.tag == "summary")
    return plain_text(summary)


def picker_links(html: str) -> list[tuple[str, str]]:
    return [(plain_text(a), a.attrs["href"]) for a in picker_of(html).descendants() if a.tag == "a"]


def ids_of(html: str) -> list[str]:
    return [n.attrs["id"] for n in parse(html).descendants() if n.attrs.get("id")]


# ---------------------------------------------------------------- the frame on every agency page


@pytest.mark.parametrize("path", ["/agency", "/agency/c/{c}", "/agency/c/{c}/contacts", "/agency/templates",
                                  "/agency/c/{c}/setup", "/agency/more"])
def test_agency_pages_use_the_new_frame_not_base(menv, world, path):
    client, _agency, _actor, c, _rt = world
    html = get(client, path.format(c=c))
    for gone in ('id="sidebar"', "data-theme-choice", 'class="ag-tabs', "wk-head", "product.js"):
        assert gone not in html, gone
    assert html.lstrip().lower().startswith("<!doctype html>") and '<html lang="en" data-theme="dark" data-theme-lock>' in html   # 2026-12-09: dark like the home page
    assert html.index('class="ui-topbar ui-frame"') < html.index('<main id="main"')
    head = head_of(html)
    assert sheets(head) == ["gambit.css", "theme.css", "trail.css", "ui.css"]   # 3f: old sheets gone; 2026-12-09: the home page theme
    assert html.count('id="i-home"') == 1 and html.count('id="i-money"') == 1
    assert count_h1(html) == 1 and 'href="#main"' in html
    [body] = [n for n in parse(html).descendants() if n.tag == "body"]
    assert "ui-agency" in body.classes and "app" not in body.classes   # 3f: body.app was product.css
    assert html.count('class="ui-topbar ui-frame"') == 1
    # no script but the head's own (the theme line with this response's nonce and gambit.js)
    scripts = [n for n in parse(html).descendants() if n.tag == "script"]
    assert all(s.attrs.get("nonce") or (s.attrs.get("src") or "").split("?")[0].endswith("/gambit.js") for s in scripts)
    footer = [n for n in parse(html).descendants() if n.tag == "footer" and "ui-foot" in n.classes]
    assert footer and {plain_text(a) for a in footer[0].descendants() if a.tag == "a"} == {"Privacy", "Terms"}
    assert len(ids_of(html)) == len(set(ids_of(html))), "an id is used twice"


def test_heading_and_body_sit_in_main(menv, world):
    client, _agency, _actor, c, _rt = world
    html = get(client, f"/agency/c/{c}")
    [main] = [n for n in parse(html).descendants() if n.tag == "main"]
    [h1] = [n for n in main.descendants() if n.tag == "h1"]
    assert "ui-h1" in h1.classes and plain_text(h1) == "Valley Plumbing"
    assert any("ui-main-body" in n.classes for n in main.descendants())   # 3f: was wk-page
    assert get(client, "/agency/templates").count('class="ui-main"') == 1   # 3f: was wk
    # 2.14: the h1 sits in .wk, the column every agency page's body uses, not at the window's edge
    [wk] = [n for n in main.elements() if "ui-main" in n.classes]   # 3f: was wk
    # 2026-12-20: only the breadcrumb (on the h1's own column) may come before the h1
    first = [n for n in wk.elements() if n.attrs.get("aria-label") != "Breadcrumb"]
    assert [n.tag for n in first][:1] == ["h1"] and h1.parent is wk
    assert [n.tag for n in wk.elements()][:2] == ["nav", "h1"]


def test_top_bar_items_with_and_without_a_client(menv, world):
    client, agency, _actor, c, _rt = world
    home = get(client, f"/agency/c/{c}")
    assert frame_tabs(home) == [("Home", u(menv, "agency_client", client_id=c)),
                                ("Set up", u(menv, "agency_setup", client_id=c)),
                                ("Leads", "/work/outreach"),   # 2026-11-26 (one product): Leads joins the frame
                                ("More", None)]
    assert re.fullmatch(r"Set up, \d+ left", tab_name(home, "Set up"))
    today_page = get(client, "/agency")
    assert frame_tabs(today_page) == [("Home", "/agency"), ("Leads", "/work/outreach"), ("More", None)]
    staff = staff_client(menv, agency)
    staff_home = get(staff, f"/agency/c/{c}")
    assert [w for w, _ in frame_tabs(staff_home)] == ["Home", "Leads", "More"]
    # The disclosure itself is current on the two legacy directory pages.
    assert current_tabs(home) == ["Home"] and current_tabs(today_page) == ["Home"]
    assert current_tabs(get(client, f"/agency/c/{c}/setup")) == ["Set up"]
    assert current_tabs(get(client, f"/agency/c/{c}/more")) == ["More"]
    assert current_tabs(get(client, "/agency/more")) == ["More"]
    assert current_tabs(get(client, f"/agency/c/{c}/about")) == []


def test_set_up_count_agrees_with_home_and_the_set_up_page(menv, world):
    client, agency, _actor, c, _rt = world
    with closing(menv.svc.store.connect()) as conn, conn:
        conn.execute("INSERT INTO agency_brand (agency_id, display_name, updated_at) VALUES (?, 'Solwise', 'now')",
                     (agency,))
    counts = {}
    for path in (f"/agency/c/{c}", f"/agency/c/{c}/setup"):
        html = get(client, path)
        done, total = map(int, re.search(r"(\d+) of (\d+) done", html).groups())
        assert done == 1 and total > 1
        counts[path] = (tab_name(html, "Set up"), total - done)
    about = tab_name(get(client, f"/agency/c/{c}/about"), "Set up")
    for name, left in counts.values():
        assert name == about == f"Set up, {left} left"


def test_set_up_leaves_navigation_when_nothing_is_left(tmp_path, monkeypatch):
    env = AgencyEnv(tmp_path)
    for feature in ("MESSAGING_RUNTIME", "CAPTURE", "MONEY"):   # all off: only the brand step is left to show
        monkeypatch.setitem(env.app.config, feature, None)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    assert tab_name(get(owner, f"/agency/c/{c}/about"), "Set up") == "Set up, 1 left"
    with closing(env.svc.store.connect()) as conn, conn:
        conn.execute("INSERT INTO agency_brand (agency_id, display_name, updated_at) VALUES (?, 'Solwise', 'now')",
                     (agency,))
    html = get(owner, f"/agency/c/{c}/about")
    assert "Set up" not in [tab_word(t) for t in tabs(html)]
    count = [n for n in parse(html).descendants() if n.tag == "span" and "ui-tab-count" in n.classes]
    assert not count


def test_set_up_count_failure_still_draws_the_page(menv, world, monkeypatch, caplog):
    client, _agency, _actor, c, _rt = world

    def boom(*_args, **_kwargs):
        raise RuntimeError("store down")
    monkeypatch.setattr(today, "setup_steps", boom)
    with caplog.at_level(logging.ERROR):
        got = client.get(f"/agency/c/{c}/about")   # F9: About's body does not read the steps itself
    html = got.get_data(as_text=True)
    assert got.status_code == 200 and tab_name(html, "Set up") == "Set up"
    assert not [n for n in parse(html).descendants() if "ui-tab-count" in n.classes]
    assert any(r.levelname == "ERROR" and "Set up count failed" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------- the picker


def test_picker_lists_clients_all_clients_add_and_switch(menv, world):
    client, agency, actor, c, _rt = world
    hill = menv.svc.create_client(actor, agency, name="Hill Dental")
    gone = menv.svc.create_client(actor, agency, name="Old Bakery")
    menv.svc.archive_client(actor, agency, gone)
    long_name = "A&B <Roofing> " + "x" * 186
    longc = menv.svc.create_client(actor, agency, name=long_name)
    html = get(client, f"/agency/c/{c}")
    assert picker_word(html) == "Valley Plumbing"
    assert picker_word(get(client, "/agency")) == "Solwise Agency"
    links = picker_links(html)
    assert links == [(long_name, u(menv, "agency_client", client_id=longc)),
                     ("Hill Dental", u(menv, "agency_client", client_id=hill)),
                     ("Valley Plumbing", u(menv, "agency_client", client_id=c)),
                     ("All clients", "/agency"), ("Add a client", u(menv, "agency_client_new"))]
    assert "Old Bakery" not in plain_text(picker_of(html))
    assert "A&amp;B &lt;Roofing&gt;" in html and "<Roofing>" not in html
    assert not [f for f in forms(html, f"/agency/c/{c}") if f.action == u(menv, "agency_switch")]   # one agency
    # a second agency: the switch form appears inside the picker
    menv.svc.create_agency("North Agency", "owner@agency.com")
    two = get(client, f"/agency/c/{c}")
    switch = [f for f in forms(two, f"/agency/c/{c}") if f.action == u(menv, "agency_switch")]
    assert len(switch) == 1 and switch[0].method == "post"
    assert set(switch[0].fields) == {"csrf", "agency_id"} and switch[0].fields["csrf"][0]
    assert [b.words for b in switch[0].buttons] == ["Switch"]
    assert any(n.tag == "form" for n in picker_of(two).descendants())
    # staff: no "Add a client"
    staff = staff_client(menv, agency)
    assert "Add a client" not in [w for w, _ in picker_links(get(staff, f"/agency/c/{c}"))]


def test_unread_dot_and_new_marks(menv, world):
    client, agency, actor, c, _rt = world
    hill = menv.svc.create_client(actor, agency, name="Hill Dental")
    html = get(client, f"/agency/c/{hill}")
    assert not [n for n in parse(html).descendants() if "ui-dot" in n.classes]
    assert "New" not in [w.split()[-1] for w, _ in picker_links(html)]
    approved_number(world)
    texted_in(world)
    html = get(client, f"/agency/c/{hill}")
    dots = [n for n in parse(html).descendants() if "ui-dot" in n.classes]
    assert len(dots) == 1 and dots[0].attrs["aria-label"] == "New messages" and dots[0].attrs["role"] == "img"
    words = dict(picker_links(html))
    assert "Valley Plumbing New" in words and "Hill Dental" in words and "Hill Dental New" not in words


# ---------------------------------------------------------------- alert and notice


def test_suspended_agency_alert_and_notice_link(menv, world):
    client, agency, _actor, c, _rt = world
    menv.svc.suspend_agency(agency, reason="test")
    for path in ("/agency", f"/agency/c/{c}", f"/agency/c/{c}/setup"):
        with client.session_transaction() as s:
            s["agency_notice"] = "Saved."
        html = get(client, path)
        alerts = [n for n in parse(html).descendants() if n.attrs.get("role") == "alert"]
        assert len(alerts) == 1 and plain_text(alerts[0]) == SUSPENDED_NOTICE
        assert html.index('role="alert"') < html.index('role="status"')
    with client.session_transaction() as s:
        s["agency_notice"] = "Saved."
        s["agency_notice_link"] = {"href": "/agency", "text": "Open it"}
    html = get(client, "/agency")
    statuses = [n for n in parse(html).descendants() if n.attrs.get("role") == "status"]
    assert len(statuses) == 1 and plain_text(statuses[0]) == "Saved. Open it"
    assert [(plain_text(a), a.attrs["href"]) for a in statuses[0].descendants() if a.tag == "a"] == [("Open it", "/agency")]
    again = get(client, "/agency")   # shown once
    assert not [n for n in parse(again).descendants() if n.attrs.get("role") == "status"]


def test_no_alert_or_notice_when_there_is_none(menv, world):
    client, _agency, _actor, c, _rt = world
    html = get(client, f"/agency/c/{c}")
    assert not [n for n in parse(html).descendants() if n.attrs.get("role") in ("alert", "status")]


# ---------------------------------------------------------------- the notice action (task 2.8)

OK_UNDO = {"endpoint": "agency_client_archive", "values": {"client_id": 3}, "fields": {"archived": "0"}, "word": "Undo"}
HOSTILE = ["x", {**OK_UNDO, "endpoint": "agency_client_delete"}, {**OK_UNDO, "values": {"client_id": "3"}},
           {**OK_UNDO, "values": {"client_id": True}}, {**OK_UNDO, "values": {"client_id": 3, "agency_id": 1}},
           {**OK_UNDO, "fields": {"confirm_name": "x"}}, {**OK_UNDO, "fields": {"archived": "2"}},
           {**OK_UNDO, "word": "Delete"}, {**OK_UNDO, "fields": {}}, {**OK_UNDO, "values": {"client_id": 0}},
           {**OK_UNDO, "values": {"client_id": -3}},
           {**OK_UNDO, "endpoint": "agency_ai_agents", "fields": {"op": "on", "workflow": 0}},
           {**OK_UNDO, "endpoint": "agency_ai_agents", "fields": {"op": "make"}},
           {**OK_UNDO, "endpoint": "agency_ai_agents", "fields": {"op": "on", "workflow": "9"}},
           {k: v for k, v in OK_UNDO.items() if k != "word"}, [OK_UNDO],
           {**OK_UNDO, "endpoint": "agency_message_stop",   # 3a: the endpoint exists now, so a text id is the hostile part
            "values": {"client_id": 3, "conversation_id": 4, "message_id": "5"}, "fields": {}, "word": "Stop it"}]


def notice_nodes(html: str) -> list[Node]:
    return [n for n in parse(html).descendants() if n.attrs.get("role") == "status"]


def notice_text(html: str) -> str:
    return " ".join(plain_text(n) for n in notice_nodes(html))


def notice_forms(html: str):
    return [form_of(f, "") for n in notice_nodes(html) for f in n.descendants() if f.tag == "form"]


def test_archive_then_undo(menv, world):
    owner, _agency, _actor, c, _rt = world
    walk = ClickPath(owner).start(f"/agency/c/{c}/about")
    walk.open("Archive", within="body").submit("Yes, archive")
    assert walk.presses == 2 and walk.url == "/agency" and "Client archived." in notice_text(walk.html)
    [f] = notice_forms(walk.html)
    assert f.action == f"/agency/c/{c}/archive" and f.fields["archived"] == ["0"] and "csrf" in f.fields
    walk.submit("Undo", within="notice")
    with closing(menv.svc.store.connect()) as conn:
        assert conn.execute("SELECT archived_at FROM client_accounts WHERE id = ?", (c,)).fetchone()[0] == ""
    assert walk.url == f"/agency/c/{c}" and "Client restored." in notice_text(walk.html)
    assert notice_forms(owner.get("/agency").get_data(as_text=True)) == []   # shown once


@pytest.mark.parametrize("bad", HOSTILE)
def test_notice_action_whitelist_drops_anything_else(menv, world, bad, caplog):
    owner, *_ = world
    with owner.session_transaction() as s:
        s["agency_notice"] = "Done."
        s["agency_notice_undo"] = bad
    with caplog.at_level(logging.INFO):
        html = get(owner, "/agency")
    assert "Done." in notice_text(html) and notice_forms(html) == []
    assert [r for r in caplog.records if r.getMessage() == "Notice action ignored" and r.levelno == logging.INFO]
    with owner.session_transaction() as s:
        assert "agency_notice_undo" not in s


def test_no_notice_action_logs_nothing(menv, world, caplog):
    owner, *_ = world
    with owner.session_transaction() as s:
        s["agency_notice"] = "Done."
    with caplog.at_level(logging.INFO):
        html = get(owner, "/agency")
    assert notice_forms(html) == []
    assert not [r for r in caplog.records if "Notice action" in r.getMessage()]


def test_notice_action_turn_back_on_renders(menv, world):
    owner, _agency, _actor, c, _rt = world
    with owner.session_transaction() as s:
        s["agency_notice"] = "Turned off."
        s["agency_notice_undo"] = {"endpoint": "agency_ai_agents", "values": {"client_id": c},
                                   "fields": {"op": "on", "workflow": 7}, "word": "Turn back on"}
    html = get(owner, "/agency")
    [f] = notice_forms(html)
    assert f.action == f"/agency/c/{c}/ai-agents" and f.fields["op"] == ["on"] and f.fields["workflow"] == ["7"]
    assert [b.words for b in f.buttons] == ["Turn back on"] and "csrf" in f.fields


# ---------------------------------------------------------------- the old menu is gone


def daily_frame(html):
    # 2026-12-21: More holds one fold per group, so its own end is the one after its panel
    return re.sub(r'<details class="ui-places" .*?</details>\s*</div>\s*</details>', "", html, flags=re.S)


def test_old_menu_is_gone(menv, world):
    client, agency, actor, c, _rt = world
    menv.svc.create_client(actor, agency, name="Hill Dental")
    client_names = {"Hill Dental"}
    allowed = {"Home", "Set up", "Leads", "More", "All clients", "Valley Plumbing", "Add a client", "Privacy", "Terms", "Search", "Inbox", "Customers"} | client_names   # Stage 3: Search; Stage 5: Answer; Stage 7
    # owner 2026-11-26 (one sidebar everywhere): the sidebar's places are frame links too; the old deep items stay gone
    allowed |= {"Today", "Clients", "Agents", "Money", "Your results", "Reports", "Explore", "Assistant", "Plans", "Tasks",
                "Calendar", "Everything else", "Business profile", "Résumé", "Help", "Account", "More for this client", "solwise ."}   # 2026-11-27: the mark
    for path in ("/agency", f"/agency/c/{c}", f"/agency/c/{c}/about", f"/agency/c/{c}/contacts", "/agency/templates"):
        html = get(client, path)
        words = {re.sub(r" (\d+ left|Done|New)$", "", w) for w, _ in frame_links(daily_frame(html))}   # F9b: the count and New marks
        assert words <= allowed, words - allowed
        for old in ("Tags and fields", "Pipeline", "Automations", "Account templates", "Approvals", "Rebilling"):
            assert old not in {w for w, _ in frame_links(daily_frame(html))}


def test_topbar_order_is_the_same_on_every_width(menv, world):
    client, _agency, _actor, c, _rt = world
    html = get(client, f"/agency/c/{c}")
    navs = [n for n in parse(html).descendants() if n.tag == "nav"]
    assert [n.attrs.get("aria-label") for n in navs] == ["Main", "Places", "Breadcrumb"]   # owner 2026-11-26: the wide screen sidebar
    assert [tab_word(t) for t in tabs(html)] == ["Home", "Set up", "Leads", "More"]
    assert html.index('class="ui-picker"') < html.index('class="ui-tabbar"')
    assert html.count('class="ui-tab"') == 4   # Leads joins (one product); no second copy of the items for phones


def test_agency_switch_still_opens_a_client_and_switches_agency(menv, world):
    client, _agency, _actor, c, _rt = world
    csrf = menv.csrf(client)
    opened = client.post("/agency/switch", data={"csrf": csrf, "client_id": c})
    assert opened.status_code == 302 and opened.headers["Location"].endswith(f"/agency/c/{c}")
    other = menv.svc.create_agency("North Agency", "owner@agency.com")
    path = ClickPath(client).start(f"/agency/c/{c}").open("Valley Plumbing")
    path.submit("Switch", within="frame", agency_id=str(other))
    assert path.url == "/agency" and picker_word(path.html) == "North Agency"


def test_frame_links_are_not_text_links(menv, world):   # replaces test_old_agency_frame_is_marked
    client, _agency, _actor, c, _rt = world
    for path in ("/agency", "/agency/find", f"/agency/c/{c}", f"/agency/c/{c}/about", f"/agency/c/{c}/setup", "/agency/more"):
        html = get(client, path)
        links = {href for _, href in frame_links(daily_frame(html))}
        assert links
        assert not links & set(text_links(html))


# ---------------------------------------------------------------- 2.14 fix pass (rulings in progress.md)


def test_frame_keeps_the_billing_banner(tmp_path):
    """The "No active plan" / "Payment needed" line base.html showed is back in the agency frame (2.7 dropped it)."""
    from test_billing import STRIPE_ENV
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_PAYWALL": "1", **STRIPE_ENV})
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    for url in ("/agency", f"/agency/c/{c}"):
        got = owner.get(url)
        assert got.status_code == 200, (url, got.status_code)
        notes = [n for n in parse(got.get_data(as_text=True)).descendants() if "billing-banner" in n.classes]
        assert len(notes) == 1, url
        assert plain_text(notes[0]).startswith("No active plan."), url
        assert notes[0].attrs.get("role") == "note"


def test_archived_client_has_no_set_up_count(menv, world):
    """Home hides the Set up meter for an archived client; the top bar agrees (2.7 minor, ruled into the fix pass)."""
    owner, agency, actor, c, _rt = world
    assert tab_name(get(owner, f"/agency/c/{c}/about"), "Set up").startswith("Set up, ")
    menv.svc.archive_client(actor, agency, c, archived=True)
    for url in (f"/agency/c/{c}", f"/agency/c/{c}/about", f"/agency/c/{c}/more"):
        html = get(owner, url)
        assert "Set up" not in [tab_word(t) for t in tabs(html)], url
        assert not [n for n in parse(html).descendants() if "ui-tab-count" in n.classes], url


# 2026-12-19: these pages put their body in the block named content, which the agency frame never shows, so an agency
# member saw only the heading (the owner's report on the résumé page). Each now shows its body once, with one heading.
@pytest.mark.parametrize("path, marker, heading", [
    ("/work/outreach/resume", 'id="resume-form"', "Facts from your résumé"),
    ("/work/outreach/proposal-request", 'id="manual-form"', "Add a proposal request"),
    ("/work/outreach/proposal-discovery", 'id="discovery-label"', "Verified proposal requests"),
    ("/work/outreach/proposal-preview", 'id="preview-label"', "Proposal request preview"),
    ("/work/outreach/proposal-match", 'id="match-start"', None),
    ("/work/outreach/calls", 'id="calls-summary"', "Call list"),
])
def test_outreach_pages_show_their_body_inside_the_agency_frame(menv, world, path, marker, heading):
    client = world[0]
    html = get(client, path)
    assert 'class="ui-topbar ui-frame"' in html                     # inside the agency frame
    [main] = [n for n in parse(html).descendants() if n.tag == "main"]
    assert marker in html and html.index(marker) > html.index('<main id="main"')
    assert count_h1(html) == 1
    if heading:
        [h1] = [n for n in main.descendants() if n.tag == "h1"]
        assert plain_text(h1) == heading
    assert html.count('class="ui-main-body"') == 1
    assert len(ids_of(html)) == len(set(ids_of(html))), "an id is used twice"


def test_breadcrumb_parent_links(menv, world):
    owner, _, actor, c, _ = world
    k = menv.svc.create_contact(actor, world[1], c, first_name="Sky")
    assert 'aria-label="Breadcrumb"' not in get(owner, "/agency")
    for path, parent in [(f"/agency/c/{c}/contacts/{k}", f"/agency/c/{c}/contacts"),
                         ("/work/outreach/resume", "/work/outreach/profile"),   # 2026-12-22: a tab of Business profile
                         ("/work/calendar", "/agency")]:
        html = get(owner, path)
        assert html.count('aria-label="Breadcrumb"') == 1
        trail = html.split('aria-label="Breadcrumb">')[1].split("</nav>")[0]
        links = re.findall(r'href="([^"]+)"', trail)
        assert links[-1] == parent
        assert all(owner.get(url).status_code == 200 for url in links)

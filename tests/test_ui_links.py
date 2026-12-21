"""Q9 links and forms, and the page scans for the phase 2 pages (UI revamp phase 2, task 2.12; spec 14, 15; F14, F15).

Written after the code (P10): each test was checked once by breaking a link or rule on purpose (see the ledger)."""

from __future__ import annotations

import os
import re
from contextlib import closing
from pathlib import Path

import pytest
import ui_support as ui
from test_agency_web import AgencyEnv
from test_messaging_web import approved_number, staff_client, texted_in
from test_ui_home import FEATURE_SETS, _approval, head_of, menv, nodes_of, world  # noqa: F401 - fixtures
from ui_helpers import Node, find_main, forms, hrefs, main_choices, parse, plain_text, text_links

STATIC = Path(__file__).parents[1] / "src" / "gambit" / "web" / "static"
TEMPLATES = Path(__file__).parents[1] / "src" / "gambit" / "web" / "templates"
SKIP_HREF = ("/logout", "/static/", "mailto:", "tel:", "http://", "https://", "#")
DASHES = ("-", "–", "—")


def phase2_pages(c: int) -> dict[str, str]:
    return {"Today": "/agency", "Today all": "/agency?needs=all", "Home": f"/agency/c/{c}",
            "Set up": f"/agency/c/{c}/setup", "Client More": f"/agency/c/{c}/more", "Agency More": "/agency/more",
            "About": f"/agency/c/{c}/about", "Find": "/agency/find", "Add a client": "/agency/clients/new"}


# Staff are never shown a link to these. Set up refuses them (404); the Add a client page still opens for them
# (unchanged since before the revamp; its post is refused by the service), so it is left out of their scan.
OWNER_ONLY = {"Set up": 404, "Add a client": 200}


def csrf_of(client) -> str:
    with client.session_transaction() as s:
        return s["csrf"]


def searched(client, words: str = "Zed") -> None:
    """Keep a Find search on the server, as the Find box does."""
    assert client.post("/agency/find", data={"csrf": csrf_of(client), "q": words}).status_code == 302


def pages_for(member, c: int, role: str) -> dict[str, str]:
    searched(member)
    out = {}
    for name, url in phase2_pages(c).items():
        got = member.get(url)
        if role == "staff" and name in OWNER_ONLY:
            assert got.status_code == OWNER_ONLY[name], (role, name, got.status_code)
            continue
        assert got.status_code == 200, (role, name, got.status_code)
        out[name] = got.get_data(as_text=True)
    return out


def fetchable(href: str) -> bool:
    return bool(href) and not href.startswith(SKIP_HREF)


# ---------------------------------------------------------------- Q9: every link opens


def feature_world(tmp_path, monkeypatch, which):
    """The world of test_home_per_role_and_feature_set: rows of each kind, with one feature switched off."""
    from cryptography.fernet import Fernet
    messaging = which != "messaging off"
    extra = {"GAMBIT_MESSAGING_MODE": "demo", "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()} if messaging else None
    env = AgencyEnv(tmp_path, extra_env=extra)
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    env.svc.create_client(actor, agency, name="Westside Dental")
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    if messaging:
        w = (owner, agency, actor, c, env.app.config["MESSAGING_RUNTIME"])
        approved_number(w)
        env.svc.create_contact(actor, agency, c, first_name="Zed", last_name="Quimby", phone="+15595550101")
        texted_in(w, body="Need a plumber")
        ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
        ui.agent_draft(env.svc, w[4].msg, actor, agency, c, ann, monkeypatch)   # sets GAMBIT_AI_AGENTS on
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
    env.svc.add_member(agency, "ada@agency.com", "admin")
    env.svc.add_member(agency, "sam@agency.com", "staff")
    members = {"owner": owner}
    for role, email in (("admin", "ada@agency.com"), ("staff", "sam@agency.com")):
        members[role] = env.signed_in(email)
        members[role].get("/agency")
    return env, agency, actor, c, members


@pytest.mark.parametrize("which", FEATURE_SETS)
def test_q9_every_link_opens(tmp_path, monkeypatch, which):
    env, _agency, _actor, c, members = feature_world(tmp_path, monkeypatch, which)
    for role, member in members.items():
        seen: set[str] = set()
        for name, html in pages_for(member, c, role).items():
            for href in hrefs(html):
                if role == "staff":
                    assert not href.startswith((f"/agency/c/{c}/setup", "/agency/clients/new")),                         f"{which} / staff / {name}: {href}"
                path = href.split("#")[0]
                if not fetchable(path) or path in seen:
                    continue
                seen.add(path)
                got = member.get(path)
                assert got.status_code in (200, 302), f"{which} / {role} / {name}: {href} answered {got.status_code}"
                if got.status_code == 302:   # phase 2 review M5: a link must not bounce the member out
                    assert not got.headers["Location"].split("?")[0].endswith(("/app", "/login", "/plans")), (which, role, href)
        assert seen, role


# ---------------------------------------------------------------- Q9: every form posts as a browser would


def form_world(tmp_path, role: str):
    """Two agencies (so the picker shows Switch), a client with a checklist item, a notice with Undo, an archived
    client, and the member under test signed in."""
    from cryptography.fernet import Fernet
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    env.svc.add_checklist_item(actor, agency, c, phase="free_week", title="Call them")
    env.svc.create_contact(actor, agency, c, first_name="Zed", last_name="Quimby", phone="+15595550101")
    gone = env.svc.create_client(actor, agency, name="Old Bakery")
    env.svc.archive_client(actor, agency, gone, archived=True)
    if role == "owner":
        member, email = owner, "owner@agency.com"
    else:
        email = {"admin": "ada@agency.com", "staff": "sam@agency.com"}[role]
        env.svc.add_member(agency, email, role)
        member = env.signed_in(email)
        member.get("/agency")
    env.svc.create_agency("North Agency", email)   # a second agency: the picker's Switch form
    member.get("/agency")
    return env, agency, c, gone, member


def shown_forms(member, c: int, gone: int, role: str) -> list[tuple[str, object]]:
    """(page, form) for each form on Today, Find, the picker, the notice, the archived Home and About; the
    destructive ones (archive, delete) last so the others still find their client."""
    searched(member)
    urls = ["/agency", "/agency/find", f"/agency/c/{c}", f"/agency/c/{gone}", f"/agency/c/{c}/about"]
    out = []
    for url in urls:
        got = member.get(url)
        assert got.status_code == 200, (role, url)
        out += [(url, f) for f in forms(got.get_data(as_text=True), url)]
    # the notice with Undo: archive something through the owner path, then read /agency
    if role != "staff":
        member.post(f"/agency/c/{c}/archive", data={"csrf": csrf_of(member), "archived": "1"})
        notice_html = member.get("/agency").get_data(as_text=True)
        undo = [f for f in forms(notice_html, "/agency") if f.fields.get("archived") == ["0"]]
        assert len(undo) == 1, role
        out.append(("/agency notice", undo[0]))
        member.post(f"/agency/c/{c}/archive", data={"csrf": csrf_of(member), "archived": "0"})
    last = ("/archive", "/delete")
    return sorted(out, key=lambda pf: pf[1].action.endswith(last))


@pytest.mark.parametrize("role", ["owner", "admin", "staff"])
@pytest.mark.parametrize("body", ["browser", "empty"])
def test_q9_every_form_posts_as_a_browser_would(tmp_path, role, body):
    """F15(a): each form is posted with browser defaults and, in a fresh world, with an empty body; both with csrf."""
    env, _agency, c, gone, member = form_world(tmp_path, role)
    found = shown_forms(member, c, gone, role)
    assert found, role
    for page, form in found:
        if form.method != "post":
            got = member.get(form.action, query_string={k: v for k, v in form.fields.items()})
        else:
            data = {k: list(v) for k, v in form.fields.items()} if body == "browser" else {}
            data["csrf"] = [csrf_of(member)]
            got = member.post(form.action, data=data)
        assert got.status_code not in (403, 404, 405, 500), f"{role} / {body} / {page}: {form.action} -> {got.status_code}"
    # the delete confirm with an empty name: its refusal, and the client stays
    if role != "staff":
        got = member.post(f"/agency/c/{c}/delete", data={"csrf": csrf_of(member), "confirm_name": "",
                                                         "back": f"/agency/c/{c}/about"}, follow_redirects=True)
        assert "Type the client's name exactly to delete it." in plain_text(parse(got.get_data(as_text=True)))
    with closing(env.svc.store.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM client_accounts WHERE id = ?", (c,)).fetchone()[0] == 1


# ---------------------------------------------------------------- a client login is sent to the app


def test_client_login_is_sent_to_the_app_from_every_new_page(menv, world):
    owner, agency, actor, c, _rt = world
    menv.svc.invite_client_user(actor, agency, c, "pat@valley.example")
    pat = menv.signed_in("pat@valley.example")
    for url in (f"/agency/c/{c}/setup", f"/agency/c/{c}/more", "/agency/more", "/agency/find"):
        got = pat.get(url)
        assert got.status_code == 302 and got.headers["Location"].endswith("/app"), url
    got = pat.post("/agency/find", data={"csrf": csrf_of(pat), "q": "Zed"})
    assert got.status_code == 302 and got.headers["Location"].endswith("/app")
    # F15(c): every agency href the owner sees on the phase 2 pages
    gathered = {h.split("#")[0] for html in pages_for(owner, c, "owner").values() for h in hrefs(html)}
    gathered = sorted(h for h in gathered if h.startswith("/agency"))
    assert len(gathered) > 10
    for href in gathered:
        got = pat.get(href)
        assert got.status_code == 302 and got.headers["Location"].endswith("/app"), href


# ---------------------------------------------------------------- page scans


def scan_members(menv, world):
    owner, agency, _actor, c, _rt = world
    approved_number(world)
    texted_in(world)
    staff = staff_client(menv, agency)
    return c, {"owner": pages_for(owner, c, "owner"), "staff": pages_for(staff, c, "staff")}


def test_phase2_pages_have_at_most_5_choices_and_2_text_links(menv, world):
    _c, pages = scan_members(menv, world)
    for role, by_name in pages.items():
        for name, html in by_name.items():
            assert main_choices(html) <= 5, f"{role} / {name}: {main_choices(html)} main choices"
            assert len(text_links(html)) <= 2, f"{role} / {name}: {text_links(html)}"


CURRENT_TAB = {"Today", "Today all", "Home", "Set up", "Client More", "Agency More"}   # F14(a)


def test_phase2_pages_read_well(menv, world):
    _c, pages = scan_members(menv, world)
    for role, by_name in pages.items():
        for name, html in by_name.items():
            where = f"{role} / {name}"
            nodes = nodes_of(html)
            assert len([n for n in nodes if n.tag == "h1"]) == 1, where
            labelled = {n.attrs.get("for") for n in nodes if n.tag == "label"}
            for node in nodes:
                if node.tag in ("input", "select", "textarea") and (node.attrs.get("type") or "").lower() not in (
                        "hidden", "submit", "button", "image", "reset"):
                    inside_label = any(a.tag == "label" for a in ancestors(node))
                    assert node.attrs.get("aria-label") or node.attrs.get("id") in labelled or inside_label, \
                        f"{where}: a field with no label: {node.attrs}"
            body = next(n for n in nodes if n.tag == "body")
            for svg in (n for n in body.descendants() if n.tag == "svg"):
                assert any(n.attrs.get("aria-hidden") == "true" for n in [svg, *ancestors(svg)]), f"{where}: {svg.attrs}"
            assert any(n.tag == "a" and n.attrs.get("href") == "#main" for n in nodes), where
            current = [n for n in nodes if n.tag in ("a", "summary") and "ui-tab" in n.classes and n.attrs.get("aria-current") == "page"]
            assert len(current) == (1 if name in CURRENT_TAB else 0), f"{where}: {len(current)} current tabs"
            for p in (n for n in find_main(parse(html)).descendants() if n.tag == "p"):   # F15(b)
                assert len(plain_text(p).split()) <= 25, f"{where}: {plain_text(p)!r}"


def ancestors(node: Node) -> list[Node]:
    out, up = [], node.parent
    while up is not None:
        out.append(up)
        up = up.parent
    return out


def test_phase2_pages_keep_the_csp(menv, world):
    owner, agency, _actor, c, _rt = world
    searched(owner)
    for name, url in phase2_pages(c).items():
        response = owner.get(url)
        nonce = re.search(r"'nonce-([^']+)'", response.headers["Content-Security-Policy"]).group(1)
        html = response.get_data(as_text=True)
        assert all(f'nonce="{nonce}"' in attrs for attrs in re.findall(r"<script(?![^>]*\bsrc=)([^>]*)>", html)), name
        sources = [s.split("?")[0] for s in re.findall(r"<script[^>]*\bsrc=\"([^\"]+)\"", html)]
        assert all(s.endswith("/static/gambit.js") for s in sources), (name, sources)
        for node in nodes_of(html):
            assert not [a for a in node.attrs if a.lower().startswith("on")], (name, node.tag, node.attrs)
            assert "style" not in node.attrs, (name, node.tag, node.attrs)


def test_phase2_words_made_in_python_have_no_dashes(menv, world, monkeypatch):
    owner, agency, actor, c, rt = world
    approved_number(world)
    texted_in(world, body="Need a plumber")
    ann = menv.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    ui.agent_draft(menv.svc, rt.msg, actor, agency, c, ann, monkeypatch)
    ui.invoice(menv.svc, agency, c, 1001, 24900, "sent", "2026-01-02")
    _approval(menv.svc, agency, c)
    customer = ["Valley Plumbing", "1 Main St, Fresno, CA 93721", "Need a plumber", "Ann Lee", "ann@x.example",
                "Solwise Agency", "Solwise", "owner@agency.com"]
    for url in ("/agency", "/agency?needs=all", f"/agency/c/{c}", f"/agency/c/{c}/setup"):
        words = plain_text(find_main(parse(owner.get(url).get_data(as_text=True))))
        frame = " ".join(plain_text(n) for n in parse(owner.get(url).get_data(as_text=True)).descendants()
                         if "ui-frame" in n.classes)
        text = f"{words} {frame}"
        for data in customer:
            text = text.replace(data, " ")
        text = re.sub(r"\+?\d[\d ()]{6,}\d", " ", text)   # phone numbers are customer data
        assert not [d for d in DASHES if d in text], (url, [m for m in re.findall(r"\S*[-–—]\S*", text)])


# ---------------------------------------------------------------- app.css stays only while agency templates use it


def app_css_classes() -> set[str]:
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "app.css").read_text(encoding="utf-8"), flags=re.DOTALL)
    selectors = re.findall(r"([^{}]+)\{", css)
    return {m for sel in selectors for m in re.findall(r"\.([A-Za-z_][\w-]*)", sel)}


def app_css_classes_in_agency_templates() -> set[str]:
    defined = app_css_classes()
    used: set[str] = set()
    for path in (TEMPLATES / "agency").glob("*.html"):
        raw = path.read_text(encoding="utf-8")
        for attr in re.findall(r"class=\"([^\"]*)\"", raw):
            words = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", " ", attr).split()
            quoted = re.findall(r"'([\w -]+)'", attr)   # classes inside a Jinja expression: 'btn btn-small'
            used |= {w for w in words + [q for item in quoted for q in item.split()] if w in defined}
    return used


def test_agency_templates_using_app_css_classes():
    assert app_css_classes_in_agency_templates() == set()   # 3f: empty, so app.css leaves the agency frame


def test_app_css_is_linked_exactly_while_agency_templates_use_it(menv, world):
    owner, *_ = world
    head = head_of(owner.get("/agency").get_data(as_text=True))
    sheets = [n.attrs["href"] for n in parse(head).descendants() if n.tag == "link" and n.attrs.get("rel") == "stylesheet"]
    linked = any(s.split("?")[0].endswith("/static/app.css") for s in sheets)
    assert linked == bool(app_css_classes_in_agency_templates()) is False   # 3f: no class left, no link


# ---------------------------------------------------------------- phase 3: legacy classes may only shrink (spec 6.5)


LEGACY_SHEETS = ("app.css", "product.css", "workspace.css")   # 3f: agency.css deleted (only agency templates used it)


def legacy_classes() -> set[str]:
    """Every class the agency layout's older sheets define (not ui-)."""
    out: set[str] = set()
    for name in LEGACY_SHEETS:
        css = re.sub(r"/\*.*?\*/", "", (STATIC / name).read_text(encoding="utf-8"), flags=re.DOTALL)
        out |= {m for sel in re.findall(r"([^{}]+)\{", css) for m in re.findall(r"\.([A-Za-z_][\w-]*)", sel)}
    return {c for c in out if not c.startswith("ui-")}


def legacy_used(path: Path) -> set[str]:
    defined, used = legacy_classes(), set()
    for attr in re.findall(r"class=\"([^\"]*)\"", path.read_text(encoding="utf-8")):
        words = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", " ", attr).split()
        quoted = re.findall(r"'([\w -]+)'", attr)
        used |= {w for w in words + [q for item in quoted for q in item.split()] if w in defined}
    return used


# After 3a: may only shrink, phase by phase, until 3f leaves only what _layout.html needs before it drops the sheets.
LEGACY_AFTER_3A: set[str] = set()   # 3f: empty (spec 16)


def test_legacy_classes_in_agency_templates_only_shrink():
    used = set().union(*(legacy_used(p) for p in (TEMPLATES / "agency").glob("*.html")))
    assert used <= LEGACY_AFTER_3A, sorted(used - LEGACY_AFTER_3A)


@pytest.mark.parametrize("name", ["inbox.html", "conversation.html", "calls.html", "appointments.html",
                                  "appointment.html", "book.html",
                                  "email_list.html", "contacts.html", "contact.html", "import.html",
                                  "settings.html", "pipeline.html", "billing.html", "invoice.html", "money.html",
                                  "ai_agents.html", "chat.html", "sol_replies.html", "brand.html",
                                  "booking.html", "_booking_type_fields.html", "forms.html", "messaging.html",
                                  "activity.html", "approvals.html", "health.html", "usage.html", "unmatched_email.html", "templates.html", "template_edit.html", "agents.html", "agent_edit.html", "account_templates.html", "account_template.html", "plans.html", "rebilling.html", "report.html", "automations.html", "automation.html", "start.html", "report_abuse.html"])   # 3b adds the Calendar, 3c Customers, 3f the rest
def test_answer_templates_use_no_legacy_class(name):
    assert legacy_used(TEMPLATES / "agency" / name) == set()


@pytest.mark.parametrize("path", ["/agency/c/{c}/automations", "/agency/c/{c}/account-template", "/agency/account-templates",
                                  "/agency/templates", "/agency/activity", "/agency/approvals", "/agency/agents",
                                  "/agency/usage", "/agency/c/{c}/usage", "/agency/health", "/agency/plans",
                                  "/agency/rebilling", "/agency/c/{c}/report"])
def test_phase3f_pages_have_at_most_5_main_choices(menv, world, path):   # 3f (spec 13, 16)
    owner, _agency, _actor, c, _rt = world
    response = owner.get(path.format(c=c))
    if response.status_code == 404:   # a page switched off in this test world (plans and rebilling need money on)
        pytest.skip("not offered here")
    assert response.status_code == 200, path
    html = response.get_data(as_text=True)
    assert main_choices(html) <= 5, f"{path}: {main_choices(html)} main choices"


# ---- 3f review fixes (2026-11-26)
def seeded_3f(world):
    from gambit.automations import workflows
    from test_ui_home import _approval
    owner, agency, actor, c, rt = world
    crm = rt.crm
    for i in range(3):
        _approval(crm, agency, c)
        crm.register_agent(actor, agency, name=f"Bot {i}", purpose="", allowed_actions=["note.create"])
        crm.create_template_from_client(actor, agency, c, f"Setup {i}")
    hook = workflows.add_workflow(crm, actor, agency, c, name="From Zapier", trigger="webhook",
                                  steps=[{"type": "email", "subject": "Hi", "body": "Hello"}], active=True)
    return hook


def test_review_3f_i3_repeated_items_stay_within_5_choices(menv, world):
    owner, agency, actor, c, rt = world
    hook = seeded_3f(world)
    for path in ("/agency/approvals", "/agency/agents", "/agency/templates", f"/agency/c/{c}/automations/{hook}"):
        html = owner.get(path).get_data(as_text=True)
        assert main_choices(html) <= 5, f"{path}: {main_choices(html)} main choices"


def test_review_3f_i1_rows_without_a_picture_get_a_one_text_column():
    css = (STATIC / "ui.css").read_text(encoding="utf-8")
    assert ".ui-row:not(:has(> .ui-row-picture))" in css


def test_review_3f_i2_m4_m7_labels_confirm_action_and_step_numbers(menv, world):
    owner, agency, actor, c, rt = world
    hook = seeded_3f(world)
    plans = (TEMPLATES / "agency" / "plans.html").read_text(encoding="utf-8")
    assert "template_select('', \"pln-t\")" in plans
    html = owner.get("/agency/account-templates").get_data(as_text=True)
    assert 'action=""' not in html
    assert "Step 1:" in owner.get(f"/agency/c/{c}/automations/{hook}").get_data(as_text=True)


def test_review_3f_m5_m6_link_colour_and_start_sheet_order():
    css = (STATIC / "ui.css").read_text(encoding="utf-8")
    assert "\n.ui-agency a {" not in css   # review M5: plain links take gambit.css colours; ui- link classes keep theirs
    start = (TEMPLATES / "agency" / "start.html").read_text(encoding="utf-8")
    assert "{% block head_last %}" in start and "{% block head_extra %}" not in start

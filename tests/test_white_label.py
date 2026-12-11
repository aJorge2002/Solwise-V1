"""White label part 1, brand (2026-11-24, spec docs/superpowers/specs/2026-11-24-white-label-design.md): crm.db v10, the
agency's brand (name, logo, accent, support email, Powered by Solwise), where it shows (public pages, the phone app and
its sign in, emails to client users) and custom domains (only hosts the Solwise owner marked connected are trusted)."""

from __future__ import annotations

import io
import json
import re
import sqlite3
from contextlib import closing

import pytest
from test_agency_web import AgencyEnv, text

import gambit.crm.store as store_mod
from gambit.crm import brand
from gambit.crm.access import ACTIONS, AGENT_NEVER, ROLE_ACTIONS, Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.crm.service import CrmService
from gambit.crm.store import TABLES, CrmStore

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 40
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 40
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 40
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
GIF = b"GIF89a" + b"\x00" * 40


# ---------------------------------------------------------------- crm.db v10
def test_new_file_is_v10_with_the_brand_tables(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION == 19
        cols = {r[1] for r in conn.execute("PRAGMA table_info(agency_brand)")}
        dcols = {r[1] for r in conn.execute("PRAGMA table_info(agency_domains)")}
    assert {"agency_brand", "agency_domains"} <= names and {"agency_brand", "agency_domains"} <= set(TABLES)
    assert {"agency_id", "display_name", "logo", "logo_type", "accent", "support_email", "show_powered", "updated_at"} <= cols
    assert {"id", "agency_id", "host", "status", "created_at", "connected_at"} <= dcols


def test_v9_file_moves_to_v10_and_keeps_its_rows(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:   # make it a version 9 file again
        conn.execute("DROP TABLE agency_onboarding")   # 2026-11-27: and the v14 table (first run)
        conn.execute("DROP TABLE results_drafts")   # 2026-11-27: and the v14 table (first run)
        conn.execute("DROP TABLE agent_jobs")   # 2026-11-24: and the v13 table (agents)
        conn.execute("DROP TABLE ai_reply_quiet")   # 2026-11-24: and the v12 tables (Sol answers texts and chats)
        conn.execute("DROP TABLE ai_reply_jobs")
        conn.execute("DROP TABLE ai_reply_settings")
        conn.execute("DROP TABLE plan_signups")   # 2026-11-24: and the v11 tables (white label part 2)
        conn.execute("DROP TABLE agency_plans")
        conn.execute("DROP TABLE usage_invoices")
        conn.execute("DROP TABLE rebill_client_markups")
        conn.execute("DROP TABLE rebill_settings")
        conn.execute("DROP TABLE agency_slugs")
        conn.execute("DROP TABLE agency_domains")
        conn.execute("DROP TABLE agency_brand")
        conn.execute("PRAGMA user_version = 9")
        conn.execute("INSERT INTO agencies (name, kind, created_at) VALUES ('A', 'agency', 'now')")
        conn.commit()
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == store_mod.SCHEMA_VERSION
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"agency_brand", "agency_domains", "account_templates"} <= names
        assert conn.execute("SELECT name FROM agencies").fetchone()[0] == "A"
        assert conn.execute("SELECT show_powered FROM agency_brand").fetchall() == []


# ---------------------------------------------------------------- checks (pure)
@pytest.mark.parametrize("data,declared,kind", [(PNG, "image/png", "image/png"), (JPEG, "image/jpeg", "image/jpeg"),
                                                (WEBP, "image/webp", "image/webp")], ids=["png", "jpeg", "webp"])
def test_logo_kinds_allowed(data, declared, kind):
    assert brand.check_logo(data, declared) == kind


@pytest.mark.parametrize("data,declared", [(SVG, "image/svg+xml"), (SVG, "image/png"), (GIF, "image/gif"),
                                           (PNG, "image/jpeg"), (JPEG, "image/png"), (b"", "image/png"),
                                           (PNG + b"\x00" * (200 * 1024), "image/png")],
                         ids=["svg", "svg-as-png", "gif", "png-as-jpeg", "jpeg-as-png", "empty", "too-big"])
def test_logo_refused(data, declared):
    with pytest.raises(Invalid):
        brand.check_logo(data, declared)


def test_contrast_ratio_with_white():
    assert round(brand.contrast_with_white("#000000"), 1) == 21.0
    assert round(brand.contrast_with_white("#ffffff"), 1) == 1.0
    assert brand.contrast_with_white("#767676") >= 4.5 > brand.contrast_with_white("#777777")


@pytest.mark.parametrize("value,expected", [("#1D4ED8", "#1d4ed8"), (" #767676 ", "#767676"), ("", "")])
def test_accent_ok(value, expected):
    assert brand.check_accent(value) == expected


@pytest.mark.parametrize("value", ["#ffffff", "#777777", "#fff", "red", "1d4ed8", "#1d4ed8;color:red", "#ggg000"])
def test_accent_refused(value):
    with pytest.raises(Invalid):
        brand.check_accent(value)


def test_display_name_and_email_checks():
    assert brand.check_name("  Bright Agency ") == "Bright Agency"
    for bad in ("<b>x</b>", "a" * 61, "x>y"):
        with pytest.raises(Invalid):
            brand.check_name(bad)
    assert brand.check_email(" Help@Bright.Example ") == "help@bright.example"
    assert brand.check_email("") == ""
    with pytest.raises(Invalid):
        brand.check_email("not an email")


@pytest.mark.parametrize("value,expected", [("App.Agency.com", "app.agency.com"), ("app.agency.com.", "app.agency.com"),
                                            ("book.xn--bcher-kva.example", "book.xn--bcher-kva.example")])
def test_host_ok(value, expected):
    assert brand.check_host(value) == expected


@pytest.mark.parametrize("value", ["solwise.org", "app.solwise.org", "SOLWISE.ORG.", "1.2.3.4", "localhost", "[::1]",
                                   "http://app.agency.com", "app.agency.com/x", "app..agency.com", "-a.agency.com",
                                   "a_b.agency.com", ("a" * 60 + ".") * 5 + "com", "app.agency.com:8080", ""],
                         ids=lambda v: v[:30] or "empty")
def test_host_refused(value):
    with pytest.raises(Invalid):
        brand.check_host(value)


def test_brand_manage_is_owner_and_admin_only():
    assert "brand.manage" in ACTIONS and "brand.manage" in AGENT_NEVER
    assert "brand.manage" in ROLE_ACTIONS["owner"] and "brand.manage" in ROLE_ACTIONS["admin"]
    assert "brand.manage" not in ROLE_ACTIONS["staff"] and "brand.manage" not in ROLE_ACTIONS["client"]


# ---------------------------------------------------------------- service
@pytest.fixture
def svc(tmp_path):
    return CrmService(CrmStore(tmp_path / "crm.db"))


def member(svc, agency, email, role, user):
    if role != "owner":
        svc.add_member(agency, email, role)
    svc.memberships_for(user, email, True)
    return Actor.user(user)


def test_owner_saves_brand_and_activity_is_written(svc):
    a = svc.create_agency("Bright", "o@bright.example")
    owner = member(svc, a, "o@bright.example", "owner", "u1")
    assert brand.settings(svc, owner, a)["show_powered"] is True   # on by default
    brand.save(svc, owner, a, display_name="Bright Growth", accent="#1d4ed8", support_email="help@bright.example",
               show_powered=False, logo=(PNG, "image/png"))
    got = brand.public(svc, a)
    assert got == {"agency_id": a, "name": "Bright Growth", "accent": "#1d4ed8", "support_email": "help@bright.example",
                   "show_powered": False, "has_logo": True}
    assert brand.logo(svc, a) == (PNG, "image/png")
    brand.save(svc, owner, a, display_name="Bright Growth", accent="", support_email="", show_powered=True,
               remove_logo=True)
    assert brand.logo(svc, a) is None and brand.public(svc, a)["show_powered"] is True
    actions = [r[0] for r in svc.store.connect().execute("SELECT action FROM activity WHERE target_type = 'brand'")]
    assert actions == ["brand.manage", "brand.manage"]


def test_a_bad_value_changes_nothing(svc):
    a = svc.create_agency("Bright", "o@bright.example")
    owner = member(svc, a, "o@bright.example", "owner", "u1")
    with pytest.raises(Invalid):
        brand.save(svc, owner, a, display_name="Bright", accent="#ffffff", support_email="", show_powered=True)
    with pytest.raises(Invalid):
        brand.save(svc, owner, a, display_name="Bright", accent="", support_email="", show_powered=True,
                   logo=(SVG, "image/svg+xml"))
    assert brand.public(svc, a) is None


def test_staff_and_agents_cannot_change_brand_or_domains(svc):
    a = svc.create_agency("Bright", "o@bright.example")
    staff = member(svc, a, "s@bright.example", "staff", "u2")
    agent = Actor.agent(svc.register_agent_admin(a, name="Bot", purpose="x", allowed_actions=["contact.create"],
                                                 client_ids=[]))
    for who in (staff, agent):
        with pytest.raises((Forbidden, NotFound)):
            brand.save(svc, who, a, display_name="Mine", accent="", support_email="", show_powered=False)
        with pytest.raises((Forbidden, NotFound)):
            brand.add_domain(svc, who, a, "app.bright.example")
        with pytest.raises((Forbidden, NotFound)):
            brand.settings(svc, who, a)
    assert brand.public(svc, a) is None


def test_other_agencies_never_see_or_change_a_brand(svc):
    a = svc.create_agency("Bright", "o@bright.example")
    b = svc.create_agency("Other", "o@other.example")
    owner_a = member(svc, a, "o@bright.example", "owner", "u1")
    owner_b = member(svc, b, "o@other.example", "owner", "u3")
    brand.save(svc, owner_a, a, display_name="Bright Growth", accent="", support_email="", show_powered=True)
    with pytest.raises(NotFound):
        brand.settings(svc, owner_b, a)
    with pytest.raises(NotFound):
        brand.save(svc, owner_b, a, display_name="Taken", accent="", support_email="", show_powered=True)
    assert brand.public(svc, a)["name"] == "Bright Growth"


def test_domains_wait_until_the_solwise_owner_connects_them(svc):
    a = svc.create_agency("Bright", "o@bright.example")
    b = svc.create_agency("Other", "o@other.example")
    owner_a = member(svc, a, "o@bright.example", "owner", "u1")
    owner_b = member(svc, b, "o@other.example", "owner", "u3")
    brand.add_domain(svc, owner_a, a, "App.Bright.Example")
    [row] = brand.domains(svc, owner_a, a)
    assert row["host"] == "app.bright.example" and row["status"] == "waiting"
    assert brand.agency_for_host(svc, "app.bright.example") is None   # not trusted while waiting
    with pytest.raises(Invalid):
        brand.add_domain(svc, owner_a, a, "book.bright.example")     # one domain per agency
    brand.connect_domain(svc, "app.bright.example")
    assert brand.agency_for_host(svc, "APP.bright.example:443") == a
    assert brand.connected_host(svc, a) == "app.bright.example" and brand.connected_host(svc, b) is None
    assert brand.domains(svc, owner_b, b) == []
    with pytest.raises(NotFound):
        brand.remove_domain(svc, owner_b, b, row["id"])
    brand.disconnect_domain(svc, "app.bright.example")
    assert brand.agency_for_host(svc, "app.bright.example") is None
    brand.remove_domain(svc, owner_a, a, row["id"])
    assert brand.domains(svc, owner_a, a) == []
    with pytest.raises(NotFound):
        brand.connect_domain(svc, "nobody.example")
    kinds = [r[0] for r in svc.store.connect().execute("SELECT summary FROM activity WHERE target_type = 'domain' ORDER BY id")]
    assert len(kinds) == 4


def test_admin_command_connects_and_lists_domains(tmp_path, capsys):
    from gambit.crm.admin import main
    db = str(tmp_path / "crm.db")
    svc = CrmService(CrmStore(db))
    a = svc.create_agency("Bright", "o@bright.example")
    owner = member(svc, a, "o@bright.example", "owner", "u1")
    brand.add_domain(svc, owner, a, "app.bright.example")
    assert main(["--db", db, "domains"]) == 0
    assert "app.bright.example" in capsys.readouterr().out
    assert main(["--db", db, "connect-domain", "app.bright.example"]) == 2   # 2026-11-24 review: --agency is required
    assert main(["--db", db, "connect-domain", "app.bright.example", "--agency", str(a + 1)]) == 1   # not its claim
    assert brand.agency_for_host(svc, "app.bright.example") is None
    assert main(["--db", db, "connect-domain", "app.bright.example", "--agency", str(a)]) == 0
    assert brand.agency_for_host(svc, "app.bright.example") == a
    assert main(["--db", db, "disconnect-domain", "app.bright.example"]) == 0
    assert brand.agency_for_host(svc, "app.bright.example") is None
    assert main(["--db", db, "connect-domain", "nobody.example", "--agency", str(a)]) == 1


# ---------------------------------------------------------------- emails to client users
class _Aws:
    def __init__(self):
        self.sent = []

    def send_raw(self, *, from_, to, raw):
        self.sent.append((from_, to, raw))
        return "m1"


class _Msg:
    def __init__(self, crm):
        self.crm, self.aws = crm, _Aws()

    def providers(self, agency_id):
        return type("P", (), {"aws": self.aws})()


def test_emails_to_client_users_carry_the_agency_name(svc):
    from gambit.messaging import notify
    a = svc.create_agency("Bright", "o@bright.example")
    owner = member(svc, a, "o@bright.example", "owner", "u1")
    c = svc.create_client(owner, a, name="Valley Plumbing")
    with svc.transaction() as conn:
        conn.execute("INSERT INTO agency_messaging (agency_id, sender_email, updated_at) VALUES (?, 'hi@bright.example', 'now')",
                     (a,))
    brand.save(svc, owner, a, display_name="Bright Growth", accent="", support_email="", show_powered=True)
    with svc.transaction() as conn:
        notify.queue_notice(conn, a, c, to="pat@valley.example", subject="Results", body="Hi", key="k", now="now")
        row = dict(conn.execute("SELECT * FROM outbox").fetchone())
    msg = _Msg(svc)
    with svc._reading() as conn:
        notify.send_notice(conn, row, msg)
    raw = msg.aws.sent[0][2].decode()
    assert "From: Bright Growth <hi@bright.example>" in raw


# ---------------------------------------------------------------- web
@pytest.fixture
def env(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    import gambit.web.capture_routes as capture_routes
    monkeypatch.setattr(capture_routes, "MIN_SECONDS", 0)
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


HOURS = {d: [["08:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Bright", "owner@bright.example")
    client = env.signed_in("owner@bright.example")
    actor = env.owner_actor(client, "owner@bright.example")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing")
    cap = env.app.config["CAPTURE"]
    pat = cap.add_person(actor, agency, c, name="Pat Plumber", email="pat@valley.example", hours=HOURS)
    cap.add_type(actor, agency, c, name="Free estimate", minutes=60, notice_minutes=0, people=[pat])
    return client, agency, actor, c


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def test_brand_page_saves_and_serves_the_logo(env, world):
    client, agency, _actor, _c = world
    page = client.get("/agency/brand")
    assert page.status_code == 200 and "Brand" in text(page) and page.headers["Cache-Control"] == "no-store"
    assert client.post("/agency/brand", data={"op": "brand", "display_name": "X"}).status_code == 403   # no CSRF
    response = client.post("/agency/brand", data={
        "csrf": env.csrf(client), "op": "brand", "display_name": "Bright Growth", "accent": "#1d4ed8",
        "support_email": "help@bright.example", "logo": (io.BytesIO(PNG), "logo.png", "image/png")},
        content_type="multipart/form-data")
    assert response.status_code == 302
    got = brand.public(env.svc, agency)
    assert got["name"] == "Bright Growth" and got["has_logo"] and got["show_powered"] is False   # box left unticked
    visitor = env.app.test_client()
    logo = visitor.get(f"/brand/{agency}/logo")
    assert logo.status_code == 200 and logo.data == PNG and logo.headers["Content-Type"] == "image/png"
    assert logo.headers["X-Content-Type-Options"] == "nosniff" and "max-age" in logo.headers["Cache-Control"]
    assert visitor.get("/brand/999/logo").status_code == 404
    assert visitor.get("/brand/99999999999999999999/logo").status_code == 404


def test_brand_page_refuses_a_disguised_logo_and_a_pale_accent(env, world):
    client, agency, _actor, _c = world
    client.post("/agency/brand", data={
        "csrf": env.csrf(client), "op": "brand", "display_name": "Bright", "accent": "",
        "logo": (io.BytesIO(SVG), "logo.png", "image/png")}, content_type="multipart/form-data")
    assert brand.public(env.svc, agency) is None
    page = text(client.get("/agency/brand"))
    assert "PNG, JPEG or WebP" in page
    post(env, client, "/agency/brand", op="brand", display_name="Bright", accent="#eeeeee")
    assert brand.public(env.svc, agency) is None
    assert env.app.test_client().get(f"/brand/{agency}/logo").status_code == 404


def test_staff_get_404_on_the_brand_page(env, world):
    _client, agency, _actor, _c = world
    env.svc.add_member(agency, "sam@bright.example", "staff")
    sam = env.signed_in("sam@bright.example")
    sam.get("/agency")
    assert sam.get("/agency/brand").status_code == 404
    assert post(env, sam, "/agency/brand", op="brand", display_name="Mine").status_code == 404
    assert post(env, sam, "/agency/brand", op="add_domain", host="app.sam.example").status_code == 404
    assert brand.public(env.svc, agency) is None
    assert "/agency/brand" not in text(sam.get("/agency"))


def test_the_domain_section_shows_the_dns_line_and_status(env, world):
    client, agency, _actor, _c = world
    post(env, client, "/agency/brand", op="add_domain", host="app.bright.example")
    page = text(client.get("/agency/brand"))
    assert "app.bright.example" in page and "CNAME" in page and "solwise.org" in page and "Waiting" in page
    post(env, client, "/agency/brand", op="add_domain", host="solwise.org")
    assert "solwise.org" in text(client.get("/agency/brand"))   # refused, the notice says so
    brand.connect_domain(env.svc, "app.bright.example")
    assert "Connected" in text(client.get("/agency/brand"))


def set_brand(env, agency, actor, **values):
    defaults = {"display_name": "Bright Growth", "accent": "#1d4ed8", "support_email": "", "show_powered": False}
    brand.save(env.svc, actor, agency, **{**defaults, **values})


def test_public_pages_show_the_brand_and_keep_report_abuse(env, world):
    _client, agency, actor, c = world
    visitor = env.app.test_client()
    plain = text(visitor.get("/b/valley-plumbing/free-estimate"))
    assert "Powered by Solwise" in plain and "Report abuse" in plain and "Bright Growth" not in plain
    set_brand(env, agency, actor, logo=(PNG, "image/png"))
    page = text(visitor.get("/b/valley-plumbing/free-estimate"))
    # R20 (UI revamp 5): old words "--cp-primary: #1d4ed8", new "--ui-brand: #1d4ed8" (public pages moved to ui.css)
    assert "Bright Growth" in page and f"/brand/{agency}/logo" in page and "--ui-brand: #1d4ed8" in page
    assert "Powered by Solwise" not in page and "Report abuse" in page
    set_brand(env, agency, actor, show_powered=True)
    assert "Powered by Solwise" in text(visitor.get("/b/valley-plumbing/free-estimate"))


# 2026-12-08: every public page kind, under each brand setting (no brand, brand, brand with "Powered by", brand with logo).
# Before, these pages were checked only with the default brand; the settings were checked on the booking page alone.
BRAND_CASES = {
    "no_brand": None,
    "brand": {},
    "brand_powered": {"show_powered": True},
    "brand_logo": {"logo": (PNG, "image/png")},
}


@pytest.mark.parametrize("case", list(BRAND_CASES))
def test_every_public_page_kind_follows_the_brand_settings(env, world, case):
    _client, agency, actor, c = world
    from gambit.capture import forms
    from gambit.money import billing
    cap = env.app.config["CAPTURE"]
    settings = BRAND_CASES[case]
    if settings is not None:
        set_brand(env, agency, actor, **settings)
    forms.add_form(cap, actor, agency, c, name="Quote", fields=[{"key": "name", "label": "Name", "required": True},
                                                                      {"key": "email", "label": "Email", "required": True}])
    money = env.app.config["MONEY"]
    billing.set_stripe(money["crm"], money["sealer"], agency, key="sk_test_x", webhook_secret="whsec_x", markup=0)
    client = world[0]
    post(env, client, f"/agency/c/{c}/billing", op="invoice", title="Setup", to_email="pat@valley.example",
         due_date="2026-12-15", desc_1="Setup", qty_1="1", unit_1="100", desc_2="", qty_2="", unit_2="")
    inv = env.svc.store.connect().execute("SELECT id, pay_token FROM invoices").fetchone()
    post(env, client, f"/agency/c/{c}/billing/invoices/{inv[0]}", op="send")
    person = env.svc.store.connect().execute("SELECT connect_token FROM calendar_people").fetchone()[0]
    visitor = env.app.test_client()
    page = text(visitor.get("/b/valley-plumbing/free-estimate"))
    slot = re.search(r'name="start" value="([^"]+)"', page).group(1)
    t = re.search(r'name="t" value="([^"]+)"', page).group(1)
    manage = visitor.post("/b/valley-plumbing/free-estimate", data={"t": t, "start": slot, "name": "Ann",
                                                                     "phone": "559-555-0101"}).headers["Location"]
    branded = settings is not None
    powered = not branded or bool(settings.get("show_powered"))
    logo = branded and "logo" in settings
    for url in ("/b/valley-plumbing", manage, "/f/valley-plumbing/quote", f"/pay/{inv[1]}", f"/connect/{person}"):
        got = visitor.get(url, follow_redirects=True)
        assert got.status_code == 200, url
        body = text(got)
        assert ("Bright Growth" in body) is branded, (case, url)
        assert ("Powered by Solwise" in body) is powered, (case, url)
        assert (f"/brand/{agency}/logo" in body) is logo, (case, url)
        assert "Report abuse" in body, (case, url)                     # always kept, whatever the brand
    if branded and not powered:
        assert "Solwise" not in text(visitor.get(f"/connect/{person}")).replace("Powered by Solwise", "").split(
            "Report abuse")[0]


def test_another_agencys_pages_do_not_get_this_brand(env, world):
    _client, agency, actor, _c = world
    set_brand(env, agency, actor)
    other = env.svc.create_agency("Other", "boss@other.example")
    boss_client = env.signed_in("boss@other.example")
    boss = env.owner_actor(boss_client, "boss@other.example")
    env.svc.create_client(boss, other, name="Other Roofing")
    cap = env.app.config["CAPTURE"]
    oc = env.svc.store.connect().execute("SELECT id FROM client_accounts WHERE name = 'Other Roofing'").fetchone()[0]
    p = cap.add_person(boss, other, oc, name="Bo", email="bo@x.example", hours=HOURS)
    cap.add_type(boss, other, oc, name="Visit", minutes=30, notice_minutes=0, people=[p])
    page = text(env.app.test_client().get("/b/other-roofing/visit"))
    assert "Bright Growth" not in page and "Powered by Solwise" in page
    assert "Bright Growth" not in text(boss_client.get("/agency/brand"))


# R20 (UI revamp 4): old words "--cp-primary: #1d4ed8", new "--ui-brand: #1d4ed8" (the app moved to ui.css; same brand colour)
def test_the_phone_app_shows_the_brand(env, world):
    client, agency, actor, c = world
    set_brand(env, agency, actor, logo=(PNG, "image/png"))
    post(env, client, f"/agency/c/{c}", op="invite_app", email="pat@valley.example")
    pat = env.signed_in("pat@valley.example")
    page = text(pat.get("/app", follow_redirects=True))
    assert "Bright Growth" in page and f"/brand/{agency}/logo" in page and "--ui-brand: #1d4ed8" in page


# ---------------------------------------------------------------- custom domains on the web
def connected(env, agency, actor, host="app.bright.example"):
    brand.add_domain(env.svc, actor, agency, host)
    brand.connect_domain(env.svc, host)
    return host


def test_sign_in_on_a_connected_domain_is_branded(env, world):
    _client, agency, actor, _c = world
    set_brand(env, agency, actor)
    host = connected(env, agency, actor)
    visitor = env.app.test_client()
    page = text(visitor.get("/login", base_url=f"http://{host}"))
    assert "Bright Growth" in page and "Create one" not in page and 'name="next" value="/app"' in page
    home = visitor.get("/", base_url=f"http://{host}")
    assert home.status_code == 302 and home.headers["Location"].endswith("/app")
    plain = text(visitor.get("/login"))
    assert "Bright Growth" not in plain and "Create one" in plain


def test_a_waiting_or_unknown_host_gets_no_brand(env, world):
    _client, agency, actor, _c = world
    set_brand(env, agency, actor)
    brand.add_domain(env.svc, actor, agency, "app.bright.example")   # waiting
    visitor = env.app.test_client()
    assert "Bright Growth" not in text(visitor.get("/login", base_url="http://app.bright.example"))
    assert "Bright Growth" not in text(visitor.get("/login", base_url="http://evil.example"))


def test_another_agencys_public_page_is_404_on_a_connected_domain(env, world):
    _client, agency, actor, _c = world
    other = env.svc.create_agency("Other", "boss@other.example")
    boss_client = env.signed_in("boss@other.example")
    boss = env.owner_actor(boss_client, "boss@other.example")
    host = connected(env, other, boss, "book.other.example")
    visitor = env.app.test_client()
    assert visitor.get("/b/valley-plumbing/free-estimate", base_url=f"http://{host}").status_code == 404
    assert visitor.get("/b/valley-plumbing/free-estimate").status_code == 200


def test_session_cookies_stay_on_their_own_host(env, world):
    _client, agency, actor, _c = world
    host = connected(env, agency, actor)
    visitor = env.app.test_client()
    response = visitor.get("/login", base_url=f"http://{host}")
    cookie = response.headers.get("Set-Cookie", "")
    assert cookie and "Domain=" not in cookie
    assert "Domain=" not in env.app.test_client().get("/login").headers.get("Set-Cookie", "")


def test_links_use_the_connected_domain_and_never_an_unknown_host(env, world):
    client, agency, actor, c = world
    from gambit.money import billing
    money = env.app.config["MONEY"]
    billing.set_stripe(money["crm"], money["sealer"], agency, key="sk_test_x", webhook_secret="whsec_x", markup=0)
    set_brand(env, agency, actor)
    post(env, client, f"/agency/c/{c}/billing", op="invoice", title="Setup", to_email="pat@valley.example",
         due_date="2026-12-15", desc_1="Setup", qty_1="1", unit_1="100", desc_2="", qty_2="", unit_2="")
    inv = env.svc.store.connect().execute("SELECT id, pay_token FROM invoices").fetchone()
    # signed in on localhost but reached through a Host header Solwise does not know: links never use it
    sneaky = client.post(f"/agency/c/{c}/billing/invoices/{inv[0]}", base_url="http://evil.example",
                         data={"csrf": env.csrf(client), "op": "send"})
    assert sneaky.status_code in (302, 403, 404)
    for row in env.svc.store.connect().execute("SELECT payload FROM outbox WHERE channel = 'notify_email'"):
        assert "evil.example" not in row[0]
    host = connected(env, agency, actor)
    post(env, client, f"/agency/c/{c}/billing/invoices/{inv[0]}", op="send")
    bodies = [json.loads(r[0]) for r in env.svc.store.connect().execute(
        "SELECT payload FROM outbox WHERE channel = 'notify_email' ORDER BY id")]
    last = bodies[-1]
    assert f"https://{host}/pay/{inv[1]}" in last["body"] and "Bright Growth" in last["body"]
    assert "Bright Growth" in last["subject"] and "Solwise" not in last["body"]
    booking = text(client.get(f"/agency/c/{c}/booking"))
    assert f"https://{host}/b/valley-plumbing" in booking


def test_link_base_falls_back_to_the_public_url_not_the_host(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo", "GAMBIT_PUBLIC_URL": "https://solwise.example",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    from gambit.web.brand_pages import link_base
    with env.app.test_request_context("/", base_url="http://evil.example"):
        assert link_base() == "https://solwise.example"
        assert link_base(12345) == "https://solwise.example"
    (tmp_path / "p").mkdir()
    plain = AgencyEnv(tmp_path / "p", extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                                 "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    with plain.app.test_request_context("/", base_url="http://evil.example"):
        assert "evil.example" not in link_base()
    with plain.app.test_request_context("/", base_url="http://localhost:5000"):
        assert link_base() == "http://localhost:5000"


# ---------------------------------------------------------------- 2026-11-24 independent review fixes
def test_a_waiting_claim_cannot_block_the_real_owner_of_a_domain(tmp_path):
    svc = CrmService(CrmStore(tmp_path / "crm.db"))
    a, b = svc.create_agency("Squatter", "o@a.example"), svc.create_agency("Real", "o@b.example")
    owner_a, owner_b = member(svc, a, "o@a.example", "owner", "u1"), member(svc, b, "o@b.example", "owner", "u2")
    brand.add_domain(svc, owner_a, a, "app.real.example")
    brand.add_domain(svc, owner_b, b, "app.real.example")   # a waiting claim is not ownership
    assert brand.domains(svc, owner_a, a) == [] and brand.domains(svc, owner_b, b)[0]["host"] == "app.real.example"
    with pytest.raises(Invalid):
        brand.connect_domain(svc, "app.real.example", agency_id=a)   # Solwise names the agency it checked
    brand.connect_domain(svc, "app.real.example", agency_id=b)
    with pytest.raises(Invalid):   # once connected it is that agency's
        brand.add_domain(svc, owner_a, a, "app.real.example")


def test_adding_a_domain_at_the_same_moment_is_a_plain_message(tmp_path, monkeypatch):
    svc = CrmService(CrmStore(tmp_path / "crm.db"))
    a = svc.create_agency("Bright", "o@bright.example")
    owner = member(svc, a, "o@bright.example", "owner", "u1")
    other = svc.create_agency("Other", "o@other.example")
    with svc.transaction() as conn:   # the other agency's row lands between the check and the insert
        conn.execute("INSERT INTO agency_domains (agency_id, host, status, created_at) VALUES (?, ?, 'connected', ?)",
                     (other, "app.race.example", "now"))
    monkeypatch.setattr(brand, "_taken", lambda conn, host, agency_id: None)   # the check saw nothing
    with pytest.raises(Invalid):
        brand.add_domain(svc, owner, a, "app.race.example")


def test_a_cross_agency_404_on_a_connected_domain_is_never_cached(env, world):
    _client, agency, actor, _c = world
    other = env.svc.create_agency("Other", "boss@other.example")
    boss_client = env.signed_in("boss@other.example")
    boss = env.owner_actor(boss_client, "boss@other.example")
    host = connected(env, other, boss, "book.other.example")
    got = env.app.test_client().get("/b/valley-plumbing/free-estimate", base_url=f"http://{host}")
    assert got.status_code == 404 and "no-store" in got.headers.get("Cache-Control", "")


def test_automation_booking_links_use_the_agencys_connected_domain(tmp_path):
    from types import SimpleNamespace

    from gambit.automations import engine
    svc = CrmService(CrmStore(tmp_path / "crm.db"))
    a = svc.create_agency("Bright", "o@bright.example")
    msg = SimpleNamespace(url=lambda path: "https://solwise.example" + path)
    with svc.transaction() as conn:
        assert engine._public_url(msg, conn, a, "/b/x") == "https://solwise.example/b/x"
        conn.execute("INSERT INTO agency_domains (agency_id, host, status, created_at) VALUES (?, ?, 'waiting', 'now')",
                     (a, "book.bright.example"))
        assert engine._public_url(msg, conn, a, "/b/x") == "https://solwise.example/b/x"   # waiting: not trusted
        conn.execute("UPDATE agency_domains SET status = 'connected'")
        assert engine._public_url(msg, conn, a, "/b/x") == "https://book.bright.example/b/x"

"""UI revamp phase 5 (spec 8.14, 6.5): the public pages (booking, manage, form, chat, connect, pay, join, not available)
load only ui.css, render light inside clients' sites, keep the brand, and use the new booking, pay and join words."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from test_agency_web import AgencyEnv, text

import gambit.web.capture_routes as capture_routes
from gambit.capture import chat, forms
from gambit.money import billing

WEB = Path(__file__).parents[1] / "src" / "gambit" / "web"
PUBLIC = sorted((WEB / "templates" / "capture").glob("*.html")) + [WEB / "templates" / "agency" / "not_available.html"]
HOURS = {d: [["08:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(capture_routes, "MIN_SECONDS", 0)
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    cap = env.app.config["CAPTURE"]
    pat = cap.add_person(actor, agency, c, name="Pat Plumber", email="pat@valley.example", hours=HOURS)
    cap.add_type(actor, agency, c, name="Free estimate", minutes=60, notice_minutes=0, people=[pat])
    money = env.app.config["MONEY"]
    billing.set_stripe(money["crm"], money["sealer"], agency, key="sk_test_x", webhook_secret="whsec_x", markup=0)
    return client, agency, actor, c, cap


def post(env, client, url, **data):
    return client.post(url, data={"csrf": env.csrf(client), **data})


def on_ui_css(page):
    assert "/static/ui.css" in page and "capture.css" not in page
    assert '<html lang="en" data-theme="light">' in page
    assert not re.search(r'class="[^"]*\bcp-', page)


# ---------------------------------------------------------------- files
def test_public_templates_and_the_chat_script_use_only_ui_classes():
    assert not (WEB / "static" / "capture.css").exists()
    for path in PUBLIC + [WEB / "static" / "capture_chat.js"]:
        source = path.read_text(encoding="utf-8")
        assert "capture.css" not in source, path.name
        assert not re.search(r"\bcp-[a-z]", source), path.name
        assert "<style" not in source and ' style="' not in source.replace('style="--ui-brand', ""), path.name


def test_not_available_page_loads_ui_css_without_inline_styles():
    source = (WEB / "templates" / "agency" / "not_available.html").read_text(encoding="utf-8")
    assert "ui.css" in source and "<style" not in source and 'data-theme="light"' in source
    assert "This page is not available" in source


def test_ui_css_has_the_public_page_rules_inside_the_budget():
    css = (WEB / "static" / "ui.css").read_text(encoding="utf-8")
    for name in (".ui-public", ".ui-slots", ".ui-slot", ".ui-day", ".ui-week", ".ui-check", ".ui-muted", ".ui-chat",
                 ".ui-chat-log", ".ui-chat-send"):
        assert re.search(re.escape(name) + r"[\s,{:.>]", css), name
    assert (WEB / "static" / "ui.css").stat().st_size <= 30 * 1024


# ---------------------------------------------------------------- pages
def test_booking_page_shows_days_then_times_and_books_it(env, world):
    visitor = env.app.test_client()
    page = text(visitor.get("/b/valley-plumbing/free-estimate"))
    on_ui_css(page)
    assert "Pick a day" in page and "Pick a time" in page and "Your details" in page and ">Book it<" in page
    days = re.findall(r'<details class="ui-card ui-day"', page)
    assert days, page
    assert page.count('name="start"') >= len(days)
    assert 'class="ui-sr" aria-hidden="true"' in page and 'name="website"' in page   # the bot trap stays
    listing = text(visitor.get("/b/valley-plumbing", follow_redirects=True))
    on_ui_css(listing)


def test_manage_page_is_restyled_and_still_cancels(env, world):
    visitor = env.app.test_client()
    page = text(visitor.get("/b/valley-plumbing/free-estimate"))
    token = re.search(r'name="t" value="([^"]+)"', page).group(1)
    start = re.search(r'name="start" value="([^"]+)"', page).group(1)
    done = visitor.post("/b/valley-plumbing/free-estimate", data={"t": token, "start": start, "name": "Ann Lee",
                                                                  "phone": "559-555-0101"})
    manage = text(visitor.get(done.headers["Location"]))
    on_ui_css(manage)
    assert "You are booked" in manage and 'class="ui-notice"' in manage and "Cancel this booking" in manage
    moving = text(visitor.get(done.headers["Location"].split("?")[0] + "?move=1"))
    on_ui_css(moving)
    assert "Move to this time" in moving and '<details class="ui-card ui-day"' in moving


def test_form_and_chat_pages_are_on_ui_css(env, world):
    _client, agency, actor, c, cap = world
    forms.add_form(cap, actor, agency, c, name="Quote request", fields=[
        {"key": "name", "label": "Name", "required": True}, {"key": "phone", "label": "Phone", "required": False}])
    chat.set_chat(cap, actor, agency, c, on=True, greeting="Hi!")
    visitor = env.app.test_client()
    form = text(visitor.get("/f/valley-plumbing/quote-request"))
    on_ui_css(form)
    assert 'class="ui-field"' in form and "(optional)" in form
    window = text(visitor.get("/w/valley-plumbing"))
    on_ui_css(window)
    assert 'class="ui-chat"' in window and 'class="ui-msg ui-msg--out"' in window and "Hi!" in window


def test_pay_page_names_the_amount_on_the_button(env, world):
    client, _agency, _actor, c, _cap = world
    post(env, client, f"/agency/c/{c}/billing", op="invoice", title="Setup", to_email="owner@valley.example",
         due_date="2026-12-15", desc_1="Water heater", qty_1="1", unit_1="249", desc_2="", qty_2="", unit_2="")
    inv = env.svc.store.connect().execute("SELECT id, pay_token FROM invoices").fetchone()
    post(env, client, f"/agency/c/{c}/billing/invoices/{inv[0]}", op="send")
    pay = text(env.app.test_client().get(f"/pay/{inv[1]}"))
    on_ui_css(pay)
    assert "Pay $249.00 by card" in pay and "Water heater" in pay


def test_join_page_names_the_plan_and_price_on_the_button(env, world):
    client, *_ = world
    post(env, client, "/agency/plans", op="create", name="Starter", monthly="99", description="Texts and reviews",
         template_ref="pack:home_services")
    page = text(env.app.test_client().get("/join/solwise-agency/starter"))
    on_ui_css(page)
    assert "Join Starter for $99 a month" in page and 'name="consent"' in page


def test_brand_accent_sets_the_ui_brand_and_readable_ink(env, world):
    _client, agency, actor, _c, _cap = world
    from gambit.crm import brand
    brand.save(env.svc, actor, agency, display_name="Bright Growth", accent="#1d4ed8", support_email="",
               show_powered=False)
    page = text(env.app.test_client().get("/b/valley-plumbing/free-estimate"))
    assert "--ui-brand: #1d4ed8; --ui-brand-ink: #ffffff" in page and "Bright Growth" in page
    assert "Report abuse" in page and "Powered by Solwise" not in page


# ---------------------------------------------------------------- review fixes (phase 5 review: 1 Important, Minors)
def _css():
    from test_ui_css import spaced_css
    return spaced_css((WEB / "static" / "ui.css").read_text(encoding="utf-8"))


def test_review_i1_a_wide_logo_is_capped():
    rule = re.search(r"\.ui-logo\s*\{([^}]*)\}", _css())
    assert rule and "max-width: 160px" in rule.group(1) and "height: 32px" in rule.group(1)
    for layout in ("capture/_page.html", "app/_layout.html"):   # the phone app had the same gap since phase 4
        assert '<img class="ui-logo" src="{{ brand.logo_url }}"' in (WEB / "templates" / layout).read_text(encoding="utf-8")


def test_review_hidden_parts_of_the_chat_stay_hidden(env, world):
    _client, agency, actor, c, cap = world
    assert re.search(r"\.ui-chat \[hidden\]\s*\{\s*display: none;", _css())
    chat.set_chat(cap, actor, agency, c, on=True, greeting="Hi!")
    window = text(env.app.test_client().get("/w/valley-plumbing"))
    assert re.search(r'id="details" hidden>', window) and re.search(r'id="problem" role="alert" hidden>', window)


def test_review_m1_booking_list_rows_show_name_and_minutes_apart(env, world):
    _client, agency, actor, c, cap = world
    pat = cap.add_person(actor, agency, c, name="Sam Second", email="sam@valley.example", hours=HOURS)
    cap.add_type(actor, agency, c, name="Repair visit", minutes=30, notice_minutes=0, people=[pat])
    listing = text(env.app.test_client().get("/b/valley-plumbing"))
    on_ui_css(listing)
    assert listing.count('<a class="ui-row"') == 2 and "Repair visit" in listing
    assert re.search(r"\.ui-public \.ui-row-text\s*\{[^}]*display: grid", _css())
    assert re.search(r"\.ui-public \.ui-row\s*\{[^}]*text-decoration: none", _css())


def test_review_m2_join_shows_one_price_format(env, world):
    client, *_ = world
    post(env, client, "/agency/plans", op="create", name="Starter", monthly="99", description="", template_ref="pack:home_services")
    post(env, client, "/agency/plans", op="create", name="Plus", monthly="99.50", description="", template_ref="pack:home_services")
    visitor = env.app.test_client()
    whole = text(visitor.get("/join/solwise-agency/starter"))
    assert "<strong>$99 a month</strong>" in whole and "$99.00" not in whole
    cents = text(visitor.get("/join/solwise-agency/plus"))
    assert "<strong>$99.50 a month</strong>" in cents and "Join Plus for $99.50 a month" in cents


def test_review_m3_move_form_opens_the_first_day_and_every_time_sits_in_a_day(env, world):
    visitor = env.app.test_client()
    page = text(visitor.get("/b/valley-plumbing/free-estimate"))
    token = re.search(r'name="t" value="([^"]+)"', page).group(1)
    start = re.search(r'name="start" value="([^"]+)"', page).group(1)
    done = visitor.post("/b/valley-plumbing/free-estimate", data={"t": token, "start": start, "name": "Ann Lee",
                                                                  "phone": "559-555-0101"})
    moving = text(visitor.get(done.headers["Location"].split("?")[0] + "?move=1"))
    days = re.findall(r'<details class="ui-card ui-day"( open)?>(.*?)</details>', moving, flags=re.S)
    assert days and days[0][0] == " open"
    for page_html in (moving, page):
        inside = sum(d.count('name="start"') for d in re.findall(r"<details[^>]*>(.*?)</details>", page_html, flags=re.S))
        assert inside == page_html.count('name="start"') > 0


def test_review_m5_a_primary_link_button_keeps_its_ink():
    assert re.search(r"\.ui-public \.ui-button--primary\[href\]\s*\{\s*color: var\(--ui-brand-ink\);", _css())


def test_shots_a_day_summary_keeps_the_space_and_shows_it_opens():
    css = _css()
    assert re.search(r"\.ui-day > summary\s*\{[^}]*gap: var\(--ui-space-2\)", css)   # "Nov 27 33 times", not "Nov 2733"
    assert re.search(r",\s*\.ui-day > summary::after\s*\{[^}]*rotate\(45deg\)", css)
    assert re.search(r",\s*\.ui-day\[open\] > summary::after\s*\{[^}]*rotate\(-135deg\)", css)

"""UI revamp phase 1 audit (read only): render every agency, phone app and public page with fakes and save the HTML.

Runs in pytest with the repo's own fakes (demo messaging, fake auth, fake Stripe). Nothing here changes src or tests.
Run from the repo root:
    python -m pytest .agents/tasks/solwise-ui-revamp/capture -q -p no:cacheprovider -s
Output: capture/html/<name>.html (static links rewritten to file paths) and capture/pages.json (metrics per page).
"""

from __future__ import annotations

import json
import re
import sys
from contextlib import closing
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "tests"))

# the repo's safety net: no test may touch the real data folder
from conftest import (isolate_private_databases, isolate_private_databases_for_shared_fixtures,  # noqa: E402,F401
                      real_data_folder_unchanged)
from test_agency_web import AgencyEnv  # noqa: E402

OUT = HERE / "html"
STATIC = (REPO / "src" / "gambit" / "web" / "static").as_uri() + "/"


class Counter(HTMLParser):
    """Counts the choices a person sees: menu links, and links and buttons inside the page body."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.in_tabs = self.in_page = self.in_side = self.in_app_tabs = 0
        self.tabs = self.side = self.app_tabs = 0
        self.links = self.buttons = self.forms = self.inputs = self.paras = self.words = self.headings = 0
        self.in_p = 0
        self.depth = 0
        self.marks: list[tuple[str, int]] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag in ("br", "img", "input", "meta", "link", "hr", "source", "use", "path"):
            self._count(tag, a)
            return
        self.depth += 1
        if tag == "nav" and "ag-tabs" in cls:
            self.marks.append(("tabs", self.depth))
        elif tag == "nav" and "ap-tabs" in cls:
            self.marks.append(("app_tabs", self.depth))
        elif tag == "aside" and "sidebar" in cls:
            self.marks.append(("side", self.depth))
        elif tag == "div" and "wk-page" in cls.split():
            self.marks.append(("page", self.depth))
        elif tag == "main" and "cp-main" in cls:
            self.marks.append(("page", self.depth))
        self._count(tag, a)

    def handle_startendtag(self, tag, attrs):   # <use/> and friends: count, never change depth
        self._count(tag, dict(attrs))

    def _where(self) -> set[str]:
        return {m for m, _ in self.marks}

    def _count(self, tag, a):
        where = self._where()
        if tag == "a" and a.get("href"):
            if "tabs" in where:
                self.tabs += 1
            elif "app_tabs" in where:
                self.app_tabs += 1
            elif "side" in where:
                self.side += 1
            elif "page" in where:
                self.links += 1
        if "page" not in where:
            return
        if tag == "button" or (tag == "input" and a.get("type") in ("submit", "button")):
            self.buttons += 1
        if tag == "form":
            self.forms += 1
        if tag in ("input", "select", "textarea") and a.get("type") not in ("hidden", "submit", "button"):
            self.inputs += 1
        if tag == "p":
            self.paras += 1
            self.in_p += 1
        if tag in ("h1", "h2", "h3"):
            self.headings += 1

    def handle_endtag(self, tag):
        if tag == "p" and self.in_p:
            self.in_p -= 1
        if self.marks and self.marks[-1][1] == self.depth:
            self.marks.pop()
        self.depth = max(0, self.depth - 1)

    def handle_data(self, data):
        if self.in_p and "page" in self._where():
            self.words += len(data.split())


def metrics(html: str) -> dict:
    c = Counter()
    c.feed(html)
    title = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
    dashes = re.findall(r"\w \u2014 \w|\w \u2013 \w|\w \- \w", re.sub(r"<[^>]+>", " ", html))
    return {"h1": re.sub(r"<[^>]+>|\s+", " ", title.group(1)).strip() if title else "", "menu_links": c.tabs,
            "sidebar_links": c.side, "app_tabs": c.app_tabs, "page_links": c.links, "page_buttons": c.buttons,
            "forms": c.forms, "fields": c.inputs, "paragraphs": c.paras, "paragraph_words": c.words,
            "headings": c.headings, "dash_hits": len(dashes)}


def save(results: dict, name: str, client, url: str, template: str) -> None:
    response = client.get(url)
    html = response.get_data(as_text=True)
    status = response.status_code
    if status in (301, 302, 303):
        results[name] = {"url": url, "template": template, "status": status, "location": response.headers.get("Location")}
        return
    html = html.replace('href="/static/', f'href="{STATIC}').replace('src="/static/', f'src="{STATIC}')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    results[name] = {"url": url, "template": template, "status": status, **metrics(html)}


def test_capture_every_page(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    results: dict = {}
    notes: list[str] = []
    agency = env.svc.create_agency("Bright Agency", "owner@agency.com")
    owner_client = env.signed_in("owner@agency.com")
    owner = env.owner_actor(owner_client, "owner@agency.com")
    c = env.svc.create_client(owner, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721",
                              phone="559-555-0100", website="https://valleyplumbing.example")
    c2 = env.svc.create_client(owner, agency, name="Sunny Dental")
    csrf = env.csrf(owner_client)

    def post(url, **data):
        return owner_client.post(url, data={"csrf": env.csrf(owner_client), **data})

    ann = env.svc.create_contact(owner, agency, c, first_name="Ann", last_name="Lee", phone="559-555-0101",
                                 email="ann@x.example")
    bo = env.svc.create_contact(owner, agency, c, first_name="Bo", last_name="Diaz", phone="559-555-0102")
    env.svc.create_contact(owner, agency, c, first_name="Cy", last_name="Park", email="cy@x.example")
    env.svc.create_tag(owner, agency, c, name="New lead")
    rt = env.app.config["MESSAGING_RUNTIME"]
    with closing(rt.crm.store.connect()) as conn:
        conn.execute("INSERT INTO email_domains (agency_id, client_id, domain, from_name, status, created_at) VALUES "
                     "(?, ?, 'valley.example', 'Valley Plumbing', 'verified', 'now')", (agency, c))
        conn.commit()
    conv = None
    try:
        with rt.crm.transaction() as conn:
            conv = rt.msg.conversation_for(conn, agency, c, ann)
            rt.msg.record_inbound(conn, agency_id=agency, client_id=c, contact_id=ann, channel="email",
                                  body="Can you come today? The sink is leaking.", provider_id="s3:k1", at=rt.msg.now())
            conv2 = rt.msg.conversation_for(conn, agency, c, bo)
            rt.msg.record_inbound(conn, agency_id=agency, client_id=c, contact_id=bo, channel="email",
                                  body="How much for a water heater?", provider_id="s3:k2", at=rt.msg.now())
    except Exception as e:  # noqa: BLE001
        notes.append(f"conversation: {type(e).__name__}: {e}")

    # booking, forms, chat
    cap = env.app.config.get("CAPTURE")
    slug = env.svc.get_client(owner, agency, c)["slug"]
    appt_id = form_slug = None
    try:
        person = cap.add_person(owner, agency, c, name="Pat",
                                hours={d: [["00:00", "23:45"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")})
        cap.add_type(owner, agency, c, name="Repair", minutes=30, notice_minutes=0, people=[person])
        times = cap.free_times(slug, "repair", start=date.today(), days=2)
        start = next(iter(times.values()))[0]["start"]
        cap.book(slug, "repair", start, name="Bo Diaz", phone="559-555-0102", email="")
        appt_id = env.svc.store.connect().execute("SELECT id FROM appointments").fetchone()[0]
    except Exception as e:  # noqa: BLE001
        notes.append(f"booking: {type(e).__name__}: {e}")
    try:
        from gambit.capture import chat, forms
        forms.add_form(cap, owner, agency, c, name="Quote request", fields=[
            {"key": "name", "label": "Name", "required": True},
            {"key": "email", "label": "Email", "required": True}])
        form_slug = env.svc.store.connect().execute("SELECT slug FROM forms").fetchone()[0]
        chat.set_chat(cap, owner, agency, c, on=True, greeting="Hi, how can we help?")
    except Exception as e:  # noqa: BLE001
        notes.append(f"forms/chat: {type(e).__name__}: {e}")

    # money
    inv_id = pay_token = None
    plan_link = None
    try:
        from gambit.money import billing
        money = env.app.config["MONEY"]
        billing.set_stripe(money["crm"], money["sealer"], agency, key="sk_test_x", webhook_secret="whsec_x", markup=10)
        post(f"/agency/c/{c}/billing", op="invoice", title="Drain repair", to_email="ann@x.example",
             due_date="2026-12-15", desc_1="Drain repair", qty_1="1", unit_1="249", desc_2="", qty_2="", unit_2="")
        inv_id, pay_token = env.svc.store.connect().execute("SELECT id, pay_token FROM invoices").fetchone()
        post(f"/agency/c/{c}/billing/invoices/{inv_id}", op="send")
        from gambit.money import resale
        resale.create_plan(money["crm"], owner, agency, name="Starter", monthly="297", description="Missed call text back")
        agency_slug = resale.agency_slug(money["crm"], agency)
        plan_slug = env.svc.store.connect().execute("SELECT slug FROM agency_plans").fetchone()[0]
        plan_link = f"/join/{agency_slug}/{plan_slug}"
    except Exception as e:  # noqa: BLE001
        notes.append(f"money: {type(e).__name__}: {e}")

    # automations and agents
    wf_id = None
    try:
        from gambit.automations import agents
        wf_id = agents.make_agent(env.svc, owner, agency, c, "new_leads", "Lead helper", "Friendly and short.", "text", True)
    except Exception as e:  # noqa: BLE001
        notes.append(f"agents: {type(e).__name__}: {e}")
    try:
        from gambit.automations import pipelines
        pipelines.add_deal(env.svc, owner, agency, c, contact_id=ann, title="Sink repair", value=249)
    except Exception as e:  # noqa: BLE001
        notes.append(f"deal: {type(e).__name__}: {e}")

    try:
        env.svc.register_agent_admin(agency, name="Front desk helper", purpose="Tags new leads",
                                     allowed_actions=["tag.assign", "note.create"])
    except Exception as e:  # noqa: BLE001
        notes.append(f"agency agent: {type(e).__name__}: {e}")
    template_id = agent_id = None
    try:
        template_id = env.svc.store.connect().execute("SELECT id FROM templates LIMIT 1").fetchone()[0]
    except Exception as e:  # noqa: BLE001
        notes.append(f"template: {type(e).__name__}: {e}")
    try:
        row = env.svc.store.connect().execute("SELECT id FROM agents LIMIT 1").fetchone()
        agent_id = row[0] if row else None
    except Exception as e:  # noqa: BLE001
        notes.append(f"agent row: {type(e).__name__}: {e}")

    o = owner_client
    pages = [
        ("workspace_home", "/workspace", "workspace.html (landing after sign in)"),
        ("agency_index", "/agency", "agency/index.html"),
        ("agency_client_new", "/agency/clients/new", "agency/client_new.html"),
        ("agency_client", f"/agency/c/{c}", "agency/client.html"),
        ("agency_contacts", f"/agency/c/{c}/contacts", "agency/contacts.html"),
        ("agency_contact", f"/agency/c/{c}/contacts/{ann}", "agency/contact.html"),
        ("agency_import", f"/agency/c/{c}/import", "agency/import.html"),
        ("agency_settings", f"/agency/c/{c}/settings", "agency/settings.html"),
        ("agency_inbox", f"/agency/c/{c}/inbox", "agency/inbox.html"),
        ("agency_conversation", f"/agency/c/{c}/inbox/{conv}", "agency/conversation.html"),
        ("agency_calls", f"/agency/c/{c}/calls", "agency/calls.html"),
        ("agency_report", f"/agency/c/{c}/report", "agency/report.html"),
        ("agency_billing", f"/agency/c/{c}/billing", "agency/billing.html"),
        ("agency_invoice", f"/agency/c/{c}/billing/invoices/{inv_id}", "agency/invoice.html"),
        ("agency_pipeline", f"/agency/c/{c}/pipeline", "agency/pipeline.html"),
        ("agency_automations", f"/agency/c/{c}/automations", "agency/automations.html"),
        ("agency_automation", f"/agency/c/{c}/automations/{wf_id}", "agency/automation.html"),
        ("agency_email_list", f"/agency/c/{c}/email-list", "agency/email_list.html"),
        ("agency_client_account_template", f"/agency/c/{c}/account-template", "agency/account_template.html"),
        ("agency_appointments", f"/agency/c/{c}/appointments", "agency/appointments.html"),
        ("agency_appointment", f"/agency/c/{c}/appointments/{appt_id}", "agency/appointment.html"),
        ("agency_booking", f"/agency/c/{c}/booking", "agency/booking.html (+ _booking_type_fields.html)"),
        ("agency_forms", f"/agency/c/{c}/forms", "agency/forms.html"),
        ("agency_chat", f"/agency/c/{c}/chat", "agency/chat.html"),
        ("agency_messaging", f"/agency/c/{c}/messaging", "agency/messaging.html"),
        ("agency_ai_agents", f"/agency/c/{c}/ai-agents", "agency/ai_agents.html"),
        ("agency_sol_replies", f"/agency/c/{c}/sol-replies", "agency/sol_replies.html"),
        ("agency_client_usage", f"/agency/c/{c}/usage", "agency/usage.html"),
        ("agency_templates", "/agency/templates", "agency/templates.html"),
        ("agency_template_edit", f"/agency/templates/{template_id}", "agency/template_edit.html"),
        ("agency_activity", "/agency/activity", "agency/activity.html"),
        ("agency_approvals", "/agency/approvals", "agency/approvals.html"),
        ("agency_agents", "/agency/agents", "agency/agents.html"),
        ("agency_agent_edit", f"/agency/agents/{agent_id}", "agency/agent_edit.html"),
        ("agency_account_templates", "/agency/account-templates", "agency/account_templates.html"),
        ("agency_brand", "/agency/brand", "agency/brand.html"),
        ("agency_usage", "/agency/usage", "agency/usage.html (agency wide)"),
        ("agency_health", "/agency/health", "agency/health.html"),
        ("agency_money", "/agency/money", "agency/money.html"),
        ("agency_plans", "/agency/plans", "agency/plans.html"),
        ("agency_rebilling", "/agency/rebilling", "agency/rebilling.html"),
    ]
    for name, url, template in pages:
        try:
            save(results, name, o, url, template)
        except Exception as e:  # noqa: BLE001
            notes.append(f"{name}: {type(e).__name__}: {e}")

    # the business owner's phone app (client login), with two businesses for the pick page
    try:
        post(f"/agency/c/{c}", op="invite_app", email="pat@valley.example")
        pat = env.signed_in("pat@valley.example")
        for name, url, template in [("app_home", f"/app/c/{c}", "app/home.html"),
                                    ("app_conversation", f"/app/c/{c}/inbox/{conv}", "app/conversation.html"),
                                    ("app_jobs", f"/app/c/{c}/jobs", "app/jobs.html"),
                                    ("app_root", "/app", "app/pick.html or redirect")]:
            save(results, name, pat, url, template)
        post(f"/agency/c/{c2}", op="invite_app", email="pat@valley.example")
        save(results, "app_pick", pat, "/app", "app/pick.html")
    except Exception as e:  # noqa: BLE001
        notes.append(f"app: {type(e).__name__}: {e}")

    # public pages, signed out
    v = env.app.test_client()
    public = [("public_home", "/", "home"), ("public_login", "/login", "login.html"),
              ("public_signup", "/signup", "signup.html"), ("public_report_abuse", "/report-abuse", "agency/report_abuse.html"),
              ("public_booking", f"/b/{slug}", "capture booking list"),
              ("public_booking_type", f"/b/{slug}/repair", "capture booking type"),
              ("public_chat", f"/w/{slug}", "capture chat")]
    if form_slug:
        public.append(("public_form", f"/f/{slug}/{form_slug}", "capture form"))
    if pay_token:
        public.append(("public_pay", f"/pay/{pay_token}", "money pay"))
    if plan_link:
        public.append(("public_join", plan_link, "capture/join.html"))
    for name, url, template in public:
        try:
            save(results, name, v, url, template)
        except Exception as e:  # noqa: BLE001
            notes.append(f"{name}: {type(e).__name__}: {e}")

    (HERE / "pages.json").write_text(json.dumps({"pages": results, "notes": notes}, indent=1), encoding="utf-8")
    print(f"\nCaptured {len(results)} pages; notes: {notes}")
    assert results

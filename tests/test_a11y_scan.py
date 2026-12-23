"""Stage 6 (2026-11-27): an accessibility scan of every agency page a member reaches (each GET page under /agency and
Leads, rendered with the test fakes). Every form field has a label, every button and link an accessible name, headings
go down one level at a time, every notice is role="status", and focus stays visible. Fakes only."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import ui_support as ui
from test_outreach_claude_client import ENV
from test_outreach_pro_web import add_lead, owner_of
from test_outreach_web import setup_run
from ui_helpers import Node, parse

CSS = Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static" / "ui.css"
SKIP = re.compile(r"(media|recording|export|download|\.csv|events|/search|callback|webhook)")
FIELD_SKIP = {"hidden", "submit", "button", "reset", "image"}


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    import os
    from cryptography.fernet import Fernet
    from test_agency_web import AgencyEnv
    from gambit.automations import agents
    old = os.environ.get("GAMBIT_AI_AGENTS")
    os.environ["GAMBIT_AI_AGENTS"] = "on"
    try:
        tmp = tmp_path_factory.mktemp("a11y")
        menv = AgencyEnv(tmp, extra_env={"GAMBIT_MESSAGING_MODE": "demo", **dict(ENV),
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
        agency = menv.svc.create_agency("Solwise Agency", "owner@agency.com")
        owner = menv.signed_in("owner@agency.com")
        actor = menv.owner_actor(owner, "owner@agency.com")
        c = menv.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
        rt = menv.app.config["MESSAGING_RUNTIME"]
        ann = rt.crm.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", phone="+15595550101",
                                    email="ann@x.example")
        conv = ui.unread_text(rt.crm, rt.msg, agency, c, ann, "Can you fix a leaking pipe today?")
        start = (datetime.now(timezone.utc) + timedelta(hours=26)).replace(microsecond=0).isoformat()
        appt = ui.appointment(rt.crm, agency, c, ann, start)
        inv = ui.invoice(rt.crm, agency, c, 1, total_cents=24900, status="sent")
        try:
            wf = agents.start_agent(menv.svc, actor, agency, c, "new_leads")
        except Exception:   # noqa: BLE001 - without the agent the automation pages are simply not scanned
            wf = None
        ids = {"client_id": c, "contact_id": ann, "conversation_id": conv, "appointment_id": appt, "invoice_id": inv,
               "workflow_id": wf}
        out: dict[str, str] = {}
        for rule in menv.app.url_map.iter_rules():
            path = rule.rule
            if "GET" not in rule.methods or not path.startswith("/agency") or SKIP.search(path):
                continue
            if any(ids.get(a) is None for a in rule.arguments):
                continue
            url = path
            for a in rule.arguments:
                url = re.sub(r"<[^>]*" + a + ">", str(ids[a]), url)
            r = owner.get(url)
            if r.status_code == 200 and "text/html" in r.headers.get("Content-Type", ""):
                out[url] = r.get_data(as_text=True)
        _csrf, run_id = setup_run(menv, owner)
        o, store = owner_of(menv, run_id)
        add_lead(store, o, run_id, email="mike@altec.example")
        lead = store.prospects(o, run_id)[-1]["id"]   # 2026-12-22: the whole Leads area, not only its first page
        for url in ("/work/outreach", f"/work/outreach/runs/{run_id}", f"/work/outreach/runs/{run_id}?view=board",
                    "/work/outreach/leads", "/work/outreach/leads?show=all", f"/work/outreach/leads/{lead}",
                    "/work/outreach/calls", "/work/outreach/profile", "/work/outreach/profile/find", "/work/outreach/resume",
                    "/work/outreach/proposal-match", "/work/outreach/proposal-request"):
            out[url] = owner.get(url).get_data(as_text=True)
        return out
    finally:
        if old is None:
            os.environ.pop("GAMBIT_AI_AGENTS", None)
        else:
            os.environ["GAMBIT_AI_AGENTS"] = old


def nodes(html: str) -> list[Node]:
    return list(parse(html).descendants())


def spoken(node: Node) -> str:
    """The text a screen reader reads: aria-hidden parts are left out (review M6)."""
    parts: list[str] = []

    def walk(current: Node) -> None:
        for child in current.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.attrs.get("aria-hidden") != "true" and child.tag not in ("script", "style"):
                walk(child)
    walk(node)
    return " ".join("".join(parts).split())


def named(node: Node, labels_for: set[str], inside_label: bool) -> bool:
    a = node.attrs
    return bool(inside_label or (a.get("id") and a["id"] in labels_for) or a.get("aria-label") or a.get("aria-labelledby")
                or a.get("title"))


def field_problems(html: str) -> list[str]:
    root = parse(html)
    labels_for = {n.attrs.get("for") for n in root.descendants()
                  if n.tag == "label" and n.attrs.get("for") and spoken(n)}   # review M6: an empty label is no label
    bad: list[str] = []

    def walk(node: Node, in_label: bool) -> None:
        for child in node.elements():
            here = in_label or child.tag == "label"
            if child.tag in ("input", "select", "textarea"):
                kind = (child.attrs.get("type") or "text").lower()
                if not (child.tag == "input" and kind in FIELD_SKIP) and not named(child, labels_for, here):
                    bad.append(f"{child.tag} name={child.attrs.get('name')} id={child.attrs.get('id')}")
            walk(child, here)
    walk(root, False)
    return bad


def name_problems(html: str) -> list[str]:
    bad = []
    for n in nodes(html):
        if "hidden" in n.attrs or n.attrs.get("aria-hidden") == "true":
            continue   # not shown and not reachable (the disabled default button that stops Enter)
        if n.tag in ("button", "a") and (n.tag == "button" or n.attrs.get("href") is not None):
            if not spoken(n) and not n.attrs.get("aria-label") and not n.attrs.get("aria-labelledby") \
                    and not n.attrs.get("title"):
                bad.append(f"{n.tag} {n.attrs.get('href') or n.attrs.get('class') or ''}")
    return bad


def heading_problems(html: str) -> list[str]:
    levels = [int(n.tag[1]) for n in nodes(html) if re.fullmatch(r"h[1-6]", n.tag or "")]
    bad = []
    if levels and levels[0] != 1:
        bad.append(f"first heading is h{levels[0]}")
    for before, after in zip(levels, levels[1:]):
        if after > before + 1:
            bad.append(f"h{before} then h{after}")
    return bad


def test_the_scan_reaches_the_agency_pages(pages):
    assert len(pages) >= 40, len(pages)
    for must in ("/agency", "/agency/answer", "/agency/more", "/work/outreach"):
        assert must in pages, must


def test_every_form_field_has_a_label(pages):
    found = {url: field_problems(html) for url, html in pages.items()}
    assert not {u: p for u, p in found.items() if p}


def test_every_button_and_link_has_a_name(pages):
    found = {url: name_problems(html) for url, html in pages.items()}
    assert not {u: p for u, p in found.items() if p}


def test_headings_go_down_one_level_at_a_time(pages):
    found = {url: heading_problems(html) for url, html in pages.items()}
    assert not {u: p for u, p in found.items() if p}


def test_every_notice_is_a_status(pages):
    for url, html in pages.items():
        for n in nodes(html):
            if "ui-notice" in n.classes:
                assert n.attrs.get("role") == "status", url


def test_focus_stays_visible():
    css = CSS.read_text(encoding="utf-8")
    assert ":focus-visible" in css
    for rule in re.findall(r"([^{}]+)\{([^}]*)\}", css):
        selector, body = rule
        if re.search(r"outline\s*:\s*(none|0)\b", body):
            assert "focus-visible" not in selector and ":focus" not in selector.replace(":focus-visible", ""), selector
    for area in (".ui-page", ".ui-topbar", ".ui-side", ".ui-notice"):
        assert re.search(re.escape(area) + r"[^{,]*:focus-visible", css), area

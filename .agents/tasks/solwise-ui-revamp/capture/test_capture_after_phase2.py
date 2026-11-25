"""UI revamp phase 2, task 2.14: render the key phase 2 pages with fakes and save the HTML (read only).

Renders the WORKTREE's code (not the main checkout's old src). Runs only under pytest, with the repo's conftest guards.
Run from the worktree:
    python -m pytest "C:\\Users\\ajorg\\Solwise V4\\.agents\\tasks\\solwise-ui-revamp\\capture\\test_capture_after_phase2.py" -q -p no:cacheprovider -s
Output: capture/html-after-phase2/<name>.html (static links rewritten to file URIs of the worktree's static folder).
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(r"C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase2")
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))   # src first

import gambit  # noqa: E402

assert REPO in Path(gambit.__file__).resolve().parents, f"gambit is not the worktree's: {gambit.__file__}"

# the repo's safety net: no test may touch the real data folder
from conftest import (isolate_private_databases, isolate_private_databases_for_shared_fixtures,  # noqa: E402,F401
                      real_data_folder_unchanged)
import ui_support as ui  # noqa: E402
from test_agency_web import AgencyEnv  # noqa: E402
from test_messaging_web import approved_number, texted_in  # noqa: E402

OUT = HERE / "html-after-phase2"
STATIC = (REPO / "src" / "gambit" / "web" / "static").as_uri() + "/"


def save(results: dict, name: str, client, url: str) -> None:
    response = client.get(url)
    html = response.get_data(as_text=True)
    assert response.status_code == 200, (name, url, response.status_code)
    html = html.replace('href="/static/', f'href="{STATIC}').replace('src="/static/', f'src="{STATIC}')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    results[name] = url


def now_utc_naive():
    return datetime.now(UTC).replace(tzinfo=None).isoformat(timespec="seconds")


def test_capture_after_phase2(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Bright Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    w = env.svc.create_client(actor, agency, name="Westside Dental")
    world = (owner, agency, actor, c, env.app.config["MESSAGING_RUNTIME"])
    approved_number(world)
    env.svc.create_contact(actor, agency, c, first_name="Zed", last_name="Quimby", phone="+15595550101")
    texted_in(world, body="Need a plumber today, the sink is leaking.")
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    env.svc.create_contact(actor, agency, w, first_name="Ann", last_name="Park", email="annp@x.example")
    ui.appointment(env.svc, agency, c, ann, now_utc_naive())
    ui.invoice(env.svc, agency, c, 1001, 49800, "sent", "2026-01-02")
    ui.invoice(env.svc, agency, w, 2001, 12000, "sent", "2026-01-03")
    ui.agent_draft(env.svc, world[4].msg, actor, agency, c, ann, monkeypatch)
    env.svc.add_checklist_item(actor, agency, c, phase="free_week", title="Call them")
    results: dict = {}
    save(results, "today-owner", owner, "/agency")
    save(results, "home-owner", owner, f"/agency/c/{c}")
    save(results, "setup-owner", owner, f"/agency/c/{c}/setup")
    save(results, "more-client", owner, f"/agency/c/{c}/more")
    save(results, "more-agency", owner, "/agency/more")
    save(results, "about-owner", owner, f"/agency/c/{c}/about")
    with owner.session_transaction() as s:
        csrf = s["csrf"]
    owner.post("/agency/find", data={"csrf": csrf, "q": "Ann"})
    save(results, "find-results", owner, "/agency/find")
    print(f"\nCaptured {len(results)} pages: {sorted(results)}")
    assert len(results) == 7

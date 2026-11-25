"""UI revamp phase 3a: render the Answer, conversation and Calls pages with fakes and save the HTML (read only).

Renders the WORKTREE's code. Runs only under pytest, with the repo's conftest guards. Run from the worktree:
    python -m pytest "C:\\Users\\ajorg\\Solwise V4\\.agents\\tasks\\solwise-ui-revamp\\capture\\test_capture_after_phase3a.py" -q -p no:cacheprovider
Output: capture/html-after-phase3a/<name>.html.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(r"C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase3a")
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))   # src first

import gambit  # noqa: E402

assert REPO in Path(gambit.__file__).resolve().parents, f"gambit is not the worktree's: {gambit.__file__}"

from conftest import (isolate_private_databases, isolate_private_databases_for_shared_fixtures,  # noqa: E402,F401
                      real_data_folder_unchanged)
import ui_support as ui  # noqa: E402
from test_agency_web import AgencyEnv  # noqa: E402
from test_messaging_web import approved_number, texted_in  # noqa: E402

OUT = HERE / "html-after-phase3a"
STATIC = (REPO / "src" / "gambit" / "web" / "static").as_uri() + "/"


def save(results: dict, name: str, client, url: str) -> None:
    response = client.get(url)
    html = response.get_data(as_text=True)
    assert response.status_code == 200, (name, url, response.status_code)
    html = html.replace('href="/static/', f'href="{STATIC}').replace('src="/static/', f'src="{STATIC}')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    results[name] = url


def test_capture_after_phase3a(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Bright Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    world = (owner, agency, actor, c, env.app.config["MESSAGING_RUNTIME"])
    rt = world[4]
    approved_number(world)
    conv = texted_in(world, body="Need a plumber today, the sink is leaking.")
    zed = env.svc.store.connect().execute("SELECT contact_id FROM conversations WHERE id = ?", (conv,)).fetchone()[0]
    env.svc.update_contact(actor, agency, c, zed, first_name="Zed", last_name="Quimby", email="zed@x.example")
    ui.verified_domain(env.svc, agency, c)
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    ui.agent_draft(env.svc, rt.msg, actor, agency, c, ann, monkeypatch)
    held = rt.msg.queue(actor, agency, c, zed, channel="sms", body="Reminder: we come tomorrow at 9.", automatic=True)
    with env.svc.transaction() as conn:
        conn.execute("UPDATE outbox SET send_after = '2099-01-01T16:00:00' WHERE id = ?", (held,))
    ui.sol_suggestion(env.svc, agency, c, conv, draft="Yes, we can come today at 3. Does that work?")
    with env.svc.transaction() as conn:
        conn.execute("INSERT INTO calls (agency_id, client_id, twilio_sid, from_number, outcome, recording_sid, at) VALUES "
                     "(?, ?, 'CA1', '+15595550101', 'answered', 'RE1', '2026-11-22T10:00:00'), "
                     "(?, ?, 'CA2', '+15595550102', 'voicemail', '', '2026-11-22T11:00:00')", (agency, c, agency, c))
    results: dict = {}
    save(results, "answer-owner", owner, f"/agency/c/{c}/inbox")
    save(results, "conversation-owner", owner, f"/agency/c/{c}/inbox/{conv}")
    save(results, "calls-owner", owner, f"/agency/c/{c}/calls")
    print(f"\nCaptured {len(results)} pages: {sorted(results)}")
    assert len(results) == 3

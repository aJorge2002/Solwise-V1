"""UI revamp phase 1, task 1.17: render the new client Home and About with fakes and save the HTML (read only).

Renders the WORKTREE's code (not the main checkout's old src). Runs only under pytest, with the repo's conftest guards.
Run from the worktree:
    python -m pytest "C:\\Users\\ajorg\\Solwise V4\\.agents\\tasks\\solwise-ui-revamp\\capture\\test_capture_after_phase1.py" -q -p no:cacheprovider -s
Output: capture/html-after-phase1/<name>.html (static links rewritten to file URIs of the worktree's static folder).
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(r"C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase1")
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))   # src first

import gambit  # noqa: E402

assert REPO in Path(gambit.__file__).resolve().parents, f"gambit is not the worktree's: {gambit.__file__}"

# the repo's safety net: no test may touch the real data folder
from conftest import (isolate_private_databases, isolate_private_databases_for_shared_fixtures,  # noqa: E402,F401
                      real_data_folder_unchanged)
import ui_support as ui  # noqa: E402
from test_agency_web import AgencyEnv  # noqa: E402
from test_messaging_web import approved_number, staff_client, texted_in  # noqa: E402

OUT = HERE / "html-after-phase1"
STATIC = (REPO / "src" / "gambit" / "web" / "static").as_uri() + "/"


def save(results: dict, name: str, client, url: str) -> None:
    response = client.get(url)
    html = response.get_data(as_text=True)
    assert response.status_code == 200, (name, url, response.status_code)
    html = html.replace('href="/static/', f'href="{STATIC}').replace('src="/static/', f'src="{STATIC}')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    results[name] = url


def make_world(tmp_path, name):
    from cryptography.fernet import Fernet
    folder = tmp_path / name
    folder.mkdir()
    env = AgencyEnv(folder, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                       "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Bright Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    return env, client, agency, actor, c, (client, agency, actor, c, env.app.config["MESSAGING_RUNTIME"])


def now_utc_naive():
    return datetime.now(UTC).replace(tzinfo=None).isoformat(timespec="seconds")


def test_capture_after_phase1(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    results: dict = {}

    # 1. owner with several Needs you rows, steps left, a busy month
    env, client, agency, actor, c, world = make_world(tmp_path, "owner")
    approved_number(world)
    zed = env.svc.create_contact(actor, agency, c, first_name="Zed", last_name="Quimby", phone="+15595550101")
    texted_in(world, body="Need a plumber today, the sink is leaking.")
    ann = env.svc.create_contact(actor, agency, c, first_name="Ann", last_name="Lee", email="ann@x.example")
    bo = env.svc.create_contact(actor, agency, c, first_name="Bo", last_name="Ray", email="bo@x.example")
    ui.appointment(env.svc, agency, c, bo, now_utc_naive())
    ui.invoice(env.svc, agency, c, 1001, 49800, "sent", "2026-01-02")
    ui.invoice(env.svc, agency, c, 1002, 24900, "paid", "2026-01-05")
    ui.payment(env.svc, agency, c, 24900)
    ui.agent_draft(env.svc, world[4].msg, actor, agency, c, ann, monkeypatch)
    home = f"/agency/c/{c}"
    save(results, "home-owner", client, home)
    save(results, "about-owner", client, f"{home}/about")

    # 2. needs=all (7 late invoices)
    env2, client2, agency2, actor2, c2, world2 = make_world(tmp_path, "needsall")
    approved_number(world2)
    texted_in(world2, body="Do you do drains?")
    for n in range(7):
        ui.invoice(env2.svc, agency2, c2, 1001 + n, 10000 + n * 2500, "sent", f"2026-01-0{n + 1}")
    save(results, "home-owner-needs-all", client2, f"/agency/c/{c2}?needs=all")

    # 3. staff with a waiting text
    env3, client3, agency3, actor3, c3, world3 = make_world(tmp_path, "staff")
    approved_number(world3)
    texted_in(world3, body="Can you come Tuesday?")
    env3.svc.create_contact(actor3, agency3, c3, first_name="Dana", last_name="Reyes", phone="+15595550102")
    staff = staff_client(env3, agency3)
    save(results, "home-staff", staff, f"/agency/c/{c3}")

    # 4. archived client, owner
    env4, client4, agency4, actor4, c4, world4 = make_world(tmp_path, "archived")
    approved_number(world4)
    texted_in(world4)
    env4.svc.archive_client(actor4, agency4, c4, archived=True)
    save(results, "home-archived-owner", client4, f"/agency/c/{c4}")

    # 5. empty: staff, nothing waiting
    env5, client5, agency5, actor5, c5, world5 = make_world(tmp_path, "empty")
    staff5 = staff_client(env5, agency5)
    save(results, "home-empty", staff5, f"/agency/c/{c5}")

    print(f"\nCaptured {len(results)} pages: {sorted(results)}")
    assert len(results) == 6

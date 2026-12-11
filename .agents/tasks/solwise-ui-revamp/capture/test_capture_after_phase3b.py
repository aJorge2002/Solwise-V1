"""UI revamp phase 3a: render the Answer, conversation and Calls pages with fakes and save the HTML (read only).

Renders the WORKTREE's code. Runs only under pytest, with the repo's conftest guards. Run from the worktree:
    python -m pytest "C:\\Users\\ajorg\\Solwise V4\\.agents\\tasks\\solwise-ui-revamp\\capture\\test_capture_after_phase3a.py" -q -p no:cacheprovider
Output: capture/html-after-phase3b/<name>.html.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(r"C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase3")
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))   # src first

import gambit  # noqa: E402

assert REPO in Path(gambit.__file__).resolve().parents, f"gambit is not the worktree's: {gambit.__file__}"

from conftest import (isolate_private_databases, isolate_private_databases_for_shared_fixtures,  # noqa: E402,F401
                      real_data_folder_unchanged)
import ui_support as ui  # noqa: E402
from test_agency_web import AgencyEnv  # noqa: E402
from test_messaging_web import approved_number, texted_in  # noqa: E402

OUT = HERE / "html-after-phase3b"
STATIC = (REPO / "src" / "gambit" / "web" / "static").as_uri() + "/"


def save(results: dict, name: str, client, url: str) -> None:
    response = client.get(url)
    html = response.get_data(as_text=True)
    assert response.status_code == 200, (name, url, response.status_code)
    html = html.replace('href="/static/', f'href="{STATIC}').replace('src="/static/', f'src="{STATIC}')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    results[name] = url


def test_capture_after_phase3b(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta
    from cryptography.fernet import Fernet
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Bright Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    cap = env.app.config["CAPTURE"]
    week = {d: [["08:00", "17:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}
    pat = cap.add_person(actor, agency, c, name="Pat Plumber", email="pat@valley.example", hours=week)
    kind = cap.add_type(actor, agency, c, name="Free estimate", minutes=60, people=[pat])
    now = datetime.now(UTC).replace(tzinfo=None)
    first = None
    for n, (fn, ln, hours) in enumerate((("Tess", "Hart", 2), ("Tom", "Reyes", 26), ("Lia", "Ortiz", 24 * 4)), 1):
        p = env.svc.create_contact(actor, agency, c, first_name=fn, last_name=ln, phone=f"+1559555010{n}")
        appt = ui.appointment(env.svc, agency, c, p, (now + timedelta(hours=hours)).isoformat(timespec="seconds"))
        first = first or appt
    results: dict = {}
    save(results, "calendar-owner", owner, f"/agency/c/{c}/appointments")
    save(results, "book-owner", owner, f"/agency/c/{c}/book?type={kind}")
    if isinstance(first, int):
        save(results, "appointment-owner", owner, f"/agency/c/{c}/appointments/{first}")
    print(f"Captured {len(results)} pages: {sorted(results)}")
    assert len(results) >= 2

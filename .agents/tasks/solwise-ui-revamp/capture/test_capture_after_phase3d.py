"""UI revamp phase 3a: render the Answer, conversation and Calls pages with fakes and save the HTML (read only).

Renders the WORKTREE's code. Runs only under pytest, with the repo's conftest guards. Run from the worktree:
    python -m pytest "C:\\Users\\ajorg\\Solwise V4\\.agents\\tasks\\solwise-ui-revamp\\capture\\test_capture_after_phase3a.py" -q -p no:cacheprovider
Output: capture/html-after-phase3d/<name>.html.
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

OUT = HERE / "html-after-phase3d"
STATIC = (REPO / "src" / "gambit" / "web" / "static").as_uri() + "/"


def save(results: dict, name: str, client, url: str) -> None:
    response = client.get(url)
    html = response.get_data(as_text=True)
    assert response.status_code == 200, (name, url, response.status_code)
    html = html.replace('href="/static/', f'href="{STATIC}').replace('src="/static/', f'src="{STATIC}')
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    results[name] = url



def test_capture_after_phase3d(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    from gambit.money import billing
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Bright Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    actor = env.owner_actor(owner, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    money = env.app.config["MONEY"]
    billing.set_stripe(money["crm"], money["sealer"], agency, key="sk_test_x", webhook_secret="whsec_x", markup=10)
    def post(url, **data):
        return owner.post(url, data={"csrf": env.csrf(owner), **data})
    post(f"/agency/c/{c}/billing", op="invoice", title="Leak repair", to_email="ann@x.example", desc_1="Leak repair",
         qty_1="1", unit_1="420")
    post(f"/agency/c/{c}/billing", op="invoice", title="Drain cleaning", to_email="bo@x.example", desc_1="Drain cleaning",
         qty_1="1", unit_1="249")
    post(f"/agency/c/{c}/billing/invoices/1", op="send")
    post(f"/agency/c/{c}/billing/invoices/1", op="paid", how="check")
    post(f"/agency/c/{c}/billing/invoices/2", op="send")
    got = post(f"/agency/c/{c}/billing", op="invoice_send", title="Water heater install", to_email="ann@x.example",
               desc_1="Water heater, 50 gallon", qty_1="1", unit_1="950", desc_2="Install and haul away", qty_2="1",
               unit_2="300")
    results: dict = {}
    save(results, "billing-owner", owner, f"/agency/c/{c}/billing")
    save(results, "invoice-confirm-owner", owner, got.headers["Location"])
    save(results, "invoice-sent-owner", owner, f"/agency/c/{c}/billing/invoices/2")
    save(results, "money-owner", owner, "/agency/money")
    print(f"Captured {len(results)} pages: {sorted(results)}")
    assert len(results) == 4

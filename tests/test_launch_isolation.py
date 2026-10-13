"""Launch gate task 8 (R3, D7): two owners, each with a P&L report (with an AI explanation) and a sales overview.
Neither can open, change or delete the other's, and the shared files (gambit.db, website and discovery files,
geocoding cache) never hold an account id, an email or anything from an owner's file. Synthetic files, fake sign-in
and a fake AI provider; no network."""

from __future__ import annotations

import io
from pathlib import Path

from test_financial_upload_web import DECLINING, FinEnv, text
from test_sales_web import SQUARE, check_of, overview_id

MARKERS = {"alice": ("alice@test.co", "Alice Lantern Bakery"), "bob": ("bob@test.co", "Bob Tidewater Tools")}


def owner(env, who):
    email, label = MARKERS[who]
    client = env.signed_in(email)
    report_id = env.report_id(env.upload(client, DECLINING))
    token = env.csrf(client)
    assert client.post(f"/financials/reports/{report_id}/explain",
                       data={"csrf": token, "ai_consent": "1"}).status_code == 302
    form = {"csrf": token, "return_to": "dashboard", "business_label": label, "file": (io.BytesIO(SQUARE), "sales.csv")}
    url = check_of(client.post("/financials/upload", data=form, content_type="multipart/form-data"))
    sales_id = overview_id(client.post(url + "/analyse", data={"csrf": env.csrf(client)}))
    held = check_of(client.post("/financials/upload", data={**form, "csrf": env.csrf(client),
                                                           "file": (io.BytesIO(SQUARE), "sales.csv")},
                                content_type="multipart/form-data"))
    return client, report_id, sales_id, held


def test_one_owner_can_never_reach_another_owners_reports_sales_or_held_files(tmp_path):
    env = FinEnv(tmp_path)
    alice, a_report, a_sales, a_held = owner(env, "alice")
    bob, b_report, b_sales, b_held = owner(env, "bob")
    token = env.csrf(bob)
    assert bob.get(f"/financials/reports/{a_report}").status_code == 404
    assert bob.get(f"/sales/{a_sales}").status_code == 404
    assert bob.get(a_held).status_code == 404
    for path in (f"/financials/reports/{a_report}/explain", f"/financials/reports/{a_report}/delete",
                 f"/sales/{a_sales}/delete", f"/sales/{a_sales}/delete-names", a_held + "/analyse", a_held + "/cancel"):
        assert bob.post(path, data={"csrf": token, "ai_consent": "1", "confirm": "1", "scope": "all"}).status_code == 404, path
    for page in ("/workspace", "/financials", f"/financials/reports/{b_report}", f"/sales/{b_sales}"):
        body = text(bob.get(page))
        assert "alice@test.co" not in body and "Alice Lantern Bakery" not in body and a_report not in body and a_sales not in body, page
    # Alice's own things are all still there after Bob's attempts
    assert alice.get(f"/financials/reports/{a_report}").status_code == 200
    assert alice.get(f"/sales/{a_sales}").status_code == 200  # (the sales label is not stored yet, M6 note)
    assert alice.get(a_held).status_code == 200


def test_shared_files_hold_no_account_data(tmp_path):
    env = FinEnv(tmp_path)
    owner(env, "alice")
    owner(env, "bob")
    state = env.app.extensions["gambit"]
    markers = [m.encode() for pair in MARKERS.values() for m in pair]  # the fake account ids contain the emails
    shared = [Path(state.paths["live"]), Path(state.paths["demo"]), Path(state.websites_dir), Path(state.discovery_dir)]
    for root in shared:
        files = [root] if root.is_file() else list(root.rglob("*")) if root.exists() else []
        for f in files:
            if f.is_file():
                data = f.read_bytes()
                for m in markers:
                    assert m not in data, (f, m)

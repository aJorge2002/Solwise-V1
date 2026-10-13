"""M2.2B: a selected business opens its own financial analysis.

    search -> select a business -> its research page -> "Financial analysis" -> /financials?business_id=...
    -> upload the existing strict CSV -> the owner-scoped workspace linked to THAT business (books.db
    ``business_ref``) is created or reused -> the existing dashboard, with a way back to the business.

MOCKED and isolated: fake Supabase, fake Groq (never called here), synthetic businesses and statements,
temp databases, real sockets blocked. Nothing here reads a real database or spends money."""

from __future__ import annotations

import io
import itertools
import json
import re
import sqlite3
import threading

import pytest
from insights_support import DECLINING, STEADY, report_for
from test_auth import AUTH_ENV, FakeAuthClient
from test_financial_upload_web import SAMPLE, FinEnv, finish_upload, no_real_network, text  # noqa: F401  (autouse: no real network)

from gambit.web.app import create_app

ELEMENTS = [
    {"type": "node", "id": 7100001, "lat": 35.28, "lon": -120.66, "tags": {"amenity": "cafe", "name": "Harbor Yoga Studio"}},
    {"type": "node", "id": 7100002, "lat": 35.281, "lon": -120.661, "tags": {"amenity": "cafe", "name": "Daybreak Cafe"}},
    {"type": "node", "id": 7100003, "lat": 35.282, "lon": -120.662, "tags": {"amenity": "cafe", "name": "Third Street Cafe"}},
]
HARBOR, DAYBREAK, THIRD = "Harbor Yoga Studio", "Daybreak Cafe", "Third Street Cafe"


class BizEnv(FinEnv):
    """The accounts-on app with three synthetic saved businesses and temp books.db / ai.db."""

    def build(self):
        holder: dict = {}

        def auth_factory(cfg):
            holder.setdefault("client", FakeAuthClient(cfg))
            return holder["client"]

        self.holder = holder
        self.app = create_app(
            db_path=str(self.tmp_path / "live.db"), demo_db_path=str(self.tmp_path / "demo.db"),
            books_db_path=str(self.tmp_path / "books.db"), ai_db_path=str(self.tmp_path / "ai.db"),
            fetch=lambda category, area: ELEMENTS, clock=itertools.count(0, 60).__next__,
            auth_client_factory=auth_factory, client_factory=lambda key: self.model,
            environ={**(AUTH_ENV if self.accounts else {}), "GROQ_API_KEY": "gsk_FAKE_TEST_KEY", **self.extra_env},
        )
        self.app.testing = True

    def seed(self):
        self.signed_in("setup@test.co").post("/discover", data={"category": "cafe", "area": "san-luis-obispo"})
        self.signed_in("demo-setup@test.co").post("/discover", data={"category": "cafe", "area": "san-luis-obispo", "mode": "demo"})
        with sqlite3.connect(self.tmp_path / "live.db") as conn:
            self.ids = {name: biz_id for biz_id, name in conn.execute("SELECT id, name FROM businesses")}
        with sqlite3.connect(self.tmp_path / "demo.db") as conn:
            self.demo_id = conn.execute("SELECT id FROM businesses ORDER BY id LIMIT 1").fetchone()[0]
        return self

    def books(self, sql, args=()):
        path = self.tmp_path / "books.db"
        if not path.exists():
            return []
        with sqlite3.connect(path) as conn:
            return conn.execute(sql, args).fetchall()

    def workspaces(self):
        return self.books("SELECT owner_id, business_ref, name FROM workspaces ORDER BY created_at, id")

    def upload_for(self, client, business_id, data=SAMPLE, *, label="", name="pnl.csv", extra=None, csrf=None, units="1"):
        form = {"csrf": csrf or self.csrf(client), "business_label": label, "file": (io.BytesIO(data), name), **(extra or {})}
        if units is not None:  # the owner's explicit unit choice; None omits it
            form["unit_scale"] = units
        if business_id is not None:
            form["business_id"] = business_id
        response = client.post("/financials/upload", data=form, content_type="multipart/form-data")
        return finish_upload(client, response, form["csrf"], consent=form.get("ai_consent") == "1")

    def page(self, client, business_id):
        return client.get(f"/financials?business_id={business_id}")

    def stored_report(self, owner, report_id):
        row = self.books("SELECT report_json FROM reports WHERE id = ? AND owner_id = ?", (report_id, owner))
        return json.loads(row[0][0]) if row else None


@pytest.fixture
def env(tmp_path):
    return BizEnv(tmp_path).seed()


def listed(html):
    """(label, report_id) of the analyses listed in the page's history."""
    block = html.split("fin-history", 1)[-1]
    return re.findall(r'<a href="/financials/reports/([A-Za-z0-9_-]+)">([^<]*)</a>', block)


# ---------------------------------------------------------------- the entry point on the research page


def test_a_selected_business_offers_financial_analysis_on_its_research_page(env):
    alice = env.signed_in("alice@test.co")
    html = text(alice.get(f"/research/{env.ids[HARBOR]}"))
    assert f'href="/financials?business_id={env.ids[HARBOR]}"' in html and "Financial analysis" in html
    assert "does not show that you own" in html  # selecting a business proves nothing about ownership or access


def test_the_entry_point_is_absent_when_accounts_are_not_set_up(tmp_path):
    open_env = BizEnv(tmp_path, accounts=False)  # the local single-person app: financial pages do not exist
    client = open_env.app.test_client()
    client.post("/discover", data={"category": "cafe", "area": "san-luis-obispo"})
    with sqlite3.connect(tmp_path / "live.db") as conn:
        biz_id = conn.execute("SELECT id FROM businesses LIMIT 1").fetchone()[0]
    page = client.get(f"/research/{biz_id}")
    assert page.status_code == 200 and "/financials" not in text(page)
    assert client.get(f"/financials?business_id={biz_id}").status_code == 404


# ---------------------------------------------------------------- opening the business page: validated, private, creates nothing


def test_a_signed_out_visitor_is_sent_to_sign_in(env):
    response = env.app.test_client().get(f"/financials?business_id={env.ids[HARBOR]}")
    assert response.status_code == 302 and "/login" in response.headers["Location"]
    assert env.workspaces() == []


@pytest.mark.parametrize("bad", ["biz_" + "0" * 32, "nope", "x y", "../../etc/passwd", "x" * 65, "biz_<script>", "bíz", "'; DROP TABLE businesses;--"])
def test_an_unknown_or_malformed_business_id_is_a_404_and_creates_nothing(env, bad):
    alice = env.signed_in("alice@test.co")
    assert alice.get("/financials", query_string={"business_id": bad}).status_code == 404
    assert env.workspaces() == []


def test_a_sample_business_id_is_not_accepted(env):
    alice = env.signed_in("alice@test.co")
    assert alice.get(f"/financials?business_id={env.demo_id}").status_code == 404


def test_a_sample_provider_row_in_the_live_database_is_still_not_accepted(env):
    with sqlite3.connect(env.tmp_path / "live.db") as conn:  # defensive: a fictional listing must never get private financials
        conn.execute("INSERT INTO businesses (id, name, created_at) VALUES ('biz_sample_row', 'Fictional Sample', '2026-01-01T00:00:00Z')")
        conn.execute("INSERT INTO business_identifiers (provider, external_id, business_id, created_at) "
                     "VALUES ('gambit_demo', 'demo-1', 'biz_sample_row', '2026-01-01T00:00:00Z')")
    alice = env.signed_in("alice@test.co")
    assert alice.get("/financials?business_id=biz_sample_row").status_code == 404
    assert env.upload_for(alice, "biz_sample_row", STEADY).status_code == 404
    assert env.workspaces() == []


def test_opening_the_page_shows_the_business_and_the_upload_but_creates_no_workspace(env):
    alice = env.signed_in("alice@test.co")
    response = env.page(alice, env.ids[HARBOR])
    html = text(response)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert f"Financial analysis for {HARBOR}" in html and f'name="business_id" value="{env.ids[HARBOR]}"' in html
    assert f'href="/research/{env.ids[HARBOR]}"' in html  # a clear way back to the business
    assert "No analyses for this business yet" in html and "does not show that you own" in html
    assert env.workspaces() == [] and env.model.calls == []  # viewing never creates a workspace or asks the AI
    env.page(alice, env.ids[HARBOR])
    assert env.workspaces() == []


# ---------------------------------------------------------------- upload: linked, owner-scoped, saved, dashboard


def test_uploading_for_a_business_links_a_workspace_to_that_business_and_shows_the_dashboard(env):
    alice = env.signed_in("alice@test.co")
    response = env.upload_for(alice, env.ids[HARBOR], STEADY, label="Harbor books")
    report_id = env.report_id(response)
    assert env.workspaces() == [("id-alice@test.co", env.ids[HARBOR], HARBOR)]  # linked by business id, owned by the session account
    assert env.books("SELECT w.business_ref FROM reports r JOIN snapshots s ON s.id = r.snapshot_id JOIN workspaces w ON w.id = s.workspace_id WHERE r.id = ?", (report_id,)) == [(env.ids[HARBOR],)]
    dashboard = text(alice.get(response.headers["Location"]))
    assert "Harbor books" in dashboard and "Summary" in dashboard  # the existing dashboard
    assert f'href="/financials?business_id={env.ids[HARBOR]}"' in dashboard and HARBOR in dashboard  # back to this business
    assert f'href="/research/{env.ids[HARBOR]}"' in dashboard
    html = text(env.page(alice, env.ids[HARBOR]))
    assert listed(html) == [(report_id, "Harbor books")]


def test_the_label_defaults_to_the_business_name(env):
    alice = env.signed_in("alice@test.co")
    html = text(env.page(alice, env.ids[DAYBREAK]))
    assert f'value="{DAYBREAK}"' in html  # pre-filled, and editable
    report_id = env.report_id(env.upload_for(alice, env.ids[DAYBREAK], STEADY, label=""))
    assert listed(text(env.page(alice, env.ids[DAYBREAK]))) == [(report_id, DAYBREAK)]


def test_a_second_upload_for_the_same_business_reuses_the_workspace(env):
    alice = env.signed_in("alice@test.co")
    first = env.report_id(env.upload_for(alice, env.ids[HARBOR], STEADY, label="Steady"))
    second = env.report_id(env.upload_for(alice, env.ids[HARBOR], DECLINING, label="Declining"))
    assert first != second and len(env.workspaces()) == 1
    assert {rid for rid, _ in listed(text(env.page(alice, env.ids[HARBOR])))} == {first, second}
    again = env.upload_for(alice, env.ids[HARBOR], STEADY, label="Steady")  # identical content: the saved report, no duplicate
    assert env.report_id(again) == first and len(env.books("SELECT id FROM reports")) == 2


def test_a_blocked_file_saves_nothing_and_keeps_the_business_context(env):
    alice = env.signed_in("alice@test.co")
    bad = b"period_start,period_end,account,category,amount,currency,unit_scale\n2024-01-01,2024-12-31,Sales,Revenue,not-a-number,USD,1\n"
    response = env.upload_for(alice, env.ids[HARBOR], bad)
    html = text(response)
    assert response.status_code == 422 and "Nothing was saved" in html
    summary = html.split('id="check-summary-title"', 1)[1].split("</dl>", 1)[0]  # M5.2: the check page keeps the business
    assert "Linked business" in summary and HARBOR in summary and f"/research/{env.ids[HARBOR]}" in summary
    assert env.books("SELECT id FROM reports") == []


@pytest.mark.parametrize("bad", ["biz_" + "0" * 32, "nope", "x" * 65, "'; DROP TABLE businesses;--", "bíz"])
def test_an_unknown_or_malformed_business_id_on_upload_is_rejected_and_saves_nothing(env, bad):
    alice = env.signed_in("alice@test.co")
    assert env.upload_for(alice, bad, STEADY).status_code == 404
    assert env.upload_for(alice, env.demo_id, STEADY).status_code == 404  # a sample business is not a real one
    assert env.workspaces() == [] and env.books("SELECT id FROM reports") == []


# ---------------------------------------------------------------- separation: businesses, accounts and the standalone list


def test_two_businesses_for_one_user_have_separate_financial_lists(env):
    alice = env.signed_in("alice@test.co")
    harbor = env.report_id(env.upload_for(alice, env.ids[HARBOR], STEADY, label="Harbor books"))
    daybreak = env.report_id(env.upload_for(alice, env.ids[DAYBREAK], DECLINING, label="Daybreak books"))
    assert listed(text(env.page(alice, env.ids[HARBOR]))) == [(harbor, "Harbor books")]
    assert listed(text(env.page(alice, env.ids[DAYBREAK]))) == [(daybreak, "Daybreak books")]
    assert env.page(alice, env.ids[THIRD]).status_code == 200 and listed(text(env.page(alice, env.ids[THIRD]))) == []
    assert sorted(ref for _, ref, _ in env.workspaces()) == sorted([env.ids[HARBOR], env.ids[DAYBREAK]])


def test_two_users_can_link_the_same_public_business_to_separate_private_workspaces(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    a_report = env.report_id(env.upload_for(alice, env.ids[HARBOR], STEADY, label="Alice private books"))
    b_report = env.report_id(env.upload_for(bob, env.ids[HARBOR], DECLINING, label="Bob private books"))
    assert sorted(env.workspaces()) == [("id-alice@test.co", env.ids[HARBOR], HARBOR), ("id-bob@test.co", env.ids[HARBOR], HARBOR)]
    a_page, b_page = text(env.page(alice, env.ids[HARBOR])), text(env.page(bob, env.ids[HARBOR]))
    assert listed(a_page) == [(a_report, "Alice private books")] and "Bob private books" not in a_page
    assert listed(b_page) == [(b_report, "Bob private books")] and "Alice private books" not in b_page
    assert bob.get(f"/financials/reports/{a_report}").status_code == 404  # another account's report is a plain 404
    assert alice.get(f"/financials/reports/{b_report}").status_code == 404
    assert bob.post(f"/financials/reports/{a_report}/delete", data={"csrf": env.csrf(bob), "scope": "all"}).status_code == 404
    assert alice.get(f"/financials/reports/{a_report}").status_code == 200


def test_a_forged_business_id_or_workspace_id_cannot_reach_another_owners_workspace(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    a_report = env.report_id(env.upload_for(alice, env.ids[HARBOR], STEADY, label="Alice private books"))
    alice_ws = env.books("SELECT id FROM workspaces WHERE owner_id = 'id-alice@test.co'")[0][0]
    forged = env.upload_for(bob, env.ids[HARBOR], DECLINING, label="Bob books", extra={"workspace_id": alice_ws, "owner_id": "id-alice@test.co"})
    b_report = env.report_id(forged)
    where = {rid: (owner, ws) for owner, ws, rid in env.books(
        "SELECT w.owner_id, w.id, r.id FROM reports r JOIN snapshots s ON s.id = r.snapshot_id JOIN workspaces w ON w.id = s.workspace_id")}
    assert where[a_report] == ("id-alice@test.co", alice_ws)  # Alice's report is where it was
    assert where[b_report][0] == "id-bob@test.co" and where[b_report][1] != alice_ws  # Bob's went into Bob's own workspace
    assert listed(text(env.page(alice, env.ids[HARBOR]))) == [(a_report, "Alice private books")]  # Alice's list is unchanged


def test_concurrent_analyses_for_one_business_never_create_two_workspaces(env):
    """M5.2: an account holds one upload at a time, so the race that matters is six simultaneous "Looks right,
    analyse" requests for the same held file and business: one report, one workspace, never two."""
    alice = env.signed_in("alice@test.co")
    csrf = env.csrf(alice)
    form = {"csrf": csrf, "business_label": "Upload", "unit_scale": "1", "business_id": env.ids[HARBOR],
            "file": (io.BytesIO(DECLINING), "pnl.csv")}
    check = alice.post("/financials/upload", data=form, content_type="multipart/form-data").headers["Location"]
    with alice.session_transaction() as sess:
        session_data = dict(sess)
    clients = []
    for _ in range(6):
        client = env.app.test_client()
        with client.session_transaction() as sess:
            sess.update(session_data)  # the same signed-in session, used by six simultaneous requests
        clients.append(client)
    results, errors = [], []
    barrier = threading.Barrier(len(clients))

    def work(index, client):
        try:
            barrier.wait()
            results.append(client.post(check + "/analyse", data={"csrf": session_data["csrf"]}).status_code)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i, c)) for i, c in enumerate(clients)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert errors == [] and set(results) <= {302, 404} and 302 in results  # a late request finds the file already gone
    assert env.workspaces() == [("id-alice@test.co", env.ids[HARBOR], HARBOR)]
    assert len(listed(text(env.page(alice, env.ids[HARBOR])))) == 1


# ---------------------------------------------------------------- persistence


def test_refreshing_and_restarting_keeps_the_report_with_its_business(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload_for(alice, env.ids[HARBOR], STEADY, label="Harbor books"))
    for _ in range(2):  # a refresh changes nothing
        assert listed(text(env.page(alice, env.ids[HARBOR]))) == [(report_id, "Harbor books")]
    env.restart()  # a new process over the same files; sessions are in memory, so sign in again
    alice = env.signed_in("alice@test.co")
    assert listed(text(env.page(alice, env.ids[HARBOR]))) == [(report_id, "Harbor books")]
    assert listed(text(env.page(alice, env.ids[DAYBREAK]))) == []
    dashboard = text(alice.get(f"/financials/reports/{report_id}"))
    assert f'href="/financials?business_id={env.ids[HARBOR]}"' in dashboard
    assert len(env.workspaces()) == 1


# ---------------------------------------------------------------- the standalone workflow is unchanged


def test_a_standalone_upload_never_lands_in_a_business_workspace(env):
    alice = env.signed_in("alice@test.co")
    business_report = env.report_id(env.upload_for(alice, env.ids[HARBOR], STEADY, label="Harbor books"))  # the first (oldest) workspace is linked
    standalone = env.report_id(env.upload_for(alice, None, DECLINING, label="My own books"))
    assert {(ref, name) for _, ref, name in env.workspaces()} == {(None, "My business"), (env.ids[HARBOR], HARBOR)}
    assert listed(text(env.page(alice, env.ids[HARBOR]))) == [(business_report, "Harbor books")]  # not attached to the business
    everything = text(alice.get("/financials"))
    assert {rid for rid, _ in listed(everything)} == {business_report, standalone}
    assert f"for <a href=\"/financials?business_id={env.ids[HARBOR]}\">{HARBOR}</a>" in everything  # the business-linked one is labelled
    assert 'name="business_id"' not in everything  # the standalone form has no business field


def test_old_standalone_reports_are_not_attached_to_a_business(env):
    alice = env.signed_in("alice@test.co")
    standalone = env.report_id(env.upload_for(alice, None, STEADY, label="Earlier standalone"))
    html = text(env.page(alice, env.ids[HARBOR]))
    assert listed(html) == [] and "Earlier standalone" not in html
    assert [ref for _, ref, _ in env.workspaces()] == [None]
    assert standalone in text(alice.get("/financials"))


def test_the_standalone_page_and_upload_behave_as_before(env):
    alice = env.signed_in("alice@test.co")
    html = text(alice.get("/financials"))
    assert "Analyze your financial statement" in html and "No analyses yet" in html and 'name="business_id"' not in html
    report_id = env.report_id(env.upload_for(alice, None, SAMPLE, label="Fictional Co"))
    dashboard = text(alice.get(f"/financials/reports/{report_id}"))
    assert "All analyses and upload" in dashboard and "/financials?business_id=" not in dashboard  # no business context
    assert env.workspaces() == [("id-alice@test.co", None, "My business")]


def test_deleting_a_business_report_returns_to_that_business(env):
    alice = env.signed_in("alice@test.co")
    report_id = env.report_id(env.upload_for(alice, env.ids[HARBOR], STEADY, label="Harbor books"))
    response = alice.post(f"/financials/reports/{report_id}/delete", data={"csrf": env.csrf(alice), "scope": "all"})
    assert response.status_code == 302 and response.headers["Location"].endswith(f"/financials?business_id={env.ids[HARBOR]}")
    assert listed(text(env.page(alice, env.ids[HARBOR]))) == [] and len(env.workspaces()) == 1  # the (now empty) link remains


# ---------------------------------------------------------------- the calculations are the engine's, unchanged


def test_the_business_report_has_exactly_the_engines_figures_for_the_synthetic_csv(env):
    alice, bob = env.signed_in("alice@test.co"), env.signed_in("bob@test.co")
    for data in (STEADY, DECLINING):
        via_business = env.report_id(env.upload_for(alice, env.ids[HARBOR], data, label="Co"))
        standalone = env.report_id(env.upload_for(bob, None, data, label="Co"))
        expected = report_for(data, "Co")
        stored = env.stored_report("id-alice@test.co", via_business)
        plain = env.stored_report("id-bob@test.co", standalone)
        for key in ("metrics", "findings", "result_status", "reporting_periods", "missing_information"):
            assert stored[key] == expected[key] == plain[key], key
    revenue = {m["id"].split(":")[0]: m["value"] for m in stored["metrics"] if m["id"].endswith("P2024-01-01_2024-12-31")}
    assert revenue["net_revenue.v1"] == "90000.00"  # DECLINING's 2024 revenue, exactly as stated in the file

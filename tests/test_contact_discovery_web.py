"""Owner-only review of contacts without changing recipients or drafts."""
import json
import sqlite3

from test_outreach_web import OutEnv, setup_run, text

from gambit.outreach.details import details_from_json
from gambit.outreach.sources import FetchedPage, FixtureFetcher, domain_of
from gambit.web.outreach_routes import ENDPOINTS


def test_contact_research(tmp_path, monkeypatch):
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid = setup_run(env, alice)
    store = env.app.config["OUTREACH_STORE"]()
    with sqlite3.connect(store.path) as conn:
        owner = conn.execute("SELECT owner_id FROM runs WHERE id = ?", (rid,)).fetchone()[0]
    p = next(p for p in store.prospects(owner, rid) if p["decision"] == "qualified")
    before = store.drafts(owner, rid)
    route = f"/work/outreach/prospects/{p['id']}/contacts"
    run = f"/work/outreach/runs/{rid}"
    calls = []
    domain = domain_of(p["website"])

    def fake(self, url):
        calls.append(url)
        return FetchedPage(url=url, html=f"<p>Ana Day, Facilities Manager: ana@{domain}</p>"
                           f"<p>blocked@{domain}</p><p>office@{domain}</p>")

    monkeypatch.setattr(FixtureFetcher, "fetch_page", fake)
    assert "work_outreach_contacts" in ENDPOINTS
    assert route in text(alice.get(run))
    assert alice.get(route).status_code in (404, 405)
    assert alice.post(route, data={"csrf": "wrong"}).status_code == 403
    bob = env.signed_in("bob@test.co")
    assert bob.post(route, data={"csrf": env.csrf(bob)}).status_code == 404
    assert not calls
    store.suppress(owner, "blocked@" + domain, "unsubscribed")
    response = alice.post(route, data={"csrf": csrf, "website": "https://other.test/"}, follow_redirects=True)
    assert calls == [p["website"]]
    html = text(response)
    assert "Ana Day" in html and "Facilities Manager" in html and "ana@" + domain in html
    assert "blocked@" + domain not in html
    saved = store.prospect(owner, p["id"])
    assert saved["contact_email"] == p["contact_email"] and saved["decision"] == p["decision"]
    assert store.drafts(owner, rid) == before
    assert not env.outbox.exists() or not list(env.outbox.iterdir())
    result = saved["details"]["contact_research"]
    assert "blocked@" not in json.dumps(result)
    assert details_from_json(json.dumps(saved["details"])).contact_research == result
    store.suppress(owner, "ana@" + domain, "unsubscribed")
    assert "ana@" + domain not in text(alice.get(run))
    assert len(calls) == 1


def test_each_copy_email_button_names_its_contact(tmp_path, monkeypatch):
    """2026-12-19: screen readers hear which contact a Copy email button copies, not the same label on every one."""
    import html as htmllib
    import re
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid = setup_run(env, alice)
    store = env.app.config["OUTREACH_STORE"]()
    with sqlite3.connect(store.path) as conn:
        owner = conn.execute("SELECT owner_id FROM runs WHERE id = ?", (rid,)).fetchone()[0]
    p = next(p for p in store.prospects(owner, rid) if p["decision"] == "qualified")
    domain = domain_of(p["website"])
    monkeypatch.setattr(FixtureFetcher, "fetch_page", lambda self, url: FetchedPage(
        url=url, html=f"<p>Ana Day, Facilities Manager: ana@{domain}</p><p>office@{domain}</p><p>info@{domain}</p>"))
    page = text(alice.post(f"/work/outreach/prospects/{p['id']}/contacts", data={"csrf": csrf}, follow_redirects=True))
    buttons = re.findall(r'<button[^>]*data-copy="ce-[^"]+"[^>]*>', page)
    labels = [htmllib.unescape(re.search(r'aria-label="([^"]+)"', b).group(1)) for b in buttons]
    org = p["organization"]
    assert labels[0] == f"Copy email for Ana Day, Facilities Manager at {org}"
    assert sorted(labels[1:]) == sorted(f"Copy {org} inbox {local}@{domain}" for local in ("info", "office"))
    assert len(set(labels)) == len(labels) == 3


def test_research_is_not_saved_when_the_website_changed_meanwhile(tmp_path, monkeypatch):
    """Review (2026-12-19): Use/Correct/Restore committed while research was reading the old site, and the old site's
    contacts were then saved as current for the new one."""
    env = OutEnv(tmp_path)
    alice = env.signed_in("alice@test.co")
    csrf, rid = setup_run(env, alice)
    store = env.app.config["OUTREACH_STORE"]()
    with sqlite3.connect(store.path) as conn:
        owner = conn.execute("SELECT owner_id FROM runs WHERE id = ?", (rid,)).fetchone()[0]
    p = next(p for p in store.prospects(owner, rid) if p["decision"] == "qualified")
    domain = domain_of(p["website"])

    def slow(self, url):
        store.set_prospect_website(owner, p["id"], "https://other-site.test/", "other-site.test", {})   # corrected meanwhile
        return FetchedPage(url=url, html=f"<p>Ana Day, Facilities Manager: ana@{domain}</p>")

    monkeypatch.setattr(FixtureFetcher, "fetch_page", slow)
    page = text(alice.post(f"/work/outreach/prospects/{p['id']}/contacts", data={"csrf": csrf}, follow_redirects=True))
    assert "changed while it was being read" in page
    assert "contact_research" not in (store.prospect(owner, p["id"])["details"] or {})

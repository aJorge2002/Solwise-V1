"""The Client More and Agency More pages (UI revamp phase 2, task 2.6; spec 4.5)."""

from __future__ import annotations

import pytest
from flask import url_for
from test_agency_web import AgencyEnv
from test_messaging_web import staff_client
from ui_helpers import Node, hrefs, main_choices, parse, plain_text, text_links, visible_text

from gambit.web.app import PRIVATE_ENDPOINTS


@pytest.fixture
def menv(tmp_path, monkeypatch):
    """Demo messaging: messaging, capture and money are on; both AI switches are on."""
    from cryptography.fernet import Fernet
    monkeypatch.setenv("GAMBIT_AI_REPLIES", "on")
    monkeypatch.setenv("GAMBIT_AI_AGENTS", "on")
    return AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                          "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})


@pytest.fixture
def world(menv):
    agency = menv.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = menv.signed_in("owner@agency.com")
    actor = menv.owner_actor(client, "owner@agency.com")
    c = menv.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    return client, agency, actor, c


def u(env, endpoint, **values):
    with env.app.test_request_context():
        return url_for(endpoint, **values)


def main_of(html: str) -> Node:
    return next(n for n in parse(html).descendants() if n.tag == "main")


def h1(html: str) -> str:
    return plain_text(next(n for n in main_of(html).descendants() if n.tag == "h1"))


def groups_of(html: str) -> list[Node]:
    return [n for n in main_of(html).descendants() if n.tag == "details" and "ui-more-group" in n.classes]


def summaries(html: str) -> list[str]:
    return [plain_text(next(x for x in g.elements() if x.tag == "summary")) for g in groups_of(html)]


def group_links(html: str, word: str) -> list[tuple[str, str]]:
    group = groups_of(html)[summaries(html).index(word)]
    return [(plain_text(a), a.attrs["href"]) for a in group.descendants() if a.tag == "a"]


def link_words(html: str) -> list[str]:
    return [w for g in summaries(html) for w, _ in group_links(html, g)]


def ancestors(node: Node):
    node = node.parent
    while node is not None:
        yield node
        node = node.parent


def test_client_more_groups_and_links_for_an_owner(menv, world):
    owner, _agency, _actor, c = world
    html = owner.get(f"/agency/c/{c}/more").get_data(as_text=True)
    assert h1(html) == "More"
    assert summaries(html) == ["Customers", "Messages", "This client", "Set up pages", "Agency"]
    q = {"client_id": c}
    assert group_links(html, "Customers") == [
        ("Bring in a list", u(menv, "agency_import", **q)), ("Tags and fields", u(menv, "agency_settings", **q)),
        ("Deals", u(menv, "agency_pipeline", **q)), ("Forms", u(menv, "agency_forms", **q)),
        ("Email a list", u(menv, "agency_email_list", **q))]
    assert group_links(html, "Messages") == [
        ("Calls", u(menv, "agency_calls", **q)), ("Automations", u(menv, "agency_automations", **q)),
        ("AI agents", u(menv, "agency_ai_agents", **q)), ("Usage", u(menv, "agency_client_usage", **q))]
    assert group_links(html, "This client") == [
        ("Details and phone app", u(menv, "agency_client_about", **q)), ("Results", u(menv, "agency_report", **q)),
        ("Account template", u(menv, "agency_client_account_template", **q)),
        ("Archive or delete", u(menv, "agency_client_about", **q) + "#archive")]
    assert group_links(html, "Set up pages") == [
        ("Phone and email", u(menv, "agency_messaging", **q)), ("Booking", u(menv, "agency_booking", **q)),
        ("Website chat", u(menv, "agency_chat", **q)), ("Sol answers", u(menv, "agency_sol_replies", **q))]
    # preflight F2: the Agency link is plain /agency/more, with no client_id query
    assert group_links(html, "Agency") == [("Agency and workspace", "/agency/more")]


def test_client_more_for_staff(menv, world):
    _owner, agency, _actor, c = world
    staff = staff_client(menv, agency)
    html = staff.get(f"/agency/c/{c}/more").get_data(as_text=True)
    assert h1(html) == "More"
    assert summaries(html) == ["Customers", "Messages", "This client", "Agency"]
    assert [w for w, _ in group_links(html, "This client")] == ["Details and phone app", "Results"]
    assert "Archive or delete" not in link_words(html) and "Set up pages" not in visible_text(html)


def test_agency_more_groups_and_links(menv, world):
    owner, _agency, _actor, _c = world
    html = owner.get("/agency/more").get_data(as_text=True)
    assert h1(html) == "Agency and workspace"
    assert summaries(html) == ["Clients", "Money", "Team", "Workspace", "You"]
    assert group_links(html, "Clients") == [
        ("All clients", u(menv, "agency")), ("Add a client", u(menv, "agency_client_new")),
        ("Client templates", u(menv, "agency_templates")), ("Account templates", u(menv, "agency_account_templates")),
        ("Brand", u(menv, "agency_brand"))]
    assert group_links(html, "Money") == [
        ("Money", u(menv, "agency_money")), ("Plans you sell", u(menv, "agency_plans")),
        ("Rebilling", u(menv, "agency_rebilling")), ("Usage", u(menv, "agency_usage")),
        ("Client reports", u(menv, "agency_results"))]   # Stage 7
    assert group_links(html, "Team") == [
        ("Inbox for every business", u(menv, "agency_answer")),   # Stage 5: the phone's way in
        ("Approvals", u(menv, "agency_approvals")), ("Agents for other apps", u(menv, "agency_agents")),
        ("Activity", u(menv, "agency_activity")), ("Health", u(menv, "agency_health"))]
    assert [w for w, _ in group_links(html, "Workspace")] == ["Overview", "Explore", "Reports", "Assistant", "Plans"]
    assert [w for w, _ in group_links(html, "You")] == ["Calendar", "Résumé", "Help", "Account"]   # 2026-12-19: Résumé for Outreach (the Leads tab)
    assert "Billing" not in link_words(html)   # paywall off


def test_agency_more_adds_billing_with_the_paywall(tmp_path):
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_PAYWALL": "1"})
    assert env.app.extensions["gambit"].billing is not None
    env.svc.create_agency("Solwise Agency", "owner@agency.com")
    owner = env.signed_in("owner@agency.com")
    html = owner.get("/agency/more").get_data(as_text=True)
    assert "Billing" in link_words(html)


def test_agency_more_hides_what_a_member_may_not_use(menv, world):
    _owner, agency, _actor, _c = world
    staff = staff_client(menv, agency)
    html = staff.get("/agency/more").get_data(as_text=True)
    words = link_words(html)
    assert "All clients" in words and "Add a client" not in words and "Brand" not in words
    assert "Plans you sell" not in words


@pytest.mark.parametrize("path", ["/agency/c/{c}/more", "/agency/more"])
def test_more_pages_have_5_closed_groups_and_no_text_links(menv, world, path):
    owner, _agency, _actor, c = world
    html = owner.get(path.format(c=c)).get_data(as_text=True)
    assert main_choices(html) == 5 and text_links(html) == []
    groups = groups_of(html)
    assert len(groups) == 5 and all("open" not in g.attrs for g in groups)
    assert all(not any("ui-card" in a.classes for a in ancestors(g)) for g in groups)   # outside any card
    assert all(any(x.tag == "ul" for x in g.elements()) for g in groups)
    assert hrefs(html, "body")


def test_more_pages_are_private_and_scoped(menv, world):
    owner, agency, actor, c = world
    assert {"agency_client_more", "agency_more"} <= PRIVATE_ENDPOINTS
    for page in (f"/agency/c/{c}/more", "/agency/more"):
        response = owner.get(page)
        assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
        signed_out = menv.app.test_client().get(page)
        assert signed_out.status_code == 302 and "/login" in signed_out.headers["Location"]
    other = menv.svc.create_agency("Other", "boss@other.com")
    boss_client = menv.signed_in("boss@other.com")
    boss = menv.owner_actor(boss_client, "boss@other.com")
    foreign = menv.svc.create_client(boss, other, name="Secret Co")
    seen = owner.get(f"/agency/c/{foreign}/more")
    assert seen.status_code == 404 and "Secret Co" not in seen.get_data(as_text=True)
    assert owner.get("/agency/c/99999999999/more").status_code == 404
    menv.svc.invite_client_user(actor, agency, c, "pat@valley.example")
    pat = menv.signed_in("pat@valley.example")
    for page in (f"/agency/c/{c}/more", "/agency/more"):
        sent = pat.get(page)
        assert sent.status_code == 302 and sent.headers["Location"].endswith("/app")


@pytest.mark.parametrize("role", ["owner", "admin", "staff"])
def test_every_more_link_opens_for_its_member(menv, world, role):
    owner, agency, _actor, c = world
    if role == "owner":
        member = owner
    else:
        menv.svc.add_member(agency, f"{role}@agency.com", role)
        member = menv.signed_in(f"{role}@agency.com")
        member.get("/agency")
    for page in (f"/agency/c/{c}/more", "/agency/more"):
        html = member.get(page).get_data(as_text=True)
        links = [h for g in summaries(html) for _, h in group_links(html, g)]
        assert links
        for href in links:
            got = member.get(href)
            assert got.status_code in (200, 302), (role, page, href)
            if got.status_code == 302:   # phase 2 review M5: a link must not bounce the member out
                assert not got.headers["Location"].split("?")[0].endswith(("/app", "/login", "/plans")), (role, page, href)

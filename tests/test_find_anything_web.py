"""Stage 3 (2026-11-27): the search endpoint and the search box markup in the top bar."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_agency_web import AgencyEnv
from ui_helpers import parse

from gambit.crm.access import Actor


@pytest.fixture
def env(tmp_path):
    return AgencyEnv(tmp_path)


@pytest.fixture
def owner(env):
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    valley = env.svc.create_client(actor, agency, name="Valley Plumbing")
    env.svc.create_contact(actor, agency, valley, first_name="Ann", last_name="Lee")
    return client, agency, actor, valley


def ask(env, client, q, csrf=None):
    return client.post("/agency/search", data={"csrf": env.csrf(client) if csrf is None else csrf, "q": q})


def test_search_answers_json_without_storing_words(env, owner):
    client, _agency, _actor, valley = owner
    response = ask(env, client, "ann")
    assert response.status_code == 200 and response.headers["Cache-Control"].startswith("no-store")
    results = response.get_json()["results"]
    assert {"group": "Customers", "label": "Ann Lee", "sub": "Valley Plumbing", "url": f"/agency/c/{valley}/contacts/1"} in results


def test_search_needs_csrf_and_sign_in(env, owner):
    client, *_ = owner
    assert ask(env, client, "ann", csrf="wrong").status_code in (400, 403)
    anon = env.app.test_client()
    assert anon.post("/agency/search", data={"q": "ann"}).status_code in (302, 400, 403, 404)


def test_a_client_login_gets_no_results(env, owner):
    _client, agency, actor, valley = owner
    env.svc.invite_client_user(actor, agency, valley, "boss@valley.example")
    boss = env.signed_in("boss@valley.example")
    boss.get("/app")
    response = ask(env, boss, "ann")
    assert response.status_code != 200 or "Ann Lee" not in response.get_data(as_text=True)


def test_top_bar_has_a_search_link_and_an_accessible_box(env, owner):
    client, *_ = owner
    root = parse(client.get("/agency").get_data(as_text=True))
    nodes = list(root.descendants())
    opener = next(n for n in nodes if "data-find" in n.attrs)
    assert opener.tag == "a" and opener.attrs["href"] == "/agency/find" and "Control+K" in opener.attrs["aria-keyshortcuts"]
    box = next(n for n in nodes if n.attrs.get("id") == "fa-box")
    assert box.tag == "dialog" and box.attrs.get("aria-labelledby") == "fa-title"
    field = next(n for n in nodes if n.attrs.get("id") == "fa-q")
    assert field.attrs["role"] == "combobox" and field.attrs["aria-controls"] == "fa-list"
    assert field.attrs["aria-expanded"] == "false" and field.attrs["aria-autocomplete"] == "list"
    label = next(n for n in nodes if n.tag == "label" and n.attrs.get("for") == "fa-q")
    assert label.attrs.get("id") == "fa-title"
    listbox = next(n for n in nodes if n.attrs.get("id") == "fa-list")
    assert listbox.attrs["role"] == "listbox" and listbox.attrs.get("aria-label")
    status = next(n for n in nodes if n.attrs.get("id") == "fa-status")
    assert status.attrs.get("aria-live") == "polite"   # not role=status: that is the frame notice


def test_the_script_knows_every_id_the_markup_uses():
    script = (Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static" / "gambit.js").read_text("utf-8")
    for name in ("fa-box", "fa-q", "fa-list", "fa-status", "data-find", "/agency/search", "aria-activedescendant",
                 "aria-selected", "aria-expanded"):
        assert name in script, name
    assert re.search(r"key\s*===\s*'k'|key\.toLowerCase\(\)\s*===\s*'k'", script)


def test_i2_typing_forgets_the_old_results_before_enter():
    script = (Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static" / "gambit.js").read_text("utf-8")
    handler = script[script.index("field.addEventListener('input'"):][:300]
    assert "results = []" in handler and "active = -1" in handler


def test_m3_results_are_grouped_and_m4_reset_on_close():
    script = (Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static" / "gambit.js").read_text("utf-8")
    block = script[script.index("Stage 3 (2026-11-27): Find anything"):]
    assert "'role', 'group'" in block and "'presentation'" not in block
    assert "addEventListener('close'" in block


def test_saved_opportunities_are_found_by_their_owner_only(env, owner):
    """2026-12-23: what a person saved on Discover, by title or organization."""
    client, *_ = owner
    store = env.app.extensions["discover_store"]()
    row = lambda i, title, org: {"id": i, "title": title, "org": org, "url": "https://x.example/1"}  # noqa: E731
    store.save("id-owner@agency.com", row("aa11", "Genomics Fellowship 100%", "Westbridge Test Bio"))
    store.save("id-someone@else.com", row("bb22", "Genomics Secret", "Other Lab"))
    found = [r for r in ask(env, client, "genomics").get_json()["results"] if r["group"] == "Saved on Discover"]
    assert found == [{"group": "Saved on Discover", "label": "Genomics Fellowship 100%", "sub": "Westbridge Test Bio", "url": "/work/discover?saved=1&id=aa11"}]
    assert [r["label"] for r in ask(env, client, "westbridge").get_json()["results"] if r["group"] == "Saved on Discover"] == ["Genomics Fellowship 100%"]
    assert not [r for r in ask(env, client, "%").get_json()["results"] if r["group"] == "Saved on Discover"]

"""Stage 2 (2026-11-27): empty states on Customers, Answer, Calendar and Money say what goes there and offer the one
action that fills it (Agents already offers its templates below its empty line)."""

from __future__ import annotations

import pytest
from test_agency_web import AgencyEnv
from ui_helpers import parse

from gambit.crm.access import Actor


@pytest.fixture
def world(tmp_path):
    from cryptography.fernet import Fernet
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    return env, client, env.svc.create_client(actor, agency, name="Valley Plumbing")


def empty_of(html):
    node = [n for n in parse(html).descendants() if "ui-empty" in n.classes][-1]   # Answer: the list's, not Waiting's
    words = " ".join(t.strip() for t in _texts(node) if t.strip())
    links = [n.attrs.get("href") for n in node.descendants() if n.tag == "a"]
    return words, links


def _texts(node):
    for child in node.children:
        if isinstance(child, str):
            yield child
        else:
            yield from _texts(child)


@pytest.mark.parametrize("page, says, goes", [
    ("contacts", "customers you add or import", "#add"),
    ("inbox", "Texts, emails and calls from customers land here", "/messaging"),
    ("appointments", "Appointments you or your customers book", "#cal-book"),
])
def test_client_page_empty_states_say_what_goes_there_and_offer_one_action(world, page, says, goes):
    _env, client, cid = world
    words, links = empty_of(client.get(f"/agency/c/{cid}/{page}").get_data(as_text=True))
    assert says in words
    assert len(links) == 1 and links[0].endswith(goes), links


def test_money_empty_state_points_to_a_client(world):
    _env, client, _cid = world
    words, links = empty_of(client.get("/agency/money").get_data(as_text=True))
    assert "Invoices and monthly retainers" in words and links == ["/agency"]

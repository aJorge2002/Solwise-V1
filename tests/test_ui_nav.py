"""ui_nav (spec section 7): which tiles a member sees, decided from the member's actions and the features on."""

from __future__ import annotations

import pytest

from gambit.crm.access import ROLE_ACTIONS
from gambit.crm.today import Features
from gambit.web import ui_nav

ALL_ON = Features(messaging=True, capture=True, money=True, ai_replies=True, ai_agents=True)
VARIANTS = {
    "all on": ALL_ON,
    "messaging off": Features(False, True, True, True, True),
    "capture off": Features(True, False, True, True, True),
    "money off": Features(True, True, False, True, True),
    "agents off": Features(True, True, True, True, False),
    "replies off": Features(True, True, True, False, True),
}
ROLES = ("owner", "admin", "staff", "client")
NEEDS = {"answer": ("message.read", "messaging"), "calendar": (None, "capture"), "customers": (None, None),
         "money": ("billing.manage", "money")}


def expected(role: str, features: Features) -> list[str]:
    can = ROLE_ACTIONS[role]
    keys = []
    for key, (action, feature) in NEEDS.items():
        if action is not None and action not in can:
            continue
        if feature is not None and not getattr(features, feature):
            continue
        keys.append(key)
    return keys


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("name", list(VARIANTS))
def test_tiles_shown_per_role_and_feature(role, name):
    shown = ui_nav.tiles_shown(ROLE_ACTIONS[role], VARIANTS[name])
    assert [t.key for t in shown] == expected(role, VARIANTS[name])
    if role in ("staff", "client"):
        assert "money" not in [t.key for t in shown]
    assert [t.key for t in ui_nav.tiles_shown(ROLE_ACTIONS["owner"], ALL_ON)] == ["answer", "calendar", "customers", "money"]


def test_tile_words_icons_and_endpoints():
    got = {t.key: (t.word, t.icon, t.endpoint) for t in ui_nav.tiles_shown(ROLE_ACTIONS["owner"], ALL_ON)}
    assert got == {"answer": ("Answer", "i-chat", "agency_inbox"), "calendar": ("Calendar", "i-calendar", "agency_appointments"),
                   "customers": ("Customers", "i-clients", "agency_contacts"), "money": ("Money", "i-money", "agency_billing")}


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("name", list(VARIANTS))
def test_every_tile_shown_is_allowed_for_that_role(role, name):
    features = VARIANTS[name]
    for tile in ui_nav.tiles_shown(ROLE_ACTIONS[role], features):
        action, feature = NEEDS[tile.key]
        assert action is None or action in ROLE_ACTIONS[role]
        assert feature is None or getattr(features, feature)


def test_features_from_config():
    config = {"MESSAGING_RUNTIME": object(), "CAPTURE": None, "MONEY": object()}
    got = ui_nav.features_from(config, ai_replies=True, ai_agents=False)
    assert got == Features(messaging=True, capture=False, money=True, ai_replies=True, ai_agents=False)
    assert ui_nav.features_from({}, ai_replies=False, ai_agents=False) == Features(False, False, False, False, False)
    with pytest.raises(Exception):
        got.messaging = False   # frozen

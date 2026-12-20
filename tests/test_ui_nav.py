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
    assert got == {"answer": ("Inbox", "i-chat", "agency_inbox"),   # 2026-12-09: the place is the Inbox
                   "calendar": ("Calendar", "i-calendar", "agency_appointments"),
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


# ---- Task 2.2: top bar, row shortcuts, More groups, notice whitelist ----

ON = ALL_ON
MONEY_OFF = VARIANTS["money off"]
ALL_OFF = Features(False, False, False, False, False)
MIXES = [ALL_ON, *[v for k, v in VARIANTS.items() if k != "all on"], ALL_OFF]


def keys(items):
    return [(i.key, i.endpoint, dict(i.values)) for i in items]


def words(groups):
    return [(g.word, [i.word for i in g.items]) for g in groups]


def pin(groups):
    return [(g.word, [(i.word, i.endpoint, dict(i.values), i.anchor) for i in g.items]) for g in groups]


def test_can_set_up():
    assert ui_nav.can_set_up(ROLE_ACTIONS["owner"]) is True
    assert ui_nav.can_set_up(ROLE_ACTIONS["admin"]) is True
    assert ui_nav.can_set_up(ROLE_ACTIONS["staff"]) is False
    assert ui_nav.can_set_up(ROLE_ACTIONS["client"]) is False
    assert ui_nav.can_set_up({"brand.manage"}) is True
    assert ui_nav.can_set_up(set()) is False


def test_setup_actions_literal():
    from gambit.crm import today
    assert today.SETUP_ACTIONS == ("messaging.setup", "capture.setup", "workflow.manage", "brand.manage")


def test_top_bar_per_role_and_client():
    c = {"id": 7}
    assert keys(ui_nav.top_bar(ROLE_ACTIONS["owner"], ON, c)) == [
        ("home", "agency_client", {"client_id": 7}), ("setup", "agency_setup", {"client_id": 7}),
        ("leads", "work_outreach", {}), ("more", "agency_client_more", {"client_id": 7})]   # one product: Leads
    assert keys(ui_nav.top_bar(ROLE_ACTIONS["owner"], ON, None)) == [("home", "agency", {}), ("leads", "work_outreach", {}),
                                                                       ("agents", "agency_agents_hub", {}), ("more", "agency_more", {})]
    assert [i.key for i in ui_nav.top_bar(ROLE_ACTIONS["staff"], ON, c)] == ["home", "leads", "more"]
    assert [(i.key, i.word, i.icon) for i in ui_nav.top_bar(ROLE_ACTIONS["owner"], ON, c)] == [
        ("home", "Home", "i-home"), ("setup", "Set up", "i-tasks"), ("leads", "Leads", "i-find"), ("more", "More", "i-more")]


def test_row_shortcuts():
    assert ui_nav.row_shortcuts(ROLE_ACTIONS["owner"], ON) == [("Set up", "agency_setup"), ("Money", "agency_billing")]
    assert ui_nav.row_shortcuts(ROLE_ACTIONS["admin"], MONEY_OFF) == [("Set up", "agency_setup")]
    assert ui_nav.row_shortcuts(ROLE_ACTIONS["staff"], ON) == []


def test_client_more_groups_literal():
    assert words(ui_nav.more_groups(ROLE_ACTIONS["staff"], ON, {"id": 7}, False)) == [
        ("Customers", ["Bring in a list", "Tags and fields", "Deals"]), ("Messages", ["Calls"]),
        ("This client", ["Details and phone app", "Results"]), ("Agency", ["Agency and workspace"])]
    c = {"id": 7}
    assert pin(ui_nav.more_groups(ROLE_ACTIONS["owner"], ON, c, False)) == [
        ("Customers", [("Bring in a list", "agency_import", {"client_id": 7}, ""),
                       ("Tags and fields", "agency_settings", {"client_id": 7}, ""),
                       ("Deals", "agency_pipeline", {"client_id": 7}, ""),
                       ("Forms", "agency_forms", {"client_id": 7}, ""),
                       ("Email a list", "agency_email_list", {"client_id": 7}, "")]),
        ("Messages", [("Calls", "agency_calls", {"client_id": 7}, ""),
                      ("Automations", "agency_automations", {"client_id": 7}, ""),
                      ("AI agents", "agency_ai_agents", {"client_id": 7}, ""),
                      ("Usage", "agency_client_usage", {"client_id": 7}, "")]),
        ("This client", [("Details and phone app", "agency_client_about", {"client_id": 7}, ""),
                         ("Results", "agency_report", {"client_id": 7}, ""),
                         ("Account template", "agency_client_account_template", {"client_id": 7}, ""),
                         ("Archive or delete", "agency_client_about", {"client_id": 7}, "#archive")]),
        ("Set up pages", [("Phone and email", "agency_messaging", {"client_id": 7}, ""),
                          ("Booking", "agency_booking", {"client_id": 7}, ""),
                          ("Website chat", "agency_chat", {"client_id": 7}, ""),
                          ("Sol answers", "agency_sol_replies", {"client_id": 7}, "")]),
        ("Agency", [("Agency and workspace", "agency_more", {}, "")])]
    got = words(ui_nav.more_groups(ROLE_ACTIONS["owner"], VARIANTS["messaging off"], c, False))
    assert got[0] == ("Customers", ["Bring in a list", "Tags and fields", "Deals", "Forms", "Email a list"])
    assert got[1] == ("Messages", ["Automations"])
    assert got[3] == ("Set up pages", ["Booking"])
    got = words(ui_nav.more_groups(ROLE_ACTIONS["owner"], VARIANTS["capture off"], c, False))
    assert got[0] == ("Customers", ["Bring in a list", "Tags and fields", "Deals", "Email a list"])
    assert got[3] == ("Set up pages", ["Phone and email", "Sol answers"])
    assert words(ui_nav.more_groups(ROLE_ACTIONS["client"], ALL_OFF, c, False)) == [
        ("This client", ["Details and phone app", "Results"]), ("Agency", ["Agency and workspace"])]


def test_agency_more_groups_literal():
    assert words(ui_nav.more_groups(ROLE_ACTIONS["staff"], ON, None, False)) == [
        ("Clients", ["All clients", "Client templates"]), ("Team", ["Inbox for every business", "Activity"]),   # Stage 5
        ("Workspace", ["Overview", "Explore", "Reports", "Assistant", "Plans"]),
        ("You", ["Calendar", "Résumé", "Help", "Account"])]
    owner = ui_nav.more_groups(ROLE_ACTIONS["owner"], ON, None, False)
    assert words(owner) == [
        ("Clients", ["All clients", "Add a client", "Client templates", "Account templates", "Brand"]),
        ("Money", ["Money", "Plans you sell", "Rebilling", "Usage", "Client reports"]),
        ("Team", ["Inbox for every business", "Approvals", "Agents for other apps", "Activity", "Health"]),
        ("Workspace", ["Overview", "Explore", "Reports", "Assistant", "Plans"]),
        ("You", ["Calendar", "Résumé", "Help", "Account"])]
    assert [(i.endpoint, dict(i.values), i.anchor) for g in owner for i in g.items] == [
        (e, {}, "") for e in ("agency", "agency_client_new", "agency_templates", "agency_account_templates", "agency_brand",
                              "agency_money", "agency_plans", "agency_rebilling", "agency_usage", "agency_results", "agency_answer", "agency_approvals",
                              "agency_agents", "agency_activity", "agency_health", "workspace", "dashboard", "financials",
                              "work_chat", "work_plans", "work_calendar", "work_outreach_resume", "help_page", "account")]
    paywalled = ui_nav.more_groups(ROLE_ACTIONS["owner"], ON, None, True)
    assert words(paywalled)[-1] == ("You", ["Calendar", "Résumé", "Help", "Account", "Billing"])
    assert paywalled[-1].items[-1].endpoint == "billing_home"
    assert words(ui_nav.more_groups(ROLE_ACTIONS["owner"], MONEY_OFF, None, False))[1] == (
        "Money", ["Usage", "Client reports"])


# (endpoint, anchor) -> (action needed or None, features needed), written out independently of ui_nav
RULES = {
    ("agency_import", ""): ("contact.import", ()), ("agency_settings", ""): ("field.update", ()),
    ("agency_pipeline", ""): ("pipeline.update", ()), ("agency_forms", ""): ("capture.setup", ("capture",)),
    ("agency_email_list", ""): ("workflow.manage", ()), ("agency_calls", ""): ("message.read", ("messaging",)),
    ("agency_automations", ""): ("workflow.manage", ()), ("agency_ai_agents", ""): ("workflow.manage", ("messaging",)),
    ("agency_client_usage", ""): ("messaging.setup", ("messaging",)), ("agency_client_about", ""): (None, ()),
    ("agency_report", ""): (None, ()), ("agency_client_account_template", ""): ("workflow.manage", ()),
    ("agency_client_about", "#archive"): ("client.archive", ()),
    ("agency_messaging", ""): ("messaging.setup", ("messaging",)), ("agency_booking", ""): ("capture.setup", ("capture",)),
    ("agency_chat", ""): ("capture.setup", ("capture", "messaging")),
    ("agency_sol_replies", ""): ("messaging.setup", ("messaging",)), ("agency_more", ""): (None, ()),
    ("agency", ""): (None, ()), ("agency_client_new", ""): ("client.create", ()),
    ("agency_templates", ""): ("template.apply", ()), ("agency_account_templates", ""): ("workflow.manage", ()),
    ("agency_brand", ""): ("brand.manage", ()), ("agency_money", ""): ("billing.manage", ("money",)),
    ("agency_plans", ""): ("billing.manage", ("money",)), ("agency_rebilling", ""): ("billing.manage", ("money",)),
    ("agency_usage", ""): ("messaging.setup", ("messaging",)), ("agency_approvals", ""): ("approval.decide", ()),
    ("agency_answer", ""): ("message.read", ("messaging",)),   # Stage 5
    ("agency_results", ""): ("messaging.setup", ()),   # Stage 7
    ("agency_agents", ""): ("agent.manage", ()), ("agency_activity", ""): ("activity.read", ()),
    ("agency_health", ""): ("messaging.setup", ("messaging",)), ("workspace", ""): (None, ()),
    ("dashboard", ""): (None, ()), ("financials", ""): (None, ()), ("work_chat", ""): (None, ()),
    ("work_plans", ""): (None, ()), ("work_calendar", ""): (None, ()), ("work_outreach", ""): (None, ()), ("work_outreach_profile", ""): (None, ()), ("work_outreach_resume", ""): (None, ()), ("agency_agents_hub", ""): ("message.read", ("ai_agents", "messaging")),
    ("help_page", ""): (None, ()), ("account", ""): (None, ()), ("billing_home", ""): (None, ()),
    ("agency_client", ""): (None, ()), ("agency_client_more", ""): (None, ()), ("agency_setup", ""): ("SETUP", ()),
    ("agency_billing", ""): ("billing.manage", ("money",)),
}


def allowed(rule, can, features):
    action, needs = rule
    if action == "SETUP":
        ok = any(a in can for a in ("messaging.setup", "capture.setup", "workflow.manage", "brand.manage"))
    else:
        ok = action is None or action in can
    return ok and all(getattr(features, f) for f in needs)


@pytest.mark.parametrize("role", ["owner", "admin", "staff", "client"])
@pytest.mark.parametrize("features", MIXES)
def test_every_more_item_is_allowed_for_that_role(role, features):
    can = ROLE_ACTIONS[role]
    c = {"id": 7}
    seen = []
    for client in (c, None):
        seen += [(i.endpoint, i.anchor) for i in ui_nav.top_bar(can, features, client)]
    seen += [(e, "") for _w, e in ui_nav.row_shortcuts(can, features)]
    for paywall in (False, True):
        for client in (c, None):
            groups = ui_nav.more_groups(can, features, client, paywall)
            for g in groups:
                assert 1 <= len(g.items) <= 5
                seen += [(i.endpoint, i.anchor) for i in g.items]
            if paywall and client is None:
                assert ("billing_home", "") in [(i.endpoint, i.anchor) for g in groups for i in g.items]
    assert seen
    for endpoint, anchor in seen:
        assert allowed(RULES[(endpoint, anchor)], can, features), (role, endpoint, anchor)


REGISTERED = {"agency_client_archive", "agency_contact_archive", "agency_ai_agents"}


def test_notice_action_whitelist():
    ok = {"endpoint": "agency_client_archive", "values": {"client_id": 3}, "fields": {"archived": "0"}, "word": "Undo"}
    assert ui_nav.notice_action(ok, REGISTERED) == ok
    assert ui_nav.notice_action({"endpoint": "agency_ai_agents", "values": {"client_id": 3},
                                 "fields": {"op": "on", "workflow": 9}, "word": "Turn back on"}, REGISTERED) is not None
    assert ui_nav.notice_action({"endpoint": "agency_contact_archive", "values": {"client_id": 3, "contact_id": 4},
                                 "fields": {"archived": "1"}, "word": "Undo"}, REGISTERED) is not None
    for bad in (None, "x", {**ok, "endpoint": "agency_client_delete"}, {**ok, "values": {"client_id": "3"}},
                {**ok, "values": {"client_id": True}}, {**ok, "values": {"client_id": 3, "agency_id": 1}},
                {**ok, "fields": {"confirm_name": "x"}}, {**ok, "fields": {"archived": "2"}}, {**ok, "word": "Delete"},
                {**ok, "fields": {}}, {**ok, "values": {"client_id": 0}}, {**ok, "values": {"client_id": -3}},
                {**ok, "endpoint": "agency_ai_agents", "fields": {"op": "on", "workflow": 0}},
                {**ok, "endpoint": "agency_ai_agents", "fields": {"op": "make"}},
                {**ok, "endpoint": "agency_ai_agents", "fields": {"op": "on", "workflow": "9"}},
                {**ok, "endpoint": "agency_ai_agents", "fields": {"op": "on", "workflow": True}},
                {k: v for k, v in ok.items() if k != "word"}, [ok],
                {**ok, "endpoint": "agency_message_stop", "values": {"client_id": 3, "conversation_id": 4, "message_id": 5},
                 "fields": {}, "word": "Stop it"}):   # agency_message_stop is not in REGISTERED in phase 2
        assert ui_nav.notice_action(bad, REGISTERED) is None
    later = REGISTERED | {"agency_message_stop"}
    stop = {"endpoint": "agency_message_stop", "values": {"client_id": 3, "conversation_id": 4, "message_id": 5},
            "fields": {}, "word": "Stop it"}
    assert ui_nav.notice_action(stop, later) == stop


def test_nav_items_do_not_share_values():
    c = {"id": 7}
    bar = ui_nav.top_bar(ROLE_ACTIONS["owner"], ON, c)
    bar[0].values["client_id"] = 99
    assert bar[1].values == {"client_id": 7} and bar[3].values == {"client_id": 7}
    items = [i for g in ui_nav.more_groups(ROLE_ACTIONS["owner"], ON, c, False) for i in g.items if i.values]
    items[0].values["client_id"] = 99
    assert all(i.values == {"client_id": 7} for i in items[1:])

"""Which items a member sees (spec section 7). Pure: decides from the member's actions and the features, no Flask."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from gambit.crm.today import SETUP_ACTIONS, Features


@dataclass(frozen=True)
class Tile:
    key: str
    word: str
    icon: str
    endpoint: str


# key, word, icon, endpoint, the action needed (None: any member), the feature needed (None: always)
_TILES = (
    ("answer", "Inbox", "i-chat", "agency_inbox", "message.read", "messaging"),   # 2026-12-09: the place
    ("calendar", "Calendar", "i-calendar", "agency_appointments", None, "capture"),
    ("customers", "Customers", "i-clients", "agency_contacts", None, None),
    ("money", "Money", "i-money", "agency_billing", "billing.manage", "money"),
)


def features_from(config: Mapping[str, Any], *, ai_replies: bool, ai_agents: bool) -> Features:
    return Features(messaging=config.get("MESSAGING_RUNTIME") is not None, capture=config.get("CAPTURE") is not None,
                    money=config.get("MONEY") is not None, ai_replies=bool(ai_replies), ai_agents=bool(ai_agents))


def tiles_shown(can: Collection[str], features: Features) -> list[Tile]:
    return [Tile(key, word, icon, endpoint) for key, word, icon, endpoint, action, feature in _TILES
            if (action is None or action in can) and (feature is None or getattr(features, feature))]


def can_set_up(can: Collection[str]) -> bool:
    return any(action in can for action in SETUP_ACTIONS)


@dataclass(frozen=True)
class NavItem:
    key: str
    word: str
    icon: str
    endpoint: str
    values: Mapping[str, int]
    anchor: str = ""


@dataclass(frozen=True)
class Group:
    word: str
    items: tuple[NavItem, ...]


def top_bar(can: Collection[str], features: Features, client: Mapping | None) -> list[NavItem]:
    def values() -> dict[str, int]:
        return {"client_id": client["id"]} if client else {}
    items = [NavItem("home", "Home", "i-home", "agency_client" if client else "agency", values())]
    if client and can_set_up(can):
        items.append(NavItem("setup", "Set up", "i-tasks", "agency_setup", values()))
    items.append(NavItem("leads", "Leads", "i-find", "work_outreach", {}))   # 2026-11-26 (one product): find, then win
    if not client and features.ai_agents and features.messaging and "message.read" in can:   # 2026-11-26: Agents
        items.append(NavItem("agents", "Agents", "i-spark", "agency_agents_hub", {}))
    items.append(NavItem("more", "More", "i-more", "agency_client_more" if client else "agency_more", values()))
    return items


# word, endpoint, the actions (any one of them is enough), the features needed
_SHORTCUTS = (
    ("Set up", "agency_setup", SETUP_ACTIONS, ()),
    ("Money", "agency_billing", ("billing.manage",), ("money",)),
)


def row_shortcuts(can: Collection[str], features: Features) -> list[tuple[str, str]]:
    return [(word, endpoint) for word, endpoint, actions, needs in _SHORTCUTS
            if any(a in can for a in actions) and all(getattr(features, f) for f in needs)]


# group word, then items: word, endpoint, anchor, whether it carries client_id, the action needed (None: any member),
# the features needed. Spec 4.5 order.
_CLIENT_MORE = (
    ("Customers", (
        ("Bring in a list", "agency_import", "", True, "contact.import", ()),
        ("Tags and fields", "agency_settings", "", True, "field.update", ()),
        ("Deals", "agency_pipeline", "", True, "pipeline.update", ()),
        ("Forms", "agency_forms", "", True, "capture.setup", ("capture",)),
        ("Email a list", "agency_email_list", "", True, "workflow.manage", ()))),
    ("Messages", (
        ("Calls", "agency_calls", "", True, "message.read", ("messaging",)),
        ("Automations", "agency_automations", "", True, "workflow.manage", ()),
        ("AI agents", "agency_ai_agents", "", True, "workflow.manage", ("messaging",)),
        ("Usage", "agency_client_usage", "", True, "messaging.setup", ("messaging",)))),
    ("This client", (
        ("Details and phone app", "agency_client_about", "", True, None, ()),
        ("Results", "agency_report", "", True, None, ()),
        ("Account template", "agency_client_account_template", "", True, "workflow.manage", ()),
        ("Archive or delete", "agency_client_about", "#archive", True, "client.archive", ()))),
    ("Set up pages", (
        ("Phone and email", "agency_messaging", "", True, "messaging.setup", ("messaging",)),
        ("Booking", "agency_booking", "", True, "capture.setup", ("capture",)),
        ("Website chat", "agency_chat", "", True, "capture.setup", ("capture", "messaging")),
        ("Sol answers", "agency_sol_replies", "", True, "messaging.setup", ("messaging",)))),
    ("Agency", (
        ("Agency and workspace", "agency_more", "", False, None, ()),)),
)

_AGENCY_MORE = (
    ("Clients", (
        ("All clients", "agency", "", False, None, ()),
        ("Add a client", "agency_client_new", "", False, "client.create", ()),
        ("Client templates", "agency_templates", "", False, "template.apply", ()),
        ("Account templates", "agency_account_templates", "", False, "workflow.manage", ()),
        ("Brand", "agency_brand", "", False, "brand.manage", ()))),
    ("Money", (
        ("Money", "agency_money", "", False, "billing.manage", ("money",)),
        ("Plans you sell", "agency_plans", "", False, "billing.manage", ("money",)),
        ("Rebilling", "agency_rebilling", "", False, "billing.manage", ("money",)),
        ("Usage", "agency_usage", "", False, "messaging.setup", ("messaging",)),
        ("Client reports", "agency_results", "", False, "messaging.setup", ()))),   # Stage 7 (phones)
    ("Team", (
        ("Inbox for every business", "agency_answer", "", False, "message.read", ("messaging",)),   # Stage 5 (phones)
        ("Approvals", "agency_approvals", "", False, "approval.decide", ()),
        ("Agents for other apps", "agency_agents", "", False, "agent.manage", ()),
        ("Activity", "agency_activity", "", False, "activity.read", ()),
        ("Health", "agency_health", "", False, "messaging.setup", ("messaging",)))),
    ("Workspace", (
        ("Overview", "workspace", "", False, None, ()),
        ("Explore", "dashboard", "", False, None, ()),
        ("Reports", "financials", "", False, None, ()),
        ("Assistant", "work_chat", "", False, None, ()),
        ("Plans", "work_plans", "", False, None, ()))),
    ("You", (
        ("Calendar", "work_calendar", "", False, None, ()),
        # 2026-12-19: Résumé in place of Outreach, which only repeated the Leads tab (More keeps at most 5 groups)
        ("Résumé", "work_outreach_resume", "", False, None, ()),
        ("Help", "help_page", "", False, None, ()),
        ("Account", "account", "", False, None, ()),
        ("Billing", "billing_home", "", False, "PAYWALL", ()))),
)


def more_groups(can: Collection[str], features: Features, client: Mapping | None, paywall_on: bool) -> list[Group]:
    groups = []
    for word, rows in (_CLIENT_MORE if client else _AGENCY_MORE):
        items = tuple(
            NavItem(w.lower().replace(" ", "_"), w, "", endpoint, {"client_id": client["id"]} if scoped else {}, anchor)
            for w, endpoint, anchor, scoped, action, needs in rows
            if (paywall_on if action == "PAYWALL" else action is None or action in can)
            and all(getattr(features, f) for f in needs))
        if items:
            groups.append(Group(word, items))
    return groups


# endpoint -> the value names it may carry (all required), and the field rules; a later phase registers more endpoints
NOTICE_ENDPOINTS = {
    "agency_client_archive": ("client_id",),
    "agency_contact_archive": ("client_id", "contact_id"),
    "agency_ai_agents": ("client_id",),
    "agency_message_stop": ("client_id", "conversation_id", "message_id"),
}
_NOTICE_WORDS = ("Undo", "Turn back on", "Stop it")


def _is_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _fields_ok(endpoint: str, fields: Mapping) -> bool:
    if endpoint == "agency_ai_agents":
        return set(fields) == {"op", "workflow"} and fields["op"] == "on" and _is_id(fields["workflow"])
    if endpoint == "agency_message_stop":
        return not fields
    return set(fields) == {"archived"} and fields["archived"] in ("0", "1")


def notice_action(value: Any, registered: Collection[str]) -> dict | None:
    """The checked notice action, or None when anything is off (an unregistered endpoint would break url_for)."""
    if not isinstance(value, Mapping) or set(value) != {"endpoint", "values", "fields", "word"}:
        return None
    endpoint, values, fields, word = value["endpoint"], value["values"], value["fields"], value["word"]
    if not isinstance(endpoint, str) or endpoint not in NOTICE_ENDPOINTS or endpoint not in registered:
        return None
    if not isinstance(values, Mapping) or not isinstance(fields, Mapping) or word not in _NOTICE_WORDS:
        return None
    if set(values) != set(NOTICE_ENDPOINTS[endpoint]) or not all(_is_id(v) for v in values.values()):
        return None
    if not _fields_ok(endpoint, fields):
        return None
    return {"endpoint": endpoint, "values": dict(values), "fields": dict(fields), "word": word}


# One sidebar everywhere (owner, 2026-11-26): the same places, in the same order, on every signed in page of an agency
# member, in the agency frame and the workspace frame alike. key, word, icon, endpoint, values, anchor.
def sidebar(can: Collection[str], features: Features, client: Mapping | None) -> list[Group]:
    groups: list[Group] = []
    if client:
        cid = {"client_id": client["id"]}
        mine = [NavItem("client_home", "Home", "i-home", "agency_client", cid)]
        if can_set_up(can):
            mine.append(NavItem("setup", "Set up", "i-tasks", "agency_setup", cid))
        mine.append(NavItem("client_more", "More for this client", "i-more", "agency_client_more", cid))
        groups.append(Group(str(client["name"]), tuple(mine)))
    first = [NavItem("today", "Today", "i-home", "agency", {}), NavItem("leads", "Leads", "i-find", "work_outreach", {}),
             NavItem("profile", "Business profile", "i-store", "work_outreach_profile", {}),   # 2026-12-19: beside Leads
             NavItem("resume", "Résumé", "i-file", "work_outreach_resume", {}),   # 2026-12-19: the existing résumé page
             NavItem("clients", "Clients", "i-clients", "agency", {}, "#today-clients")]
    if features.messaging and "message.read" in can:   # Stage 5: Answer across every business
        first.append(NavItem("answer", "Inbox", "i-chat", "agency_answer", {}))   # 2026-12-09: the place is the Inbox; "Answer" stays the reply button
    if features.ai_agents and features.messaging and "message.read" in can:
        first.append(NavItem("agents", "Agents", "i-spark", "agency_agents_hub", {}))
    if "billing.manage" in can and features.money:
        first.append(NavItem("money", "Money", "i-money", "agency_money", {}))
    if "messaging.setup" in can:   # Stage 7: owners and admins send last month's reports
        first.append(NavItem("client_reports", "Client reports", "i-overview", "agency_results", {}))
    groups.append(Group("Your agency", tuple(first)))   # one shell (2026-11-27): every group has a label
    groups.append(Group("Your numbers", (NavItem("results", "Your results", "i-overview", "workspace", {}),
                                         NavItem("reports", "Reports", "i-data", "financials", {}),
                                         NavItem("explore", "Explore", "i-explore", "dashboard", {}))))
    groups.append(Group("Plan and act", (NavItem("assistant", "Assistant", "i-chat", "work_chat", {}),
                                         NavItem("plans", "Plans", "i-compass", "work_plans", {}),
                                         NavItem("tasks", "Tasks", "i-tasks", "work_plans", {"tab": "tasks"}),
                                         NavItem("calendar", "Calendar", "i-calendar", "work_calendar", {}))))
    groups.append(Group("Help and account", (NavItem("more", "Everything else", "i-more", "agency_more", {}),
                             NavItem("help", "Help", "i-question", "help_page", {}),
                             NavItem("account", "Account", "i-user", "account", {}))))
    return groups


# Prefixes, most specific first: the first one an endpoint starts with names its place (review: one ordered list)
_SIDE_HERE = (("work_outreach_profile", "profile"), ("work_outreach_resume", "resume"), ("work_outreach", "leads"), ("work_calendar", "calendar"), ("work_event", "calendar"),
              ("work_connect", "calendar"), ("work_disconnect", "calendar"), ("work_task", "tasks"),
              ("work_plan", "plans"), ("work_build", "plans"), ("work_compare", "plans"), ("work_idea", "plans"),
              ("work_", "assistant"), ("agency_answer", "answer"), ("agency_results", "client_reports"), ("agency_agents_hub", "agents"), ("agency_agent_page", "agents"), ("agency_outreach", "agents"),
              ("agency_money", "money"), ("agency_plans", "money"), ("agency_rebilling", "money"),
              ("agency_billing", "money"), ("workspace", "results"), ("financial", "reports"), ("dashboard", "explore"),
              ("areas", "explore"), ("agency_client_more", "client_more"), ("agency_more", "more"),
              ("agency_setup", "setup"), ("help_page", "help"), ("account", "account"))


def side_current(endpoint: str, args: Mapping[str, str], client: Mapping | None) -> str:
    """The sidebar key for this page ('' when none is current)."""
    if endpoint == "work_plans" and args.get("tab") == "tasks":
        return "tasks"
    if endpoint == "agency":
        return "today"
    if endpoint == "agency_client" and client:
        return "client_home"
    return next((key for start, key in _SIDE_HERE if endpoint.startswith(start)), "")

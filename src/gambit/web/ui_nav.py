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
                    money=config.get("MONEY") is not None, ai_replies=bool(ai_replies), ai_agents=bool(ai_agents),
                    discover=bool((config.get("DISCOVER_READY") or (lambda: False))()))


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
    if features.discover and len(items) < 4:   # 2026-12-23: at most five, More included
        items.insert(1, NavItem("discover", "Discover", "i-compass", "work_discover", {}))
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
        ("Business profile", "work_outreach_profile", "", False, None, ()),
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


def sidebar(can: Collection[str], features: Features, client: Mapping | None, *,
            setup_left: bool = False) -> list[Group]:
    """Daily places. Customers belong to one client, so start at the client list outside a client."""
    cid = {"client_id": client["id"]} if client else {}
    items = [NavItem("client_home", "Home", "i-home", "agency_client", cid) if client else
             NavItem("today", "Home", "i-home", "agency", {}),
             NavItem("leads", "Leads", "i-find", "work_outreach", {})]
    if features.discover:   # 2026-12-23: opportunities to apply for, above the businesses you approach
        items.insert(1, NavItem("discover", "Discover", "i-compass", "work_discover", {}))
    inbox = features.messaging and "message.read" in can
    if inbox:
        items.append(NavItem("answer", "Inbox", "i-chat", "agency_inbox" if client else "agency_answer", cid))
    if client and features.capture:
        items.append(NavItem("calendar", "Calendar", "i-calendar", "agency_appointments", cid))
    else:
        items.append(NavItem("calendar", "Calendar", "i-calendar", "work_calendar", {}))
    if client:
        items.append(NavItem("customers", "Customers", "i-clients", "agency_contacts", cid))
    else:
        items.append(NavItem("customers", "Customers", "i-clients", "agency", {"customers": 1}, "#today-clients"))
    if inbox and features.ai_agents:
        items.append(NavItem("agents", "Agents", "i-spark", "agency_agents_hub", {}))
    if client and setup_left and can_set_up(can):
        items.append(NavItem("setup", "Set up", "i-tasks", "agency_setup", cid))
    return [Group(str(client["name"]) if client else "Your agency", tuple(items))]


# Prefixes, most specific first: the first one an endpoint starts with names its place (review: one ordered list)
# 2026-12-22 (product experience): Business profile and Résumé are tabs of Leads, as their breadcrumb says, so Leads stays
# the highlighted place there; before, pressing a Leads tab moved the highlight to More > You.
_SIDE_HERE = (("work_discover", "discover"), ("work_outreach", "leads"), ("work_calendar", "calendar"), ("work_event", "calendar"),
              ("work_connect", "calendar"), ("work_disconnect", "calendar"), ("work_task", "tasks"),
              ("work_plan", "plans"), ("work_build", "plans"), ("work_compare", "plans"), ("work_idea", "plans"),
              ("work_", "assistant"), ("agency_inbox", "answer"), ("agency_conversation", "answer"),
              ("agency_appointment", "calendar"), ("agency_contact", "customers"),
              ("agency_answer", "answer"), ("agency_results", "client_reports"), ("agency_agents_hub", "agents"), ("agency_agent_page", "agents"), ("agency_outreach", "agents"),
              ("agency_money", "money"), ("agency_plans", "money"), ("agency_rebilling", "money"),
              ("agency_billing", "money"), ("workspace", "results"), ("financial", "reports"), ("dashboard", "explore"),
              ("areas", "explore"), ("agency_client_more", "client_more"), ("agency_more", "more"),
              ("agency_setup", "setup"), ("help_page", "help"), ("account", "account"))


def side_current(endpoint: str, args: Mapping[str, str], client: Mapping | None) -> str:
    """The sidebar key for this page ('' when none is current)."""
    if endpoint == "work_plans" and args.get("tab") == "tasks":
        return "tasks"
    if endpoint == "agency":
        return "customers" if args.get("customers") == "1" else "today"
    if endpoint == "agency_client" and client:
        return "client_home"
    return next((key for start, key in _SIDE_HERE if endpoint.startswith(start)), "")


# Breadcrumbs (2026-12-20): each page's parent by endpoint, so a renamed menu label never breaks a trail. A parent
# shows only when the member's resolved menu links to it (role and plan checks already applied); otherwise the trail
# skips to the next parent up. An endpoint not listed has Home as its parent.
TRAIL_ROOTS = frozenset({"agency", "workspace", "client_app_home", "client_app", "agency_answer"})
_CLIENT_MORE_PAGES = ("agency_import", "agency_settings", "agency_pipeline", "agency_forms", "agency_email_list",
                      "agency_calls", "agency_automations", "agency_ai_agents", "agency_client_usage",
                      "agency_client_about", "agency_report", "agency_client_account_template", "agency_messaging",
                      "agency_booking", "agency_chat", "agency_sol_replies", "agency_billing")
_AGENCY_MORE_PAGES = ("agency_client_new", "agency_templates", "agency_account_templates", "agency_brand",
                      "agency_money", "agency_plans", "agency_rebilling", "agency_usage", "agency_results",
                      "agency_approvals", "agency_agents", "agency_activity", "agency_health", "agency_tiers")
TRAIL_PARENT: dict[str, str] = {
    **{e: "agency_client_more" for e in _CLIENT_MORE_PAGES},
    **{e: "agency_more" for e in _AGENCY_MORE_PAGES},
    "agency_client": "agency", "agency_client_more": "agency_client", "agency_setup": "agency_client",
    "agency_contacts": "agency_client", "agency_inbox": "agency_client", "agency_appointments": "agency_client",
    "agency_contact": "agency_contacts", "agency_conversation": "agency_inbox",
    "agency_appointment": "agency_appointments", "agency_book": "agency_appointments",
    "agency_invoice": "agency_billing", "agency_automation": "agency_automations",
    "agency_agent_edit": "agency_agents", "agency_template_edit": "agency_templates",
    "agency_unmatched_email": "agency_health",
    "agency_agent_page": "agency_agents_hub", "agency_agent_new": "agency_agents_hub",
    "agency_outreach": "agency_agent_page",   # the agent's own page comes from the outreach page (trail_extra)
    "work_discover_you": "work_discover",
    "work_event": "work_calendar", "work_connections": "work_calendar",
    "work_plan": "work_plans", "work_build": "work_plans", "work_build_kits": "work_plans",
    "work_compare": "work_plans", "work_idea": "work_ideas", "work_ideas": "work_plans",
    "help_search": "help_page", "billing_return": "billing_home",
    # a file being checked was added from Home and is listed there until it is saved: its way back is Home
    "financial_check": "", "financial_batch": "",
    "work_conversation": "work_chat",
    "work_outreach_profile": "work_outreach", "work_outreach_resume": "work_outreach_profile",
    # 2026-12-22: inside Leads, by the tab each page belongs to (ui_trail adds the tabs the menu does not list)
    "work_outreach_lead": "work_outreach_leads", "work_outreach_profile_find": "work_outreach",
    "work_outreach_profile_find_preview": "work_outreach", "work_outreach_profile_find_prospects": "work_outreach",
    "work_outreach_profile_results": "work_outreach_run",
    **{e: "work_outreach_proposal_match" for e in (
        "work_outreach_proposal_request", "work_outreach_proposal_request_save", "work_outreach_proposal_discovery",
        "work_outreach_proposal_preview")},
    "client_app_conversation": "client_app_inbox",
}
# The phone app's own tabs are always on screen at the bottom, so they get no trail; their detail pages do.
_APP_TABS = frozenset({"client_app_inbox", "client_app_jobs"})
# Most specific first, checked after the exact table.
_TRAIL_PREFIX = (("work_outreach_profile_", "work_outreach_profile"), ("work_outreach_", "work_outreach"),
                 ("areas_", "dashboard"), ("areas", "dashboard"), ("financial_", "financials"),
                 ("sales_", "financials"))


def trail_parent(endpoint: str) -> str:
    """The parent endpoint of a page ('' when its parent is Home)."""
    if endpoint in TRAIL_PARENT:
        return TRAIL_PARENT[endpoint]
    return next((parent for start, parent in _TRAIL_PREFIX if endpoint.startswith(start)), "")


def trail(endpoint: str, path: str, links: Mapping[str, tuple[str, str]], home: str | None) -> list[tuple[str, str]]:
    """Breadcrumb parents, Home first, as (word, href). ``links`` maps an endpoint to the (word, href) the member's
    menu shows for it; a parent missing from it (no access, locked plan, feature off) is skipped, never guessed. Root
    pages get no trail."""
    if not endpoint or endpoint in TRAIL_ROOTS or endpoint in _APP_TABS or not home:
        return []
    found: list[tuple[str, str]] = []
    seen = {endpoint}
    parent = trail_parent(endpoint)
    while parent and parent not in TRAIL_ROOTS and parent not in seen:
        seen.add(parent)
        hit = links.get(parent)
        if hit and hit[0] and hit[1] and hit[1].split("#")[0] != path:
            found.append((hit[0], hit[1]))
        parent = trail_parent(parent)
    return [("Home", home), *reversed(found)]


def more_parent(endpoint: str, here: str) -> str:
    """Highlight the directory entry for a detail page, including workspace subpages."""
    parents = {"reports": "financials", "explore": "dashboard", "assistant": "work_chat",
               "plans": "work_plans", "account": "account"}
    return {"agency_agent_edit": "agency_agents", "agency_template_edit": "agency_templates",
            "agency_automation": "agency_automations",
            "billing_return": "billing_home"}.get(endpoint, parents.get(here, ""))

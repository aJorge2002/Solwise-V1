"""Find anything (Stage 3, 2026-11-27; plan docs/superpowers/plans/2026-11-27-find-anything.md).

One search over the member's visible clients, customers (name, email, phone), conversations and invoices, their own leads and
saved opportunities (read by the caller from Leads and Discover) and the pages they may open. At most ``LIMIT`` results, each ``{"group", "label", "sub",
"url"}``. Runs inside ``CrmService._read``, so the principal decides what is visible: another agency, a hidden client and
archived customers never appear. A fixed number of statements however many clients there are. Under 2 characters only
pages come back. Read only; nothing here leaves crm.db."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

LIMIT = 20
PER_GROUP = 8
# (label, url, permission or None, extra words that find it)
PAGES: tuple[tuple[str, str, str | None, str], ...] = (
    ("Today", "/agency", None, "home start needs"),
    ("Leads", "/work/outreach", None, "find leads search prospects"),
    ("Discover", "/work/discover", None, "research science grants fellowships internships jobs funding opportunities"),
    ("Add a client", "/agency/clients/new", "client.create", "new client business"),
    ("Money", "/agency/money", "billing.manage", "billing invoices payments paid"),
    ("Agents", "/agency/agents-hub", None, "ai agent automations"),
    ("Find a customer", "/agency/find", None, "customers contacts people"),
    ("Calendar", "/work/calendar", None, "bookings appointments"),
    ("Account", "/account", None, "settings sign out password"),
)


# review I3: a phone kept as typed ("(559) 555-0101") is compared by its digits
_BARE = ("replace(replace(replace(replace(replace(replace(k.phone, '-', ''), ' ', ''), '(', ''), ')', ''), '+', ''), "
         "'.', '')")


def _like(words: str) -> str:
    return "%" + words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _person(row: Any) -> str:
    return (f"{row['first_name']} {row['last_name']}".strip() or row["company"] or row["email"] or row["phone"]
            or "A customer")


def pages(allowed: frozenset[str], words: str, offered: frozenset[str] | None = None) -> list[dict[str, Any]]:
    """``offered``: the page labels switched on here (review I1: Money, Agents and Leads can be off); None is all."""
    folded = " ".join(words.lower().split())
    out = []
    for label, url, need, extra in PAGES:
        if (need is not None and need not in allowed) or (offered is not None and label not in offered):
            continue
        if folded and folded not in f"{label} {extra}".lower():
            continue
        out.append({"group": "Pages", "label": label, "sub": "Page", "url": url})
    return out


def search(svc: Any, actor: Any, agency_id: int, words: str, *,
           leads: Callable[[str, int], list[dict[str, Any]]] | None = None,
           saved: Callable[[str, int], list[dict[str, Any]]] | None = None,
           offered: frozenset[str] | None = None) -> list[dict[str, Any]]:
    text = " ".join(str(words or "").split())[:200]

    def go(conn: Any, p: Any) -> tuple[list[dict[str, Any]], frozenset[str]]:
        if len(text) < 2:
            return pages(p.allowed, text, offered)[:LIMIT], p.allowed
        ids = [r[0] for r in conn.execute("SELECT id FROM client_accounts WHERE agency_id = ? AND archived_at = ''",
                                          (agency_id,))]
        if p.clients is not None:
            ids = [i for i in ids if i in p.clients]
        out: list[dict[str, Any]] = []
        if ids:
            marks = ",".join("?" * len(ids))
            like = _like(text)
            digits = re.sub(r"\D", "", text)
            phone = f"%{digits}%" if len(digits) >= 4 else "#"   # a short number would match every phone; no bare phone has #
            for r in conn.execute(f"SELECT id, name, phase FROM client_accounts WHERE id IN ({marks}) AND name LIKE ? "
                                  f"ESCAPE '\\' ORDER BY lower(name) LIMIT ?", (*ids, like, PER_GROUP)):
                out.append({"group": "Clients", "label": r["name"], "sub": "Client", "url": f"/agency/c/{r['id']}"})
            who = ("(k.first_name || ' ' || k.last_name LIKE ? ESCAPE '\\' OR k.company LIKE ? ESCAPE '\\' OR "
                   f"k.email LIKE ? ESCAPE '\\' OR {_BARE} LIKE ?)")
            values = (like, like, like, phone)
            for r in conn.execute(f"SELECT k.*, c.name AS client_name FROM contacts k JOIN client_accounts c ON "
                                  f"c.id = k.client_id WHERE k.client_id IN ({marks}) AND k.archived_at = '' AND {who} "
                                  f"ORDER BY lower(k.first_name), k.id LIMIT ?", (*ids, *values, PER_GROUP)):
                out.append({"group": "Customers", "label": _person(r), "sub": r["client_name"],
                            "url": f"/agency/c/{r['client_id']}/contacts/{r['id']}"})
            for r in conn.execute(f"SELECT v.id, v.client_id, k.first_name, k.last_name, k.company, k.email, k.phone, "
                                  f"c.name AS client_name FROM conversations v JOIN contacts k ON k.id = v.contact_id "
                                  f"JOIN client_accounts c ON c.id = v.client_id WHERE v.client_id IN ({marks}) AND "
                                  f"k.archived_at = '' AND {who} ORDER BY v.last_message_at DESC, v.id DESC LIMIT ?",
                                  (*ids, *values, PER_GROUP)):
                out.append({"group": "Conversations", "label": f"Conversation with {_person(r)}", "sub": r["client_name"],
                            "url": f"/agency/c/{r['client_id']}/inbox/{r['id']}"})
            if "billing.manage" in p.allowed and (offered is None or "Money" in offered):
                for r in conn.execute(f"SELECT i.id, i.client_id, i.number, i.title, i.status, c.name AS client_name FROM "
                                      f"invoices i JOIN client_accounts c ON c.id = i.client_id WHERE i.client_id IN "
                                      f"({marks}) AND (i.title LIKE ? ESCAPE '\\' OR CAST(i.number AS TEXT) LIKE ?) "
                                      f"ORDER BY i.number DESC LIMIT ?", (*ids, like, like, PER_GROUP)):
                    out.append({"group": "Invoices", "label": f"Invoice {r['number']}" + (f", {r['title']}" if r["title"] else ""),
                                "sub": f"{r['client_name']}, " + {"draft": "not sent yet", "sent": "sent, not paid",
                                                                   "paid": "paid", "void": "void"}.get(r["status"], ""),
                                "url": f"/agency/c/{r['client_id']}/billing/invoices/{r['id']}"})
        return out, p.allowed
    found, allowed = svc._read(actor, agency_id, go)
    if len(text) >= 2:
        if leads is not None:
            found += [{"group": "Leads", **lead} for lead in leads(text, PER_GROUP)][:PER_GROUP]
        if saved is not None:
            found += [{"group": "Saved on Discover", **one} for one in saved(text, PER_GROUP)][:PER_GROUP]
        found += pages(allowed, text, offered)   # review M1: one read, not two
    return found[:LIMIT]

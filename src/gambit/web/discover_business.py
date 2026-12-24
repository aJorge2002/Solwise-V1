"""Business on Discover (2026-12-23): one list of everything a business could pursue, in the shape the Research side uses.

Three kinds, never blurred: *leads* (businesses your searches found; they have not asked for anything), *requests* (a buyer
published what it wants) and *research funding for small companies* (from the opportunity catalogue). ``demand`` says how sure the
interest is, strongest first: they asked, a need was seen, they invite vendors, they name your service, only the right type.

Pure: it works from records the routes read. What a lead needs next is the one rule in ``outreach/worklist.py``, unchanged, and every
action (email, call, send) stays on the lead's own page with its checks."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import urlsplit

from gambit.opportunities.catalog import Catalog, status_on
from gambit.opportunities.search import PAGE, Option
from gambit.outreach import cards, pipeline
from gambit.web import discover_view as view

KINDS = {"lead": "Buyer lead", "request": "Published request", "funding": "Small business research funding"}
DEMAND = {"asked": "They published a request", "need": "A need was seen", "invites": "They invite vendors", "names": "They name your service", "type": "The kind of buyer you asked for"}
REACH = {"email": "Published email", "phone": "Phone number", "none": "No contact found"}
SORTS = {"next": "What needs you", "newest": "Newest", "deadline": "Closing soonest"}
FACETS = (("kind", "Type", KINDS, True), ("demand", "Interest", DEMAND, True), ("service", "Your service", None, True), ("stage", "Stage", pipeline.LABEL, False),
          ("reach", "How to reach them", REACH, False), ("city", "City", None, False))
_FROM_REASON = {"need": "need", "signal": "need", "vendor_page": "invites", "match": "names", "type": "type"}
_STRENGTH = {k: i for i, k in enumerate((*DEMAND, ""))}
_SMALL = re.compile(r"\b(SBIR|STTR|small business (innovation|technology|transition|translator))\b|\bR4[1-4]\b|\bSB1\b", re.I)
_FACT_WORDS = {"remote": "Remote", "solo": "Individuals may apply", "project": "The work", "free": "Free to respond", "geography": "Where"}
_MISSING_WORDS = {"remote": "whether it is remote", "solo": "whether an individual may apply", "project": "the scope of work", "free": "whether it is free to respond", "deadline": "a full closing time",
                  "email": "an email for proposals", "buyer": "the buyer", "budget": "a budget"}
MAX_ROWS = 200


@dataclass(frozen=True)
class Look:
    q: str = ""
    filters: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    sort: str = "next"
    pick: str = ""
    n: int = PAGE


@dataclass
class Found:
    total: int
    rows: list[dict[str, Any]]
    facets: dict[str, list[Option]]


def _link(url: Any) -> str:
    """An http(s) address, or nothing."""
    parts = urlsplit(str(url or ""))
    return str(url) if parts.scheme in ("http", "https") and parts.hostname else ""


def small_business_funding(cat: Catalog, today: str) -> list[dict[str, Any]]:
    """Open or announced federal research funding made for small companies, by the notice's own title and applicant list."""
    out = []
    for o in cat.all_from("grants_gov"):
        if _SMALL.search(o["title"]) and any(t["facet"] == "applicant" and t["value"] == "small_business" for t in o["tags"]) and (status := status_on(o, today)) != "closed":
            out.append({**o, "status": status})
    return out


def _lead(r: Mapping[str, Any]) -> dict[str, Any]:
    p, why = r["p"], cards.reason(r["p"])
    phones = [x.get("value") for x in (p.get("details") or {}).get("phones") or [] if x.get("value")]
    closed = r["stage"] in pipeline.CLOSED
    return {"id": f"L{p['id']}", "kind": "lead", "title": p["organization"], "org": "", "where": p.get("site_city") or "", "service": (p.get("inputs") or {}).get("service") or "", "city": p.get("site_city") or "",
            "demand": _FROM_REASON.get(why.get("kind", ""), ""), "stage": r["stage"], "reach": [*(["email"] if p.get("contact_email") else []), *(["phone"] if phones else [])] or ["none"], "why": why,
            "email": p.get("contact_email") or "", "person": p.get("contact_name") or "", "phones": phones, "step": r["step"], "closes": "", "soon": False, "deadline": "", "pay": "",
            "status": "closed" if closed else "open", "added": str(p.get("created_at") or "")[:10], "rank": r["step"]["rank"], "url": _link(p.get("website")), "lead_id": p["id"], "record": None}


def _request(c: Any, today: str) -> dict[str, Any]:
    f = c.fields
    closing = {"deadline": str(f.get("deadline_date") or "")}
    words, soon = view.closes(closing, today)
    return {"id": f"R{re.sub(r'[^A-Za-z0-9]', '', str(c.key))[:36]}", "kind": "request", "title": str(f.get("scope") or f"Request from {c.buyer}")[:200], "org": c.buyer, "where": "", "service": "", "city": "",
            "demand": "asked", "stage": "", "reach": ["email"] if f.get("email") else ["none"], "why": {}, "email": str(f.get("email") or ""), "person": "", "phones": [], "step": None, "closes": words, "soon": soon,
            "deadline": closing["deadline"], "pay": str(f.get("budget") or ""), "status": "closed" if closing["deadline"] and closing["deadline"] < today else "open", "added": "", "rank": 7,
            "url": _link(f.get("source_url")), "lead_id": None, "record": c}


def _funding(o: Mapping[str, Any], today: str) -> dict[str, Any]:
    words, soon = view.closes(o, today)
    return {"id": f"F{o['id']}", "kind": "funding", "title": o["title"], "org": o["org"], "where": "", "service": "", "city": "", "demand": "", "stage": "", "reach": [], "why": {}, "email": "", "person": "",
            "phones": [], "step": None, "closes": words, "soon": soon, "deadline": o["deadline"], "pay": view.pay(o), "status": o["status"], "added": o["posted"], "rank": 7, "url": _link(o["url"]), "lead_id": None, "record": o}


def items(leads: Iterable[Mapping[str, Any]], requests: Iterable[Any], funding: Iterable[Mapping[str, Any]], today: str) -> list[dict[str, Any]]:
    out = [*map(_lead, leads), *(_request(c, today) for c in requests), *(_funding(o, today) for o in funding)]
    for i in out:
        words = [i["title"], i["org"], i["service"], i["city"], i["why"].get("text", ""), i["why"].get("fit", ""), i["why"].get("label", ""), KINDS[i["kind"]]]
        if i["kind"] == "request":
            words += [fact.text for fact in i["record"].evidence.values()]
        i["words"] = " ".join(words).lower()
    return out


def _values(i: Mapping[str, Any], facet: str) -> list[str]:
    value = i[facet]
    return [v for v in (value if isinstance(value, list) else [value]) if v]


def _order(sort: str) -> Any:
    late = lambda i: i["status"] == "closed"  # noqa: E731
    fresh = lambda i: -int(i["added"].replace("-", "") or 0) if i["added"][:4].isdigit() else 0  # noqa: E731
    if sort == "newest":
        return lambda i: (late(i), fresh(i), i["id"])
    if sort == "deadline":
        return lambda i: (late(i), i["deadline"] or "9999", _STRENGTH[i["demand"]], i["id"])
    # what waits for the person, then how sure the interest is, then the newest; a published request before a guess
    return lambda i: (late(i), not (i["step"] or {}).get("needs", False), i["rank"] if (i["step"] or {}).get("needs") else 0, i["kind"] == "funding", _STRENGTH[i["demand"]], fresh(i), i["id"])


def run(everything: list[dict[str, Any]], look: Look) -> Found:
    asked = re.findall(r"[^\W_]+", look.q.lower())
    base = [i for i in everything if all(w in i["words"] for w in asked)]

    def held(skip: str = "") -> list[dict[str, Any]]:
        return [i for i in base if all(set(_values(i, f)) & set(chosen) for f, chosen in look.filters.items() if chosen and f != skip)]
    facets = {}
    for key, _, labels, _ in FACETS:
        pool = held(key)
        counts: dict[str, int] = {}
        for i in pool:
            for v in _values(i, key):
                counts[v] = counts.get(v, 0) + 1
        chosen = look.filters.get(key, ())
        options = [Option(v, labels[v] if labels else v, counts.get(v, 0), v in chosen) for v in (labels or sorted({*counts, *chosen}, key=lambda v: (-counts.get(v, 0), v))) if counts.get(v) or v in chosen]
        facets[key] = options
    rows = sorted(held(), key=_order(look.sort))
    return Found(len(rows), rows[:look.n], facets)


def row(i: Mapping[str, Any], pick: str) -> dict[str, Any]:
    """The shape the shared result row draws."""
    fit = None
    if i["kind"] == "lead" and i["demand"]:
        fit = {"tone": "good" if i["demand"] in ("need", "invites", "names") else "plain", "label": DEMAND[i["demand"]], "detail": i["step"]["words"] if i["step"]["needs"] else ""}
    elif i["kind"] == "lead":
        fit = {"tone": "plain", "label": pipeline.LABEL[i["stage"]] if i["status"] == "closed" else "No reason found yet", "detail": ""}
    elif i["kind"] == "request":
        fit = {"tone": "good", "label": DEMAND["asked"], "detail": ""}
    else:
        fit = {"tone": "plain", "label": "For small companies", "detail": ""}
    return {"id": i["id"], "title": i["title"], "org": i["org"] or i["service"], "where": i["where"], "type": KINDS[i["kind"]], "work": "", "pay": i["pay"], "closes": i["closes"], "soon": i["soon"], "fit": fit,
            "summary": "", "status": i["status"], "status_words": "Closed" if i["kind"] != "lead" else pipeline.LABEL[i["stage"]], "saved": False,
            "picked": i["id"] == pick, "unstated": False}


_SAYS = {"need": ("A need was seen", "Solwise saw this on their site. They have not asked for help, so write as someone new to them."),
         "invites": ("They invite vendors", "They ask vendors to get in touch in general. That is an open door, not a request for this service."),
         "names": ("They name your service", "Their own words name the kind of service you sell. They have not asked for a provider."),
         "type": ("The kind of buyer you asked for", "No specific need was seen."), "": ("No reason found yet", "Solwise found no reason to write to them yet.")}


def detail(i: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {**row(i, i["id"]), "kind": i["kind"], "org": i["org"], "service": i["service"], "source": {"url": i["url"], "host": (urlsplit(i["url"]).hostname or "").removeprefix("www.")}, "quotes": [], "silent": [],
                           "lead_id": i["lead_id"], "step": i["step"], "email": i["email"], "person": i["person"], "phones": i["phones"], "added": view.day(i["added"]) if i["kind"] == "lead" and i["added"] else ""}
    if i["kind"] == "lead":
        label, words = _SAYS[i["demand"]]
        why = i["why"]
        out["fit"] = {"label": label, "words": words, "tone": "good" if i["demand"] in ("need", "invites", "names") else "plain", "basis": why.get("basis", ""), "say": why.get("fit", ""), "quote": why.get("text", ""),
                      "url": _link(why.get("url"))}
        out["silent"] = [w for w, gone in (("an email", not i["email"]), ("a phone number", not i["phones"])) if gone]
    elif i["kind"] == "request":
        c = i["record"]
        out["fit"] = {"label": DEMAND["asked"], "words": "The buyer published this. Read the whole posting before you answer.", "tone": "good", "basis": "Their own posting", "say": "", "quote": "", "url": ""}
        out["quotes"] = [{"head": _FACT_WORDS.get(k, k.capitalize()), "quote": f.text, "url": _link(f.source)} for k, f in c.evidence.items() if f.text]
        if c.fields.get("deadline_text"):
            out["quotes"].insert(0, {"head": "Closing", "quote": str(c.fields["deadline_text"]), "url": i["url"]})
        out["silent"] = [_MISSING_WORDS.get(m, m) for m in c.missing]
        out["found_on"] = c.source_name
    return out


def pairs_of(look: Look) -> list[tuple[str, str]]:
    out = [("for", "business")] + ([("q", look.q)] if look.q else []) + [(k, v) for k, *_ in FACETS for v in look.filters.get(k, ())]
    return out + ([("sort", look.sort)] if look.sort != "next" else []) + ([("n", str(look.n))] if look.n != PAGE else []) + ([("id", look.pick)] if look.pick else [])


def from_pairs(pairs: Iterable[tuple[str, str]], everything: list[dict[str, Any]]) -> Look:
    pairs = [(str(k), " ".join(str(v).split())[:200]) for k, v in pairs]
    one = lambda key: next((v for k, v in pairs if k == key and v), "")  # noqa: E731
    known = {key: set(labels) if labels else {v for i in everything for v in _values(i, key)} for key, _, labels, _ in FACETS}
    filters = {key: chosen for key in known if (chosen := tuple(dict.fromkeys(v for k, v in pairs if k == key and v in known[key])))}
    n = one("n")
    return Look(one("q")[:120], filters, one("sort") if one("sort") in SORTS else "next", re.sub(r"[^A-Za-z0-9]", "", one("id"))[:40], min(MAX_ROWS, max(PAGE, int(n) if n.isascii() and n.isdigit() and len(n) < 5 else PAGE)))


def without(look: Look, facet: str, value: str = "") -> Look:
    if facet == "q":
        return replace(look, q="", pick="", n=PAGE)
    left = tuple(v for v in look.filters.get(facet, ()) if value and v != value)
    return replace(look, filters={**{k: v for k, v in look.filters.items() if k != facet}, **({facet: left} if left else {})}, pick="", n=PAGE)

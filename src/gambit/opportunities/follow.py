"""What changed for a person since they last looked (2026-12-23): new results in the searches they keep, and saved ones about to close.

Worked out from the catalogue when a page is opened. Nothing runs in the background, nothing is emailed or texted, and no AI is
used. "New" means the catalogue first saw it after the day they last opened that search."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import date
from typing import Any

from gambit.opportunities import place as places, search
from gambit.opportunities.catalog import Catalog, status_on
from gambit.opportunities.own import FINISHED
from gambit.opportunities.place import Place
from gambit.opportunities.query import FUNDING_TYPES, _JOBS
from gambit.opportunities.search import PAGE
from gambit.opportunities.taxonomy import BY_KEY, FACETS

SOON_DAYS = 14


def search_text(p: Place) -> str:
    """The search as it is kept: without the open opportunity, the page length or which parts a sentence set."""
    return places.to_query(replace(p, pick="", read=(), saved=False, ask=replace(p.ask, n=PAGE)))


def name_for(p: Place) -> str:
    """A name a person would give it, from its parts."""
    a, out = p.ask, [p.ask.org] if p.ask.org else []
    out += [n.partition(":")[2] for n in a.named] + [BY_KEY[k].label for k in a.about if k in BY_KEY] + ([f"\u201c{a.words}\u201d"] if a.words else [])
    for f in FACETS:
        chosen = a.filters.get(f.key, ())
        whole = {frozenset(_JOBS): "Jobs", frozenset(FUNDING_TYPES): "Funding"}.get(frozenset(chosen)) if f.key == "type" else None
        out += [whole] if whole else [f.values[v] for v in chosen]
    out += [w for on, w in ((a.place, a.place), (a.paid, "Pay stated"), (a.no_phd, "No PhD asked"), (a.sector, "Biotech and pharma"), (a.takes, {"associate": "Associate degree", "bachelors": "Bachelor's", "masters": "Master's"}.get(a.takes, "")), (a.month, f"closing {a.month}"), (a.pay, f"${a.pay:,} or more")) if on]
    return ", ".join(out[:5]) + (f" and {len(out) - 5} more" if len(out) > 5 else "") if out else "Everything new"


_found: dict[tuple, list[str]] = {}


def _ids(cat: Catalog, query: str, today: str) -> list[str]:
    """What a kept search finds, worked out once per catalogue and day: Home and every Discover page ask."""
    key = (str(cat.path), cat.version(), query, today)
    if key not in _found:
        if len(_found) > 400:
            _found.clear()
        _found[key] = search.run(cat, places.from_query(query).ask, today).ids
    return _found[key]


def whats_new(cat: Catalog, kept: Iterable[Mapping[str, Any]], today: str) -> list[dict[str, Any]]:
    """Each kept search with how many it finds and how many of those are new since the person last opened it."""
    kept = list(kept)
    rows = search.index(cat).rows if kept else {}
    out = []
    for s in kept:
        ids = [i for i in _ids(cat, s["query"], today) if i in rows]
        out.append({**s, "total": len(ids), "new": sum(rows[i]["first_seen"] > s["looked_at"] for i in ids)})
    return out


def closing(cat: Catalog, saved: Iterable[Mapping[str, Any]], today: str) -> list[dict[str, Any]]:
    """Saved ones that close within two weeks and are not applied for or set aside, soonest first."""
    waiting = {s["opportunity_id"]: s for s in saved if s["stage"] not in FINISHED}
    out = []
    for o in cat.many(waiting):
        if o["deadline"] and status_on(o, today) != "closed":
            days = (date.fromisoformat(o["deadline"]) - date.fromisoformat(today)).days
            if days <= SOON_DAYS:
                out.append({"id": o["id"], "title": o["title"], "deadline": o["deadline"], "days": days})
    return sorted(out, key=lambda c: (c["days"], c["title"]))

"""Where a person is on Discover, as an address (2026-12-23): one way in from the query string and one way out.

Everything the page shows is in its address, so back, forward, reload and a bookmark all work. Only known names and values are
read; anything else is dropped. ``read`` remembers which parts the last typed sentence set, so the next sentence replaces those
and leaves what the person ticked by hand."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any
from urllib.parse import parse_qsl, urlencode

from gambit.opportunities import query, search
from gambit.opportunities.catalog import Catalog
from gambit.opportunities.search import PAGE, SORTS, Ask
from gambit.opportunities.taxonomy import BY_KEY, FACET_BY_KEY, FACETS, STATES, WORK, says

MAX_ROWS = 200
WITHIN = {14: "Next 2 weeks", 30: "Next 30 days", 90: "Next 3 months"}


@dataclass(frozen=True)
class Place:
    ask: Ask = field(default_factory=Ask)
    q: str = ""
    read: tuple[str, ...] = ()
    pick: str = ""
    saved: bool = False


def _many(pairs: Iterable[tuple[str, str]], key: str, allowed: Collection[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(v for k, v in pairs if k == key and v in allowed))


def _one(pairs: Iterable[tuple[str, str]], key: str) -> str:
    return next((" ".join(str(v).split()) for k, v in pairs if k == key and str(v).strip()), "")


def from_pairs(pairs: Iterable[tuple[str, str]]) -> Place:
    pairs = [(str(k), str(v)[:400]) for k, v in pairs]
    number = lambda key: int(v) if (v := _one(pairs, key)).isascii() and v.isdigit() and len(v) < 5 else 0  # noqa: E731
    pay = int(v) if (v := _one(pairs, "pay")).isascii() and v.isdigit() and len(v) < 8 else 0
    pick, text = _one(pairs, "id"), _one(pairs, "q")[:query.MAX_CHARS]
    about = _many(pairs, "about", BY_KEY)[:8]
    named = tuple(dict.fromkeys(v for k, v in pairs if k == "named" and v.partition(":")[0] in about and says(*v.partition(":")[::2])))
    ask = Ask(text=text, about=about, named=named, any_field=_one(pairs, "any_field") == "1", first="sbir" if _one(pairs, "first") == "sbir" else "", any_topic=_one(pairs, "any") == "1", words=_one(pairs, "words")[:120], any_word=_one(pairs, "some") == "1",
              filters={f.key: chosen for f in FACETS if (chosen := _many(pairs, f.key, f.values))}, place=_one(pairs, "place")[:40], not_state=_many(pairs, "not_state", STATES)[:10], org=_one(pairs, "org")[:120], paid=_one(pairs, "paid") == "1",
              no_phd=_one(pairs, "no_phd") == "1", visa=_one(pairs, "visa") == "1", pay=pay, sector="biotech" if _one(pairs, "sector") == "biotech" else "", no_degree=_one(pairs, "no_degree") == "1", doctor=d if (d := _one(pairs, "doctor")) in ("physician", "pharmacist", "veterinarian", "dentist") else "", within=number("within") if number("within") <= 366 else 0, month=m if re.fullmatch(r"20\d\d-(?:0[1-9]|1[0-2])", m := _one(pairs, "month")) else "", takes=t if (t := _one(pairs, "takes")) in ("associate", "bachelors", "masters") else "", prefer=_many(pairs, "prefer", WORK),
              unstated=_one(pairs, "unstated") == "1", sort=s if (s := _one(pairs, "sort")) in SORTS else "relevance", n=min(MAX_ROWS, max(PAGE, number("n"))))
    return Place(ask, text, _many(pairs, "read", (*FACET_BY_KEY, "about", "words", "place", "paid", "no_phd", "prefer", "not_state", "visa", "org", "doctor", "no_degree", "pay", "sector", "takes", "month", "within")),
                 pick if pick.isalnum() and len(pick) <= 40 else "", _one(pairs, "saved") == "1")


def from_query(text: Any) -> Place:
    """From a query string posted back by a form: parsed and rebuilt, never used as it came."""
    raw = str(text or "")[:4000]
    try:
        return from_pairs(parse_qsl(raw, max_num_fields=120) if "://" not in raw else [])
    except ValueError:   # more parts than any search has
        return Place()


def pairs_of(p: Place) -> list[tuple[str, str]]:
    a = p.ask
    out = [("q", p.q)] if p.q else []
    out += [("about", k) for k in a.about] + [("named", n) for n in a.named] + ([("any_field", "1")] if a.any_field else []) + ([("first", a.first)] if a.first else []) + ([("any", "1")] if a.any_topic else []) + ([("words", a.words)] if a.words else []) + ([("some", "1")] if a.words and a.any_word else [])
    out += [(f.key, v) for f in FACETS for v in a.filters.get(f.key, ())] + ([("place", a.place)] if a.place else []) + [("not_state", v) for v in a.not_state] + ([("org", a.org)] if a.org else [])
    out += [(k, "1") for k, on in (("paid", a.paid), ("no_phd", a.no_phd), ("visa", a.visa), ("no_degree", a.no_degree), ("unstated", a.unstated), ("saved", p.saved)) if on]
    out += ([("doctor", a.doctor)] if a.doctor else []) + ([("pay", str(a.pay))] if a.pay else []) + ([("sector", a.sector)] if a.sector else []) + ([("month", a.month)] if a.month else []) + ([("takes", a.takes)] if a.takes else [])
    out += ([("within", str(a.within))] if a.within else []) + [("prefer", v) for v in a.prefer] + ([("sort", a.sort)] if a.sort != "relevance" else [])
    return out + ([("n", str(a.n))] if a.n != PAGE else []) + [("read", v) for v in p.read] + ([("id", p.pick)] if p.pick else [])


def to_query(p: Place) -> str:
    return urlencode(pairs_of(p))


def without(p: Place, part: str, value: str = "") -> Place:
    """The same place with one part of the search removed; the picked one is let go, because the list changes."""
    a = p.ask
    if part in FACET_BY_KEY:
        left = tuple(v for v in a.filters.get(part, ()) if value and v != value)
        a = replace(a, filters={**{k: v for k, v in a.filters.items() if k != part}, **({part: left} if left else {})})
    elif part in ("about", "prefer", "named", "not_state"):
        a = replace(a, **{part: tuple(v for v in getattr(a, part) if value and v != value)})
    else:
        a = replace(a, **{part: type(getattr(Ask(), part))()})
    a = replace(a, named=tuple(n for n in a.named if n.partition(":")[0] in a.about), any_field=a.any_field and bool(a.about))
    if len(a.about) < 2:
        a = replace(a, any_topic=False)
    if not a.words:
        a = replace(a, any_word=False)
    if part in p.read or part == "named":   # the sentence no longer says what the list shows
        p, a = replace(p, q=""), replace(a, text="")
    if part in ("applicant", "type"):
        a = replace(a, first="")
    return replace(p, ask=replace(a, n=PAGE), pick="", read=tuple(r for r in p.read if r != part or (part in FACET_BY_KEY and a.filters.get(part)) or (part == "about" and a.about)))


# No posting here has the first title; the second is the nearest thing people mean by it
NEAREST = {"research assistant": "research associate", "research aide": "research associate", "lab helper": "lab assistant"}


def understood(cat: Catalog, text: str) -> query.Read:
    """What a sentence says, read against this catalogue: a misspelt word put right and a title nobody uses here swapped for the
    nearest one, each told in the notes."""
    ix = search.index(cat)
    text, changed = search.spelled(cat, text)
    notes = [f"Searched for \u201c{right}\u201d instead of \u201c{wrong}\u201d." for wrong, right in changed]
    for said, near in NEAREST.items():
        if re.search(rf"\b{said}s?\b", text, re.I) and not any(set(said.split()) <= set(re.findall(r"[a-z]+", r["title"].lower())) for r in ix.rows.values()):
            text = re.sub(rf"\b{said}(s?)\b", rf"{near}\1", text, flags=re.I)
            notes.append(f"No job here is called {said}. These are {near} jobs, the nearest thing.")
    got = query.read(text, ix.places)
    return replace(got, notes=(*notes, *got.notes), text=text)


def searched(p: Place, places: Collection[str], got: query.Read | None = None) -> Place:
    """A sentence was typed and Search pressed: what the last sentence set goes, what this one says comes in."""
    kept = replace(p, read=(), pick="")
    for part in p.read:
        kept = without(kept, part)
    got = got or query.read(p.q, places)
    parts = {k: v for k, v in (("about", got.about), ("words", got.words), ("place", got.place), ("paid", got.paid), ("no_phd", got.no_phd), ("visa", got.visa), ("doctor", got.doctor), ("no_degree", got.no_degree), ("pay", got.pay), ("sector", got.sector), ("takes", got.takes), ("org", got.org), ("prefer", got.prefer), ("not_state", got.not_state)) if v}
    ask = replace(kept.ask, filters={**kept.ask.filters, **got.filters}, named=got.named, any_topic=got.any_topic, any_word=False, any_field=got.first == "sbir", first=got.first, unstated=False, n=PAGE, **parts)
    return Place(ask, p.q, (*got.filters, *parts), "", False)


def typed(cat: Catalog, p: Place, today: str) -> Place:
    """The search a typed sentence leads to in this catalogue. Nothing is loosened: when few postings have all of it, the page lists near
    ones apart, each with what it misses (``search.run``). Only a word no posting has is left out, and said; when nothing would be left
    of the sentence but its kind ("lupus funding"), the word stays and the list is empty (science audit 2, N18)."""
    got = understood(cat, p.q)
    there = searched(p, (), got)
    kind, n = got.closing
    kind, _, year = kind.partition(" ")
    day = date.fromisoformat(today)
    if kind == "before":
        month, number_ = divmod(n, 100)
        try:
            until = date(int(year or day.year), month, number_)
            until = until if year or until > day else date(day.year + 1, month, number_)
            kind, n = "days", min(366, (until - day).days - 1)
        except ValueError:
            kind = ""
        kind = kind if n > 0 else ""
    if kind:
        there = replace(there, read=(*there.read, "within" if kind == "days" else "month"), ask=replace(there.ask, within=n) if kind == "days" else replace(there.ask, month=f"{year or day.year + (n < day.month)}-{n:02d}"))
    there = replace(there, ask=replace(there.ask, text=got.text or there.ask.text))
    if got.own and not search.count(cat, there.ask, today):   # nothing there names their own subject: the place and the level still count
        there = replace(there, ask=replace(there.ask, about=tuple(k for k in there.ask.about if k not in got.own), named=()), read=tuple(r for r in there.read if r != "about"))
    nowhere = set(search.unknown_words(cat, there.ask.words))
    words = " ".join(w for w in there.ask.words.split() if w not in nowhere)
    named = tuple(n for n in there.ask.named if search.mentions(cat, n))
    a = there.ask
    rare = " ".join(w for w in words.split() if w not in search.plain_words(cat, words) or w in search.title_said(got.text or p.q))
    if rare != words and (a.about or a.place or a.pay or a.sector or a.org or a.doctor or a.filters.get("state") or a.filters.get("career") or a.filters.get("work") or a.takes or got.own or len(p.q.split()) > 5) and "words" in there.read:
        words = rare   # they narrow nothing, and asking for each of them would empty the list
    if nowhere and not words and not there.ask.about and not there.ask.place:
        words = there.ask.words
    ask = replace(there.ask, words=words, named=named)
    if not ask.any_field and not search.count(cat, ask, today) and search.count(cat, replace(ask, any_field=True), today):
        ask = replace(ask, any_field=True)   # nothing names the subject, and NIH's own notices take any health field: they are the answer
    return replace(there, ask=ask)

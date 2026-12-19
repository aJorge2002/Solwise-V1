"""Customer suggestions for a service (2026-12-19, business profiles).

From a service described in ordinary words, which kinds of customer commonly use that kind of service, and why. The
knowledge is a maintained vocabulary (``buyer_vocab.json``): kinds of service ("families") with the words that name
them, and for each the customer categories that commonly use it, with a category-level reason. Nothing here claims
that any business has a problem, needs the service or wants to be contacted.

How a service is read, in order:

1. Words: a family's words in the service text (whole words; a phrase counts more than one word), plus customer
   categories the user named themselves ("websites for dentists").
2. Spelling: with RapidFuzz installed, a long word written slightly differently ("bookeeping") still counts. Without
   it, words are compared exactly.
3. Meaning (optional, only when the caller passes an encoder, which happens only on a press): the local model compares
   the service text with each family's description and adds families that are close in meaning but share no words.

When nothing is clear enough the result says so (``needs_input``): the page asks the user to pick or describe their
customers instead of guessing. No numbers are shown as confidence: strengths are words.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

try:   # optional: without it, words are compared exactly
    from rapidfuzz import fuzz as _fuzz
except ImportError:   # pragma: no cover - exercised by monkeypatching in the tests
    _fuzz = None

VOCAB_PATH = Path(__file__).with_name("buyer_vocab.json")
STRENGTHS = ("strong", "related", "explore")
LABELS = {"strong": "Strong category fit", "related": "Related customer category", "explore": "Worth exploring",
          "named": "You named this customer"}
FUZZ_RATIO = 90          # RapidFuzz ratio for one long word written slightly differently
FUZZ_MIN_LENGTH = 6
MEANING_MIN = 0.42       # cosine similarity for a family found by meaning alone (never shown as a number)
MAX_FAMILIES = 3         # the families a service is read as, most clearly named first
FIRST_SHOWN = 6          # suggestions shown before "Show more"


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    type: str
    osm: tuple[tuple[str, str], ...]
    synonyms: tuple[str, ...]

    @property
    def searchable(self) -> bool:
        return bool(self.osm) and self.type != "household"


@dataclass(frozen=True)
class Family:
    key: str
    label: str
    words: tuple[str, ...]
    about: str
    buyers: tuple[tuple[str, str, str], ...]   # (category key, strength, reason)


@dataclass(frozen=True)
class Suggestion:
    category: str
    label: str
    strength: str                  # strong | related | explore | named
    reason: str
    informed_by: tuple[str, ...]   # the service's words (or "the meaning of your description") behind it
    family: str                    # the kind of service the reason comes from ("" for a named customer)
    searchable: bool
    customer_type: str
    how: str = "words"             # words | spelling | meaning | named

    @property
    def label_text(self) -> str:
        return LABELS[self.strength]

    @property
    def coverage(self) -> str:
        if self.customer_type == "household":
            return "Not searchable: Solwise does not build lists of households to contact."
        if self.searchable:
            return "Searchable in Solwise's business list."
        return "Not in Solwise's business list yet: posted projects only, or add businesses you know."


@dataclass
class Suggestions:
    service: str
    families: list[tuple[str, str, str]] = field(default_factory=list)   # (family key, label, how it was read)
    items: list[Suggestion] = field(default_factory=list)
    excluded: list[Suggestion] = field(default_factory=list)              # suggestions an exclusion took out
    dismissed: list[Suggestion] = field(default_factory=list)
    needs_input: bool = False
    note: str = ""

    @property
    def first(self) -> list[Suggestion]:
        return self.items[:FIRST_SHOWN]

    @property
    def more(self) -> list[Suggestion]:
        return self.items[FIRST_SHOWN:]


@lru_cache(maxsize=1)
def _vocab() -> tuple[dict[str, Category], tuple[Family, ...]]:
    raw = json.loads(VOCAB_PATH.read_text(encoding="utf-8"))
    cats = {c["key"]: Category(c["key"], c["label"], c["type"], tuple((k, v) for k, v in c["osm"]), tuple(c.get("synonyms") or ()))
            for c in raw["categories"]}
    fams = []
    for f in raw["families"]:
        buyers = tuple((b[0], b[1], b[2]) for b in f["buyers"])
        unknown = [b[0] for b in buyers if b[0] not in cats or b[1] not in STRENGTHS]
        if unknown:
            raise ValueError(f"buyer_vocab.json: family {f['key']} names unknown categories or strengths: {unknown}")
        fams.append(Family(f["key"], f["label"], tuple(w.lower() for w in f["words"]), f["about"], buyers))
    return cats, tuple(fams)


def categories() -> dict[str, Category]:
    return _vocab()[0]


def families() -> tuple[Family, ...]:
    return _vocab()[1]


def category_label(key: str) -> str:
    c = categories().get(key)
    return c.label if c else key


def osm_filters(keys: Iterable[str]) -> tuple[tuple[str, str], ...]:
    """The map tags for these categories, in order, without repeats; categories the map cannot search add nothing."""
    out: list[tuple[str, str]] = []
    for k in keys:
        c = categories().get(k)
        if c is not None and c.searchable:
            out += [t for t in c.osm if t not in out]
    return tuple(out)


def categories_for_tags(tags: Mapping[str, Any], keys: Iterable[str]) -> list[str]:
    """Which of ``keys`` a map listing with these tags belongs to (exact tag values)."""
    out = []
    for k in keys:
        c = categories().get(k)
        if c is not None and any(str(tags.get(t) or "") == v for t, v in c.osm):
            out.append(k)
    return out


_WORD = re.compile(r"[a-z0-9][a-z0-9&.+'-]*")


def _norm(text: str) -> str:
    return " " + " ".join(_WORD.findall(str(text or "").lower().replace("’", "'"))) + " "


def _has(text: str, phrase: str) -> bool:
    return f" {' '.join(_WORD.findall(phrase.lower()))} " in text


def _close_words(text: str, words: Sequence[str]) -> list[str]:
    """Family words written slightly differently in ``text`` (long single words only)."""
    if _fuzz is None:
        return []
    tokens = {t for t in text.split() if len(t) >= FUZZ_MIN_LENGTH}
    out = []
    for w in words:
        if " " in w or len(w) < FUZZ_MIN_LENGTH:
            continue
        if any(t != w and t[0] == w[0] and _fuzz.ratio(t, w) >= FUZZ_RATIO for t in tokens):
            out.append(w)
    return out


def read_service(text: str, encoder: Callable[[list[str]], Any] | None = None) -> list[tuple[Family, tuple[str, ...], str]]:
    """The kinds of service ``text`` describes: (family, the words behind it, how), clearest first."""
    t = _norm(text)
    scored: list[tuple[int, int, Family, tuple[str, ...], str]] = []
    for i, f in enumerate(families()):
        hits = tuple(w for w in f.words if _has(t, w))
        # a word inside a longer phrase that also matched counts once ("hvac" within "commercial hvac")
        hits = tuple(w for w in hits if not any(w != o and f" {w} " in f" {o} " for o in hits))
        how = "words"
        if not hits:
            hits, how = tuple(_close_words(t, f.words)), "spelling"
        if hits:
            score = sum(3 if " " in w else 2 for w in hits)
            scored.append((score, -i, f, hits, how))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    found = [(f, hits, how) for _, _, f, hits, how in scored[:MAX_FAMILIES]]
    if encoder is not None and len(found) < MAX_FAMILIES and text.strip():
        from gambit.outreach.proposal_semantic import similarities
        have = {f.key for f, _, _ in found}
        rest = [f for f in families() if f.key not in have]
        try:
            sims = similarities(encoder, [f"{f.label}. {f.about}" for f in rest], [text])[0]
        except Exception:   # a broken encoder is never half-applied: words only
            sims = []
        close = sorted(((s, f) for s, f in zip(sims, rest) if s >= MEANING_MIN), key=lambda x: -x[0])
        found += [(f, ("the meaning of your description",), "meaning") for _, f in close[:MAX_FAMILIES - len(found)]]
    return found


def named_customers(text: str) -> list[str]:
    """Customer categories the user named in their own words ("websites for dental offices")."""
    t = _norm(text)
    out = []
    for c in categories().values():
        names = (c.label, *c.synonyms)
        if any(_has(t, n) for n in names if len(n) > 3):
            out.append(c.key)
    return out


_DOWNGRADE = {"strong": "related", "related": "explore", "explore": "explore"}


def suggest(service_name: str, text: str, *, excluded: Iterable[str] = (), dismissed: Iterable[str] = (),
            chosen: Iterable[str] = (), customer_types: Iterable[str] = (),
            encoder: Callable[[list[str]], Any] | None = None) -> Suggestions:
    """Customer suggestions for one service. ``excluded`` categories never appear as suggestions (they are listed
    apart); ``dismissed`` ones are listed apart so they can be restored; ``chosen`` ones are already the user's and are
    left out. ``customer_types`` (business, nonprofit...) narrow the list when the user chose any; households stay
    visible but are marked not searchable."""
    cats = categories()
    excluded, dismissed, chosen = set(excluded), set(dismissed), set(chosen)
    types = set(customer_types)
    out = Suggestions(service_name)
    best: dict[str, Suggestion] = {}
    order = {"named": 0, "strong": 1, "related": 2, "explore": 3}

    def offer(s: Suggestion) -> None:
        old = best.get(s.category)
        if old is None or order[s.strength] < order[old.strength]:
            best[s.category] = s

    for key in named_customers(text):
        c = cats[key]
        offer(Suggestion(key, c.label, "named", "You described this kind of customer yourself.", (c.label.lower(),), "",
                         c.searchable, c.type, "named"))
    for fam, hits, how in read_service(text, encoder):
        out.families.append((fam.key, fam.label, how))
        for key, strength, reason in fam.buyers:
            c = cats[key]
            level = strength if how == "words" else _DOWNGRADE[strength]   # spelling or meaning alone: one step less sure
            offer(Suggestion(key, c.label, level, reason, hits, fam.label, c.searchable, c.type, how))
    for s in sorted(best.values(), key=lambda s: (order[s.strength], not s.searchable, s.label)):
        if s.category in excluded:
            out.excluded.append(s)
        elif s.category in chosen:
            continue
        elif s.category in dismissed:
            out.dismissed.append(s)
        elif types and cats[s.category].type not in types:
            continue
        else:
            out.items.append(s)
    if not out.families and not best:
        out.needs_input = True
        out.note = ("Solwise could not tell from this description who usually buys it. Add a few words about the work "
                    "(for example what you deliver and for whom), or pick or type your customers below.")
    elif out.families and all(how != "words" for _, _, how in out.families):
        out.note = "These suggestions come from similar wording, not an exact match. Check each one before you accept it."
    return out


def all_categories() -> list[Category]:
    return sorted(categories().values(), key=lambda c: (c.type != "business", c.label))

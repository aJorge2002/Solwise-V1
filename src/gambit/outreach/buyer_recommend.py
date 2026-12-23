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
import os
import re
import unicodedata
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
MEANING_MIN = 0.30       # cosine similarity for a family found by meaning alone (never shown as a number); chosen
                         # 2026-12-19 on 51 labelled fictional descriptions (docs in the PR): best answers, none wrong
MAX_FAMILIES = 5         # the families a service is read as, most clearly named first (several offerings)
MAX_PARTS = 8            # offerings and customer phrases read from one description
NAMED_MEANING_MIN = 0.55 # cosine similarity for a customer phrase read as a category by meaning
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
        """On the map, or (2026-12-21) in Solwise's own US list when this server has it."""
        from gambit.discovery import business_list
        return self.type != "household" and (bool(self.osm) or (
            self.key in business_list.KINDS and business_list.ready(business_list.configured_path(os.environ))))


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
        return "Not in Solwise's business list yet: proposal requests only, or add businesses you know."


@dataclass
class Suggestions:
    service: str
    families: list[tuple[str, str, str]] = field(default_factory=list)   # (family key, label, how it was read)
    items: list[Suggestion] = field(default_factory=list)
    excluded: list[Suggestion] = field(default_factory=list)              # suggestions an exclusion took out
    dismissed: list[Suggestion] = field(default_factory=list)
    needs_input: bool = False
    note: str = ""
    question: str = ""
    other_types: list[str] = field(default_factory=list)   # labels left out because the profile chose other customer types

    @property
    def first(self) -> list[Suggestion]:
        return self.items[:FIRST_SHOWN]

    @property
    def more(self) -> list[Suggestion]:
        return self.items[FIRST_SHOWN:]


@lru_cache(maxsize=1)
def _vocab() -> tuple[dict[str, Category], tuple[Family, ...], list[dict[str, Any]]]:
    raw = json.loads(VOCAB_PATH.read_text(encoding="utf-8"))
    more = json.loads(VOCAB_PATH.with_name("service_names.json").read_text(encoding="utf-8"))   # 2026-12-21
    unknown = set(more["words"]) - {f["key"] for f in raw["families"]}
    if unknown:
        raise ValueError(f"service_names.json: unknown families {sorted(unknown)}")
    raw["families"] = [{**f, "words": [*f["words"], *more["words"].get(f["key"], [])]} for f in raw["families"]] + more["families"]
    cats = {c["key"]: Category(c["key"], c["label"], c["type"], tuple((k, v) for k, v in c["osm"]), tuple(c.get("synonyms") or ()))
            for c in raw["categories"]}
    fams = []
    for f in raw["families"]:
        buyers = tuple((b[0], b[1], b[2]) for b in f["buyers"])
        unknown = [b[0] for b in buyers if b[0] not in cats or b[1] not in STRENGTHS]
        if unknown:
            raise ValueError(f"buyer_vocab.json: family {f['key']} names unknown categories or strengths: {unknown}")
        fams.append(Family(f["key"], f["label"], tuple(w.lower() for w in f["words"]), f["about"], buyers))
    for need in raw["needs"]:
        if (not need["terms"] or not need["buyers"] or set(need["buyers"]) - cats.keys()
                or need.get("strength", "strong") not in STRENGTHS):
            raise ValueError(f"Invalid buyer need: {need['label']}")
    return cats, tuple(fams), raw["needs"]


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
    # 2026-12-19: a word at the end of a sentence ("we cool restaurants.") keeps its full stop out of the match
    # Fold accents in customer and service text without changing the stored wording.
    text = "".join(c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c))
    words = (w.rstrip(".'-+") for w in _WORD.findall(str(text or "").lower().replace("’", "'")))
    return " " + " ".join(w for w in words if w) + " "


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


def parts_of(text: str) -> list[str]:
    """The separate offerings in a description ("websites, SEO and Google Ads; bookkeeping"), so each is read on its
    own: by sentence, semicolon, line, comma and "and"/"plus"/"&". Bounded; the whole text is always the first part."""
    whole = " ".join(str(text or "").split())
    if not whole:
        return []
    pieces = re.split(r"[.;\n]+|,|\s+(?:and|plus|as well as|&)\s+|/", str(text or ""), flags=re.I)
    out = [whole]
    for x in pieces:
        x = " ".join(x.split())
        if len(x) >= 3 and x.lower() not in {o.lower() for o in out}:
            out.append(x)
    return out[:MAX_PARTS + 1]


GENERIC = frozenset("""service services solution solutions company companies business businesses work works help support
quality best great good professional professionals expert experts local affordable fast reliable custom stuff things thing
more and the our your we you for with all any other provider providers agency firm team offer offering offerings
prices price pricing value hello world test""".split())


def _content_words(text: str) -> list[str]:
    """The words of ``text`` that say what the work is (not "services", "quality", "best"...)."""
    return [w for w in _WORD.findall(str(text or "").lower()) if len(w) >= 3 and w not in GENERIC and w.isalpha()]


def _family_text(f: Family) -> str:
    return f"{f.label}: {f.about} ({', '.join(f.words[:8])})"


def read_service(text: str, encoder: Callable[[list[str]], Any] | None = None) -> list[tuple[Family, tuple[str, ...], str]]:
    """The kinds of service ``text`` describes: (family, the words behind it, how), clearest first. A description of
    several offerings can be read as several kinds (up to ``MAX_FAMILIES``)."""
    text = _unnegated(text)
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
        found += _by_meaning(text, encoder, {f.key for f, _, _ in found}, MAX_FAMILIES - len(found))
    return found


def _by_meaning(text: str, encoder: Callable[[list[str]], Any], have: set[str], room: int
                ) -> list[tuple[Family, tuple[str, ...], str]]:
    """Kinds of service close in meaning to the description or to one of its offerings, for words the vocabulary does
    not know. Each offering may add its closest kind; the whole description may add one more."""
    from gambit.outreach.proposal_semantic import similarities
    rest = list(families())
    parts = [x for x in parts_of(text) if _content_words(x)]   # "Services" alone means nothing: ask instead
    if not parts:
        return []
    try:
        rows = similarities(encoder, [_family_text(f) for f in rest], parts)
    except Exception:   # a broken encoder is never half-applied: words only
        return []
    best: dict[str, tuple[float, Family, str]] = {}
    for part, sims in zip(parts, rows):
        ranked = sorted(zip(sims, rest), key=lambda x: -x[0])
        for s, f in ranked[:1]:
            if f.key not in have and s >= MEANING_MIN and (f.key not in best or s > best[f.key][0]):
                best[f.key] = (s, f, part)
    picked = sorted(best.values(), key=lambda x: -x[0])[:room]
    return [(f, (part if len(part) <= 60 else part[:57] + "...",), "meaning") for _, f, part in picked]


_FOR = re.compile(r"\b(?:for|serving|serves?|(?:clients?|customers?|buyers?)\s+(?:like|such as|including))\s+"
                  r"([a-z][a-z ,&/'-]{2,120})", re.I)
_STOP = re.compile(r"\b(?:that|who|which|to|in|with|by|so|across|near|around|throughout|within|on|at|from|of|our|your|their)\b", re.I)


def customer_phrases(text: str) -> list[str]:
    """The customers a description names after "for", "serving", "clients like"... ("for dental offices and senior
    living communities" gives "dental offices", "senior living communities")."""
    out: list[str] = []
    for m in _FOR.finditer(str(text or "")):
        for x in re.split(r",|\s+(?:and|or|&)\s+|/", _STOP.split(m.group(1))[0]):
            x = re.sub(r"^(?:(?:the|a|an|all|other|local|small|busy|many|most|independent)\s+)+", "", " ".join(x.split()), flags=re.I).strip(" -'")
            if 3 <= len(x) <= 60 and len(x.split()) <= 5 and x.lower() not in {o.lower() for o in out}:
                out.append(x)
    return out[:MAX_PARTS]


def _singular(name: str) -> str:
    """"dental offices" -> "dental office", "clinics" -> "clinic" (the last word only; short words left alone)."""
    words = name.split()
    last = words[-1] if words else ""
    if len(last) > 4 and last.endswith("ies"):
        last = last[:-3] + "y"
    elif len(last) > 4 and last.endswith(("ches", "shes", "sses", "xes", "zes")):
        last = last[:-2]
    elif len(last) > 4 and last.endswith("s") and not last.endswith("ss"):
        last = last[:-1]
    return " ".join([*words[:-1], last])


def _cat_text(c: Category) -> str:
    return f"{c.label}: {', '.join(c.synonyms)}"


_NEGATION = re.compile(r"\b(?:no(?!-code\b)|not|never|without|except|excluding|exclude|nor|don'?t|do not|does not|doesn'?t|won'?t)\b"
                       r"(?!\s+only\b)([^.;:!?\n]*?)"
                       r"(?=[.;:!?\n]|$|\b(?:but|however|instead)\b|,\s*only\b)", re.I)


def _unnegated(text: str) -> str:
    """The text without what it rules out: "Commercial HVAC for offices. No residential work." names offices, never
    households (review 2026-12-19). A negation runs to the end of its sentence or clause."""
    return _NEGATION.sub(" ", str(text or ""))


@lru_cache(maxsize=1)
def _aliases() -> dict[str, list[tuple[list[str], str]]]:
    aliases: dict[str, list[tuple[list[str], str]]] = {}
    for c in categories().values():
        for name in (c.label, *c.synonyms):
            for form in dict.fromkeys((name, _singular(name))):
                tokens = _norm(form).split()
                if tokens and len(form) > 3:
                    aliases.setdefault(tokens[0], []).append((tokens, c.key))
    for group in aliases.values():
        group.sort(key=lambda pair: -len(pair[0]))
    return aliases


def named_customers(text: str, encoder: Callable[[list[str]], Any] | None = None) -> list[tuple[str, str, str]]:
    """Customer categories the user named in their own words: (category key, the words, how). Exact names and
    synonyms first; with RapidFuzz, a long name spelled slightly differently; with an encoder, a phrase after "for" or
    "serving" that is close in meaning to a category ("senior living communities" to care homes)."""
    t = _norm(_unnegated(text))
    # Match the longest name at each position. A veterinary clinic is not also
    # a human clinic, but "clinics and veterinary clinics" names both.
    words = t.split()
    out: list[tuple[str, str, str]] = []
    have: set[str] = set()
    aliases = _aliases()
    i = 0
    while i < len(words):
        for tokens, key in aliases.get(words[i], ()):
            if words[i:i + len(tokens)] == tokens:
                if key not in have:
                    out.append((key, " ".join(tokens), "named"))
                    have.add(key)
                i += len(tokens)
                break
        else:
            i += 1
    phrases = [ph for ph in customer_phrases(_unnegated(text)) if _content_words(ph)]   # "businesses" alone names no one
    if _fuzz is not None:
        for c in categories().values():
            if c.key in have:
                continue
            for ph in phrases:
                if any(len(n) >= FUZZ_MIN_LENGTH and _fuzz.ratio(ph.lower(), n.lower()) >= FUZZ_RATIO for n in (c.label, *c.synonyms)):
                    out.append((c.key, ph, "spelling"))
                    have.add(c.key)
                    break
    # 2026-12-19 walkthrough: a phrase already matched by name or spelling ("hospitals") is not matched again by
    # meaning, which only ever offered a second, weaker type for it ("medical practices")
    found_words = [w for _, w, _ in out]
    phrases = [ph for ph in phrases if not any(w == ph.lower() or _has(_norm(ph), w) for w in found_words)]
    if encoder is not None and phrases:
        from gambit.outreach.proposal_semantic import similarities
        cats = [c for c in categories().values() if c.key not in have]
        try:
            rows = similarities(encoder, [_cat_text(c) for c in cats], phrases)
        except Exception:
            rows = []
        for ph, sims in zip(phrases, rows):
            ranked = sorted(zip(sims, cats), key=lambda x: -x[0])
            for s, c in ranked[:1]:
                if s >= NAMED_MEANING_MIN and c.key not in have:
                    out.append((c.key, ph, "meaning"))
                    have.add(c.key)
    return out


def match_custom(name: str, encoder: Callable[[list[str]], Any] | None = None) -> tuple[str, str] | None:
    """The Solwise customer type closest to one the user typed ("craft breweries"): (key, how) or None when nothing is
    close enough, so the page keeps it as the user's own type instead of forcing it into another one."""
    got = [x for x in named_customers(f"for {name}", encoder) if x[1].lower() in name.lower() or x[2] == "meaning"]
    if not got:
        got = named_customers(f"for {name}", encoder)
    return (got[0][0], got[0][2]) if got else None


# --------------------------------------------------------------------------------------------- the owner's own types
# 2026-12-19 (refinement): a customer type in the owner's own words still drives the search for businesses. The map
# knows businesses by kind (tags) and by name, so a type no Solwise category covers is searched by the words a business
# of that kind puts in its name ("Solar farm operators" finds "Valley Solar Farm LLC"). Words that say nothing about the
# kind ("operators", "companies", "local") are left out; a type with nothing left cannot be searched, and says so.
_ROLE_WORDS = set("""operator operators company companies business businesses owner owners firm firms service services
provider providers organization organizations organisation organisations office offices people person clients client
customers customer agency agencies group groups team teams manager managers management local small large big medium
commercial independent professional professionals private public new other various all any kind kinds type types
place places site sites shop shops store stores the and for with who that our your their of in on at by""".split())
_TOO_BROAD = set("""green good best great quality family home homes care health service help community city county
national global international general modern smart premium luxury eco friendly""".split())


@dataclass(frozen=True)
class CustomSearch:
    """How one of the owner's own customer types is searched: ``terms`` are business-name words (empty when it cannot
    be searched), ``reason`` says why not, ``alternatives`` are Solwise types worth choosing instead."""
    name: str
    terms: tuple[str, ...] = ()
    reason: str = ""
    alternatives: tuple[str, ...] = ()

    @property
    def searchable(self) -> bool:
        return bool(self.terms)


def _singular_word(w: str) -> str:
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("ouses"):   # 2026-12-21: "warehouses" is "warehouse", so "Valley Warehouse" is found by name
        return w[:-1]
    if w.endswith(("ses", "xes", "ches", "shes")):
        return w[:-2]
    return w[:-1] if w.endswith("s") and not w.endswith("ss") and len(w) > 3 else w


def name_pattern(term: str) -> str:
    """The business-name pattern for one term: its words in order, the last one singular or plural. Letters, digits,
    spaces, "s?" and "(y|ies)" only, so it is safe in the map service's quoted regex and in Python's."""
    words = term.split()
    if not words:
        return ""
    last = words[-1]
    last = f"{last[:-1]}(y|ies)" if last.endswith("y") and len(last) > 3 else f"{last}s?"
    return " ".join([*words[:-1], last])


def custom_search(name: str) -> CustomSearch:
    """2026-12-19: the search for one customer type in the owner's own words."""
    words = [w for w in re.findall(r"[a-z0-9]+", str(name or "").lower())]
    core = [_singular_word(w) for w in words if w not in _ROLE_WORDS and len(w) >= 3]
    alternatives = _alternatives(name)
    if not core:
        return CustomSearch(name, (), "it names no kind of business (words like \"companies\" or \"owners\" match any "
                            "business name)", alternatives)
    if len(core) == 1 and (core[0] in _TOO_BROAD or len(core[0]) < 4):
        return CustomSearch(name, (), f'"{core[0]}" is too general to find businesses by name', alternatives)
    return CustomSearch(name, (" ".join(core[:3]),), "", alternatives)


def _alternatives(name: str) -> tuple[str, ...]:
    """Up to three Solwise types that share a word with ``name`` (searchable ones first); the meaning match on the
    customers page can find more."""
    weak = {"center", "centre", "shop", "store", "house", "hall", "room", "studio", "supply"}
    own = {_singular_word(w) for w in re.findall(r"[a-z]+", str(name or "").lower()) if w not in _ROLE_WORDS and len(w) >= 4}
    own -= weak
    scored = []
    for c in categories().values():
        words = {_singular_word(w) for w in re.findall(r"[a-z]+", " ".join((c.label, *c.synonyms)).lower())}
        shared = len(own & words)
        if shared:
            scored.append((-shared, not c.searchable, c.label, c.key))
    return tuple(k for *_, k in sorted(scored)[:3])


def _semantic_order(weak: list[Suggestion], text: str, encoder: Callable[[list[str]], Any]) -> list[Suggestion]:
    """Compare the work with the specific buyer's operating need, within tentative suggestions only."""
    from gambit.outreach.proposal_semantic import similarities
    try:
        scores, = similarities(encoder, [f"{s.label}: {s.reason}" for s in weak], [text])
    except Exception:
        return weak
    return [s for _, s in sorted(zip(scores, weak), key=lambda pair: -pair[0])]


_DOWNGRADE = {"strong": "related", "related": "explore", "explore": "explore"}


def suggest(service_name: str, text: str, *, excluded: Iterable[str] = (), dismissed: Iterable[str] = (),
            chosen: Iterable[str] = (), customer_types: Iterable[str] = (), avoid: Iterable[str] = (),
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
    named: set[str] = set()
    text = text.replace("’", "'")
    positive = _unnegated(text)
    ruled_out = {k for m in _NEGATION.finditer(text) for k, _, _ in named_customers(m.group(1))}
    for term in avoid:
        ruled_out.update(k for k, _, _ in named_customers(term))
    # Apply "only" to one segment, without treating "commercial and
    # residential work only" as two mutually exclusive requirements.
    exclusive = re.search(r"\b(commercial|business|b2b|residential|households?|homeowners?)"
                          r"(?:\s+(?!and\b|or\b)\w+){0,2}[ -]+only\b", positive, re.I)
    only = re.search(r"\bonly (commercial|residential)\b", positive, re.I) or exclusive
    segment = only[1].lower() if only else ""
    if re.search(r"\b(?:commercial (?:and|or|&) residential|residential (?:and|or|&) commercial)\b", positive, re.I):
        segment = ""
    if segment in {"commercial", "business", "b2b"}:
        ruled_out.add("homeowners")
    residential_only = segment in {"residential", "homeowner", "homeowners", "household", "households"}
    support: dict[str, set[str]] = {}
    scope = _norm(positive)
    needs = [n for n in _vocab()[2] if any(_has(scope, term) for term in n["terms"])]
    focus = {k for n in needs for k in n["buyers"]}
    phrases = customer_phrases(positive)
    direct = {k for phrase in phrases for k, _, _ in named_customers(phrase)}
    # Bare "office" can describe the provider's own work. Only treat it as an
    # audience after a buyer connector, never as a substring of "dental offices".
    offices = next((p for p in phrases if p.lower() in {"office", "offices"}), None)
    if offices:
        direct.add("office_buildings")

    # Buildings identify the site. The contracting party may be a property manager.
    audience = direct - {"office_buildings"}
    if residential_only:
        audience = {"homeowners"}
    if "office_buildings" in direct and not audience:
        audience = {"office_buildings", "property_managers"}

    def offer(s: Suggestion) -> None:
        old = best.get(s.category)
        if old is None or order[s.strength] < order[old.strength]:
            best[s.category] = s

    if offices:
        c = cats["office_buildings"]
        named.add(c.key)
        offer(Suggestion(c.key, c.label, "named", "You described offices as customers.", (offices,), "",
                         c.searchable, c.type, "named"))
    matches = read_service(text, encoder)
    service_words = {word for _, hits, how in matches if how == "words" for hit in hits for word in hit.split()}
    for key, words, how in named_customers(positive, encoder):
        # A provider's trade ("courier", "locksmith") need not be its buyer.
        if key not in direct and words in service_words:
            continue
        c = cats[key]
        if how == "named":
            named.add(key)
        reason = ("You described this kind of customer yourself." if how == "named" else
                  f'Closest Solwise customer type to "{words}", which you described. Check it fits.')
        confidence = {"named": "named", "meaning": "explore", "spelling": "related"}[how]
        offer(Suggestion(key, c.label, confidence, reason, (words,), "", c.searchable, c.type, how))
    if not direct and named and len(parts_of(positive)) == 1 and not (focus - named):
        # A specific single-offering audience such as "hotel photography" is
        # stronger evidence than all customers of the general photography family.
        audience = named.copy()
        if "office_buildings" in audience:
            audience.add("property_managers")
    for n in needs:
        evidence = tuple(term for term in n["terms"] if _has(scope, term))
        for key, reason in n["buyers"].items():
            c = cats[key]
            offer(Suggestion(key, c.label, n.get("strength", "strong"), reason, evidence, n["label"],
                             c.searchable, c.type))
    # Preserve independent offerings. A narrow need like refrigeration should not
    # suppress a second service like website design elsewhere in the description.
    independent: set[str] = set()
    offering_parts = [_norm(part) for part in parts_of(positive)[1:]]
    independent_parts = [part for part in offering_parts
                         if not any(_has(part, term) for n in needs for term in n["terms"])]
    for fam, hits, how in matches:
        out.families.append((fam.key, fam.label, how))
        separate = focus and how == "words" and any(_has(part, hit) for part in independent_parts for hit in hits)
        for key, strength, reason in fam.buyers:
            if separate:
                independent.add(key)
            c = cats[key]
            level = "explore" if how == "meaning" else _DOWNGRADE[strength] if how == "spelling" else strength
            if how == "words":
                support.setdefault(key, set()).add(fam.key)
            offer(Suggestion(key, c.label, level, reason, hits, fam.label, c.searchable, c.type, how))

    # Retain the editor's buyer order on ties. Multiple independent service families
    # provide support, but never outweigh the stated audience or an exclusion.
    def rank(s: Suggestion) -> tuple:
        return (s.category not in direct, s.category not in named, s.category not in focus,
                order[s.strength], -len(support.get(s.category, ())), s.how == "meaning")

    explicit_needs = {k for n in needs for k in n["buyers"]
                      if any(_has(_norm(ph), term) for ph in phrases for term in n["terms"])}
    for s in sorted(best.values(), key=rank):
        if s.category in excluded:
            out.excluded.append(s)
        elif s.category in ruled_out or s.category in chosen or (residential_only and s.customer_type != "household"):
            continue
        elif s.category in dismissed:
            out.dismissed.append(s)
        elif types and s.customer_type not in types and s.category not in named:
            out.other_types.append(s.label)
        elif audience and s.category not in audience | named | explicit_needs:
            continue
        elif focus and s.category not in focus | named | independent:
            continue
        else:
            out.items.append(s)
    weak = [s for s in out.items if s.how == "meaning"]
    strong = [s for s in out.items if s.how != "meaning"]
    if weak:
        if encoder is not None and len(weak) > 1:
            weak = _semantic_order(weak, positive, encoder)
        # Leave room for a distinct offering identified by meaning, behind any explicit buyers.
        split = max(sum(s.strength in ("named", "strong") for s in strong), FIRST_SHOWN - 1)
        out.items = strong[:split] + weak[:1 if strong else 3] + strong[split:]
    if not direct and not focus and not named and not chosen:
        questions = {
            "cleaning": "Which properties do you clean? For example, homes, offices, clinics or commercial kitchens.",
            "equipment_repair": "What equipment do you repair, and where is it used?",
            "commercial_hvac": "Do you serve homes, commercial buildings or both?",
            "photography": "What do you photograph, and who usually hires you?",
        }
        if len(out.families) == 1 and not re.search(r"\b(commercial|residential)\b", positive, re.I):
            out.question = questions.get(out.families[0][0], "")
        if weak and not strong:
            out.question = out.question or "Who usually hires you, and what do you deliver for them?"

    if not out.families and not best:
        out.question = "What do you deliver, and who normally pays for it?"
        out.needs_input = True
        out.note = ("Solwise could not tell from this description who usually buys it. Add a few words about the work "
                    "(for example what you deliver and for whom), or pick or type your customers below.")
    elif not needs and out.families and all(how != "words" for _, _, how in out.families):
        out.note = "These suggestions come from similar wording, not an exact match. Check each one before you accept it."
    return out


def all_categories() -> list[Category]:
    return sorted(categories().values(), key=lambda c: (c.type != "business", c.label))

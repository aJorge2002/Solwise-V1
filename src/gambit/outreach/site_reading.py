"""What a business says it is, from its own pages, without AI (2026-12-21).

A site states its name, what it does and who it serves in the parts written for search engines: its structured data, its
page description and its title. Body text and menus name clients, features and form choices, so a single word there
("market", "restaurants") says nothing about who buys. Page text is untrusted: a sentence aimed at the reader ends the
reading of that text, and nothing here is used in an email until the owner approves it."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

from gambit.outreach import buyer_recommend as rec
from gambit.outreach.buyers import state_code
from gambit.outreach.htmlparse import INJECTION_RE, Page, sentences

_SPLIT = re.compile(r"\s*[|·•»]\s*|\s+[-–—:]\s+")
_ORG = re.compile(r"(?:Organization|Business|Service|Store|Corporation|Agency|Contractor|Restaurant|Office|Dentist|Attorney)$")
_PLACE_TAIL = re.compile(r"\s+(?:in|near|across|throughout|serving|based in)\s+(?:the\s+)?[A-Z].*$")
_ORG_TAIL = re.compile(r"\s+(?:agency|company|firm|studio|contractors?|business|experts?|specialists?)$", re.I)
_ONLINE = re.compile(r"\b(?:software|saas|platform|app|apps|online|workspace|virtual|remote|e-?commerce|digital product)\b", re.I)
_LOCAL = re.compile(r"\b(?:roof|plumb|hvac|heating|cooling|electric(?:al|ian)|clean|janitor|landscap|lawn|paint|remodel|floor|pest|pool|"
                    r"paving|concrete|fenc|gutter|window|carpet|moving|movers|locksmith|handyman|repair|catering|security guard)", re.I)
MAX_BUYERS = 4
MAX_SERVICE = 100


def _clean(text: Any, limit: int = 600) -> str:
    out = []
    for s in sentences(" ".join(str(text or "").split())[:limit]):
        if INJECTION_RE.search(s):
            break
        out.append(s)
    return " ".join(out)


def _things(data: Any, depth: int = 0) -> Iterator[dict[str, Any]]:
    """Every object in a page's structured data, outermost first."""
    if depth > 6:
        return
    if isinstance(data, dict):
        yield data
        for v in data.values():
            yield from _things(v, depth + 1)
    elif isinstance(data, list):
        for v in data[:50]:
            yield from _things(v, depth + 1)


def _types(thing: dict[str, Any]) -> list[str]:
    kind = thing.get("@type")
    return [str(k) for k in (kind if isinstance(kind, list) else [kind])]


def _organizations(pages: list[Page]) -> list[dict[str, Any]]:
    return [t for p in pages for t in _things(p.jsonld) if any(_ORG.search(k) for k in _types(t))]


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _is_domain(name: str, page: Page) -> bool:
    labels = (urlsplit(page.url).hostname or "").removeprefix("www.").split(".")
    host, short = _squash(labels[0]), _squash(name)
    return len(short) >= 3 and len(host) >= 3 and (short in host or host in short)


def _parts(page: Page) -> list[str]:
    return [x for x in (_clean(p, 160) for p in _SPLIT.split(page.title or "")) if x]


def name(pages: list[Page]) -> str:
    if not pages:
        return ""
    home = pages[0]
    parts = _parts(home)
    first = [_clean(t.get("name"), 120) for t in _organizations([home])] + [_clean(home.site_name, 120)]
    options = [x for x in [*first, *parts] if x]
    matching = [x for x in options if _is_domain(x, home) and len(x) <= 60]
    if matching:
        return matching[0]
    heading = home.blocks[0].heading if home.blocks else ""
    return (options or [_clean(heading, 120)])[0]


def descriptions(pages: list[Page]) -> list[str]:
    """The business's own one paragraph about itself, structured data first, home page only."""
    home = pages[:1]
    texts = [_clean(t.get("description")) for t in _organizations(home)] + [_clean(p.description) for p in home]
    return list(dict.fromkeys(t for t in texts if t))


def _known(text: str) -> bool:
    return any(how == "words" for _, _, how in rec.read_service(text))


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if len(text) > 1 and not text[1].isupper() else text


def _short(text: str) -> str:
    text = _PLACE_TAIL.sub("", re.split(r"[.:;!?]|,\s|\s(?:that|which|who|where)\s", text, maxsplit=1)[0]).strip(" ,-")
    if " for " not in text:
        text = _ORG_TAIL.sub("", text)
    if len(text) > MAX_SERVICE:
        text = text[:MAX_SERVICE].rsplit(" ", 1)[0]
    return _lower_first(text)


def service(pages: list[Page], business: str) -> str:
    """What it sells in a few words: "X is ...", else the title part that names a service, else the page description."""
    if not pages:
        return ""
    says = re.compile(rf"^{re.escape(business)}\s+(?:is|are)\s+(?:an?\s+|the\s+|your\s+)?(.+)", re.I) if business else None
    about = descriptions(pages)
    for text in about:
        m = says.match(text) if says else None
        if m:
            got = _short(m[1])
            if " for " in got or _known(got) or _ONLINE.search(got):
                return got
    others = [p for p in _parts(pages[0]) if _squash(p) != _squash(business)]
    for text in [*others, *(sentences(t)[0] for t in about if sentences(t))]:
        if _known(text):
            return _short(text)
    if "|" in (pages[0].title or "") and others:   # the usual "Name | what we do", in words Solwise does not know
        return _short(others[0])
    return ""


def buyers(pages: list[Page], business: str, sells: str) -> tuple[list[str], str]:
    """Kinds of business to look for, and how they were found: "named" (the site says it serves them), "service" (who
    usually buys this) or ""."""
    from gambit.outreach import own_words
    if not pages:
        return [], ""
    home = pages[0]
    about = descriptions(pages)
    for texts in (about, [home.title, *(b.heading for b in home.blocks[:4])]):
        named: list[str] = []
        for text in texts:
            for phrase in rec.customer_phrases(_clean(text)):
                if own_words.read([phrase]).categories and phrase.lower() not in {x.lower() for x in named}:
                    named.append(phrase)
        if named:
            return named[:MAX_BUYERS], "named"
    if not sells or not _known(sells):
        return [], ""
    kinds = rec.categories()
    usual = [s.category for s in rec.suggest(business, sells).items if s.strength == "strong" and s.searchable and s.how == "words"]
    return [kinds[k].label for k in usual[:MAX_BUYERS]], "service" if usual else ""


def home_place(pages: list[Page]) -> str:
    """The town a business gives as its address in its structured data ("Boulder, CO"), or ""."""
    for thing in _things([p.jsonld for p in pages]):
        town, state = _clean(thing.get("addressLocality"), 60), state_code(str(thing.get("addressRegion") or ""))
        if town and state and re.fullmatch(r"[A-Za-z .'-]+", town):
            return f"{town}, {state}"
    return ""


def sold_online(sells: str) -> bool:
    return bool(_ONLINE.search(sells or ""))


def needs_a_place(sells: str) -> bool:
    """Work done at the customer's own building: a nationwide search would find buyers it cannot serve."""
    return bool(_LOCAL.search(sells or "")) and not sold_online(sells)

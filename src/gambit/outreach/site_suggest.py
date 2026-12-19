"""Suggestions from the owner's own website for their business profile (2026-12-19, business profiles refinement).

Only when the owner presses "Read my website": the same safe reader as the rest of Solwise (robots.txt, public
addresses only, at most ``site_learning.MAX_PAGES`` pages, sentences that read like instructions dropped). Nothing here
calls a model or a paid service: services are found by Solwise's own service vocabulary, specialties are the site's own
short headings and lines, and supporting facts are sentences quoted word for word from the site. Nothing is saved
here: the owner ticks what fits, and facts are saved Not approved, so they reach outreach only after Approve.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

MAX_SERVICES = 5
MAX_SPECIALTIES = 10
MAX_FACTS = 8
MAX_QUOTE = 240

# sentences worth offering as a supporting fact: experience, credentials, track record, who they work with
FACT_RE = re.compile(r"\b(?:since (?:19|20)\d\d|(?:\d+|over \d+|more than \d+)\+? years?|founded|established|"
                     r"licen[cs]ed|certified|accredited|insured|bonded|award|member of|"
                     r"(?:over |more than )?\d[\d,]*\+? (?:projects|clients|customers|businesses|homes|buildings|sites|"
                     r"installations|companies|organizations|schools|events|jobs))\b", re.I)
_NOT_A_FACT = re.compile(r"\b(?:cookie|privacy|terms of|copyright|all rights|subscribe|newsletter|click|login|sign in)\b", re.I)


@dataclass
class Suggested:
    text: str
    quote: str
    url: str
    family: str = ""


@dataclass
class SiteSuggestions:
    pages: list[str] = field(default_factory=list)
    services: list[Suggested] = field(default_factory=list)
    specialties: list[Suggested] = field(default_factory=list)
    facts: list[Suggested] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.services or self.specialties or self.facts)


def _lines(page: Any) -> list[tuple[str, bool, str]]:
    """(text, is_heading, the heading it sits under) for each heading and line of a page, without sentences that read
    like instructions."""
    from gambit.automations.site_learning import _clean
    out: list[tuple[str, bool, str]] = []
    for b in getattr(page, "blocks", []) or []:
        h = _clean(" ".join(str(b.heading or "").split()))
        if h:
            out.append((h, True, h))
        for line in b.lines:
            c = _clean(" ".join(str(line).split()))
            if c:
                out.append((c, False, h))
    return out


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def suggest(pages: list[Any]) -> SiteSuggestions:
    """What the pages suggest for the profile. Every suggestion quotes the page it came from."""
    from gambit.outreach import buyer_recommend as rec
    out = SiteSuggestions(pages=[p.url for p in pages])
    rows = [(text, heading, p.url) for p in pages for text, heading, _ in _lines(p)]
    under = {(text, p.url): above for p in pages for text, heading, above in _lines(p) if not heading}
    corpus = rec._norm(" ".join(t for t, _, _ in rows))
    scored = []
    for fam in rec.families():
        hits = [w for w in fam.words if rec._has(corpus, w)]
        if hits:
            scored.append((-len(hits), fam.label, fam, hits))
    names_seen: set[str] = set()
    for _, _, fam, hits in sorted(scored, key=lambda x: (x[0], x[1]))[:MAX_SERVICES]:
        heading = next(((t, u) for t, h, u in rows if h and len(t.split()) <= 8
                        and any(rec._has(rec._norm(t), w) for w in hits)), None)
        line = next(((t, u) for t, _, u in rows if any(rec._has(rec._norm(t), w) for w in hits)), ("", ""))
        name = heading[0] if heading else fam.label
        if name.lower() in names_seen:
            continue
        names_seen.add(name.lower())
        quote, url = heading if heading else line
        out.services.append(Suggested(name[:80], quote[:MAX_QUOTE], url, fam.label))
    words = [w for _, _, _, hits in scored for w in hits]
    seen = set(names_seen)
    service_headings = {s.text.lower() for s in out.services}
    for text, heading, url in rows:
        n = len(text.split())
        # a short line naming a service word, or any short item listed under a heading that is a suggested service
        listed = not heading and under.get((text, url), "").lower() in service_headings
        if 2 <= n <= 7 and text.lower() not in seen and not text.endswith(".") and not _NOT_A_FACT.search(text) \
                and (listed or any(rec._has(rec._norm(text), w) for w in words)):
            seen.add(text.lower())
            out.specialties.append(Suggested(text.strip(" .:-")[:80], text[:MAX_QUOTE], url))
            if len(out.specialties) >= MAX_SPECIALTIES:
                break
    facts_seen: set[str] = set()
    for text, heading, url in rows:
        if heading:
            continue
        for s in _sentences(text):
            if 20 <= len(s) <= MAX_QUOTE and FACT_RE.search(s) and not _NOT_A_FACT.search(s) and s.lower() not in facts_seen:
                facts_seen.add(s.lower())
                out.facts.append(Suggested(s, s, url))
        if len(out.facts) >= MAX_FACTS:
            break
    out.facts = out.facts[:MAX_FACTS]
    return out


def read(fetcher_factory: Callable[[str], Any], website: str) -> SiteSuggestions:
    """Read the owner's own website (on their press only) and return suggestions. Raises site_learning.NotLearned."""
    from gambit.automations.site_learning import read_site
    return suggest(read_site(fetcher_factory, website))


def clean_website(value: Any) -> str:
    """A website address as the owner typed it, checked: "" when empty. Raises ValueError for anything else."""
    url = " ".join(str(value or "").split())[:200]
    if not url:
        return ""
    if "://" not in url:
        url = "https://" + url
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?::\d{2,5})?(?:/[^\s<>\"']*)?", url):
        raise ValueError("Write the website as an address, such as example.com.")
    return url

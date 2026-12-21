"""Buyers described in the owner's own words, read as a search of Solwise's business list (2026-12-21).

"Other (describe them)" has no map tags, so a free search for it searched nothing and still said "0 found on
OpenStreetMap". Each phrase is now read the way the business profile reads customer types: a Solwise category when one
is named, else the words a business of that kind puts in its name. A phrase that names no kind of business ("local")
is left out and said, never searched silently. No model, no cost."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from gambit.outreach import buyer_recommend as rec
from gambit.outreach.buyers import RunInputs

# Everyday names for a category that its own label and synonyms do not hold ("roofing", "SEO agencies"). Whole phrases
# only, so "staffing agencies" keeps its own category. Kept here, not in buyer_vocab.json: there a bare "plumbing" also
# describes what the owner sells, here it can only be a buyer.
_SERVICE_TRADES = ("hvac_contractors", "plumbing_companies", "electricians", "roofers", "landscapers", "specialty_trades")
_PHRASES: dict[tuple[str, ...], tuple[str, ...]] = {
    ("service", "home service", "home services", "contractors", "trades"): _SERVICE_TRADES,
    ("agencies", "agency", "ad", "advertising", "marketing", "digital", "digital marketing", "creative", "seo", "web",
     "web design", "website design", "design", "branding", "social media", "pr", "public relations"): ("marketing_agencies",),
    ("consulting",): ("consultancies",),
    ("saas", "software", "tech", "technology", "it", "it services"): ("it_companies",),
    ("hvac", "heating and cooling", "air conditioning"): ("hvac_contractors",),
    ("plumbing",): ("plumbing_companies",),
    ("electrical",): ("electricians",),
    ("roofing",): ("roofers",),
    ("landscaping", "lawn care"): ("landscapers",),
    ("construction", "remodeling"): ("builders",),
    ("dental",): ("dental_offices",),
    ("medical", "healthcare"): ("medical_practices",),
    ("law", "legal"): ("law_firms",),
    ("accounting", "bookkeeping", "tax"): ("accounting_firms",),
    ("insurance",): ("insurance_agencies",),
    ("real estate",): ("real_estate_agencies",),
    ("property management",): ("property_managers",),
    ("staffing", "recruiting"): ("staffing_agencies",),
    ("photographers", "photography"): ("photo_studios",),
    ("movers", "moving"): ("logistics_companies",),
    ("fitness",): ("fitness_studios",),
    ("retail", "retailers"): ("independent_retailers",),
}
_GROUPS = {name: keys for names, keys in _PHRASES.items() for name in names}
# Words that say how big or near a buyer is, and what an organization is called: "small SEO agencies" is "seo".
_SIZE = re.compile(r"^(?:(?:local|small|large|independent|professional|solo|boutique|growing)\s+)+")
_ORG = re.compile(r"\s+(?:business(?:es)?|compan(?:y|ies)|firms?|agenc(?:y|ies)|studios?|offices?|practices?|contractors?)$")


def _everyday(plain: str) -> tuple[str, ...]:
    short = _SIZE.sub("", plain)
    return _GROUPS.get(short) or _GROUPS.get(_ORG.sub("", short)) or ()


@dataclass(frozen=True)
class Reading:
    categories: tuple[str, ...] = ()
    terms: tuple[str, ...] = ()       # words searched for in business names
    left_out: tuple[str, ...] = ()    # phrases that name no kind of business

    @property
    def searchable(self) -> bool:
        return bool(self.categories or self.terms)

    @property
    def text(self) -> str:
        return ", ".join([*(rec.category_label(k) for k in self.categories), *(f'names with "{t}"' for t in self.terms)])


def read(words: Iterable[str]) -> Reading:
    cats: list[str] = []
    terms: list[str] = []
    left: list[str] = []
    for word in words:
        plain = " ".join(word.lower().replace("-", " ").split())
        named = rec.named_customers(word) or rec.named_customers(plain)   # Solwise's own names first
        keys = [k for k, _, _ in named if rec.categories()[k].searchable] or _everyday(plain)
        if keys:
            cats += [k for k in keys if k not in cats]
            continue
        own = rec.custom_search(plain)
        if own.searchable:
            terms += [t for t in own.terms if t not in terms]
        else:
            left.append(word)
    return Reading(tuple(cats), tuple(terms), tuple(left))


def resolve(inputs: RunInputs) -> RunInputs:
    """``inputs`` with its buyer words turned into what each place is searched for. A picked kind, a profile search and
    a search with no place on the map (Anywhere) are unchanged, and so are words that name no kind of business."""
    if inputs.buyer_kind != "other" or inputs.categories or inputs.plan or inputs.anywhere:
        return inputs
    got = read(inputs.extra_words)
    if not got.searchable:
        return inputs
    return replace(inputs, categories=got.categories,
                   plan=tuple((place, got.categories, got.terms) for place in (*inputs.cities, *inputs.zips)))

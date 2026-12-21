"""Buyers described in the owner's own words, read as a search of Solwise's business list (2026-12-21).

"Other (describe them)" has no map tags, so a free search for it searched nothing and still said "0 found on
OpenStreetMap". Each phrase is now read the way the business profile reads customer types: a Solwise category when one
is named, else the words a business of that kind puts in its name. A phrase that names no kind of business ("local")
is left out and said, never searched silently. No model, no cost."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from gambit.outreach import buyer_recommend as rec
from gambit.outreach.buyers import RunInputs

# Phrases people use for a group of categories. Whole phrases only, so "staffing agencies" keeps its own category.
_SERVICE_TRADES = ("hvac_contractors", "plumbing_companies", "electricians", "roofers", "landscapers", "specialty_trades")
_GROUPS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(("agencies", "agency"), ("marketing_agencies",)),
    **dict.fromkeys(("service businesses", "service business", "local service businesses", "home services",
                     "home service businesses", "home service companies", "contractors", "trades"), _SERVICE_TRADES),
}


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
        keys = _GROUPS.get(plain) or [k for k, _, _ in rec.named_customers(word) or rec.named_customers(plain)
                                      if rec.osm_filters((k,))]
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

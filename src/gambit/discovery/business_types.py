"""Turn what an analyst types into one of the supported OpenStreetMap categories.

This is a fixed lookup, not a search. Typed text is tidied (case, accents, spacing, a plural last
word) and compared with an approved list of names. There is no fuzzy matching, no substring
matching and no AI: a name that is not on the list is refused, never guessed. For example
"Yoga studios" is not a synonym for fitness, because OpenStreetMap tags yoga studios differently
from gyms, so it is reported as unsupported.

The result is always a key of ``overpass.CATEGORIES`` (or ``None``). Typed text never reaches the
Overpass query: the query is built only from the category and area that these keys select.
"""

from __future__ import annotations

import re
import unicodedata

from gambit.discovery import overpass

UNSUPPORTED_MESSAGE = "Solwise doesn't support this business type yet. Try one of the available categories."
MISSING_MESSAGE = "Enter a business type to search for."

# Approved names for each category. Each one is the category's own label or a common name for the
# kinds of places the category's OpenStreetMap tags already cover (see overpass.CATEGORIES).
# Anything broader or different (yoga, pilates, bakery, ...) is deliberately absent.
_ALIASES: dict[str, tuple[str, ...]] = {
    "cafe": ("cafe", "coffee shop", "coffeehouse", "coffee house"),
    "fitness": ("fitness", "fitness facility", "fitness center", "fitness centre", "gym"),
    "restaurant": ("restaurant", "fast food", "food service"),
    "retail": (
        "retail", "retail store", "retail shop", "shopping", "clothing store", "clothing shop",
        "clothes store", "clothes shop", "convenience store", "supermarket", "gift shop",
    ),
    "beauty": ("beauty", "beauty salon", "hair salon", "hairdresser", "salon", "spa"),
    # Service categories. Only words that clearly mean the category are listed. Left out on purpose because
    # they could mean something else: "cleaner(s)" and "dry cleaning" (a different OSM tag), "mechanic" and
    # "garage", "painter" and "painting" (an artist?), "vet" (veteran?), "contractor", "handyman".
    "plumbing": ("plumber", "plumbing", "plumbing contractor", "plumbing service", "plumbing company"),
    "electrical": ("electrician", "electrical", "electrical contractor", "electrical service", "electrical company"),
    "roofing": ("roofer", "roofing", "roofing contractor", "roofing company"),
    "hvac": ("hvac", "hvac contractor", "hvac service", "heating and cooling", "heating and air conditioning", "air conditioning"),
    "auto_repair": ("auto repair", "auto repair shop", "car repair", "auto mechanic", "car mechanic"),
    "cleaning": ("cleaning", "cleaning service", "cleaning company", "commercial cleaning", "janitorial", "window cleaning", "building cleaning"),
    "landscaping": ("landscaping", "landscaper", "landscape gardener", "gardener", "gardening", "landscaping company", "landscape designer"),
    "accounting": ("accountant", "accounting", "accounting service", "accounting firm", "cpa"),
    "house_painting": ("house painting", "house painter", "painting contractor", "painting company", "painting service", "residential painting", "commercial painting"),
    "dentist": ("dentist", "dental", "dental office", "dental clinic", "dental practice", "dentistry"),
    "veterinary": ("veterinarian", "veterinary", "veterinary clinic", "vet clinic", "animal hospital"),
    "law_office": ("lawyer", "attorney", "law firm", "law office", "legal service"),
}

# Names offered as suggestions besides each category's label. Every one of them resolves.
_COMMON_NAMES = ("Coffee shops", "Gyms", "Restaurants", "Retail stores", "Hair salons", "Plumbers", "Electricians", "Roofers", "Accountants", "Lawyers")


def normalize(text: str | None) -> str:
    """Lower-case, accent-free text with symbols and runs of spaces reduced to single spaces."""
    decomposed = unicodedata.normalize("NFKD", (text or "").replace("&", " and "))
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain.casefold()).split())


def _singular(text: str) -> str:
    """The same text with only its last word made singular (restaurants -> restaurant)."""
    head, space, word = text.rpartition(" ")
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith(("sses", "shes", "ches", "xes")):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss") and len(word) > 2:
        word = word[:-1]
    return head + space + word


def _build_lookup() -> dict[str, str]:
    lookup: dict[str, str] = {}
    for key, names in _ALIASES.items():
        if key not in overpass.CATEGORIES:  # a name can only point at a category that exists
            continue
        for name in (overpass.CATEGORIES[key].label, *names):
            lookup[normalize(name)] = key
    return lookup


_LOOKUP = _build_lookup()


def resolve(text: str | None) -> str | None:
    """The category key for what was typed, or None when it is not an approved name."""
    cleaned = normalize(text)
    if not cleaned:
        return None
    return _LOOKUP.get(cleaned) or _LOOKUP.get(_singular(cleaned))


# The head words of each category: what a person would type to mean it. Used only to OFFER a category when a
# search finds nothing ("Did you mean ...?"), never to search one silently. Ambiguous words such as "painter",
# "mechanic" and "vet" are here on purpose: offering them is safe, auto-searching them is not.
_HEAD_WORDS: dict[str, tuple[str, ...]] = {
    "cafe": ("cafe", "coffee"), "fitness": ("gym", "fitness"), "restaurant": ("restaurant",), "retail": ("retail",),
    "beauty": ("salon", "hairdresser", "barber", "beauty"),
    "plumbing": ("plumber", "plumbing"), "electrical": ("electrician", "electrical"), "roofing": ("roofer", "roofing"),
    "hvac": ("hvac",), "auto_repair": ("mechanic",), "cleaning": ("cleaning", "janitorial"),
    "landscaping": ("landscaping", "landscaper", "gardener", "gardening"), "accounting": ("accountant", "accounting"),
    "house_painting": ("painter", "painting"), "dentist": ("dentist", "dental", "dentistry"),
    "veterinary": ("veterinarian", "veterinary", "vet"), "law_office": ("lawyer", "attorney"),
}
_MAX_SIMILAR = 3


def _edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i]
        for j, cb in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _matches_head(token: str, head: str) -> bool:
    if token == head:
        return True
    if len(token) >= 4 and head.startswith(token):  # "plumb" -> plumber
        return True
    if len(token) >= 5 and len(head) >= 5:  # a one- or two-letter slip in a longer word
        return _edit_distance(token, head) <= (1 if len(token) < 8 else 2)
    return False


def similar_categories(text: str | None) -> list[str]:
    """Up to three category keys a typed phrase plausibly means (a head word, a prefix or a small typo of one),
    in menu order. Empty for gibberish, generic words and trades Gambit does not map."""
    tokens = [token for token in normalize(text).split() if len(token) >= 3]
    found = [
        key for key, heads in _HEAD_WORDS.items()
        if key in overpass.CATEGORIES and any(_matches_head(token, head) for token in tokens for head in heads)
    ]
    return found[:_MAX_SIMILAR]


def supported_labels() -> list[str]:
    """The category labels, in menu order, for telling people what they can search for."""
    return [category.label for category in overpass.CATEGORIES.values()]


def suggestions() -> list[str]:
    """Names shown in the type-ahead list: every category label, then a few common names."""
    names = [*supported_labels(), *_COMMON_NAMES]
    return list(dict.fromkeys(names))

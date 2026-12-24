"""Run inputs and the fixed list of buyer kinds (2026-11-21).

Each kind maps to OpenStreetMap tags (discovery) and keyword tables (qualification). No model is used to decide who is a
buyer: the user picks a kind and may add their own words."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

MAX_COUNT = 25
MAX_PLACES = 10
MAX_FIELD = 200


@dataclass(frozen=True)
class BuyerKind:
    key: str
    label: str
    osm_filters: tuple[tuple[str, str], ...]
    role_words: tuple[str, ...]   # email local parts that can act on the work
    page_words: tuple[str, ...]   # words that show the organization is this kind


def _kind(key: str, label: str, osm: tuple[tuple[str, str], ...], roles: str, words: str) -> BuyerKind:
    return BuyerKind(key, label, osm, tuple(roles.split()), tuple(words.split()))


_COMMON_ROLES = "owner manager office operations admin"
BUYER_KINDS: dict[str, BuyerKind] = {k.key: k for k in (
    _kind("property_managers", "Property managers", (("office", "property_management"), ("office", "estate_agent")),
          f"{_COMMON_ROLES} vendors vendor facilities maintenance procurement purchasing management propertymanagement",
          "property properties tenants leasing building buildings plaza portfolio commons"),
    _kind("restaurants", "Restaurants and cafes", (("amenity", "restaurant"), ("amenity", "cafe")),
          f"{_COMMON_ROLES} gm chef catering", "restaurant cafe menu dining kitchen"),
    _kind("medical_offices", "Medical and dental offices", (("amenity", "dentist"), ("amenity", "doctors"), ("amenity", "clinic")),
          f"{_COMMON_ROLES} practice frontoffice", "dental dentist clinic medical patients practice"),
    _kind("retail", "Retail stores", (("shop", "clothes"), ("shop", "gift"), ("shop", "hardware"), ("shop", "furniture")),
          f"{_COMMON_ROLES} store purchasing buyer", "store shop retail boutique"),
    _kind("professional_offices", "Professional offices", (("office", "lawyer"), ("office", "accountant"), ("office", "insurance"),
                                                           ("office", "financial")),
          f"{_COMMON_ROLES} firm", "law accounting insurance firm clients advisors"),
    _kind("trades", "Contractors and trades", (("craft", "plumber"), ("craft", "electrician"), ("craft", "hvac"),
                                               ("office", "construction_company"), ("craft", "roofer"), ("craft", "carpenter"),
                                               ("craft", "painter"), ("craft", "gardener"), ("craft", "builder"),
                                               ("craft", "tiler"), ("craft", "plasterer"), ("craft", "glaziery"),
                                               ("craft", "floorer"), ("craft", "handyman"), ("office", "contractor"),
                                               ("shop", "trade")),
          f"{_COMMON_ROLES} estimating projects dispatch", "contractor construction plumbing electrical projects"),
    _kind("gyms", "Gyms and studios", (("leisure", "fitness_centre"), ("leisure", "sports_centre")),
          f"{_COMMON_ROLES} studio membership", "gym fitness studio classes members"),
    _kind("schools", "Schools and childcare", (("amenity", "school"), ("amenity", "kindergarten"), ("amenity", "childcare")),
          f"{_COMMON_ROLES} principal director", "school students childcare preschool families"),
    _kind("other", "Other (describe them)", (), _COMMON_ROLES, ""),
)}

PROFILE_KIND = "profile"


def profile_kind(keys: tuple[str, ...], terms: tuple[str, ...] = ()) -> BuyerKind:
    """2026-12-19 (business profiles): a buyer kind made from the profile's chosen customer categories: their map tags,
    the common roles, and their names as the words that show an organization is one of them."""
    from gambit.outreach import buyer_recommend as rec
    cats = [rec.categories()[k] for k in keys if k in rec.categories()]
    names = [c.label for c in cats] + [t.capitalize() for t in terms]   # terms: the owner's own types (2026-12-19)
    label = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    words = " ".join(dict.fromkeys(w for c in cats for w in re.findall(r"[a-z]+", " ".join((c.label, *c.synonyms)).lower())
                                   if len(w) > 3))
    words = " ".join(dict.fromkeys([*words.split(), *(w for t in terms for w in t.split() if len(w) > 3)]))
    return BuyerKind(PROFILE_KIND, label or "Your chosen customers", rec.osm_filters(keys), tuple(_COMMON_ROLES.split()),
                     tuple(words.split()))


# 2026-12-13 (Leads first run): "What do you sell?" is the only question a first-time seller must answer, so the kind of
# buyer is read from their own words ("bookkeeping for restaurants", "label printers for retail stores") when they leave
# Search options alone. Words, not a model: no cost, and "" when nothing clearly names one kind.
_KIND_WORDS: dict[str, str] = {
    "property_managers": r"propert(?:y|ies)|apartment|landlord|hoa\b|leasing|building managers?",
    "restaurants": r"restaurants?|cafes?|caf\u00e9s?|coffee shops?|diners?|bakery|bakeries|bars?\b(?! (?:soap|codes?|stools?|charts?|exam))|food service",
    "medical_offices": r"dent(?:al|ists?)(?! labs?\b)|doctors?|clinics?|medical|chiropract\w*|physical therap\w*|optometr\w*|patients",
    "retail": r"retail|stores?\b|shops?\b(?! drawings?)|boutiques?",
    "professional_offices": r"law firms?|lawyers?|attorneys?|accountants?|accounting firms?|cpas?\b|insurance agen\w*|"
                            r"financial advisors?",
    "trades": r"trades?\b|contractors?|plumb\w*|hvac|electric(?:al|ians?)|roof\w*|landscap\w*|handyman|home services?|"
              r"garage doors?|pest control|pool service",
    "gyms": r"gyms?\b|fitness|(?<!photography )(?<!photo )(?<!recording )(?<!design )(?<!art )(?<!music )studios?\b|yoga|pilates|martial arts",
    "schools": r"schools?\b|preschools?|childcare|daycares?|tutoring centers?",
}


# "roofing", "i'm a plumber", "roof repair": the seller's own trade, never who they sell to (independent test, 2026-12-23: a roofer's
# search drafted emails to other roofers). A trade is the buyer after "for" or "serving", or when what is sold is for running one.
_TRADE_WORDS = _KIND_WORDS["trades"]
_FOR_THEM = re.compile(r"\b(?:for|serv(?:e|es|ing)|help(?:s|ing)?|sell(?:s|ing)? to|work(?:s|ing)? with|support(?:s|ing)?)\b(.*)$", re.I)
_RUN_ONE = r"(?:\s+\w+)?\s+(?:compan(?:y|ies)|business(?:es)?|contractors?|firms?|shops?|owners?|crews?|marketing|leads?|software|websites?|web design|seo|ads|advertising|bookkeeping|accounting|insurance|uniforms?|supplies|training|scheduling|answering|receptionist)\b"
_SELF = re.compile(r"^\W*(?:(?:i|we)(?:'m|\u2019m|'re|\u2019re| am| are| run| own| have)?|my|our)\s+(?:an?\s+|the\s+)?", re.I)
_FILLER = frozenset("a an the and or of in my our we i am are is run own local best affordable quality professional residential commercial small service services business company work works working shop studio firm inc llc co".split())


def _their_words(service: str) -> str:
    """The words of an offer that can say who buys it: those after "for", else all of them but the seller's own trade."""
    text = str(service or "")
    after = _FOR_THEM.search(text)
    if after and any(re.search(rf"\b(?:{words})", after.group(1), re.I) for words in _KIND_WORDS.values()):
        return after.group(1)
    if _SELF.match(text) and not after:   # "we run a yoga studio" is who they are
        text = re.sub(rf"\b(?:{'|'.join(_KIND_WORDS.values())})", " ", _SELF.sub("", text), count=1, flags=re.I)
    text = re.sub(rf"\b(?:{_TRADE_WORDS})\b(?!{_RUN_ONE})", " ", text, flags=re.I)
    rest = re.sub(rf"\b(?:{'|'.join(_KIND_WORDS.values())})\w*", " ", text, flags=re.I)
    return text if [w for w in re.findall(r"[a-z]+", rest.lower()) if w not in _FILLER] else ""   # a trade alone ("daycare", "law firm") is the seller


def guess_kind(service: str, extra: str = "") -> str:
    """The one kind of buyer the words name, or "" when they name none or several equally."""
    text = f"{_their_words(service)} {extra}"
    hits = {k: len(re.findall(rf"\b(?:{words})", text, re.I)) for k, words in _KIND_WORDS.items()}
    best = max(hits.values(), default=0)
    winners = [k for k, n in hits.items() if n == best and n]
    return winners[0] if len(winners) == 1 else ""


_ZIP_RE = re.compile(r"^\d{5}$")
# 2026-12-08 (owner: "any sort of business find their ideal clients, such as anyone making a startup"): a run need not
# be local. "Anywhere" (or online, nationwide, remote) searches the whole web: no map, no Google listings, no area check.
# 2026-12-08 (focus review): hidden from the form (still accepted when typed): the eval run found 0 of 3 startup leads,
# because the free need checks are built for local service businesses.
ANYWHERE = "Anywhere"
# 2026-12-08: "Fresno, CA" splits on the comma; "CA" is not a city. Before this fix it became a place of its own, so every
# California address counted as in the area (a Fountain Valley dentist became a Fresno lead).
US_STATES = {s.lower() for s in (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI "
    "SC SD TN TX UT VT VA WA WV WI WY DC").split()} | {
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida", "georgia",
    "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine", "maryland",
    "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada", "new hampshire",
    "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio", "oklahoma", "oregon",
    "pennsylvania", "rhode island", "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont",
    "virginia", "washington", "west virginia", "wisconsin", "wyoming"}
_CODES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR "
          "PA RI SC SD TN TX UT VT VA WA WV WI WY").split()
_NAMES = ("alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida", "georgia",
          "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine", "maryland",
          "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada",
          "new hampshire", "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio", "oklahoma",
          "oregon", "pennsylvania", "rhode island", "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont",
          "virginia", "washington", "west virginia", "wisconsin", "wyoming")
STATE_CODES = {**{c.lower(): c for c in (*_CODES, "DC")}, **dict(zip(_NAMES, _CODES))}


def state_code(text: str) -> str:
    """"California", "ca" or "CA." -> "CA"; anything else -> ""."""
    return STATE_CODES.get(re.sub(r"\s+", " ", str(text or "")).lower().strip(". "), "")


def split_place(place: str) -> tuple[str, str]:
    """A run place as (city, state code): "Escondido, CA" -> ("Escondido", "CA"); "Escondido" -> ("Escondido", "")."""
    head, sep, tail = str(place or "").rpartition(",")
    if sep and state_code(tail):
        return head.strip(), state_code(tail)
    return str(place or "").strip(), ""


ANYWHERE_WORDS = {"anywhere", "online", "remote", "everywhere", "worldwide"}
# 2026-12-13 (owner): Nationwide searches every business in Solwise's own business list (the map file), not the web.
# What that list covers is shown beside the option before a run (``local_places.coverage``).
NATIONWIDE = "Nationwide"
MAX_RESEARCH_DOLLARS = 6   # 2026-12-13: the most one search's paid research may spend (the run cap, RAISED_RUN_CAP_MICRO)
NATIONWIDE_WORDS = {"nationwide", "usa", "us", "united states", "all states"}


def _list(text: object, limit: int = MAX_PLACES, unique: bool = True) -> tuple[str, ...]:
    """Comma separated items. ``unique=False`` (2026-12-12) keeps repeats, for places: "Elk Grove, California,
    Roseville, California" needs its second "California"."""
    items = [i for i in (re.sub(r"\s+", " ", part).strip() for part in str(text or "")[:MAX_FIELD * 2].split(",")) if i]
    return tuple(dict.fromkeys(items) if unique else items)[:limit]


def _text(form: Mapping[str, object], name: str) -> str:
    return re.sub(r"\s+", " ", str(form.get(name) or "")).strip()[:MAX_FIELD]


@dataclass(frozen=True)
class RunInputs:
    service: str
    cities: tuple[str, ...]
    zips: tuple[str, ...]
    buyer_kind: str
    extra_words: tuple[str, ...]
    next_step: str
    count: int
    # 2026-12-13 (owner): paid AI research the user approved for this search, in micro-dollars; 0 is a free search
    # (the map and the businesses' own websites only). Older saved searches have none, so they stay free.
    research_budget: int = 0
    # 2026-12-19 (business profiles): customer categories chosen in the profile (keys of buyer_vocab.json). When set, the
    # map is searched for exactly these categories (``kind`` is built from them) and ``buyer_kind`` is "profile".
    categories: tuple[str, ...] = ()
    exclude_orgs: tuple[str, ...] = ()   # organizations the profile excludes (left out of the map results)
    # 2026-12-19 (refinement): what to search around each place, for services with different areas and the owner's own
    # customer types: (place, category keys, business-name terms). Empty: every place searches ``categories``.
    plan: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = ()

    def plan_for(self, place: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """The category keys and business-name terms searched around ``place``."""
        for where, keys, terms in self.plan:
            if where == place:
                return keys, terms
        return (self.categories, ()) if not self.plan else ((), ())

    @property
    def name_terms(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(t for _, _, terms in self.plan for t in terms))

    @property
    def anywhere(self) -> bool:
        return self.cities[:1] == (ANYWHERE,) and not self.zips

    @property
    def nationwide(self) -> bool:
        """Every business of this kind in Solwise's business list: no city, so no 25 mile area check."""
        return self.cities[:1] == (NATIONWIDE,) and not self.zips

    @property
    def no_area(self) -> bool:
        """No fixed area to check a business against (Anywhere or Nationwide)."""
        return self.anywhere or self.nationwide

    def names_city(self, city: str, state: str = "") -> bool:
        """True when ``city`` (with its state, when known) is one of this run's cities. A run city typed with its state
        ("Escondido, CA") matches "Escondido" alone or "Escondido, CA", never "Escondido" in another state."""
        name, code = re.sub(r"\s+", " ", str(city or "")).strip().lower(), state_code(state)
        if not name:
            return False
        for place in self.cities:
            run_name, run_code = split_place(place)
            if run_name.lower() == name and (not run_code or not code or run_code == code):
                return True
        return False

    @property
    def kind(self) -> BuyerKind:
        if self.categories or self.plan:
            return profile_kind(self.categories, self.name_terms)
        return BUYER_KINDS[self.buyer_kind]

    def as_dict(self) -> dict[str, object]:
        return {"service": self.service, "cities": list(self.cities), "zips": list(self.zips), "buyer_kind": self.buyer_kind,
                "extra_words": list(self.extra_words), "next_step": self.next_step, "count": self.count,
                **({"research_budget": self.research_budget} if self.research_budget else {}),
                **({"categories": list(self.categories)} if self.categories else {}),
                **({"exclude_orgs": list(self.exclude_orgs)} if self.exclude_orgs else {}),
                **({"plan": [[w, list(k), list(n)] for w, k, n in self.plan]} if self.plan else {})}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> RunInputs:
        return cls(str(data["service"]), tuple(data["cities"]), tuple(data["zips"]), str(data["buyer_kind"]),  # type: ignore[arg-type]
                   tuple(data["extra_words"]), str(data["next_step"]), int(data["count"]),  # type: ignore[arg-type]
                   int(data.get("research_budget") or 0),  # type: ignore[arg-type]
                   tuple(str(k) for k in data.get("categories") or ()),  # type: ignore[union-attr]
                   tuple(str(k) for k in data.get("exclude_orgs") or ()),  # type: ignore[union-attr]
                   tuple((str(w), tuple(map(str, k)), tuple(map(str, n)))
                         for w, k, n in data.get("plan") or ()))  # type: ignore[union-attr,misc]

    @classmethod
    def parse(cls, form: Mapping[str, object]) -> RunInputs:
        """Check the run form. Raises ValueError with a message for the user."""
        service = _text(form, "service")
        if not service:
            raise ValueError("Say which service you offer.")
        cities: list[str] = []
        zips = list(_list(form.get("zips")))
        anywhere, states = False, 0
        nationwide = _text(form, "scope").lower() == "nationwide"
        # 2026-12-12 (Leads): a state after a city ("Escondido, California") stays with that city as "Escondido, CA", so
        # two cities with the same name stay apart; before, the state was dropped
        for field_name in ("cities", "where"):   # round 2: one "Where" field; five digits is a ZIP code, else a city
            after_city = False
            for place in _list(form.get(field_name), limit=MAX_PLACES * 2, unique=False):   # a state may follow each
                low = place.lower().strip(". ")
                if field_name == "where" and low in ANYWHERE_WORDS:
                    anywhere, after_city = True, False
                    continue
                if field_name == "where" and low in NATIONWIDE_WORDS:
                    nationwide, after_city = True, False
                    continue
                if low in US_STATES:   # a state is not a place of its own ("Fresno, CA")
                    if after_city:
                        cities[-1] = f"{cities[-1]}, {state_code(low)}"
                    else:
                        states += 1
                    after_city = False
                    continue
                if place.isdigit() and not _ZIP_RE.match(place):   # 2026-12-08: "9340" is a mistyped ZIP, not a city
                    raise ValueError(f"{place} is not a ZIP code: ZIP codes have five digits.")
                after_city = not _ZIP_RE.match(place)
                (cities if after_city else zips).append(place)
        if anywhere:
            cities, zips = [ANYWHERE], []
        elif nationwide:
            cities, zips = [NATIONWIDE], []
        cities, zips = tuple(dict.fromkeys(cities))[:MAX_PLACES], tuple(dict.fromkeys(zips))[:MAX_PLACES]
        if any(not _ZIP_RE.match(z) for z in zips):
            raise ValueError("ZIP codes must be five digits, separated by commas.")
        if not cities and not zips:
            if states:
                raise ValueError("A whole state is too wide: add a city or ZIP code in it.")
            raise ValueError("Add at least one city or ZIP code.")
        kind = _text(form, "buyer_kind") or guess_kind(service, _text(form, "extra_words"))
        if kind not in BUYER_KINDS:
            raise ValueError("Say who buys it, such as restaurants or contractors, or pick a kind of buyer under "
                             "Search options.")
        extra = _list(form.get("extra_words"))
        if kind == "other" and not extra:
            raise ValueError("For Other, add words that describe the buyers you want.")
        next_step = _text(form, "next_step")
        if not next_step:
            raise ValueError("Say what next step you want, such as a short call.")
        raw = str(form.get("count") or "").strip()
        if not raw.isdigit() or not 1 <= int(raw) <= MAX_COUNT:
            raise ValueError(f"Choose between 1 and {MAX_COUNT} businesses ready to email.")
        budget = 0
        if _text(form, "research") == "1":   # 2026-12-13 (owner): paid research only when chosen, with its cap
            dollars = str(form.get("budget") or "").strip()
            if not dollars.isdigit() or not 1 <= int(dollars) <= MAX_RESEARCH_DOLLARS:
                raise ValueError(f"Say how much paid research may spend: 1 to {MAX_RESEARCH_DOLLARS} US dollars.")
            budget = int(dollars) * 1_000_000
        return cls(service, cities, zips, kind, extra, next_step, int(raw), budget)

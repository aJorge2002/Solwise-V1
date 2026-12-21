"""Where outreach candidates come from, and how a candidate's own pages are read (2026-11-21).

Live: OpenStreetMap listings of the buyer kind in each of the user's cities (through the existing ``discovery`` code), plus
OpenAI web search suggestions when configured. Demo: fictional fixture candidates and ``fixture://`` pages packaged with
the app. Either way a candidate is only a name and a website; its own pages are read with the safe fetcher (robots.txt,
public addresses only) before anything is decided."""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from gambit.outreach.buyers import BuyerKind, RunInputs
from gambit.outreach.htmlparse import Page, parse
from gambit.research.safe_fetch import FetchBlocked, FetchedPage

FOLLOW_RE = re.compile(r"contact|about|vendor|supplier|propert|portfolio|location|team|staff|our ?people|facilit|work with us",
                       re.I)
MAX_PAGES = 3
MAP_PAGE_SIZE = 60      # 2026-12-12 (Leads): listings asked for per place per page (page n asks for the nearest (n+1) x 60)
MAX_MAP_PAGES = 10      # the most map pages one run reads per place (600 listings), its bounded work limit
ZIP_RADIUS_MILES = 5   # a ZIP code run searches the map within this many miles of the ZIP's centre (one of RADIUS_CHOICES)
PRO_RADIUS_MILES = 25  # 2026-11-26 (Outreach Pro, owner): a pro run searches 25 miles around each ZIP or city
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Candidate:
    name: str
    website: str
    source: str   # openstreetmap | overture | openai_search | claude_search | fixture
    phone: str = ""     # from the map listing, when it has one (2026-11-23, prospect details)
    address: str = ""
    listing_url: str = ""   # 2026-11-25: the listing page a web search found it on (used when it has no website)
    rating: str = ""        # 2026-11-26: Google listing stars and review count (Places add on), else empty
    reviews: int = 0
    # 2026-12-19 (business profiles): why a profile search found it: category keys, "custom:<term>" for a business-name
    # match on the owner's own customer type, "place:<place>" for the place it was found around
    categories: tuple[str, ...] = ()
    # 2026-12-19 (contact intelligence): the map listing's position, used only to match public website records
    lat: float | None = None
    lon: float | None = None


def name_matches(term: str, name: str) -> bool:
    """2026-12-19: whether a business name holds one of the owner's own customer-type terms (singular or plural)."""
    from gambit.outreach.buyer_recommend import name_pattern
    return bool(re.search(r"\b" + name_pattern(term) + r"\b", name or "", re.I))


def domain_of(url: str) -> str:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def name_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def dedupe(candidates: list[Candidate]) -> list[Candidate]:
    """One candidate per website, and (2026-11-25) one per business name, so a business with no website is kept once.
    A listing with a website wins over the same name without one."""
    by_name: dict[str, int] = {}
    seen: set[str] = set()
    out: list[Candidate] = []
    for c in candidates:
        d, n = domain_of(c.website), name_key(c.name)
        if not n:
            continue
        if d and d in seen:
            i = next((j for j, o in enumerate(out) if domain_of(o.website) == d), None)
            if i is not None and c.categories:   # 2026-12-19: the same business found twice keeps both reasons
                out[i] = replace(out[i], categories=tuple(dict.fromkeys((*out[i].categories, *c.categories))))
            continue
        if n in by_name:
            i = by_name[n]
            reasons = tuple(dict.fromkeys((*out[i].categories, *c.categories)))
            if d and not out[i].website:   # the same business, now with its website
                # phone and address keep the source they came from (details.free_details names it on the card)
                keep = out[i] if (out[i].phone or out[i].address) else c
                out[i] = Candidate(out[i].name, c.website, keep.source, keep.phone, keep.address, keep.listing_url,
                                   categories=reasons)
                seen.add(d)
            elif reasons != out[i].categories:
                out[i] = replace(out[i], categories=reasons)
            continue
        by_name[n] = len(out)
        if d:
            seen.add(d)
        out.append(c)
    return out


# ---------------------------------------------------------------- demo fixtures
def fixture_candidates(fixtures_dir: Path, inputs: RunInputs) -> list[Candidate]:
    rows = json.loads((fixtures_dir / "candidates.json").read_text(encoding="utf-8"))
    if inputs.categories or inputs.plan:   # 2026-12-19 (business profiles): fixture kinds are category keys
        out = []
        for place in (inputs.cities + inputs.zips) if inputs.plan else ("",):
            keys, terms = inputs.plan_for(place) if inputs.plan else (inputs.categories, ())
            for r in rows:
                if excluded_org(r["name"], inputs.exclude_orgs):
                    continue
                why = [k for k in keys if k in r.get("kinds", [])]
                why += [f"custom:{t}" for t in terms if name_matches(t, r["name"])]
                if why:
                    out.append(Candidate(r["name"], r["website"], "fixture",
                                         categories=tuple(why + ([f"place:{place}"] if place else []))))
        return dedupe(out)
    return [Candidate(r["name"], r["website"], "fixture") for r in rows if inputs.buyer_kind in r.get("kinds", [])
            or inputs.buyer_kind == "other"]


class FixtureFetcher:
    """Serves ``fixture://<domain>/<page>`` from the packaged fixture folder. No network."""

    def __init__(self, root: Path, start_url: str) -> None:
        self.root, self.host = root, urllib.parse.urlsplit(start_url).hostname or ""

    def same_site(self, url: str) -> bool:
        parts = urllib.parse.urlsplit(url)
        return parts.scheme == "fixture" and parts.hostname == self.host

    def fetch_page(self, url: str) -> FetchedPage:
        parts = urllib.parse.urlsplit(url)
        name = parts.path.strip("/") or "index.html"
        path = (self.root / "web" / (parts.hostname or "") / name).resolve()
        if not self.same_site(url) or not str(path).startswith(str((self.root / "web").resolve())) or not path.is_file():
            raise FetchBlocked("not_found", "That page could not be read.")
        return FetchedPage(url=url, html=path.read_text(encoding="utf-8"))


def fixture_fetcher(fixtures_dir: Path) -> Callable[[str], FixtureFetcher]:
    return lambda url: FixtureFetcher(fixtures_dir, url)


def live_fetcher() -> Callable[[str], Any]:
    from gambit.research.safe_fetch import SiteFetcher
    return lambda url: SiteFetcher(url)


# ---------------------------------------------------------------- reading a candidate's pages
def collect_pages(fetcher: Any, start_url: str, max_pages: int = MAX_PAGES, follow: re.Pattern[str] = FOLLOW_RE,
                  *, outreach: bool = False) -> list[Page]:
    """The homepage plus the most relevant linked pages on the same site, at most ``max_pages``. Raises FetchBlocked when
    the homepage cannot be read."""
    large = False
    if outreach and max_pages >= 2 and hasattr(fetcher, "outreach_start"):
        first, large = fetcher.outreach_start(start_url)
        if large:
            max_pages -= 1
    else:
        first = fetcher.fetch_page(start_url)
    pages = [parse(first.url, first.html)]
    links = [link for link in pages[0].links if fetcher.same_site(link.href) and follow.search(link.text + " " + link.href)]
    seen = {first.url.rstrip("/"), start_url.rstrip("/")}
    attempts = 1
    for link in links:
        if len(pages) >= max_pages or (large and attempts >= max_pages):
            break
        href = link.href.split("#")[0]
        if href.rstrip("/") in seen:
            continue
        seen.add(href.rstrip("/"))
        attempts += 1
        try:
            got = fetcher.fetch_page(href)
        except FetchBlocked:
            continue
        pages.append(parse(got.url, got.html))
    return pages


# ---------------------------------------------------------------- live OpenStreetMap
class Found(list):
    """Candidates plus what went wrong finding them (2026-11-25): the run's feed says so instead of a silent 0."""

    def __init__(self, items: list[Candidate] | None = None, problems: list[str] | None = None) -> None:
        super().__init__(items or [])
        self.problems: list[str] = list(problems or [])
        self.uncovered: list[str] = []   # places outside the business list's coverage (said so, never "none found")
        # 2026-12-12 (Leads): places whose map listings may hold more businesses (the last page came back full)
        self.more: list[str] = []


MAP_RETRY_CODES = ("service_busy", "timeout", "rate_limited", "unreachable")


def osm_candidates(inputs: RunInputs, *, geocoder: Any, opener: Callable[..., Any] | None = None,
                   pause: Callable[[float], None] = time.sleep, radius: int = ZIP_RADIUS_MILES,
                   endpoints: tuple[str, ...] = (), page: int = 0, only: tuple[str, ...] | None = None) -> Found:
    """OpenStreetMap listings of the buyer kind in each of the user's cities and ZIP codes. Listings with a website come
    first; since 2026-11-25 (owner) listings without one are kept too: a business with no website is a lead, not noise.
    A busy map service is asked once more after a short pause; a place that still fails is named in ``problems``.

    2026-12-12 (Leads): a city search used to stop at the map's usual 10 listings. Page ``page`` asks each place for its
    nearest ``(page + 1) * MAP_PAGE_SIZE`` listings (nearest first, the same order every time, so each page holds the one
    before it; the run leaves out the businesses it has already seen). ``only`` limits a later page to the places named
    in the last page's ``more``: a place whose page came back short has nothing further."""
    from gambit.discovery import overpass

    kind: BuyerKind = inputs.kind
    out = Found()
    if not kind.osm_filters and not inputs.name_terms:   # 2026-12-21: said, so it never reads as "searched, found none"
        out.problems.append("The business list was not searched: these words name no kind of business it knows.")
        return out
    category = overpass.Category(key=f"outreach_{kind.key}", label=kind.label, industry=kind.label, filters=kind.osm_filters)
    limit = (max(0, page) + 1) * MAP_PAGE_SIZE
    from gambit.outreach.buyer_recommend import name_pattern, osm_filters
    for place in (*inputs.cities, *inputs.zips):
        if only is not None and place not in only:
            continue
        try:
            if inputs.nationwide:   # 2026-12-13: the whole business list; there is no public map service for this
                import os

                from gambit.discovery import local_places
                if local_places.configured_path(os.environ) is None:
                    out.problems.append("Nationwide search needs Solwise's business list, which this server does not have.")
                    return out
                area = local_places.nationwide_area()
            elif place in inputs.zips:
                # 2026-11-25: a bare ZIP is not a place name to the free-text lookup ("33418" was never found, so the map
                # was never searched). The ZIP lookup gives its centre; the area is the circle around it.
                point = geocoder.resolve_zip(place)
                area = overpass.area_around(point.lat, point.lon, radius, key=f"zip:{place}:r{radius}", label=f"ZIP {place}")
            else:
                found = geocoder.candidates_for(place)
                if not found:
                    continue
                box = found[0].area
                area = box if radius < PRO_RADIUS_MILES else overpass.area_around(   # pro: 25 miles around the centre
                    (box.south + box.north) / 2, (box.west + box.east) / 2, radius, key=f"city:{place}:r{radius}", label=place)
        except Exception:   # a place that cannot be resolved is skipped and named in the feed
            log.info("Outreach could not resolve a place")
            out.problems.append(f"{place} could not be found on the map.")
            continue
        kwargs: dict[str, Any] = {"opener": opener} if opener else {}
        # 2026-12-19 (refinement): with a plan, each place searches the categories of the services whose area it is,
        # and one search by business name for the owner's own customer types there
        keys, terms = inputs.plan_for(place) if inputs.plan else (inputs.categories, ())
        searches: list[tuple[Any, tuple[str, ...], tuple[str, ...]]] = []
        filters = osm_filters(keys) if inputs.plan else category.filters
        if filters:
            searches.append((category if not inputs.plan else overpass.Category(
                key=f"outreach_profile_{'_'.join(sorted(keys))[:60]}", label=kind.label, industry=kind.label,
                filters=filters), keys, ()))
        if terms:
            searches.append((overpass.Category(key=f"outreach_names_{'_'.join(sorted(terms))[:60]}", label=kind.label,
                                               industry=kind.label, filters=(),
                                               name_regex="|".join(name_pattern(x) for x in terms)), (), terms))
        covered = True
        for search, search_keys, search_terms in searches:
            if not covered:
                break
            elements = None
            # 2026-11-28: with ``endpoints`` (the free client report) a busy instance hands over to the next at once;
            # without them, the main instance is asked once more after a short pause, as before.
            tries = [{"endpoint": e} for e in endpoints] if endpoints else [{}, {}]
            for attempt, where in enumerate(tries, start=1):
                try:
                    elements = overpass.fetch_elements(search, area, **kwargs, **where, limit=limit)
                    break
                except overpass.DiscoveryError as error:
                    log.info("Outreach map search failed for a place (%s)", error.code)
                    if error.code == "not_covered":
                        out.uncovered.append(place)
                        out.problems.append(f"{place} is outside the area Solwise's business list covers (the western "
                                            "United States) for now.")
                        covered = False
                        break
                    if attempt < len(tries) and error.code in MAP_RETRY_CODES:
                        if not endpoints:
                            pause(5)
                        continue
                    out.problems.append(f"The map service did not answer for {place} ({error.code.replace('_', ' ')}).")
            if elements is None:
                continue
            if len(elements) >= limit and place not in out.more:   # a full page: the map may hold more for this place
                out.more.append(place)
            if area.radius_m:
                elements, _ = overpass.nearest_within(elements, area, limit=limit)
            records, _ = overpass.elements_to_records(elements, search)
            phones = osm_phones(elements)
            records = sorted(records, key=lambda r: not r.get("website"))
            found_as = profile_categories(elements, search_keys) if search_keys else {}
            for r in records:
                if excluded_org(r["name"], inputs.exclude_orgs):
                    continue
                why = list(found_as.get(r["external_id"], ()))
                why += [f"custom:{x}" for x in search_terms if name_matches(x, r["name"])]
                if search_terms and not why:   # the name search's pattern is looser than a whole-word match
                    continue
                if inputs.plan:
                    why.append(f"place:{place}")
                out.append(Candidate(r["name"], r.get("website") or "", "openstreetmap",
                                     phone=phones.get(r["external_id"], ""), address=r.get("location") or "",
                                     categories=tuple(why), lat=r.get("lat"), lon=r.get("lon")))
    return out


# 2026-12-21: the older preset kinds of buyer, as the customer types of Solwise's own list
_PRESET_TYPES = {"property_managers": ("property_managers",), "restaurants": ("restaurants", "cafes"),
                 "medical_offices": ("dental_offices", "medical_practices"), "retail": ("independent_retailers",),
                 "professional_offices": ("law_firms", "accounting_firms", "insurance_agencies", "financial_advisors"),
                 "trades": ("plumbing_companies", "electricians", "hvac_contractors", "roofers", "builders", "landscapers",
                            "specialty_trades"),
                 "gyms": ("fitness_studios",), "schools": ("schools", "childcare")}


def _centre(place: str, inputs: RunInputs, geocoder: Any, radius: int) -> tuple[float, float, float] | None:
    """A place's latitude, longitude and how many miles around it to look. None when it cannot be found."""
    try:
        if place in inputs.zips:
            point = geocoder.resolve_zip(place)
            return point.lat, point.lon, radius
        found = geocoder.candidates_for(place)
    except Exception:
        return None
    if not found:
        return None
    box = found[0].area
    return ((box.south + box.north) / 2, (box.west + box.east) / 2, max(radius, (box.north - box.south) * 69 / 2)
            if radius < PRO_RADIUS_MILES else radius)


def listed_candidates(inputs: RunInputs, *, geocoder: Any, businesses: Path | None, radius: int = ZIP_RADIUS_MILES,
                      page: int = 0, only: tuple[str, ...] | None = None) -> Found:
    """Businesses for a Leads search (2026-12-21): Solwise's own US list first, the ones most likely to publish an email
    ahead, then the map for what the list does not hold: searches by business name, and nearby businesses with no website.
    Without the list this is the map search, unchanged."""
    from gambit.discovery import business_list

    map_only = lambda: osm_candidates(inputs, geocoder=geocoder, radius=radius, page=page, only=only)  # noqa: E731
    if not business_list.ready(businesses):
        return map_only()
    assert businesses is not None
    out = Found()
    limit = (max(0, page) + 1) * MAP_PAGE_SIZE
    chosen = bool(inputs.plan or inputs.categories)
    listed, seen = False, set()
    for place in (*inputs.cities, *inputs.zips):
        keys = inputs.plan_for(place)[0] if chosen else _PRESET_TYPES.get(inputs.buyer_kind, ())
        keys = tuple(k for k in keys if k in business_list.KINDS)
        if not keys or (only is not None and place not in only):
            continue
        near = None if inputs.nationwide else _centre(place, inputs, geocoder, radius)
        if near is None and not inputs.nationwide:
            continue   # the map search below names a place it cannot find
        try:
            rows = business_list.find(businesses, keys, limit=limit, near=near)
        except LookupError:
            log.warning("Solwise's business list could not be read")
            return map_only()
        listed = True
        if len(rows) >= limit:
            out.more.append(place)
        for r in rows:
            site = domain_of(r["website"])
            if excluded_org(r["name"], inputs.exclude_orgs) or (place, site) in seen:   # one place of a chain is enough
                continue
            seen.add((place, site))
            why = ((r["kind"],) + ((f"place:{place}",) if inputs.plan else ())) if chosen else ()
            out.append(Candidate(r["name"], r["website"], "overture", phone=r["phone"], address=r["address"],
                                 categories=why, lat=r["lat"], lon=r["lon"]))
    rest = inputs
    if listed and inputs.nationwide:   # the list holds far more than the map: only business names are left to look for
        if not inputs.name_terms:
            return out
        rest = replace(inputs, categories=(), plan=tuple((where, (), terms) for where, _, terms in inputs.plan))
    if not rest.kind.osm_filters and not rest.name_terms and listed:
        return out
    more = osm_candidates(rest, geocoder=geocoder, radius=radius, page=page, only=only)
    out.extend(more)
    out.more += [x for x in more.more if x not in out.more]
    if listed:   # the map stops at the western states; the list does not
        out.problems = [x for x in more.problems if not any(x.startswith(f"{u} is outside") for u in more.uncovered)]
    else:
        out.problems, out.uncovered = more.problems, more.uncovered
    return out


def profile_categories(elements: list[dict[str, Any]], keys: tuple[str, ...]) -> dict[str, list[str]]:
    """2026-12-19 (business profiles): which chosen customer categories each map listing is, from its own tags."""
    from gambit.outreach.buyer_recommend import categories_for_tags
    out = {}
    for e in elements:
        tags = e.get("tags") if isinstance(e, dict) else None
        if isinstance(tags, dict):
            out[f"{e.get('type')}/{e.get('id')}"] = categories_for_tags(tags, keys)
    return out


def excluded_org(name: str, excluded: tuple[str, ...]) -> bool:
    """2026-12-19: an organization the profile excludes, by its name (case and spacing ignored, whole words)."""
    low = " " + " ".join(re.findall(r"[a-z0-9]+", str(name or "").lower())) + " "
    return any(f" {' '.join(re.findall(r'[a-z0-9]+', x.lower()))} " in low for x in excluded if x.strip())


def osm_phones(elements: list[dict[str, Any]]) -> dict[str, str]:
    """A business's listed phone by map id. Read here, for outreach only: the map search feature never collects phones."""
    found = {}
    for e in elements:
        tags = e.get("tags") if isinstance(e, dict) else None
        if not isinstance(tags, dict):
            continue
        phone = next((str(tags[k]).strip() for k in ("phone", "contact:phone") if str(tags.get(k) or "").strip()), "")
        if phone:
            found[f"{e.get('type')}/{e.get('id')}"] = phone[:40]
    return found


ROUND_HINTS = (
    "",
    " Also look in the towns next to these places (within about 10 miles).",
    " Look in the towns next to these places (within about 10 miles), and use listing sites you have not tried yet "
    "(Angi, Nextdoor, Thumbtack, HomeAdvisor, the chamber of commerce, local directories).",
    " Try other names for this kind of business and its specialties, in these places and the towns next to them.",
)


TRADE_WORDS = ("HVAC", "plumbing", "roofing", "electrical")


def trade_words(inputs: RunInputs) -> tuple[str, ...]:
    """2026-11-26 (Outreach Pro): one broad search returns few trades, so the run also searches trade by trade: the four
    main home service trades, then the user's own words. Other kinds of buyer have no trade list."""
    if inputs.buyer_kind != "trades":
        return ()
    return tuple(dict.fromkeys((*TRADE_WORDS, *inputs.extra_words)))


def search_query(inputs: RunInputs, round_no: int = 0, exclude: list[str] | tuple[str, ...] = (), trade: str = "",
                 radius: int = 0) -> str:
    """The web search request. Later rounds (2026-11-25) reach further and skip businesses already found. ``trade``
    (2026-11-26) narrows one search to one trade; ``radius`` names the run's area in miles."""
    places = ", ".join((*inputs.cities, *inputs.zips))
    words = ", ".join(inputs.extra_words)
    kind = inputs.kind.label.lower() if inputs.buyer_kind != "other" else words
    extra = f" ({words})" if words and inputs.buyer_kind != "other" and not trade else ""
    if trade:
        kind = f"{trade} contractors"
    where = f"in or within {radius} miles of {places}" if radius else f"in {places}"
    if inputs.anywhere:   # 2026-12-08: any location, including online companies
        where = "anywhere in the United States, including online and remote companies"
    elif inputs.nationwide:
        where = "anywhere in the United States"
    query = f"{kind}{extra} {where} that could buy {inputs.service}"
    if round_no:
        query += ROUND_HINTS[min(round_no, len(ROUND_HINTS) - 1)]
    if exclude:
        query += " Already found, do not list again: " + "; ".join(list(exclude)[:120]) + "."
    return query


def has_site(c: Candidate) -> bool:
    return bool(domain_of(c.website))

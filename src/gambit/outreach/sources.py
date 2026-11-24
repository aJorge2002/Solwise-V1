"""Where outreach candidates come from, and how a candidate's own pages are read (2026-11-21).

Live: OpenStreetMap listings of the buyer kind in each of the user's cities (through the existing ``discovery`` code), plus
OpenAI web search suggestions when configured. Demo: fictional fixture candidates and ``fixture://`` pages packaged with
the app. Either way a candidate is only a name and a website; its own pages are read with the safe fetcher (robots.txt,
public addresses only) before anything is decided."""

from __future__ import annotations

import json
import re
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gambit.outreach.buyers import BuyerKind, RunInputs
from gambit.outreach.htmlparse import Page, parse
from gambit.research.safe_fetch import FetchBlocked, FetchedPage

FOLLOW_RE = re.compile(r"contact|about|vendor|supplier|propert|portfolio|location|team|staff|our ?people|facilit|work with us",
                       re.I)
MAX_PAGES = 3
MAX_OSM_PER_CITY = 40


@dataclass(frozen=True)
class Candidate:
    name: str
    website: str
    source: str   # openstreetmap | openai_search | claude_search | fixture
    phone: str = ""     # from the map listing, when it has one (2026-11-23, prospect details)
    address: str = ""


def domain_of(url: str) -> str:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def dedupe(candidates: list[Candidate]) -> list[Candidate]:
    seen: set[str] = set()
    out = []
    for c in candidates:
        d = domain_of(c.website)
        if d and d not in seen:
            seen.add(d)
            out.append(c)
    return out


# ---------------------------------------------------------------- demo fixtures
def fixture_candidates(fixtures_dir: Path, inputs: RunInputs) -> list[Candidate]:
    rows = json.loads((fixtures_dir / "candidates.json").read_text(encoding="utf-8"))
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
def collect_pages(fetcher: Any, start_url: str, max_pages: int = MAX_PAGES, follow: re.Pattern[str] = FOLLOW_RE) -> list[Page]:
    """The homepage plus the most relevant linked pages on the same site, at most ``max_pages``. Raises FetchBlocked when
    the homepage cannot be read."""
    first = fetcher.fetch_page(start_url)
    pages = [parse(first.url, first.html)]
    links = [link for link in pages[0].links if fetcher.same_site(link.href) and follow.search(link.text + " " + link.href)]
    seen = {first.url.rstrip("/"), start_url.rstrip("/")}
    for link in links:
        if len(pages) >= max_pages:
            break
        href = link.href.split("#")[0]
        if href.rstrip("/") in seen:
            continue
        seen.add(href.rstrip("/"))
        try:
            got = fetcher.fetch_page(href)
        except FetchBlocked:
            continue
        pages.append(parse(got.url, got.html))
    return pages


# ---------------------------------------------------------------- live OpenStreetMap
def osm_candidates(inputs: RunInputs, *, geocoder: Any, opener: Callable[..., Any] | None = None) -> list[Candidate]:
    """OpenStreetMap listings of the buyer kind with a website, in each of the user's cities and ZIP codes."""
    from gambit.discovery import overpass

    kind: BuyerKind = inputs.kind
    if not kind.osm_filters:
        return []
    category = overpass.Category(key=f"outreach_{kind.key}", label=kind.label, industry=kind.label, filters=kind.osm_filters)
    out: list[Candidate] = []
    for place in (*inputs.cities, *inputs.zips):
        try:
            found = geocoder.candidates_for(place)
        except Exception:   # a place that cannot be resolved is skipped; the run reports what it found
            continue
        if not found:
            continue
        kwargs = {"opener": opener} if opener else {}
        try:
            elements = overpass.fetch_elements(category, found[0].area, **kwargs)
        except overpass.DiscoveryError:
            continue
        records, _ = overpass.elements_to_records(elements, category)
        phones = osm_phones(elements)
        out += [Candidate(r["name"], r["website"], "openstreetmap", phone=phones.get(r["external_id"], ""),
                          address=r.get("location") or "")
                for r in records if r.get("website")][:MAX_OSM_PER_CITY]
    return out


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


def search_query(inputs: RunInputs) -> str:
    places = ", ".join((*inputs.cities, *inputs.zips))
    words = ", ".join(inputs.extra_words)
    kind = inputs.kind.label.lower() if inputs.buyer_kind != "other" else words
    extra = f" ({words})" if words and inputs.buyer_kind != "other" else ""
    return f"{kind}{extra} in {places} that could buy {inputs.service}"
